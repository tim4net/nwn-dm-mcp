#!/usr/bin/env python3
"""Seat feed test: tools/seat_feed.py serves a seat JSONL in
the gateway shape - /events with since/wait long-poll,
/health - against a temp stream written the way the session
layer writes it.

Run: python3 tests/test_seat_feed.py
"""
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.events import EventSink  # noqa: E402

PORT = 18795
BASE = f"http://127.0.0.1:{PORT}"


def get(path, timeout=10):
    with urllib.request.urlopen(BASE + path,
                                timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def wait_health(deadline_s=15):
    t0 = time.time()
    while time.time() - t0 < deadline_s:
        try:
            return get("/health", timeout=2)
        except Exception:
            time.sleep(0.2)
    raise AssertionError("feed server did not come up")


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
        finally:
            proc.terminate()
            proc.wait(timeout=5)
    print("test_seat_feed: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
