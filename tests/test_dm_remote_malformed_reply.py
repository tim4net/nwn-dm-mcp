#!/usr/bin/env python3
"""dm_remote malformed daemon replies + seat_feed
Transfer-Encoding refusal (#107): send_op parsed the
daemon reply with a bare json.loads(data.decode()), so
an invalid-JSON or invalid-UTF-8 reply raised bare
JSONDecodeError / UnicodeDecodeError - caught in
main() only as the caller's own bad JSON, and escaping
the DriverError contract seat_feed call_driver is
written against. It now refuses as DriverError, the
same malformed-reply family as the non-object refusal.
seat_feed /call likewise never refused
Transfer-Encoding the way server.py does (PR #178): a
chunked body failed as a parse error with the chunk
bytes left unread, or, with a Content-Length also
present, had its chunk framing read as the body. It
now refuses pre-read with the same 400 shape.

Run: python3 tests/test_dm_remote_malformed_reply.py
"""
import importlib.util
import json
import os
import socket
import tempfile
import threading
from http.server import ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))


def load(name):
    path = os.path.join(ROOT, "tools", name + ".py")
    spec = importlib.util.spec_from_file_location(
        name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


dm_remote = load("dm_remote")
seat_feed = load("seat_feed")


def fake_daemon(state_dir, reply):
    srv = socket.socket(socket.AF_UNIX,
                        socket.SOCK_STREAM)
    srv.bind(os.path.join(state_dir, "driver.sock"))
    srv.listen(1)

    def serve():
        conn, _ = srv.accept()
        data = b""
        while not data.endswith(b"\n"):
            chunk = conn.recv(65536)
            if not chunk:
                break
            data += chunk
        conn.sendall(reply)
        conn.close()
        srv.close()

    threading.Thread(target=serve, daemon=True).start()


def send_op_reply(reply):
    with tempfile.TemporaryDirectory() as td:
        fake_daemon(td, reply)
        return dm_remote.send_op(
            {"state_dir": td}, {"op": "ping"}, timeout=10)


def test_send_op_malformed_reply():
    # Invalid JSON: DriverError, not bare
    # JSONDecodeError (a ValueError - assert the exact
    # type so the old escape cannot pass as a catch).
    for reply in (b"not json\n", b'{"driver": }\n'):
        try:
            send_op_reply(reply)
        except dm_remote.DriverError as e:
            assert "malformed" in str(e), e
        except ValueError as e:
            raise AssertionError(
                f"bare {type(e).__name__} escaped: {e}")
        else:
            raise AssertionError(
                f"invalid-JSON reply accepted: {reply!r}")
    # Invalid UTF-8: DriverError, not bare
    # UnicodeDecodeError.
    try:
        send_op_reply(b'{"driver": "\xff\xfe"}\n')
    except dm_remote.DriverError as e:
        assert "malformed" in str(e), e
    except ValueError as e:
        raise AssertionError(
            f"bare {type(e).__name__} escaped: {e}")
    else:
        raise AssertionError("invalid-UTF-8 reply accepted")
    # A legal reply is unchanged.
    resp = send_op_reply(
        json.dumps({"driver": "ok"}).encode() + b"\n")
    assert resp == {"driver": "ok"}, resp


def raw_call(port, extra_headers, body):
    req = (b"POST /call HTTP/1.1\r\n"
           b"Host: 127.0.0.1\r\n"
           b"Content-Type: application/json\r\n"
           + extra_headers
           + b"Content-Length: "
           + str(len(body)).encode() + b"\r\n\r\n" + body)
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=10) as s:
        s.sendall(req)
        chunks = []
        while True:
            chunk = s.recv(65536)
            if not chunk:
                break
            chunks.append(chunk)
    head, _, payload = b"".join(chunks).partition(
        b"\r\n\r\n")
    status = int(head.split(b" ", 2)[1])
    return status, json.loads(payload.decode("utf-8"))


def test_seat_feed_transfer_encoding():
    # driver_config is set (so /call is configured) but
    # points nowhere: a request that reaches the driver
    # fails 502, so a 400 proves the pre-read refusal
    # fired and the driver was never invoked.
    handler = seat_feed.make_handler(
        "test-seat", "/nonexistent/events.jsonl",
        driver_config="/nonexistent/driver.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever,
                     daemon=True).start()
    try:
        body = json.dumps(
            {"tool": "player_say",
             "args": {"text": "hi"}}).encode("utf-8")
        # Transfer-Encoding present, with an otherwise
        # legal Content-Length and body: refused 400
        # pre-read instead of executing the call.
        code, doc = raw_call(
            port, b"Transfer-Encoding: chunked\r\n", body)
        assert code == 400 and doc["ok"] is False, \
            (code, doc)
        # Control: the same request without the header
        # passes the refusal and reaches the (absent)
        # driver, answering 502 - the header is what
        # refused above, and the server is unharmed.
        code, doc = raw_call(port, b"", body)
        assert code == 502 and doc["ok"] is False, \
            (code, doc)
    finally:
        server.shutdown()
        server.server_close()


def main():
    test_send_op_malformed_reply()
    test_seat_feed_transfer_encoding()
    print("dm_remote malformed reply + seat_feed "
          "transfer-encoding OK")


if __name__ == "__main__":
    main()
