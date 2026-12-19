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
            "last": <newest seq, or continuation cursor>,
            "reset": <since ahead of stream newest seq>,
            "truncated": <reply capped, page from last>}

`wait` long-polls (clamped 0..30, default 25): the reply is
held until at least one event newer than `since` exists or
the wait expires. The file tail is re-checked on a 100 ms
tick while waiting (only appended bytes are read and parsed),
so a held reply lands within ~0.1 s of the frame that
produced the event.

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
import ipaddress
import json
import os
import sys
import threading
import time
import urllib.parse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POLL_TICK_S = 0.1

# Incremental tail cache bound: the JSONL file is append-only
# and never rotated by the sink, so only the recent tail is
# retained in memory (matching the sink mirror bound). A
# cursor older than the retained tail falls back to one
# streaming scan of the file for that call.
MAX_CACHED_EVENTS = 1000

# One event line bound (excluding its newline), matching
# the stdio line cap: chat/join/party events are a few KB
# at the outside. Without it a giant newline-less partial
# line was re-read whole - and held whole as tail_raw - on
# every 100 ms poll. An over-cap line is skipped like a
# malformed one; the scan for its newline resumes where
# the last poll stopped instead of re-reading it (#107).
MAX_EVENT_LINE_BYTES = 1024 * 1024

# A /call body is one tool name plus its args object - a few
# KB at the outside. The cap refuses a declared length the
# handler would otherwise park a thread (and buffer) on.
MAX_CALL_BODY_BYTES = 1024 * 1024

# One /events reply bound, matching the retained tail: a
# stale cursor pages from the continuation `last` instead
# of replaying the whole stream in one body (#291).
MAX_EVENTS_REPLY = MAX_CACHED_EVENTS

# Bounded wait for the serialized /call lock: a verb queued
# behind a wedged call refuses instead of firing minutes
# later, out of the context that sent it (#291).
CALL_LOCK_WAIT_S = 5.0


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
    # site is unchanged. Digit count is bounded
    # before int(): past the Python 4300-digit
    # conversion limit int() raised for a legal
    # length spelled with thousands of leading
    # zeros, and a huge length refused only by that
    # interpreter limit (gone if the limit is
    # raised, leaving a quadratic conversion). Strip
    # zeros, refuse >18 significant digits in the
    # same ValueError shape; every length the 1 MiB
    # cap could accept converts exactly. Same helper
    # as server.py.
    values = headers.get_all("Content-Length", [])
    if len(values) > 1:
        raise ValueError("duplicate content-length")
    if not values:
        return 0
    text = values[0].strip()
    if not text or not text.isascii() \
            or not text.isdigit():
        raise ValueError("content-length shape")
    digits = text.lstrip("0") or "0"
    if len(digits) > 18:
        raise ValueError("content-length shape")
    return int(digits)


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
        out = {}
        for k, v in value.items():
            key = _safe_echo(k)
            if key in out:
                # Sanitizing can collide distinct keys
                # (a lone surrogate and a literal U+FFFD
                # both become U+FFFD); a dict comp would
                # silently drop the earlier entry. Keep
                # both under a suffixed key instead.
                n = 2
                while f"{key} ({n})" in out:
                    n += 1
                key = f"{key} ({n})"
            out[key] = _safe_echo(v)
        return out
    if isinstance(value, (list, tuple)):
        return [_safe_echo(v) for v in value]
    return value


def _parse_event_line(line):
    """One JSONL line as an event dict with an int seq, or
    None when the line is blank, malformed, a non-object, or
    carries no usable seq (all skipped, never a crash)."""
    line = line.strip()
    if not line:
        return None
    try:
        ev = json.loads(
            line,
            object_pairs_hook=_no_dup_object,
            parse_float=_finite_json_float,
            parse_constant=_refuse_json_constant)
    except (ValueError, RecursionError):
        # A deeply nested line raises RecursionError, not
        # ValueError: uncaught it poisoned the file, crashing
        # every /events and /health read instead of being
        # skipped like a mid-write line.
        return None
    if not isinstance(ev, dict):
        # A valid-JSON non-object line (123, "x", [..], null,
        # true) crashed ev.get with AttributeError, taking
        # /events and /health down with it instead of being
        # skipped like a mid-write line.
        return None
    seq = ev.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool) \
            or seq < 1:
        # The sink stamps seq >= 1; junk seq lines evicted
        # real events from the tail (#291).
        return None
    return ev


# Tail cache, one entry per events file: bytes of complete
# lines consumed, the newest seq seen, the retained recent
# tail, and the newest seq evicted from that tail. The sink
# only ever appends (lines are never rewritten or removed),
# so a poll parses just the bytes appended since the last
# one. Before this, every 100 ms long-poll tick - and every
# /health - re-read and re-parsed the whole ever-growing
# file: a 2000-event stream cost 2000 JSON parses per tick
# even with the cursor already at the end, and /health built
# the full event list only to discard it (#107).
_tail_lock = threading.Lock()
_tail_cache = {}


def _fresh_tail(dev, ino):
    return {"dev": dev, "ino": ino, "offset": 0, "last": None,
            "events": deque(maxlen=MAX_CACHED_EVENTS),
            "evicted_max": None,
            "tail_raw": None, "tail_ev": None,
            "oversized_scanned": None}


def _record_tail_event(state, ev):
    seq = ev["seq"]
    if state["last"] is not None and seq <= state["last"]:
        # Duplicate / non-increasing seq: permanently
        # invisible past an advanced cursor, and it evicted
        # real events from the tail. The sink contract is
        # unique and increasing; skip the rest (#291).
        return
    state["last"] = seq
    events = state["events"]
    if len(events) == MAX_CACHED_EVENTS:
        evicted = events[0]["idx"]
        if state["evicted_max"] is None or \
                evicted > state["evicted_max"]:
            state["evicted_max"] = evicted
    events.append({"idx": seq, "event": ev})


def _refresh_tail(path):
    """Bring the tail cache for path up to date; the state,
    or None when the file cannot be opened. Caller holds
    _tail_lock. A replaced or truncated file (new inode, or
    shorter than the consumed offset) restarts from zero.
    A final line without its newline yet is held as the
    provisional tail: parsed once per distinct content and
    served if already valid, but not consumed - when the
    newline lands it is recorded exactly once."""
    key = os.path.abspath(path)
    try:
        f = open(path, "rb")
    except OSError:
        _tail_cache.pop(key, None)
        return None
    with f:
        st = os.fstat(f.fileno())
        state = _tail_cache.get(key)
        if state is None or state["dev"] != st.st_dev or \
                state["ino"] != st.st_ino or \
                st.st_size < state["offset"]:
            if len(_tail_cache) >= 16:
                _tail_cache.clear()
            state = _fresh_tail(st.st_dev, st.st_ino)
            _tail_cache[key] = state
        while True:
            scanned = state["oversized_scanned"]
            if scanned is not None:
                if st.st_size < scanned:
                    # The over-cap partial shrank under
                    # the scan point (in-place rewrite):
                    # restart it from the consumed offset.
                    state["oversized_scanned"] = None
                    continue
                # Resume hunting the over-cap line's
                # newline where the last poll stopped;
                # only bytes appended since are read.
                f.seek(scanned)
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        state["oversized_scanned"] = scanned
                        state["tail_raw"] = None
                        state["tail_ev"] = None
                        return state
                    nl = chunk.find(b"\n")
                    if nl >= 0:
                        state["offset"] = scanned + nl + 1
                        state["oversized_scanned"] = None
                        state["tail_raw"] = None
                        state["tail_ev"] = None
                        break
                    scanned += len(chunk)
                continue
            f.seek(state["offset"])
            line = f.readline(MAX_EVENT_LINE_BYTES + 2)
            if not line:
                state["tail_raw"] = None
                state["tail_ev"] = None
                break
            if line.endswith(b"\n"):
                state["offset"] += len(line)
                state["tail_raw"] = None
                state["tail_ev"] = None
                if len(line) - 1 > MAX_EVENT_LINE_BYTES:
                    continue
                ev = _parse_event_line(line)
                if ev is not None:
                    _record_tail_event(state, ev)
                continue
            if len(line) > MAX_EVENT_LINE_BYTES:
                # Over-cap line, newline not yet seen:
                # never held or parsed; the chunk scan
                # above takes it from here.
                state["oversized_scanned"] = \
                    state["offset"] + len(line)
                state["tail_raw"] = None
                state["tail_ev"] = None
                continue
            if line != state["tail_raw"]:
                state["tail_raw"] = line
                state["tail_ev"] = _parse_event_line(line)
            break
    return state


def _scan_events(path, since):
    page = _scan_events_page(path, since)
    return page["events"], page["last"]


def _scan_events_page(path, since):
    """Streaming full scan for a cursor older than the
    retained tail: line by line, never the whole file in
    memory at once. The reply is capped at
    MAX_EVENTS_REPLY with `truncated` set and `last` as
    the continuation cursor; `reset` marks a cursor ahead
    of the stream newest seq (#291)."""
    events = []
    true_last = 0
    prev_seq = 0
    truncated = False
    try:
        f = open(path, "rb")
    except OSError:
        return {"events": events, "last": since,
                "reset": False, "truncated": False}
    with f:
        while True:
            line = f.readline(MAX_EVENT_LINE_BYTES + 2)
            if not line:
                break
            if len(line) - (1 if line.endswith(b"\n")
                            else 0) > MAX_EVENT_LINE_BYTES:
                # Over-cap line: skip it without holding
                # it whole, draining to its newline in
                # chunks when it runs past the cap read.
                if not line.endswith(b"\n"):
                    while True:
                        chunk = f.read(65536)
                        if not chunk:
                            break
                        nl = chunk.find(b"\n")
                        if nl >= 0:
                            f.seek(nl + 1 - len(chunk), 1)
                            break
                continue
            ev = _parse_event_line(line)
            if ev is None:
                continue
            seq = ev["seq"]
            if seq <= prev_seq:
                continue
            prev_seq = seq
            true_last = seq
            if seq > since:
                if len(events) >= MAX_EVENTS_REPLY:
                    truncated = True
                else:
                    events.append({"idx": seq, "event": ev})
    if truncated:
        last = events[-1]["idx"]
    elif since > true_last and true_last:
        last = true_last
    elif since > true_last:
        last = 0
    else:
        last = true_last if true_last else since
    return {"events": events, "last": last,
            "reset": since > true_last,
            "truncated": truncated}


def read_events(path, since):
    page = read_events_page(path, since)
    return page["events"], page["last"]


def read_events_page(path, since):
    """Events with seq > since as a page dict: events,
    last, reset, truncated. A missing or partially written
    file is not an error. Only appended bytes are parsed
    per call (see the tail cache above); a cursor older
    than the retained tail takes one streaming full scan.
    `reset` marks a cursor ahead of the stream newest seq
    (rotated/truncated stream) with the true last, instead
    of silence indistinguishable from a quiet seat;
    `truncated` marks a capped reply whose `last` is the
    continuation cursor (#291)."""
    with _tail_lock:
        state = _refresh_tail(path)
        if state is None:
            return {"events": [], "last": since,
                    "reset": False, "truncated": False}
        if state["evicted_max"] is not None and \
                since < state["evicted_max"]:
            stale = True
        else:
            stale = False
            events = [{"idx": e["idx"],
                       "event": dict(e["event"])}
                      for e in state["events"]
                      if e["idx"] > since]
            true_last = state["last"] or 0
            tail = state["tail_ev"]
            if tail is not None and \
                    tail["seq"] > true_last:
                true_last = tail["seq"]
                if tail["seq"] > since:
                    events.append({"idx": tail["seq"],
                                   "event": dict(tail)})
            truncated = len(events) > MAX_EVENTS_REPLY
            if truncated:
                events = events[:MAX_EVENTS_REPLY]
                last = events[-1]["idx"]
            else:
                last = true_last
            return {"events": events, "last": last,
                    "reset": since > true_last,
                    "truncated": truncated}
    if stale:
        # The whole-file scan runs OUTSIDE the tail lock:
        # holding it stalled every other poll and /health
        # behind one stale cursor rescan. The writer
        # appends without the lock either way, so the
        # scan loses no atomicity it ever provided (#107).
        return _scan_events_page(path, since)


def read_last_seq(path):
    """Newest seq in the stream, or 0: the /health answer
    without building (and discarding) the event list."""
    with _tail_lock:
        state = _refresh_tail(path)
        if state is None:
            return 0
        last = 0
        if state["last"] is not None and state["last"] > last:
            last = state["last"]
        tail = state["tail_ev"]
        if tail is not None and tail["seq"] > last:
            last = tail["seq"]
        return last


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


def _query_int(qs, key, default):
    values = qs.get(key)
    if values is None:
        return default
    if len(values) != 1:
        raise ValueError(f"duplicate {key}")
    text = values[0]
    if not text or not text.isascii() or not text.isdigit():
        raise ValueError(f"{key} shape")
    digits = text.lstrip("0") or "0"
    if len(digits) > 18:
        raise ValueError(f"{key} shape")
    return int(digits)


def load_config(path):
    """Validated seat-feed config, or ValueError.

    Before this, main() read the config with plain
    json.load and no shape check: a missing file, bad
    JSON, a missing key, or a non-object config crashed
    with a bare traceback; duplicate keys collapsed
    last-wins and NaN parsed; port True bound port 1,
    8795.9 truncated, "8795" coerced, and 0 / -1 / 99999
    were handed to the socket layer. bind was unchecked
    although the docstring promises localhost-only (the
    feed is reached over SSH and /call drives the seat):
    "" / "0.0.0.0" / a LAN address exposed the drive
    endpoint on every interface. An empty driver_config
    silently disabled /call, a non-object pin_connect
    was accepted at startup only to crash the handler
    (dict(pin)) on the first player_connect, and a pin
    with no driver_config silently did nothing. Refuse
    the shape here, before anything binds (#107)."""
    path = os.path.expanduser(path)
    try:
        with open(path) as f:
            cfg = json.load(
                f,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
    except OSError as e:
        raise ValueError(
            f"cannot read seat feed config {path}: {e}")
    except (ValueError, RecursionError) as e:
        raise ValueError(
            f"seat feed config {path} is not JSON: {e}")
    if not isinstance(cfg, dict):
        raise ValueError(
            f"seat feed config {path} must be a JSON object")
    unknown = sorted(set(cfg) - {
        "seat", "events_file", "port", "bind",
        "driver_config", "pin_connect"})
    if unknown:
        # A misspelled pin_connect silently dropped the
        # identity pin while /call kept working (#291).
        raise ValueError(
            f"seat feed config {path} unknown keys: "
            f"{unknown}")
    for key in ("seat", "events_file"):
        if not isinstance(cfg.get(key), str) or not cfg[key]:
            raise ValueError(
                f"seat feed config {path} {key} must be a "
                "non-empty string")
    port = cfg.get("port")
    if isinstance(port, bool) or not isinstance(port, int) \
            or not 1 <= port <= 65535:
        raise ValueError(
            f"seat feed config {path} port must be an "
            "integer 1-65535")
    bind = cfg.setdefault("bind", "127.0.0.1")
    if not isinstance(bind, str) or not bind:
        raise ValueError(
            f"seat feed config {path} bind must be a "
            "loopback address")
    if bind != "localhost":
        try:
            loopback = ipaddress.ip_address(bind).is_loopback
        except ValueError:
            loopback = False
        if not loopback:
            raise ValueError(
                f"seat feed config {path} bind must be a "
                "loopback address")
    driver_config = cfg.get("driver_config")
    if driver_config is not None and (
            not isinstance(driver_config, str)
            or not driver_config):
        raise ValueError(
            f"seat feed config {path} driver_config must "
            "be a non-empty string")
    pin_connect = cfg.get("pin_connect")
    if pin_connect is not None:
        if not isinstance(pin_connect, dict):
            raise ValueError(
                f"seat feed config {path} pin_connect must "
                "be an object")
        if not driver_config:
            raise ValueError(
                f"seat feed config {path} pin_connect "
                "needs driver_config")
    cfg["events_file"] = os.path.expanduser(cfg["events_file"])
    if driver_config:
        cfg["driver_config"] = os.path.expanduser(driver_config)
    return cfg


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
            if not call_lock.acquire(
                    timeout=CALL_LOCK_WAIT_S):
                self._json(503, {
                    "ok": False, "tool": tool,
                    "error": "seat busy: call queue wait "
                             "exceeded"})
                return
            try:
                text, is_error = call_driver(
                    driver_config, tool, args)
            except Exception as e:
                self._json(502, {"ok": False, "tool": tool,
                                 "error": f"{type(e).__name__}: "
                                          f"{e}"})
                return
            finally:
                call_lock.release()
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
                last = read_last_seq(events_file)
                self._json(200, {"ok": True, "seat": seat,
                                 "last_seq": last,
                                 "events_file": events_file})
                return
            if parsed.path != "/events":
                self._json(404, {"error": "not found"})
                return
            # Query shape: duplicate since/wait silently
            # took the FIRST value (a second reader framing
            # by the last saw a different cursor), int()
            # accepted spellings no poller sends ("1_0",
            # "+5", " 5"), a negative/blank/garbage since
            # fell back to 0 and replayed the whole stream,
            # and a >4300-digit value fell back the same
            # way past the int() conversion limit. Refuse
            # anything but one plain-digit value per key;
            # omission keeps the documented defaults and
            # wait keeps its 0..30 clamp (#107).
            qs = urllib.parse.parse_qs(
                parsed.query, keep_blank_values=True)
            try:
                since = _query_int(qs, "since", 0)
                wait = min(30, _query_int(qs, "wait", 25))
            except ValueError:
                self._json(400, {
                    "error": "since/wait must be single "
                             "non-negative integers"})
                return
            deadline = time.time() + wait
            while True:
                page = read_events_page(events_file, since)
                if page["events"] or page["reset"] or \
                        time.time() >= deadline:
                    break
                time.sleep(min(POLL_TICK_S,
                               max(0.0, deadline - time.time())))
            self._json(200, {"seat": seat,
                             "events": page["events"],
                             "last": page["last"],
                             "reset": page["reset"],
                             "truncated": page["truncated"]})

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
    try:
        cfg = load_config(args.config)
    except ValueError as e:
        print(f"seat_feed: {e}", file=sys.stderr)
        return 2
    seat = cfg["seat"]
    events_file = cfg["events_file"]
    port = cfg["port"]
    bind = cfg["bind"]
    driver_config = cfg.get("driver_config")
    pin_connect = cfg.get("pin_connect")
    try:
        server = ThreadingHTTPServer(
            (bind, port), make_handler(seat, events_file,
                                       driver_config,
                                       pin_connect))
    except OSError as e:
        print(f"seat_feed: cannot bind {bind}:{port}: {e}",
              file=sys.stderr)
        return 2
    server.daemon_threads = True
    print(f"seat feed '{seat}' on {bind}:{port} "
          f"serving {events_file}"
          f"{' with /call drive' if driver_config else ''}"
          f" pin_connect={'on' if pin_connect else 'off'}",
          file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
