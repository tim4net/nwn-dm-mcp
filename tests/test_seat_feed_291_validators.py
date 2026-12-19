#!/usr/bin/env python3
"""seat_feed #291: unknown config keys, reset signal,
capped scan reply, seq contract, bounded call queue.

Run: python3 tests/test_seat_feed_291_validators.py
"""
import importlib.util
import json
import os
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


seat_feed = load("seat_feed")


def write_events(path, seqs, mode="w"):
    with open(path, mode) as f:
        for seq in seqs:
            f.write(json.dumps(
                {"seq": seq, "kind": "chat",
                 "text": f"m{seq}"}) + "\n")


def test_unknown_config_key_refused():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "cfg.json")
        cfg = {"seat": "s", "events_file": "e.jsonl",
               "port": 8795, "driver_config": "d.json",
               "pin_conect": {"account": "x"}}
        with open(path, "w") as f:
            json.dump(cfg, f)
        try:
            seat_feed.load_config(path)
        except ValueError as e:
            assert "pin_conect" in str(e), e
        else:
            raise AssertionError("misspelled pin accepted")
        cfg["pin_connect"] = cfg.pop("pin_conect")
        with open(path, "w") as f:
            json.dump(cfg, f)
        assert seat_feed.load_config(path)["pin_connect"]


def test_reset_signal_and_true_last():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [1, 2])
        page = seat_feed.read_events_page(path, 500)
        assert page["events"] == [], page
        assert page["last"] == 2, page
        assert page["reset"] is True, page
        page = seat_feed.read_events_page(path, 2)
        assert page["reset"] is False, page
        assert page["last"] == 2, page


def test_scan_reply_capped_with_continuation():
    total = seat_feed.MAX_CACHED_EVENTS + 25
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, range(1, total + 1))
        seat_feed.read_events(path, total)
        page = seat_feed.read_events_page(path, 0)
        assert len(page["events"]) == \
            seat_feed.MAX_CACHED_EVENTS, page["last"]
        assert page["truncated"] is True, page
        assert page["last"] == seat_feed.MAX_CACHED_EVENTS
        rest = seat_feed.read_events_page(path, page["last"])
        assert [e["idx"] for e in rest["events"]] == list(
            range(seat_feed.MAX_CACHED_EVENTS + 1,
                  total + 1)), rest
        assert rest["truncated"] is False, rest
        assert rest["last"] == total, rest


def test_seq_contract():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        write_events(path, [0, -3, 1, 1, 3, 2, 4])
        events, last = seat_feed.read_events(path, 0)
        assert [e["idx"] for e in events] == [1, 3, 4], events
        assert last == 4, last
        assert seat_feed.read_last_seq(path) == 4


def test_call_lock_bounded():
    old_wait = seat_feed.CALL_LOCK_WAIT_S
    seat_feed.CALL_LOCK_WAIT_S = 0.2
    entered = threading.Event()
    release = threading.Event()
    orig = seat_feed.call_driver

    def slow(driver_config, tool, args):
        entered.set()
        release.wait(5)
        return "ok", False

    seat_feed.call_driver = slow
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        seat_feed.make_handler("s", "e.jsonl", "d.json"))
    server.daemon_threads = True
    thread = threading.Thread(
        target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/call"
    results = []

    def post():
        req = urllib.request.Request(
            url, data=json.dumps(
                {"tool": "player_say", "args": {}}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                results.append((r.status, json.load(r)))
        except urllib.error.HTTPError as e:
            results.append((e.code, json.load(e)))

    try:
        first = threading.Thread(target=post, daemon=True)
        first.start()
        assert entered.wait(5)
        started = time.time()
        post()
        elapsed = time.time() - started
        assert elapsed < 2, elapsed
        assert results[-1][0] == 503, results
        assert results[-1][1]["ok"] is False, results
    finally:
        release.set()
        server.shutdown()
        server.server_close()
        seat_feed.call_driver = orig
        seat_feed.CALL_LOCK_WAIT_S = old_wait


def main():
    test_unknown_config_key_refused()
    print("unknown config key refused: PASS")
    test_reset_signal_and_true_last()
    print("reset signal + true last: PASS")
    test_scan_reply_capped_with_continuation()
    print("scan reply capped + continuation: PASS")
    test_seq_contract()
    print("seq contract: PASS")
    test_call_lock_bounded()
    print("call lock bounded: PASS")
    print("test_seat_feed_291_validators: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
