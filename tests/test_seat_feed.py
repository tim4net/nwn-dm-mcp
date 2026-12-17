#!/usr/bin/env python3
"""Seat feed test: tools/seat_feed.py serves a seat JSONL in
the gateway shape - /events with since/wait long-poll,
/health - against a temp stream written the way the session
layer writes it.

Run: python3 tests/test_seat_feed.py
"""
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

PORT = 18795
PORT2 = 18796
BASE = f"http://127.0.0.1:{PORT}"
BASE2 = f"http://127.0.0.1:{PORT2}"


def get(path, timeout=10, base=BASE):
    with urllib.request.urlopen(base + path,
                                timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def post(path, obj, base=BASE):
    req = urllib.request.Request(
        base + path, data=json.dumps(obj).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, json.loads(
                resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read().decode("utf-8"))


def raw_post(port, declared_length, body=b""):
    """POST /call with a caller-chosen Content-Length,
    which urllib will not fake. Returns (status, doc)."""
    req = (f"POST /call HTTP/1.0\r\nHost: 127.0.0.1\r\n"
           f"Content-Type: application/json\r\n"
           f"Content-Length: {declared_length}\r\n\r\n"
           ).encode("utf-8") + body
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(req)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, json.loads(payload.decode("utf-8"))


def wait_health(deadline_s=15, base=BASE):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            return get("/health", timeout=2, base=base)
        except Exception:
            time.sleep(0.2)
    raise AssertionError("feed server did not come up")


class FakeDriver(threading.Thread):
    """A dm_remote daemon stand-in on the config's unix
    socket: answers ping, records calls, returns canned tool
    text. Just enough of the daemon protocol for the feed's
    /call path to be exercised end to end."""

    def __init__(self, state_dir):
        super().__init__(daemon=True)
        self.calls = []
        self.sock = socket.socket(socket.AF_UNIX,
                                  socket.SOCK_STREAM)
        self.sock.bind(os.path.join(state_dir, "driver.sock"))
        self.sock.listen(8)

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
            if req.get("op") == "ping":
                resp = {"driver": "ok", "server_dead": None}
            elif req.get("op") == "call":
                self.calls.append((req["name"], req.get("args")))
                resp = {"jsonrpc": "2.0", "id": 1,
                        "result": {
                            "content": [{
                                "type": "text",
                                "text": "fake:" + req["name"]}],
                            "isError": False}}
            else:
                resp = {"driver_error": "unknown op"}
            conn.sendall((json.dumps(resp) + "\n").encode("utf-8"))
        except Exception:
            pass
        finally:
            conn.close()


def main():
    with tempfile.TemporaryDirectory() as d:
        events_file = os.path.join(d, "events.jsonl")
        cfg = os.path.join(d, "feed.json")
        with open(cfg, "w") as f:
            json.dump({"seat": "test-seat",
                       "events_file": events_file,
                       "port": PORT, "bind": "127.0.0.1"}, f)
        proc = subprocess.Popen(
            [sys.executable,
             os.path.join(ROOT, "tools", "seat_feed.py"),
             "--config", cfg],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            health = wait_health()
            assert health["ok"] is True, health
            assert health["seat"] == "test-seat", health
            assert health["last_seq"] == 0, health

            # Empty stream: a zero-wait poll answers at once.
            doc = get("/events?since=0&wait=0")
            assert doc["events"] == [] and doc["last"] == 0, doc
            assert doc["seat"] == "test-seat", doc

            sink = EventSink(events_file)
            sink.emit({"seat": "test-seat", "kind": "join",
                       "character": "Legal1"})
            sink.emit({"seat": "test-seat", "kind": "chat",
                       "channel": "tell", "text": "hi"})
            doc = get("/events?since=0&wait=0")
            assert [e["idx"] for e in doc["events"]] == [1, 2], \
                doc
            assert doc["events"][0]["event"]["character"] == \
                "Legal1", doc
            assert doc["last"] == 2, doc
            # since is exclusive and the cursor survives.
            doc = get("/events?since=1&wait=0")
            assert [e["idx"] for e in doc["events"]] == [2], doc

            # Long-poll: an event written mid-wait is served
            # promptly, not at the deadline.
            box = {}

            def poll():
                box["doc"] = get("/events?since=2&wait=10",
                                 timeout=15)
                box["at"] = time.time()

            t = threading.Thread(target=poll)
            t0 = time.time()
            t.start()
            time.sleep(0.5)
            sink.emit({"seat": "test-seat", "kind": "chat",
                       "channel": "shout", "text": "now"})
            t.join(timeout=10)
            assert "doc" in box, "long-poll never returned"
            assert box["at"] - t0 < 5, box["at"] - t0
            assert [e["idx"] for e in box["doc"]["events"]] == \
                [3], box["doc"]
            health = get("/health")
            assert health["last_seq"] == 3, health

            # Non-object JSONL lines are skipped, not a
            # crash: each of these shapes used to take
            # /events and /health down with AttributeError
            # on ev.get. A bool seq is not a seq either.
            # The valid line after them still serves.
            with open(events_file, "a") as f:
                for bad in ("123", '"hello"', "[1, 2]",
                            "null", "true",
                            '{"seq": true, "kind": "chat"}'):
                    f.write(bad + "\n")
                f.write(json.dumps(
                    {"seq": 4, "seat": "test-seat",
                     "kind": "chat", "channel": "tell",
                     "text": "after"}) + "\n")
            doc = get("/events?since=3&wait=0")
            assert [e["idx"] for e in doc["events"]] == [4], \
                doc
            assert doc["last"] == 4, doc
            health = get("/health")
            assert health["last_seq"] == 4, health

            # /call on a feed with no driver configured is
            # refused, not silently proxied.
            code, doc = post("/call", {"tool": "player_say",
                                       "args": {"text": "hi"}})
            assert code == 403 and doc["ok"] is False, doc
        finally:
            proc.terminate()
            proc.wait(timeout=5)

        # Drive half: a second feed wired to a fake driver
        # daemon, with pin_connect set.
        state_dir = os.path.join(d, "driver-state")
        os.makedirs(state_dir)
        fake = FakeDriver(state_dir)
        fake.start()
        driver_cfg = os.path.join(d, "driver.json")
        with open(driver_cfg, "w") as f:
            json.dump({"ssh_command": ["/bin/bash"],
                       "remote_launcher": "/bin/true",
                       "state_dir": state_dir}, f)
        pin = {"account": "tester", "character": "legalplayer9",
               "port": 51220}
        cfg2 = os.path.join(d, "feed2.json")
        with open(cfg2, "w") as f:
            json.dump({"seat": "drive-seat",
                       "events_file": events_file,
                       "port": PORT2, "bind": "127.0.0.1",
                       "driver_config": driver_cfg,
                       "pin_connect": pin}, f)
        proc2 = subprocess.Popen(
            [sys.executable,
             os.path.join(ROOT, "tools", "seat_feed.py"),
             "--config", cfg2],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            wait_health(base=BASE2)
            code, doc = post("/call",
                             {"tool": "player_say",
                              "args": {"text": "hi"}}, base=BASE2)
            assert code == 200 and doc["ok"] is True, doc
            assert doc["text"] == "fake:player_say", doc
            assert fake.calls[-1] == ("player_say",
                                      {"text": "hi"}), fake.calls
            # player_connect is pinned: caller arguments are
            # replaced wholesale by the configured identity.
            code, doc = post("/call",
                             {"tool": "player_connect",
                              "args": {"account": "mallory"}},
                             base=BASE2)
            assert code == 200 and doc["ok"] is True, doc
            assert fake.calls[-1] == ("player_connect", pin), \
                fake.calls
            # A malformed body is a 400, not a crash.
            code, doc = post("/call", {"args": {}}, base=BASE2)
            assert code == 400 and doc["ok"] is False, doc
            # An over-cap declared length is refused up
            # front - no body is ever sent, so a handler
            # that tried to read it would park instead of
            # answering 400.
            code, doc = raw_post(PORT2, 1024 * 1024 + 1)
            assert code == 400 and doc["ok"] is False, doc
            # A body exactly at the cap is still a legal
            # call (JSON plus trailing whitespace padding).
            body = json.dumps(
                {"tool": "player_say",
                 "args": {"text": "at cap"}}).encode("utf-8")
            body += b" " * (1024 * 1024 - len(body))
            code, doc = raw_post(PORT2, len(body), body)
            assert code == 200 and doc["ok"] is True, doc
            assert fake.calls[-1] == ("player_say",
                                      {"text": "at cap"}), \
                fake.calls
        finally:
            proc2.terminate()
            proc2.wait(timeout=5)
    print("test_seat_feed: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
