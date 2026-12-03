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

Configuration is one JSON file (--config):

    {"seat": "saskia-dm",
     "events_file": "/home/.../events/dm-seat.jsonl",
     "port": 8795,
     "bind": "127.0.0.1"}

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
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

POLL_TICK_S = 0.1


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
            ev = json.loads(line)
        except ValueError:
            continue
        seq = ev.get("seq")
        if not isinstance(seq, int):
            continue
        if seq > last:
            last = seq
        if seq > since:
            events.append({"idx": seq, "event": ev})
    return events, last


def make_handler(seat, events_file):
    class FeedHandler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, code, obj):
            raw = json.dumps(obj).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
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
    server = ThreadingHTTPServer(
        (bind, port), make_handler(seat, events_file))
    server.daemon_threads = True
    print(f"seat feed '{seat}' on {bind}:{port} "
          f"serving {events_file}", file=sys.stderr, flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
