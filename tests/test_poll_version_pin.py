#!/usr/bin/env python3
"""BNXR version extraction pinning (#107): parse_bnxi_reply
searched the whole datagram for the version pattern with
unbounded components, so a version-shaped run inside the module
name posed as the server build ahead of the real version record,
a truncated module record still yielded a version, and a lying
datagram could present a tens-of-kilobytes digit run as the
version. Extraction now runs only over the records after a
well-formed module record, with bounded components.

Run: python3 tests/test_poll_version_pin.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll  # noqa: E402

REAL = b"8193.37.17.26c6e573.S.11.0.RX"
FAKE = b"8193.99.99.deadbeef.S.99.99.RX"


def bnxr(declared, raw, count=1):
    header = b"BNXR" + b"\x02\x14\xfd\x00\x01\x28"
    header += bytes([count]) + b"\x06\x00\x01\x01\x00\x01\x01\x00"
    assert len(header) == 19
    return header + bytes([declared]) + raw


def test_real_version_after_module_ok():
    info = poll.parse_bnxi_reply(
        bnxr(4, b"Mod1" + bytes([len(REAL)]) + REAL))
    assert info["module"] == "Mod1", info
    assert info["version"] == REAL.decode("ascii"), info


def test_version_inside_module_name_ignored():
    mod = b"Mod " + FAKE
    info = poll.parse_bnxi_reply(
        bnxr(len(mod), mod + bytes([len(REAL)]) + REAL))
    assert info["version"] == REAL.decode("ascii"), info


def test_truncated_module_yields_no_version():
    info = poll.parse_bnxi_reply(bnxr(200, b"Mod " + FAKE))
    assert info["error"] == "truncated BNXR module record", info
    assert "version" not in info, info


def test_giant_components_refused():
    giant_digits = (b"8193." + b"9" * 60000
                    + b".17.26c6e573.S.11.0.RX")
    info = poll.parse_bnxi_reply(bnxr(4, b"Mod1" + giant_digits))
    assert "version" not in info, info.get("version", "")[:80]
    giant_hash = (b"8193.37.17." + b"a" * 60000 + b".S.11.0.RX")
    info = poll.parse_bnxi_reply(bnxr(4, b"Mod1" + giant_hash))
    assert "version" not in info, info.get("version", "")[:80]


def test_version_tail_of_longer_run_refused():
    # 18193... is not the 8193 build; RX9 is not the RX suffix.
    info = poll.parse_bnxi_reply(
        bnxr(4, b"Mod1" + b"1" + REAL))
    assert "version" not in info, info
    info = poll.parse_bnxi_reply(
        bnxr(4, b"Mod1" + REAL + b"9"))
    assert "version" not in info, info


def main():
    test_real_version_after_module_ok()
    test_version_inside_module_name_ignored()
    test_truncated_module_yields_no_version()
    test_giant_components_refused()
    test_version_tail_of_longer_run_refused()
    print("poll version pin OK")


if __name__ == "__main__":
    main()
