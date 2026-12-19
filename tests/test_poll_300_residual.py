#!/usr/bin/env python3
"""poll.py residual audit fixes (#300): invalid BNER earned the
BNXI identity packet, a BNER-only partial answer was discarded
as no-answer, the BNXR fixed header was unchecked and count_byte
survived parse errors, trailing/control/lossy name bytes passed,
the version regex scanned URL/hash records and hardcoded the
build, timeout was validated after BNES left, identity/host
inputs were unvalidated at library level, and a mismatched
flood spun while a recv OSError aborted the fallback.

Run: python3 tests/test_poll_300_residual.py
"""
import os
import socket as real_socket
import struct
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll, server  # noqa: E402

HOST = "192.0.2.10"
PORT = 5121
GOOD = (HOST, PORT)
REAL_VERSION = b"8193.37.17.26c6e573.S.11.0.RX"
FAKE_VERSION = b"8193.99.99.deadbeef.S.99.99.RX"


def bner(name=b"Real Name", marker=b"\x55", declared=None,
         trailing=b""):
    if declared is None:
        declared = len(name)
    return (b"BNER" + marker + struct.pack("<I", declared)
            + name + trailing)


def bnxr(module=b"RealModule", count=2, records=b"",
         header_mid=b"\x02\x14\xfd\x00\x01\x28",
         header_tail=b"\x06\x00\x01\x01\x00\x01\x01\x00",
         declared=None):
    header = b"BNXR" + header_mid + bytes([count]) + header_tail
    assert len(header) == 19, len(header)
    if declared is None:
        declared = len(module)
    return header + bytes([declared]) + module + records


def record(payload):
    assert len(payload) <= 255
    return bytes([len(payload)]) + payload


class FakeSocket:
    def __init__(self, queue, fail_bnxi=False):
        self.queue = list(queue)
        self.sent = []
        self.closed = False
        self.fail_bnxi = fail_bnxi

    def settimeout(self, value):
        pass

    def sendto(self, data, addr):
        if self.fail_bnxi and data[:4] == b"BNXI":
            raise OSError("bnxi send refused")
        self.sent.append((data, addr))

    def recvfrom(self, bufsize):
        if not self.queue:
            raise real_socket.timeout("queue empty")
        item = self.queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True


def run_poll(queue, holder=None, fail_bnxi=False, **kwargs):
    fake = FakeSocket(queue, fail_bnxi=fail_bnxi)
    if holder is not None:
        holder.append(fake)
    resolve_calls = []

    def fake_getaddrinfo(h, port, family, socktype):
        resolve_calls.append((h, port))
        return [(real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
                 "", GOOD)]

    namespace = types.SimpleNamespace(
        socket=lambda family, socktype: fake,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=fake_getaddrinfo,
        gaierror=real_socket.gaierror,
    )
    fake.resolve_calls = resolve_calls
    real = poll.socket
    poll.socket = namespace
    try:
        result = poll.poll_server(
            kwargs.pop("host", HOST), kwargs.pop("port", PORT),
            **kwargs)
    finally:
        poll.socket = real
    fake.resolve_calls = resolve_calls
    return result, fake


def expect(exc_type, fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        return exc
    raise AssertionError(f"{fn.__name__} accepted {args!r} {kwargs!r}")


def test_invalid_bner_earns_no_bnxi_then_good_wins():
    queue = [
        (bner(b"Garbage", marker=b"\x00"), GOOD),
        (bner(b"Real Name", trailing=b"junk"), GOOD),
        (bner(), GOOD),
        (bnxr(), GOOD),
    ]
    result, fake = run_poll(queue)
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert [d[:4] for d, _a in fake.sent] == [b"BNES", b"BNXI"]


def test_only_invalid_bner_times_out_without_bnxi():
    holder = []
    expect(real_socket.timeout, run_poll,
           [(bner(b"Garbage", marker=b"\x00"), GOOD)],
           holder=holder)
    assert [d[:4] for d, _a in holder[0].sent] == [b"BNES"]


def test_bner_only_partial_returned_on_bnxi_timeout():
    result, _fake = run_poll([(bner(), GOOD)])
    assert result["server_name"] == "Real Name", result
    assert result["error"] == "bnxr timeout", result
    assert "count_byte" not in result, result
    assert "module" not in result, result


def test_bner_only_partial_returned_on_bnxi_send_error():
    result, _fake = run_poll([(bner(), GOOD)], fail_bnxi=True)
    assert result["server_name"] == "Real Name", result
    assert "bnxi" in result["error"], result
    assert "count_byte" not in result, result


def test_tool_who_prints_partial_and_error_not_no_answer():
    saved = server.poll_server
    server.poll_server = lambda *a, **k: {
        "host": HOST, "port": PORT,
        "server_name": "Real Name", "error": "bnxr timeout"}
    try:
        out = server.tool_who(
            {"host": HOST, "port": PORT, "account": "dm",
             "public_id": "PUB"})
    finally:
        server.poll_server = saved
    text = out["content"][0]["text"]
    assert "Real Name" in text, text
    assert "bnxr timeout" in text, text
    assert "No cleartext poll answer" not in text, text
    assert "count byte: None" not in text, text


def test_bnxr_fixed_header_validated():
    for kwargs in ({"header_mid": b"\x02\x14\xfd\x00\x01\x29"},
                   {"header_tail": b"\x06\x00\x01\x01\x00\x01\x01\x01"}):
        info = poll.parse_bnxi_reply(bnxr(**kwargs))
        assert "error" in info, info
        assert "count_byte" not in info, info
        assert "module" not in info, info
        assert "version" not in info, info


def test_count_byte_omitted_on_module_parse_error():
    info = poll.parse_bnxi_reply(bnxr(b"Mod1", declared=200))
    assert info["error"] == "truncated BNXR module record", info
    assert "count_byte" not in info, info


def test_trailing_control_and_lossy_names_refused():
    assert poll.parse_bner(bner(b"Real", trailing=b"x")) is None
    assert poll.parse_bner(bner(b"Bad\x00Name")) is None
    assert poll.parse_bner(bner(b"Bad\nName")) is None
    assert poll.parse_bner(bner(b"Bad\x1b[31mName")) is None
    assert poll.parse_bner(bner(b"Bad\xffName")) is None
    assert poll.parse_bner(bner(b"Good Name")) == "Good Name"
    for module in (b"", b"Bad\x00Mod", b"Bad\nMod", b"Bad\xffMod"):
        info = poll.parse_bnxi_reply(bnxr(module))
        assert "error" in info, (module, info)
        assert "module" not in info, info
        assert "count_byte" not in info, info


def test_version_only_from_its_own_record():
    url = b"https://example.invalid/" + FAKE_VERSION + b"/x"
    info = poll.parse_bnxi_reply(bnxr(
        records=record(url) + record(b"a" * 64)
        + record(REAL_VERSION)))
    assert info["version"] == REAL_VERSION.decode(), info
    # Version-shaped substring inside the URL record alone is
    # not the server build.
    info = poll.parse_bnxi_reply(bnxr(records=record(url)))
    assert "version" not in info, info
    # General shape: another build number and uppercase hex in
    # its own record still parse (no hardcoded 8193/lowercase).
    other = b"8194.1.2.ABCDEF.S.11.0.RX"
    info = poll.parse_bnxi_reply(bnxr(records=record(other)))
    assert info["version"] == other.decode(), info


def test_timeout_validated_before_resolve_or_send():
    for bad in (float("nan"), float("inf"), "3", True, 0, -1,
                None, 10 ** 9):
        holder = []
        expect(ValueError, run_poll, [(bner(), GOOD)],
               holder=holder, timeout=bad)
        assert holder[0].sent == [], (bad, holder[0].sent)
        assert holder[0].resolve_calls == [], bad


def test_identity_and_host_inputs_validated():
    for account, public_id in (("", "PUB"), ("a\x00b", "PUB"),
                               ("dm", "P\x1bUB"), (None, "PUB"),
                               ("dm", 42), ("\ud800", "PUB")):
        expect(ValueError, poll.build_bnxi, account, public_id)
    assert poll.build_bnxi("dm", "")
    for kwargs in ({"host": None}, {"host": ""}, {"host": 42},
                   {"host": "bad host"}, {"host": "::1"},
                   {"port": True}, {"port": 0}, {"port": 70000},
                   {"port": "5121"}):
        holder = []
        expect(ValueError, run_poll, [(bner(), GOOD)],
               holder=holder, **kwargs)
        assert holder[0].sent == [], kwargs
        assert holder[0].resolve_calls == [], kwargs


def test_mismatched_flood_capped():
    queue = [(b"JUNK" + b"\x00" * 20, GOOD)] * 500 + [
        (bner(), GOOD), (bnxr(), GOOD)]
    holder = []
    expect(real_socket.timeout, run_poll, queue, holder=holder)
    assert [d[:4] for d, _a in holder[0].sent] == [b"BNES"]
    # The genuine reply behind the flood was not consumed.
    assert len(holder[0].queue) > 0, holder[0].queue


def test_recv_oserror_drops_and_continues():
    queue = [
        OSError("connection refused"),
        (bner(), GOOD),
        OSError("connection refused"),
        (bnxr(), GOOD),
    ]
    result, _fake = run_poll(queue)
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result


def main():
    test_invalid_bner_earns_no_bnxi_then_good_wins()
    test_only_invalid_bner_times_out_without_bnxi()
    test_bner_only_partial_returned_on_bnxi_timeout()
    test_bner_only_partial_returned_on_bnxi_send_error()
    test_tool_who_prints_partial_and_error_not_no_answer()
    test_bnxr_fixed_header_validated()
    test_count_byte_omitted_on_module_parse_error()
    test_trailing_control_and_lossy_names_refused()
    test_version_only_from_its_own_record()
    test_timeout_validated_before_resolve_or_send()
    test_identity_and_host_inputs_validated()
    test_mismatched_flood_capped()
    test_recv_oserror_drops_and_continues()
    print("poll 300 residual OK")


if __name__ == "__main__":
    main()
