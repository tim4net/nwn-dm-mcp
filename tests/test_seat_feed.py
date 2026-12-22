#!/usr/bin/env python3
"""Seat feed test: tools/seat_feed.py serves a seat JSONL in
the gateway shape - /events with since/wait long-poll,
/health, and POST /call with pin_connect identity pinning -
against temp streams written the way the session layer
writes them.

Audit-hardened (#549): every verdict goes through check() /
check_eq() with an explicit counter, so the verdict survives
python3 -O (bare asserts vanish there and the old PASS print
was unconditional); an AST self-check pins zero bare asserts
in this file. GET/POST legs pin exact status, Content-Type,
Content-Length, and the full body dict, not subsets. The
since/wait query-shape matrix, malformed-JSONL matrix
(invalid JSON, seq shapes, duplicate/out-of-order seq,
oversize line, partial final line, rotation/truncation/
missing file), the 1000-event eviction/truncated page, the
/call refusal and driver-failure matrices, and the config
refusal matrix are covered. Ports are ephemeral, server
stderr is captured into failures, and shutdown has a kill
fallback.

Residuals pinned as-is so a change is a visible diff, not
endorsed as contract: a missing events file answers
since ahead of the stream with last=since and reset false
(no stream to reset against); an unknown tool name is
forwarded to the driver verbatim (the feed does not
validate tool names); args omitted or null forwards as {};
the wait clamp at 30 and the 25 s default are not
duration-witnessed (only that reset/event replies return
immediately under them), and the driver transport timeout
(180 s in dm_remote) is not exercised.

Run: python3 tests/test_seat_feed.py
"""
import ast
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.events import EventSink  # noqa: E402

CHECKS = [0]
QUERY_ERROR = {"error": "since/wait must be single "
                        "non-negative integers"}
BODY_ERROR = {"ok": False,
              "error": "body must be JSON "
                       "{\"tool\": str, \"args\": object}"}


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def http(base, path, data=None, headers=None, timeout=15):
    req = urllib.request.Request(
        base + path, data=data, headers=headers or {},
        method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def expect(base, path, status, doc, label, data=None,
           headers=None, timeout=15):
    code, hdrs, raw = http(base, path, data=data,
                           headers=headers, timeout=timeout)
    check_eq(code, status, label + " status")
    check_eq(hdrs.get("Content-Type"), "application/json",
             label + " content-type")
    check_eq(hdrs.get("Content-Length"), str(len(raw)),
             label + " content-length")
    check_eq(json.loads(raw.decode("utf-8")), doc,
             label + " body")
    return doc


def post_obj(base, path, obj, status, doc, label):
    return expect(base, path, status, doc, label,
                  data=json.dumps(obj).encode("utf-8"),
                  headers={"Content-Type":
                           "application/json"})


def raw_request(port, payload):
    """One raw HTTP/1.0 request; returns (status, headers,
    body dict). For framing urllib will not fake."""
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=15) as s:
        s.sendall(payload)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, body = b"".join(chunks).partition(b"\r\n\r\n")
    lines = head.decode("iso-8859-1").split("\r\n")
    status = int(lines[0].split(" ", 2)[1])
    hdrs = {}
    for line in lines[1:]:
        k, _, v = line.partition(":")
        hdrs[k.strip()] = v.strip()
    return status, hdrs, body


def expect_raw(port, payload, status, doc, label):
    code, hdrs, body = raw_request(port, payload)
    check_eq(code, status, label + " status")
    check_eq(hdrs.get("Content-Type"), "application/json",
             label + " content-type")
    check_eq(hdrs.get("Content-Length"), str(len(body)),
             label + " content-length")
    check_eq(json.loads(body.decode("utf-8")), doc,
             label + " body")


def raw_post(port, header_lines, body=b""):
    head = ("POST /call HTTP/1.0\r\nHost: 127.0.0.1\r\n"
            "Content-Type: application/json\r\n"
            + "".join(h + "\r\n" for h in header_lines)
            + "\r\n").encode("utf-8")
    return head + body


class Feed:
    """One seat_feed subprocess on an ephemeral port, stderr
    captured to a file so a startup crash reads as itself,
    not as a health timeout."""

    def __init__(self, d, name, seat, events_file, extra=None):
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        self.seat = seat
        self.events_file = events_file
        cfg = {"seat": seat, "events_file": events_file,
               "port": self.port, "bind": "127.0.0.1"}
        cfg.update(extra or {})
        cfg_path = os.path.join(d, name + ".json")
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        self.err_path = os.path.join(d, name + ".stderr")
        self.err_file = open(self.err_path, "wb")
        self.proc = subprocess.Popen(
            [sys.executable,
             os.path.join(ROOT, "tools", "seat_feed.py"),
             "--config", cfg_path],
            stdout=subprocess.DEVNULL, stderr=self.err_file)
        self.wait_health()

    def stderr(self):
        self.err_file.flush()
        with open(self.err_path, "rb") as f:
            return f.read().decode("utf-8", "replace")

    def health_doc(self, last_seq):
        return {"ok": True, "seat": self.seat,
                "last_seq": last_seq,
                "events_file": self.events_file}

    def wait_health(self, deadline_s=15):
        t0 = time.time()
        last_err = None
        while time.time() - t0 < deadline_s:
            if self.proc.poll() is not None:
                raise AssertionError(
                    "feed %s exited rc=%s; stderr: %s"
                    % (self.seat, self.proc.returncode,
                       self.stderr()))
            try:
                code, _, raw = http(self.base, "/health",
                                    timeout=2)
                if code == 200:
                    return json.loads(raw.decode("utf-8"))
            except Exception as e:  # not up yet
                last_err = e
            time.sleep(0.1)
        raise AssertionError(
            "feed %s did not come up (%r); stderr: %s"
            % (self.seat, last_err, self.stderr()))

    def expect_health(self, last_seq, label):
        expect(self.base, "/health", 200,
               self.health_doc(last_seq), label)

    def expect_events(self, query, events, last, label,
                      reset=False, truncated=False):
        expect(self.base, "/events?" + query, 200,
               {"seat": self.seat, "events": events,
                "last": last, "reset": reset,
                "truncated": truncated}, label)

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)
        check(self.proc.poll() is not None,
              "feed %s stopped" % self.seat)
        self.err_file.close()


class FakeDriver(threading.Thread):
    """A dm_remote daemon stand-in on the config's unix
    socket: answers ping, records every request verbatim,
    returns canned tool text, with failure modes keyed by
    tool name. Just enough of the daemon protocol for the
    feed's /call path to be exercised end to end."""

    def __init__(self, state_dir):
        super().__init__(daemon=True)
        self.requests = []
        self.lock = threading.Lock()
        self.sock = socket.socket(socket.AF_UNIX,
                                  socket.SOCK_STREAM)
        self.sock.bind(os.path.join(state_dir, "driver.sock"))
        self.sock.listen(8)

    def calls(self):
        with self.lock:
            return [(r["name"], r.get("args"))
                    for r in self.requests
                    if r.get("op") == "call"]

    def run(self):
        while True:
            conn, _ = self.sock.accept()
            threading.Thread(target=self._client, args=(conn,),
                             daemon=True).start()

    def _client(self, conn):
        try:
            data = b""
            while not data.endswith(b"\n"):
                chunk = conn.recv(65536)
                if not chunk:
                    break
                data += chunk
            req = json.loads(data.decode("utf-8"))
            with self.lock:
                self.requests.append(req)
            if req.get("op") == "ping":
                resp = {"driver": "ok", "server_dead": None}
            elif req.get("op") == "call":
                name = req["name"]
                if name == "slow_tool":
                    time.sleep(6)
                if name == "driver_error_tool":
                    resp = {"driver_error": "boom"}
                elif name == "rpc_error_tool":
                    resp = {"jsonrpc": "2.0", "id": 1,
                            "error": {"code": -32601,
                                      "message": "nope"}}
                else:
                    resp = {"jsonrpc": "2.0", "id": 1,
                            "result": {
                                "content": [{
                                    "type": "text",
                                    "text": "fake:" + name}],
                                "isError":
                                    name == "is_error_tool"}}
            else:
                resp = {"driver_error": "unknown op"}
            conn.sendall((json.dumps(resp) + "\n").encode())
        except Exception:
            pass
        finally:
            conn.close()


def ev(seq, **fields):
    doc = {"seq": seq}
    doc.update(fields)
    return {"idx": seq, "event": doc}


def config_refusals(d):
    """load_config refusal matrix through the real CLI:
    exit 2, empty stdout, exact stderr line, nothing binds."""
    tool = os.path.join(ROOT, "tools", "seat_feed.py")
    base = {"seat": "s", "events_file": os.path.join(d, "e"),
            "port": free_port(), "bind": "127.0.0.1"}

    def run_case(label, content, want_stderr):
        path = os.path.join(d, "bad-" + label + ".json")
        if content is not None:
            with open(path, "w") as f:
                f.write(content if isinstance(content, str)
                        else json.dumps(content))
        out = subprocess.run(
            [sys.executable, tool, "--config", path],
            capture_output=True, timeout=10)
        check_eq(out.returncode, 2, label + " rc")
        check_eq(out.stdout, b"", label + " stdout")
        check_eq(out.stderr.decode("utf-8"),
                 want_stderr.replace("{path}", path),
                 label + " stderr")

    def cfg(**over):
        doc = dict(base)
        doc.update(over)
        return doc

    run_case("missing", None,
             "seat_feed: cannot read seat feed config {path}: "
             "[Errno 2] No such file or directory: "
             "'{path}'\n")
    run_case("malformed", "{",
             "seat_feed: seat feed config {path} is not JSON: "
             "Expecting property name enclosed in double "
             "quotes: line 1 column 2 (char 1)\n")
    run_case("non-object", "[]",
             "seat_feed: seat feed config {path} must be a "
             "JSON object\n")
    run_case("duplicate-key",
             '{"seat": "a", "seat": "b", "events_file": "e",'
             ' "port": 1}',
             "seat_feed: seat feed config {path} is not JSON: "
             "duplicate JSON key: 'seat'\n")
    run_case("nan-port",
             '{"seat": "s", "events_file": "e", "port": NaN}',
             "seat_feed: seat feed config {path} is not JSON: "
             "non-finite JSON constant: 'NaN'\n")
    run_case("unknown-key", cfg(pin_conect={}),
             "seat_feed: seat feed config {path} unknown "
             "keys: ['pin_conect']\n")
    for label, doc in (("seat-missing",
                        {k: v for k, v in base.items()
                         if k != "seat"}),
                       ("seat-empty", cfg(seat="")),
                       ("seat-int", cfg(seat=7))):
        run_case(label, doc,
                 "seat_feed: seat feed config {path} seat "
                 "must be a non-empty string\n")
    run_case("events-empty", cfg(events_file=""),
             "seat_feed: seat feed config {path} events_file "
             "must be a non-empty string\n")
    for label, port in (("port-bool", True), ("port-zero", 0),
                        ("port-big", 65536),
                        ("port-str", "8795"),
                        ("port-float", 8795.5)):
        run_case(label, cfg(port=port),
                 "seat_feed: seat feed config {path} port "
                 "must be an integer 1-65535\n")
    for label, bind in (("bind-empty", ""),
                        ("bind-any", "0.0.0.0")):
        run_case(label, cfg(bind=bind),
                 "seat_feed: seat feed config {path} bind "
                 "must be a loopback address\n")
    for label, dc in (("driver-empty", ""),
                      ("driver-int", 123)):
        run_case(label, cfg(driver_config=dc),
                 "seat_feed: seat feed config {path} "
                 "driver_config must be a non-empty string\n")
    run_case("pin-non-object",
             cfg(driver_config="d.json", pin_connect=[]),
             "seat_feed: seat feed config {path} pin_connect "
             "must be an object\n")
    run_case("pin-no-driver", cfg(pin_connect={}),
             "seat_feed: seat feed config {path} pin_connect "
             "needs driver_config\n")


def main():
    # AST self-check: zero bare asserts, so -O cannot
    # silently drop the verdict.
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    check_eq([n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "no bare asserts in this file")

    with tempfile.TemporaryDirectory() as d:
        config_refusals(d)

        events_file = os.path.join(d, "events.jsonl")
        feed = Feed(d, "feed", "test-seat", events_file)
        try:
            # Missing events file: health ok at seq 0, empty
            # page; since ahead pins last=since, reset false
            # (residual, see docstring).
            feed.expect_health(0, "health missing file")
            feed.expect_events("since=0&wait=0", [], 0,
                               "events missing file")
            feed.expect_events("since=5&wait=0", [], 5,
                               "events missing file ahead")

            e1 = ev(1, seat="test-seat", kind="join",
                    character="Legal1")
            e2 = ev(2, seat="test-seat", kind="chat",
                    channel="tell", text="hi")
            with open(events_file, "w") as f:
                for e in (e1, e2):
                    f.write(json.dumps(e["event"]) + "\n")
            feed.expect_health(2, "health two events")
            feed.expect_events("since=0&wait=0", [e1, e2], 2,
                               "events since 0 exact")
            feed.expect_events("since=1&wait=0", [e2], 2,
                               "since exclusive")
            feed.expect_events("since=2&wait=0", [], 2,
                               "since at tail")
            feed.expect_events("since=001&wait=0", [e2], 2,
                               "leading zeros legal")
            feed.expect_events("wait=0", [e1, e2], 2,
                               "since omitted defaults 0")
            feed.expect_events("since=0", [e1, e2], 2,
                               "wait omitted, events ready")
            feed.expect_events("since=99&wait=0", [], 2,
                               "since ahead reset", reset=True)
            feed.expect_events("since=99&wait=99", [], 2,
                               "reset answers at once",
                               reset=True)

            # Query-shape refusals: exact 400 body each.
            for label, query in (
                    ("since-negative", "since=-1&wait=0"),
                    ("since-blank", "since=&wait=0"),
                    ("since-garbage", "since=abc&wait=0"),
                    ("since-duplicate",
                     "since=0&since=1&wait=0"),
                    ("since-plus", "since=%2B1&wait=0"),
                    ("since-space", "since=%201&wait=0"),
                    ("since-underscore", "since=1_0&wait=0"),
                    ("since-huge",
                     "since=1234567890123456789&wait=0"),
                    ("wait-negative", "since=0&wait=-1"),
                    ("wait-blank", "since=0&wait="),
                    ("wait-garbage", "since=0&wait=soon"),
                    ("wait-duplicate",
                     "since=0&wait=0&wait=1"),
                    ("wait-plus", "since=0&wait=%2B1")):
                expect(feed.base, "/events?" + query, 400,
                       QUERY_ERROR, label)

            expect(feed.base, "/nope", 404,
                   {"error": "not found"}, "unknown GET path")
            post_obj(feed.base, "/nope", {}, 404,
                     {"error": "not found"}, "unknown POST path")
            # /call with no driver configured is refused,
            # not silently proxied.
            post_obj(feed.base, "/call",
                     {"tool": "player_say",
                      "args": {"text": "hi"}}, 403,
                     {"ok": False,
                      "error": "call endpoint not configured "
                               "for this seat"},
                     "call no driver")

            # The sink stamps seq+ts; the feed serves the
            # stamped event whole (ts shape checked, the
            # rest exact).
            sink = EventSink(events_file)
            sink.emit({"seat": "test-seat", "kind": "chat",
                       "channel": "shout", "text": "stamped"})
            code, _, raw = http(feed.base,
                                "/events?since=2&wait=0")
            check_eq(code, 200, "sink event status")
            doc = json.loads(raw.decode("utf-8"))
            check_eq(doc["last"], 3, "sink event last")
            check_eq(len(doc["events"]), 1, "sink event count")
            stamped = dict(doc["events"][0]["event"])
            ts = stamped.pop("ts", None)
            check(isinstance(ts, (int, float))
                  and not isinstance(ts, bool) and ts > 0,
                  "sink event ts stamped")
            check_eq(doc["events"][0]["idx"], 3,
                     "sink event idx")
            check_eq(stamped,
                     {"seq": 3, "seat": "test-seat",
                      "kind": "chat", "channel": "shout",
                      "text": "stamped"},
                     "sink event fields exact")
            feed.expect_health(3, "health after sink")

            # Long-poll: an event written mid-wait is served
            # promptly, thread errors re-raised.
            box = {}

            def poll():
                try:
                    box["result"] = http(
                        feed.base, "/events?since=3&wait=10",
                        timeout=15)
                    box["at"] = time.time()
                except Exception as e:
                    box["error"] = e

            t = threading.Thread(target=poll)
            t0 = time.time()
            t.start()
            time.sleep(0.5)
            e4 = ev(4, seat="test-seat", kind="chat",
                    channel="shout", text="now")
            with open(events_file, "a") as f:
                f.write(json.dumps(e4["event"]) + "\n")
            t.join(timeout=10)
            check(not t.is_alive(), "long-poll returned")
            check("error" not in box,
                  "long-poll no thread error: %r"
                  % box.get("error"))
            elapsed = box["at"] - t0
            check(0.4 < elapsed < 2.5,
                  "long-poll prompt: %.2fs" % elapsed)
            code, _, raw = box["result"]
            check_eq(code, 200, "long-poll status")
            check_eq(json.loads(raw.decode("utf-8")),
                     {"seat": "test-seat", "events": [e4],
                      "last": 4, "reset": False,
                      "truncated": False},
                     "long-poll body exact")

            # Wait expiry: no event, empty reply at deadline.
            t0 = time.time()
            feed.expect_events("since=4&wait=1", [], 4,
                               "wait expiry empty")
            elapsed = time.time() - t0
            check(0.9 < elapsed < 2.5,
                  "wait expiry bounded: %.2fs" % elapsed)

            # Malformed JSONL matrix: every bad shape is
            # skipped, the valid line after them serves
            # with its full payload.
            e5 = ev(5, seat="test-seat", kind="chat",
                    channel="tell", text="after")
            bad_lines = (
                "123", '"hello"', "[1, 2]", "null", "true",
                "not json {", "",
                '{"seq": true, "kind": "chat"}',
                '{"seq": "5", "kind": "chat"}',
                '{"seq": 5.0, "kind": "chat"}',
                '{"seq": 0, "kind": "chat"}',
                '{"seq": -1, "kind": "chat"}',
                '{"seq": 5, "seq": 6, "kind": "chat"}',
                '{"seq": 5, "kind": "chat", "x": NaN}',
                '{"kind": "chat"}',
            )
            with open(events_file, "a") as f:
                for bad in bad_lines:
                    f.write(bad + "\n")
                f.write(json.dumps(e5["event"]) + "\n")
            feed.expect_events("since=4&wait=0", [e5], 5,
                               "malformed skipped, valid serves")
            feed.expect_health(5, "health after malformed")

            # Duplicate and out-of-order seq never serve.
            e6 = ev(6, seat="test-seat", kind="chat",
                    channel="tell", text="six")
            with open(events_file, "a") as f:
                f.write(json.dumps(
                    {"seq": 5, "seat": "test-seat",
                     "kind": "chat", "text": "dupe"}) + "\n")
                f.write(json.dumps(
                    {"seq": 3, "seat": "test-seat",
                     "kind": "chat", "text": "late"}) + "\n")
                f.write(json.dumps(e6["event"]) + "\n")
            feed.expect_events("since=5&wait=0", [e6], 6,
                               "duplicate/out-of-order skipped")

            # Partial final line: served provisionally,
            # recorded exactly once when the newline lands.
            e7 = ev(7, seat="test-seat", kind="chat",
                    channel="tell", text="partial")
            e8 = ev(8, seat="test-seat", kind="chat",
                    channel="tell", text="eight")
            with open(events_file, "a") as f:
                f.write(json.dumps(e7["event"]))
            feed.expect_events("since=6&wait=0", [e7], 7,
                               "partial line provisional")
            feed.expect_health(7, "health partial")
            with open(events_file, "a") as f:
                f.write("\n" + json.dumps(e8["event"]) + "\n")
            feed.expect_events("since=6&wait=0", [e7, e8], 8,
                               "partial recorded once")

            # Oversize line (>1 MiB) skipped whole; the
            # valid line after it serves.
            e10 = ev(10, seat="test-seat", kind="chat",
                     channel="tell", text="ten")
            big = json.dumps({"seq": 9, "seat": "test-seat",
                              "kind": "chat",
                              "text": "x" * (1024 * 1024)})
            check(len(big) > 1024 * 1024, "oversize fixture")
            with open(events_file, "a") as f:
                f.write(big + "\n")
                f.write(json.dumps(e10["event"]) + "\n")
            feed.expect_events("since=8&wait=0", [e10], 10,
                               "oversize line skipped")
            feed.expect_health(10, "health after oversize")

            # Rotation: a replaced file (new inode) restarts
            # the tail; reset flags cursors ahead of it.
            r1 = ev(1, seat="test-seat", kind="join",
                    character="Rotated")
            r2 = ev(2, seat="test-seat", kind="chat",
                    channel="tell", text="rotated")
            rotated = os.path.join(d, "rotated.jsonl")
            with open(rotated, "w") as f:
                for e in (r1, r2):
                    f.write(json.dumps(e["event"]) + "\n")
            os.replace(rotated, events_file)
            feed.expect_health(2, "health after rotation")
            feed.expect_events("since=0&wait=0", [r1, r2], 2,
                               "rotated stream serves")
            feed.expect_events("since=10&wait=0", [], 2,
                               "pre-rotation cursor resets",
                               reset=True)

            # In-place truncation restarts from zero too.
            with open(events_file, "w") as f:
                f.write(json.dumps(r1["event"]) + "\n")
            feed.expect_health(1, "health after truncation")
            feed.expect_events("since=0&wait=0", [r1], 1,
                               "truncated stream serves")

            # Removal: back to the missing-file answers.
            os.unlink(events_file)
            feed.expect_health(0, "health after removal")
            feed.expect_events("since=0&wait=0", [], 0,
                               "events after removal")
        finally:
            feed.stop()

        # Eviction / truncated page past 1000 events.
        big_file = os.path.join(d, "big.jsonl")
        all_events = [ev(i, seat="evict-seat", kind="chat",
                         channel="tell", text="m%d" % i)
                      for i in range(1, 1006)]
        with open(big_file, "w") as f:
            for e in all_events:
                f.write(json.dumps(e["event"]) + "\n")
        evict = Feed(d, "evict", "evict-seat", big_file)
        try:
            evict.expect_health(1005, "evict health")
            evict.expect_events("since=0&wait=0",
                                all_events[:1000], 1000,
                                "stale cursor truncated page",
                                truncated=True)
            evict.expect_events("since=1000&wait=0",
                                all_events[1000:], 1005,
                                "continuation page")
            evict.expect_events("since=5&wait=0",
                                all_events[5:], 1005,
                                "retained tail boundary")
        finally:
            evict.stop()

        # Drive half: a second feed wired to a fake driver
        # daemon, with pin_connect set, sharing the eviction
        # file (own seat/health, no cross-feed bleed).
        state_dir = os.path.join(d, "driver-state")
        os.makedirs(state_dir)
        fake = FakeDriver(state_dir)
        fake.start()
        driver_cfg = os.path.join(d, "driver.json")
        with open(driver_cfg, "w") as f:
            json.dump({"ssh_command": ["/bin/bash"],
                       "remote_launcher": "/bin/true",
                       "state_dir": state_dir}, f)
        pin = {"account": "tester",
               "character": "legalplayer9", "port": 51220}
        drive = Feed(d, "drive", "drive-seat", big_file,
                     extra={"driver_config": driver_cfg,
                            "pin_connect": pin})
        try:
            drive.expect_health(1005, "drive health own seat")
            drive.expect_events(
                "since=1004&wait=0",
                [dict(all_events[1004])], 1005,
                "drive events shared file")

            def ok_doc(tool, text=None, is_error=False):
                return {"ok": not is_error, "tool": tool,
                        "text": text if text is not None
                        else "fake:" + tool,
                        "is_error": is_error}

            post_obj(drive.base, "/call",
                     {"tool": "player_say",
                      "args": {"text": "hi"}}, 200,
                     ok_doc("player_say"), "call player_say")
            check_eq(fake.requests[-2:], [
                {"op": "ping"},
                {"op": "call", "name": "player_say",
                 "args": {"text": "hi"}}],
                "driver ping+call shapes exact")
            # args omitted / null forwards as {} (pinned).
            post_obj(drive.base, "/call",
                     {"tool": "player_say"}, 200,
                     ok_doc("player_say"), "call args omitted")
            check_eq(fake.calls()[-1], ("player_say", {}),
                     "args omitted forwarded empty")
            post_obj(drive.base, "/call",
                     {"tool": "player_say", "args": None}, 200,
                     ok_doc("player_say"), "call args null")
            check_eq(fake.calls()[-1], ("player_say", {}),
                     "args null forwarded empty")
            # player_connect is pinned: caller arguments are
            # replaced wholesale, even omitted ones.
            post_obj(drive.base, "/call",
                     {"tool": "player_connect",
                      "args": {"account": "mallory"}}, 200,
                     ok_doc("player_connect"), "call pinned")
            check_eq(fake.calls()[-1], ("player_connect", pin),
                     "pin replaces caller args")
            post_obj(drive.base, "/call",
                     {"tool": "player_connect"}, 200,
                     ok_doc("player_connect"),
                     "call pinned no args")
            check_eq(fake.calls()[-1], ("player_connect", pin),
                     "pin applies without caller args")
            # Pin does not touch non-connect tools.
            post_obj(drive.base, "/call",
                     {"tool": "player_say",
                      "args": {"account": "mallory",
                               "text": "hi"}}, 200,
                     ok_doc("player_say"), "call non-connect")
            check_eq(fake.calls()[-1],
                     ("player_say",
                      {"account": "mallory", "text": "hi"}),
                     "non-connect args verbatim")
            # Unknown tool forwarded verbatim (pinned
            # residual: feed does not validate names).
            post_obj(drive.base, "/call",
                     {"tool": "unknown_tool", "args": {}}, 200,
                     ok_doc("unknown_tool"), "call unknown tool")
            # Driver failure shapes.
            post_obj(drive.base, "/call",
                     {"tool": "is_error_tool", "args": {}}, 200,
                     ok_doc("is_error_tool", is_error=True),
                     "call isError")
            post_obj(drive.base, "/call",
                     {"tool": "rpc_error_tool", "args": {}}, 200,
                     ok_doc("rpc_error_tool",
                            text="JSON-RPC error: "
                                 "{'code': -32601, "
                                 "'message': 'nope'}",
                            is_error=True),
                     "call rpc error")
            post_obj(drive.base, "/call",
                     {"tool": "driver_error_tool", "args": {}},
                     502,
                     {"ok": False, "tool": "driver_error_tool",
                      "error": "DriverError: boom"},
                     "call driver_error")

            # Body-shape refusals: exact 400 body, and none
            # of them reach the driver.
            calls_before = len(fake.calls())
            for label, obj in (
                    ("missing tool", {"args": {}}),
                    ("tool int", {"tool": 7, "args": {}}),
                    ("args list",
                     {"tool": "player_say", "args": []}),
                    ("args false",
                     {"tool": "player_say", "args": False}),
                    ("body list", [1, 2]),
                    ("body string", "player_say")):
                post_obj(drive.base, "/call", obj, 400,
                         BODY_ERROR, label)
            for label, raw in (
                    ("duplicate keys",
                     b'{"tool": "player_say",'
                     b' "tool": "player_disconnect",'
                     b' "args": {}}'),
                    ("nan arg",
                     b'{"tool": "player_say",'
                     b' "args": {"x": NaN}}'),
                    ("invalid json", b"{nope"),
                    ("empty body", b"")):
                expect(drive.base, "/call", 400, BODY_ERROR,
                       label, data=raw,
                       headers={"Content-Type":
                                "application/json"})
            check_eq(len(fake.calls()), calls_before,
                     "refused bodies never reach driver")

            # Content-Length framing matrix (raw socket).
            good = json.dumps(
                {"tool": "player_say",
                 "args": {"text": "raw"}}).encode()
            for label, headers, body in (
                    ("length garbage",
                     ["Content-Length: abc"], good),
                    ("length negative",
                     ["Content-Length: -1"], good),
                    ("length plus",
                     ["Content-Length: +%d" % len(good)],
                     good),
                    ("length underscore",
                     ["Content-Length: 1_0"], good),
                    ("length duplicate",
                     ["Content-Length: %d" % len(good),
                      "Content-Length: %d" % len(good)],
                     good),
                    ("length missing", [], good),
                    ("transfer-encoding",
                     ["Content-Length: %d" % len(good),
                      "Transfer-Encoding: chunked"], good)):
                expect_raw(drive.port, raw_post(drive.port,
                                                headers, body),
                           400, BODY_ERROR, label)
            check_eq(len(fake.calls()), calls_before,
                     "framing refusals never reach driver")
            # Over-cap declared length refused up front - no
            # body sent, so a handler that tried to read it
            # would park instead of answering 400.
            expect_raw(drive.port,
                       raw_post(drive.port,
                                ["Content-Length: %d"
                                 % (1024 * 1024 + 1)]),
                       400, BODY_ERROR, "over-cap declared")
            # A body exactly at the cap is still a legal
            # call (JSON plus trailing whitespace padding).
            body = json.dumps(
                {"tool": "player_say",
                 "args": {"text": "at cap"}}).encode()
            body += b" " * (1024 * 1024 - len(body))
            expect_raw(drive.port,
                       raw_post(drive.port,
                                ["Content-Length: %d"
                                 % len(body)], body),
                       200, ok_doc("player_say"), "at-cap body")
            check_eq(fake.calls()[-1],
                     ("player_say", {"text": "at cap"}),
                     "at-cap call forwarded")

            # Seat-busy: a call queued behind a wedged one
            # refuses 503 after the lock wait instead of
            # firing late; the wedged call still completes.
            slow_box = {}

            def slow():
                try:
                    slow_box["result"] = http(
                        drive.base, "/call",
                        data=json.dumps(
                            {"tool": "slow_tool",
                             "args": {}}).encode(),
                        headers={"Content-Type":
                                 "application/json"},
                        timeout=20)
                except Exception as e:
                    slow_box["error"] = e

            t = threading.Thread(target=slow)
            t.start()
            deadline = time.time() + 5
            while ("slow_tool", {}) not in fake.calls():
                check(time.time() < deadline,
                      "slow call reached driver")
                time.sleep(0.05)
            t0 = time.time()
            post_obj(drive.base, "/call",
                     {"tool": "player_say",
                      "args": {"text": "queued"}}, 503,
                     {"ok": False, "tool": "player_say",
                      "error": "seat busy: call queue wait "
                               "exceeded"},
                     "seat busy refusal")
            elapsed = time.time() - t0
            check(4.5 < elapsed < 8,
                  "seat busy after lock wait: %.2fs" % elapsed)
            t.join(timeout=10)
            check(not t.is_alive(), "slow call returned")
            check("error" not in slow_box,
                  "slow call no thread error: %r"
                  % slow_box.get("error"))
            code, _, raw = slow_box["result"]
            check_eq(code, 200, "slow call status")
            check_eq(json.loads(raw.decode("utf-8")),
                     ok_doc("slow_tool"), "slow call body")
            check(("player_say", {"text": "queued"})
                  not in fake.calls(),
                  "busy-refused call never reached driver")

            # Every driver request the feed sent was a bare
            # ping or an exact call shape.
            for req in fake.requests:
                if req.get("op") == "ping":
                    check_eq(req, {"op": "ping"},
                             "ping shape exact")
                else:
                    check_eq(sorted(req),
                             ["args", "name", "op"],
                             "call shape keys exact")
        finally:
            drive.stop()
    print("test_seat_feed: PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
