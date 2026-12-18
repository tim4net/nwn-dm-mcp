"""seat_feed config / CLI / query validators.

Defect classes (desk audit, Dec 18 2026):
- main() read the config with plain json.load and no shape
  check: a missing file / bad JSON / missing key /
  non-object config crashed with a bare traceback, duplicate
  keys collapsed last-wins, NaN parsed, port True bound
  port 1, 8795.9 truncated, "8795" coerced, and 0 / -1 /
  99999 were handed to the socket layer.
- bind was unchecked although the docstring promises
  localhost-only (the feed is reached over SSH, and /call
  drives the seat): bind "" / "0.0.0.0" / a LAN address
  exposed the drive endpoint on every interface, and a
  non-string bind crashed or bound nonsense. An empty
  driver_config silently disabled /call, and a non-object
  pin_connect was accepted at startup only to crash the
  handler (dict(pin)) on the first player_connect; a pin
  with no driver_config silently did nothing.
- GET /events query parsing: duplicate since/wait silently
  took the first value, int() spellings no poller sends
  ("1_0", "+5", " 5") parsed, a negative or blank since
  replayed from the start, and a >4300-digit since raised
  past int() conversion and fell back to since=0 (full
  replay) instead of refusing.
"""
import http.client
import importlib.util
import json
import pathlib
import threading
from http.server import ThreadingHTTPServer

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "tools" / "seat_feed.py"

spec = importlib.util.spec_from_file_location("seat_feed", SCRIPT)
seat_feed = importlib.util.module_from_spec(spec)
spec.loader.exec_module(seat_feed)

BASE = {"seat": "s", "events_file": "/tmp/x.jsonl", "port": 8795}


class FakeServer:
    binds = []

    def __init__(self, addr, handler):
        FakeServer.binds.append(addr)

    def serve_forever(self):
        pass


@pytest.fixture
def fake_server(monkeypatch):
    FakeServer.binds = []
    monkeypatch.setattr(seat_feed, "ThreadingHTTPServer",
                        FakeServer)
    return FakeServer


def run_main(tmp_path, cfg=None, raw=None):
    path = tmp_path / "cfg.json"
    path.write_text(raw if raw is not None else json.dumps(cfg))
    return seat_feed.main(["--config", str(path)])


@pytest.mark.parametrize("mod", [
    {"port": "8795"}, {"port": "8795x"}, {"port": True},
    {"port": 8795.9}, {"port": 0}, {"port": -1},
    {"port": 99999}, {"port": None},
    {"seat": 123}, {"seat": ""}, {"seat": None},
    {"events_file": 123}, {"events_file": ""},
    {"bind": 123}, {"bind": ""}, {"bind": "0.0.0.0"},
    {"bind": "192.168.1.5"}, {"bind": "example.com"},
    {"driver_config": 123}, {"driver_config": ""},
    {"pin_connect": "x"}, {"pin_connect": [1]},
    {"pin_connect": {"account": "a"}},
])
def test_bad_config_shape_refused_cleanly(
        tmp_path, fake_server, capsys, mod):
    cfg = dict(BASE)
    cfg.update(mod)
    assert run_main(tmp_path, cfg) == 2
    assert fake_server.binds == []
    err = capsys.readouterr().err
    assert "seat_feed:" in err
    assert "Traceback" not in err


@pytest.mark.parametrize("raw", [
    "{bad json",
    '["not", "an", "object"]',
    '{"seat": "a", "seat": "b", "events_file": "/tmp/x",'
    ' "port": 8795}',
    '{"seat": "s", "events_file": "/tmp/x", "port": NaN}',
    '{"events_file": "/tmp/x", "port": 8795}',
    '{"seat": "s", "port": 8795}',
    '{"seat": "s", "events_file": "/tmp/x"}',
])
def test_bad_config_text_refused_cleanly(
        tmp_path, fake_server, capsys, raw):
    assert run_main(tmp_path, raw=raw) == 2
    assert fake_server.binds == []
    assert "Traceback" not in capsys.readouterr().err


def test_missing_config_file_refused_cleanly(
        tmp_path, fake_server, capsys):
    rc = seat_feed.main(
        ["--config", str(tmp_path / "nope.json")])
    assert rc == 2
    assert fake_server.binds == []
    assert "Traceback" not in capsys.readouterr().err


@pytest.mark.parametrize("mod,addr", [
    ({}, ("127.0.0.1", 8795)),
    ({"bind": "localhost"}, ("localhost", 8795)),
    ({"bind": "127.0.0.2"}, ("127.0.0.2", 8795)),
    ({"driver_config": "/tmp/d.json",
      "pin_connect": {"account": "a"}},
     ("127.0.0.1", 8795)),
])
def test_valid_config_binds(tmp_path, fake_server, mod, addr):
    cfg = dict(BASE)
    cfg.update(mod)
    assert run_main(tmp_path, cfg) == 0
    assert fake_server.binds == [addr]


@pytest.fixture
def feed(tmp_path):
    events = tmp_path / "events.jsonl"
    events.write_text('{"seq": 1, "kind": "chat"}\n'
                      '{"seq": 2, "kind": "chat"}\n')
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        seat_feed.make_handler("s", str(events)))
    server.daemon_threads = True
    t = threading.Thread(target=server.serve_forever,
                         daemon=True)
    t.start()
    yield server.server_address[1]
    server.shutdown()
    server.server_close()


def get(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port,
                                      timeout=5)
    conn.request("GET", path)
    resp = conn.getresponse()
    body = json.loads(resp.read().decode("utf-8"))
    conn.close()
    return resp.status, body


@pytest.mark.parametrize("path", [
    "/events?since=1&since=0&wait=0",
    "/events?wait=0&wait=30",
    "/events?since=1_0&wait=0",
    "/events?since=%2B5&wait=0",
    "/events?since=%205&wait=0",
    "/events?since=-1&wait=0",
    "/events?since=&wait=0",
    "/events?since=abc&wait=0",
    "/events?since=" + "9" * 5000 + "&wait=0",
    "/events?wait=1_0",
    "/events?wait=-1",
    "/events?wait=",
    "/events?wait=abc",
])
def test_bad_query_refused(feed, path):
    status, body = get(feed, path)
    assert status == 400
    assert "error" in body


def test_good_query_still_serves(feed):
    status, body = get(feed, "/events?since=1&wait=0")
    assert status == 200
    assert [e["idx"] for e in body["events"]] == [2]
    assert body["last"] == 2
    status, body = get(feed, "/events?wait=0")
    assert status == 200
    assert [e["idx"] for e in body["events"]] == [1, 2]
