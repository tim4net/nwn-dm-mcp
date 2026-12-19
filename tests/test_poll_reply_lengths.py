#!/usr/bin/env python3
"""Poll reply length-field strictness (#107): parse_bner trusted
the peer-declared u32 name length and parse_bnxi_reply trusted
the module length byte, so a truncated or lying datagram yielded
a cut-off server/module name presented as fact. Declared lengths
that overrun the datagram now refuse the field. build_bnxi also
crashed cryptically (bytes([len]) ValueError) on an account or
public_id over the 255-byte length-prefix cap, and poll_server
built that packet only after the first datagram was already
sent; the packet is now built up front with a clear error.

Run: python3 tests/test_poll_reply_lengths.py
"""
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll  # noqa: E402


def bner_declared(declared, raw):
    return b"BNER" + b"\x55" + struct.pack("<I", declared) + raw


def bnxr_declared(declared, raw, count=1):
    header = b"BNXR" + b"\x02\x14\xfd\x00\x01\x28"
    header += bytes([count]) + b"\x06\x00\x01\x01\x00\x01\x01\x00"
    assert len(header) == 19
    return header + bytes([declared]) + raw


def test_bner_exact_length_ok():
    assert poll.parse_bner(bner_declared(4, b"Real")) == "Real"


def test_bner_overrun_refused():
    # Declares 100 name bytes, carries 4: no truncated name.
    assert poll.parse_bner(bner_declared(100, b"Real")) is None
    # Declares 5, carries 4.
    assert poll.parse_bner(bner_declared(5, b"Real")) is None


def test_bner_zero_length_ok():
    assert poll.parse_bner(bner_declared(0, b"")) == ""


def test_bner_wrong_marker_refused():
    # Layout is BNER + 0x55 + u32 length + name. Any other
    # marker byte is not a BNER name record, yet the name was
    # presented as server_name - and poll_server then aims
    # BNXI (account + public_id) at that responder.
    for marker in (b"\x00", b"\x54", b"\xff"):
        pkt = b"BNER" + marker + struct.pack("<I", 4) + b"Real"
        assert poll.parse_bner(pkt) is None, marker


def test_bner_giant_name_refused():
    # The u32 length was unbounded short of the datagram:
    # a lying reply could present a ~64 KiB run as the
    # server name. Real BNER packets are ~30 B and every
    # length-prefixed poll field caps at 255; bound the
    # name the same way. Exactly 255 still parses.
    assert poll.parse_bner(
        bner_declared(255, b"R" * 255)) == "R" * 255
    assert poll.parse_bner(
        bner_declared(256, b"R" * 256)) is None
    assert poll.parse_bner(
        bner_declared(60000, b"R" * 60000)) is None


def test_bnxi_module_exact_length_ok():
    info = poll.parse_bnxi_reply(bnxr_declared(4, b"Mod1"))
    assert info["module"] == "Mod1", info
    assert "error" not in info, info


def test_bnxi_module_overrun_refused():
    info = poll.parse_bnxi_reply(bnxr_declared(200, b"Mod1"))
    assert "module" not in info, info
    assert info["error"] == "truncated BNXR module record", info
    # Count byte is omitted on a parse error so no caller can
    # present the count from a refused reply (#300).
    assert "count_byte" not in info, info


def test_bnxi_module_missing_record_refused():
    header_only = bnxr_declared(0, b"")[:-1]
    assert len(header_only) == 19
    # 19-byte packet is below the 20-byte floor already; a
    # 20-byte packet whose length byte promises bytes that are
    # absent is the overrun case above. Pin the floor too.
    info = poll.parse_bnxi_reply(header_only)
    assert info["error"] == "not a BNXR packet", info


def test_build_bnxi_oversize_clear_error():
    for account, public_id in [("a" * 256, ""), ("dm", "b" * 256)]:
        try:
            poll.build_bnxi(account, public_id)
        except ValueError as exc:
            assert "255" in str(exc), exc
        else:
            raise AssertionError("oversize field not refused")
    # Exactly at the cap still builds.
    assert poll.build_bnxi("a" * 255, "b" * 255)


def test_poll_server_builds_bnxi_before_sending():
    # An oversize account must fail before any datagram leaves:
    # no half-completed poll, no resolution either.
    sent = []

    class FakeSocket:
        def settimeout(self, value):
            pass

        def sendto(self, data, addr):
            sent.append((data, addr))

        def recvfrom(self, bufsize):
            raise AssertionError("recvfrom must not be reached")

        def close(self):
            pass

    import types
    real = poll.socket
    poll.socket = types.SimpleNamespace(
        socket=lambda family, socktype: FakeSocket(),
        AF_INET=real.AF_INET,
        SOCK_DGRAM=real.SOCK_DGRAM,
        timeout=real.timeout,
        getaddrinfo=lambda *a: (_ for _ in ()).throw(
            AssertionError("resolution must not be reached")),
    )
    try:
        poll.poll_server("192.0.2.10", 5121, account="a" * 256)
    except ValueError as exc:
        assert "255" in str(exc), exc
    else:
        raise AssertionError("oversize account not refused")
    finally:
        poll.socket = real
    assert sent == [], sent


def main():
    test_bner_exact_length_ok()
    test_bner_overrun_refused()
    test_bner_zero_length_ok()
    test_bner_wrong_marker_refused()
    test_bner_giant_name_refused()
    test_bnxi_module_exact_length_ok()
    test_bnxi_module_overrun_refused()
    test_bnxi_module_missing_record_refused()
    test_build_bnxi_oversize_clear_error()
    test_poll_server_builds_bnxi_before_sending()
    print("poll reply lengths OK")


if __name__ == "__main__":
    main()
