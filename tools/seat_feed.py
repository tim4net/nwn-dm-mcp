#!/usr/bin/env python3
"""Serve one seat's event stream as a localhost long-poll feed.

The seat's session layer appends qualifying in-game events to
a JSONL file the moment their frames are parsed
(src/nwn_dm_mcp/events.py). This server tails that file and
exposes it in exactly the shape the fleet's Discord gateway
feeds use, so the same consumer pattern (a small poller, or a
watcher hook short-polling over SSH) works unchanged:

    GET /events?since=<seq>&wait=<secs>
        -> {"seat": <id>,
            "events": [{"idx": <seq>, "event": {...}}, ...],
            "last": <newest seq in the stream, or `since`>}

`wait` long-polls (clamped 0..30, default 25): the reply is
held until at least one event newer than `since` exists or
the wait expires. The file is re-read on a 100 ms tick while
waiting, so a held reply lands within ~0.1 s of the frame
that produced the event.

    GET /health
        -> {"ok": true, "seat": <id>, "last_seq": <n>,
            "events_file": <path>}

    POST /call        (only when the config sets driver_config)
        body: {"tool": "player_say", "args": {...}}
        -> {"ok": true, "tool": ..., "text": ...,
            "is_error": false}

    /call is the drive half of the feed, mirroring the
    Discord gateway feeds' POST /send: it forwards one tool
    call to the seat's own driver daemon (tools/dm_remote.py)
    and returns the tool's text. A bot whose tunnel key may
    open only this port can therefore both hear its seat
    (GET /events) and drive it (POST /call) without shell
    access to the host. When the config also sets
    pin_connect, a player_connect call ignores the caller's
    arguments and uses pin_connect verbatim - the seat can
    only ever enter the world as the one identity its
    operator configured.

Configuration is one JSON file (--config):

    {"seat": "saskia-dm",
     "events_file": "/home/.../events/dm-seat.jsonl",
     "port": 8795,
     "bind": "127.0.0.1",
     "driver_config": "/home/.../driver.json",   (optional)
     "pin_connect": {player_connect args}}       (optional)

Bind stays on localhost: the feed is reached over SSH (the
gateway-feed pattern), never exposed. One process serves one
seat; a second seat is a second process with its own config
and port (seat/README.md has the clone recipe, and
seat/nwn-seat-feed@.service runs instances under systemd).

Zero dependencies: Python standard library only.
"""
import argparse
import json
import os
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POLL_TICK_S = 0.1

# A /call body is one tool name plus its args object - a few
# KB at the outside. The cap refuses a declared length the
# handler would otherwise park a thread (and buffer) on.
MAX_CALL_BODY_BYTES = 1024 * 1024


def _no_dup_object(pairs):
    # Duplicate JSON keys: plain json.loads keeps the
    # LAST value silently, so {"tool": "player_say",
    # "tool": "player_disconnect"} executed the
    # second tool while anything reading the first
    # value saw a chat, and a duplicated event "seq"
    # rewound/fast-forwarded the feed cursor. An
    # escaped spelling ("\u0074ool") decodes to the
    # same key, so a text scan cannot catch it.
    # Refuse as a parse error - the /call 400 and the
    # read_events skip malformed JSON already gets
    # (#107). Same key in sibling objects is legal.
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(
                f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _finite_json_float(text):
    # Non-finite JSON numbers: Python json.loads
    # accepts the non-standard constants NaN /
    # Infinity / -Infinity, and an overflowing
    # exponent (1e999) silently becomes inf. Neither
    # is legal JSON, and both poison downstream:
    # a NaN request id echoes back through
    # json.dumps as bare NaN, which a strict MCP
    # client cannot parse - the tool already ran
    # but its reply reads as lost, inviting a retry
    # of a destructive verb; in dm_remote a NaN
    # reply id never matches its response slot
    # (nan != nan), so the caller times out on a
    # call that executed; a NaN event field or
    # daemon reply re-dumps as invalid JSON for
    # every strict reader. Refuse at parse, as a
    # ValueError, landing in the parse-error shape
    # each site already produces (#107). The mirror
    # case underflows: 1e-999 silently becomes 0.0,
    # so a nonzero value reads back as exact zero
    # (a zero id, a zero argument) with no signal.
    # Refuse a nonzero mantissa that rounds to
    # zero; true zeros (0.0, -0.0, 0e-999) and
    # tiny-but-representable values (5e-324,
    # 1e-320) parse as before, as do finite floats
    # however large (1e308); per-verb validators
    # still bound them.
    out = float(text)
    if out != out or out in (float("inf"),
                             float("-inf")):
        raise ValueError(
            f"non-finite JSON number: {text!r}")
    if out == 0.0:
        mantissa = text.lower().split("e", 1)[0]
        if any(c in "123456789" for c in mantissa):
            raise ValueError(
                f"JSON number underflows to zero: "
                f"{text!r}")
    return out


def _refuse_json_constant(name):
    raise ValueError(
        f"non-finite JSON constant: {name!r}")


def _content_length(headers):
    # Content-Length framing: headers.get returns the
    # FIRST of duplicate headers, so a request
    # carrying two lengths was framed by whichever
    # came first here while any other reader of the
    # same bytes (a proxy, a logger, a second parser)
    # could frame it by the other - the classic
    # request-smuggling split, and the leftover bytes
    # then parse as the next request on a kept-alive
    # connection. int() also accepts spellings no
    # HTTP peer sends: "1_0", "+10", and non-ASCII
    # digits all parse as 10. Refuse duplicates and
    # anything but plain ASCII digits as a
    # ValueError, landing in the 400 shape the length
    # cap already produces (#107). A missing header
    # stays 0 (the empty-body parse error), leading
    # zeros stay legal, and the cap check at the call
    # site is unchanged. Same helper as server.py.
    values = headers.get_all("Content-Length", [])
    if len(values) > 1:
        raise ValueError("duplicate content-length")
    if not values:
        return 0
    text = values[0].strip()
    if not text or not text.isascii() \
            or not text.isdigit():
        raise ValueError("content-length shape")
    return int(text)


def _declared_body(headers):
    # Unread-body keep-alive poisoning: routes that
    # never read a request body (GET, and seat_feed
    # early refusals) answered and kept the
    # connection, so a declared body was left in
    # the stream and parsed as the NEXT request -
    # on server.py the unauthenticated GET /health
    # was the entry, and the smuggled bytes ran as
    # a request the pooled connection never sent,
    # desyncing every later reply on it. The POST
    # refusal paths already close for exactly this
    # reason (#178/#189); the non-consuming routes
    # did not. Close whenever a body is declared:
    # any Transfer-Encoding header, or a
    # Content-Length that is not plain zero
    # (malformed and duplicate lengths count -
    # framing nobody here will consume). A bodyless
    # request keeps keep-alive exactly as before
    # (#107). Same helper in server.py/seat_feed.py.
    if headers.get_all("Transfer-Encoding", []):
        return True
    return any(v.strip().strip("0")
               for v in headers.get_all(
                   "Content-Length", []))


def _safe_echo(value):
    # Exception/tool echoes: /call replies quote the
    # tool name, the driver exception, and the tool
    # text verbatim, so a lone-surrogate string in any
    # of them put a surrogate escape on the wire that
    # no strict reader can decode (server.py _text,
    # same fix). Walk the reply shape and replace
    # each unpaired surrogate with U+FFFD; valid
    # Unicode echoes exactly as before (#107).
    if isinstance(value, str):
        return "".join(
            "\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c
            for c in value)
    if isinstance(value, dict):
        return {_safe_echo(k): _safe_echo(v)
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_safe_echo(v) for v in value]
    return value


def read_events(path, since):
    """All events in the JSONL stream with seq > since, as
    (events, last_seq). A missing or partially written file
    is not an error: the seat may not have emitted yet, and a
    line caught mid-write is skipped this round and read
    whole on the next."""
    events = []
    last = since
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return events, last
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(
                line,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
        except (ValueError, RecursionError):
            # A deeply nested line raises RecursionError,
            # not ValueError: uncaught it poisoned the
            # file, crashing every /events and /health
            # read instead of being skipped like a
            # mid-write line.
            continue
        if not isinstance(ev, dict):
            # A valid-JSON non-object line (123, "x", [..],
            # null, true) crashed ev.get with AttributeError,
            # taking /events and /health down with it instead
            # of being skipped like a mid-write line.
            continue
        seq = ev.get("seq")
        if not isinstance(seq, int) or isinstance(seq, bool):
            continue
        if seq > last:
            last = seq
        if seq > since:
            events.append({"idx": seq, "event": ev})
    return events, last


def call_driver(driver_config, tool, args):
    """Forward one tool call to the seat's driver daemon.

    Returns (text, is_error). Raises dm_remote.DriverError on
    transport/config failure. dm_remote lives beside this
    script in tools/; the import is lazy so a feed without a
    driver never pays for it.
    """
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import dm_remote
    cfg = dm_remote.load_config(driver_config)
    dm_remote.ensure_daemon(cfg)
    resp = dm_remote.send_op(cfg, {"op": "call", "name": tool,
                                   "args": args})
    if "driver_error" in resp:
        raise dm_remote.DriverError(resp["driver_error"])
    if "error" in resp:
        return (f"JSON-RPC error: {resp['error']}", True)
    return dm_remote.tool_text(resp)


def make_handler(seat, events_file, driver_config=None,
                 pin_connect=None):
    call_lock = threading.Lock()

    class FeedHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send_error(self, code, message=None,
                       explain=None):
            # Unimplemented methods land here via the
            # stdlib 501 path, which sends Connection:
            # close but never sets close_connection, so
            # a kept-alive connection parsed the unread
            # body as the next request (server.py, same
            # fix). Every send_error reply is terminal
            # for this connection (#107).
            self.close_connection = True
            super().send_error(code, message, explain)

        def _json(self, code, obj):
            raw = json.dumps(
                _safe_echo(obj)).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/call":
                # Body never read on this refusal;
                # close so it cannot parse as the
                # next request (server.py POST 404
                # already does).
                if _declared_body(self.headers):
                    self.close_connection = True
                self._json(404, {"error": "not found"})
                return
            if not driver_config:
                if _declared_body(self.headers):
                    self.close_connection = True
                self._json(403, {
                    "ok": False,
                    "error": "call endpoint not configured "
                             "for this seat"})
                return
            try:
                if self.headers.get_all(
                        "Transfer-Encoding", []):
                    # Any Transfer-Encoding header refuses,
                    # empty or duplicate included: get()
                    # returns the FIRST, so an empty first
                    # header hid a second "chunked"
                    # (server.py, same fix, #107).
                    # Chunked bodies are not read here;
                    # with no Content-Length they already
                    # failed as parse errors with the
                    # chunk bytes left unread, and with
                    # one the handler read chunk framing
                    # as the body. Refuse up front
                    # instead (server.py HTTP transport,
                    # PR #178, one layer out); close so
                    # the unread bytes cannot be parsed
                    # as the next request.
                    self.close_connection = True
                    raise ValueError("transfer encoding")
                length = _content_length(self.headers)
                if length < 0:
                    # read(-1) reads to EOF: a negative
                    # length parked the handler thread
                    # instead of refusing the request.
                    raise ValueError("negative length")
                if length > MAX_CALL_BODY_BYTES:
                    # Same park, other direction: an
                    # unbounded declared length made
                    # rfile.read(length) wait on (and
                    # buffer) a body no tool call needs.
                    raise ValueError("body too large")
                body = json.loads(
                    self.rfile.read(length).decode("utf-8"),
                    object_pairs_hook=_no_dup_object,
                    parse_float=_finite_json_float,
                    parse_constant=_refuse_json_constant)
                if not isinstance(body, dict):
                    # A valid-JSON non-object body crashed
                    # body["tool"] with a bare TypeError
                    # outside the except below, dropping
                    # the connection with no JSON answer.
                    raise ValueError("body shape")
                tool = body["tool"]
                args = body.get("args")
                if args is None:
                    args = {}
                # Falsy non-dict args ([], False, 0, "")
                # coerced via `or {}` and EXECUTED the
                # tool with no args - the envelope trap
                # PR #172 closed in server.py, one layer
                # out, where the coercion happened
                # before the server could refuse it.
                # Only omission/None is the empty form.
                if not isinstance(tool, str) or \
                        not isinstance(args, dict):
                    raise ValueError("tool/args shape")
            except (ValueError, KeyError, UnicodeDecodeError,
                    RecursionError):
                # RecursionError: deeply nested JSON
                # inside the body cap, same parse-refusal
                # shape instead of a dropped connection.
                # Close: a framing refusal (duplicate /
                # malformed / over-cap length) leaves the
                # body unread, and on a keep-alive
                # connection those bytes would parse as
                # the next request; after a body-shape
                # refusal the body was read and closing
                # is harmless. server.py already closes.
                self.close_connection = True
                self._json(400, {
                    "ok": False,
                    "error": "body must be JSON "
                             "{\"tool\": str, \"args\": object}"})
                return
            if tool == "player_connect" and \
                    pin_connect is not None:
                # The seat enters only as its pinned identity;
                # caller-supplied connect arguments are
                # ignored wholesale.
                args = dict(pin_connect)
            try:
                with call_lock:
                    text, is_error = call_driver(
                        driver_config, tool, args)
            except Exception as e:
                self._json(502, {"ok": False, "tool": tool,
                                 "error": f"{type(e).__name__}: "
                                          f"{e}"})
                return
            self._json(200, {"ok": not is_error, "tool": tool,
                             "text": text, "is_error": is_error})

        def do_GET(self):
            # GET never reads a body here; a declared
            # one would parse as the next request on
            # a kept-alive connection.
            if _declared_body(self.headers):
                self.close_connection = True
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path == "/health":
                _events, last = read_events(events_file, 0)
                self._json(200, {"ok": True, "seat": seat,
                                 "last_seq": last,
                                 "events_file": events_file})
                return
            if parsed.path != "/events":
                self._json(404, {"error": "not found"})
                return
            qs = urllib.parse.parse_qs(parsed.query)
            try:
                since = int(qs.get("since", ["0"])[0])
            except ValueError:
                since = 0
            try:
                wait = min(30, max(0, int(qs.get("wait",
                                                 ["25"])[0])))
            except ValueError:
                wait = 25
            deadline = time.time() + wait
            while True:
                events, last = read_events(events_file, since)
                if events or time.time() >= deadline:
                    break
                time.sleep(min(POLL_TICK_S,
                               max(0.0, deadline - time.time())))
            self._json(200, {"seat": seat, "events": events,
                             "last": last})

    return FeedHandler


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="seat_feed",
        description="Serve one seat's event stream as a "
                    "localhost long-poll feed (see docstring)")
    ap.add_argument("--config", required=True,
                    help="JSON config: seat, events_file, port, "
                         "bind")
    args = ap.parse_args(argv)
    with open(os.path.expanduser(args.config)) as f:
        cfg = json.load(f)
    seat = cfg["seat"]
    events_file = os.path.expanduser(cfg["events_file"])
    port = int(cfg["port"])
    bind = cfg.get("bind", "127.0.0.1")
    driver_config = cfg.get("driver_config")
    if driver_config:
        driver_config = os.path.expanduser(driver_config)
    pin_connect = cfg.get("pin_connect")
    server = ThreadingHTTPServer(
        (bind, port), make_handler(seat, events_file,
                                   driver_config, pin_connect))
    server.daemon_threads = True
    print(f"seat feed '{seat}' on {bind}:{port} "
          f"serving {events_file}"
          f"{' with /call drive' if driver_config else ''}",
          file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
