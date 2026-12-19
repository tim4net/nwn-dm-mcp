#!/usr/bin/env python3
"""#304 residual: protocol.py login/frame slice validation.

Run: python3 tests/test_login_frame_304_residual.py
"""
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

import nwn_dm_mcp.protocol as protocol  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    BNCS_CONN_BYTE, build_bncs, build_bnvs, build_frame,
    build_frame_multi, build_message, build_player_bnvs,
    bnvs_strings, fragment_byte, frame_checksum,
    load_cdkey_token, parse_bncr, parse_bnvr, parse_frame)

CH = ["a" * 32, "b" * 32, "c" * 32]
# Synthetic 41-char stored-key shape (#339 pin); not real.
KEY41 = "ABCDE-12345-FGHIJ-67890-KLMNP-QRSTU-VWXYZ"


def refuses(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except (ValueError, TypeError):
        return
    raise AssertionError(f"{fn.__name__}{args!r} did not refuse")


def main():
    # build_frame: control payload, oversize, masking
    refuses(build_frame, 1, 0, 0x10, b"x")
    refuses(build_frame, 1, 0, 0x4A, bytes(949))
    refuses(build_frame, 65536, 0, 0x4A, b"x")
    refuses(build_frame, 1, -1, 0x4A, b"x")
    refuses(build_frame, 1, 0, True, b"x")
    refuses(build_frame, 1, 0, 256, b"x")
    refuses(build_frame, 1, 0, 0x4A, "text")
    # Established single-frame form pinned: 256..948 payloads
    # ride one frame (session FRAGMENT_CHUNK) with [11]=255.
    f = build_frame(1, 0xFFFF, 0x4A, bytes(300))
    assert len(f) == 312 and f[10] == 0 and f[11] == 255
    assert frame_checksum(f) == int.from_bytes(f[1:3], "big")

    # build_frame_multi bounds
    refuses(build_frame_multi, 1, 0, 0x4A, b"x", 0)
    refuses(build_frame_multi, 1, 0, 0x4A, b"x", 65536)
    refuses(build_frame_multi, 1, 0, 0x4A, bytes(949), 2)
    refuses(build_frame_multi, 65536, 0, 0x4A, b"x", 2)
    refuses(build_frame_multi, 1, 0, 0x4A, b"", 2)

    # parse_frame: short, bad magic, batched checksum, fallback
    refuses(parse_frame, b"\x4d\x00\x00\x00")
    refuses(parse_frame, b"\x00" * 12)
    f1 = build_frame_multi(7, 0, 0x4A, b"hello", 2)
    f2 = build_frame_multi(8, 0, 0x4A, b"world!", 2)
    fr = parse_frame(f1 + f2)
    assert fr["payload"] == b"hello", fr
    assert fr["checksum_ok"] is True, fr
    assert fr["length_fallback"] is False, fr
    bad = bytearray(f1)
    bad[10:12] = struct.pack(">H", 0x7FFF)
    fr = parse_frame(bytes(bad))
    assert fr["length_fallback"] is True, fr
    assert fr["payload"] == b"hello", fr

    # parse_bncr exact shapes (DM 106 B / player 73 B)
    dm = b"BNCR" + b"\x02\x14P " + " ".join(CH).encode()
    assert len(dm) == 106
    assert parse_bncr(dm) == CH
    pl = b"BNCR" + b"\x02\x14V " + " ".join(CH[:2]).encode()
    assert len(pl) == 73
    assert parse_bncr(pl) == CH[:2]
    refuses(parse_bncr, b"XXXX" + dm[4:])
    refuses(parse_bncr, dm + b" " + b"d" * 32)
    refuses(parse_bncr, b"BNCR" + b"\x02\x14P " + b"A" * 32
            + b" " + b"b" * 32 + b" " + b"c" * 32)
    refuses(parse_bncr, b"BNCR" + b"\x02\x14P " + b"a" * 33
            + b" " + b"b" * 32 + b" " + b"c" * 31)
    refuses(parse_bncr, b"junk" + b"a" * 32)

    # parse_bnvr exact shapes, unknown leaks no packet hex
    assert parse_bnvr(b"BNVR" + b"\x41" + bytes(16)) == \
        ("success", None)
    assert parse_bnvr(b"BNVR" + b"R\x03") == ("rejected", 3)
    refuses_ok = parse_bnvr(b"XXXX" + b"\x41" + bytes(16))
    assert refuses_ok[0] == "unknown", refuses_ok
    assert isinstance(refuses_ok[1], int), refuses_ok
    assert parse_bnvr(b"BNVR" + b"R\x03junk")[0] == "unknown"
    assert parse_bnvr(b"BNVR" + b"\x41" + bytes(15))[0] == \
        "unknown"

    # build_bncs byte-length prefixes + validation
    # (PSI stubbed: libhydrogen is a rig dependency)
    protocol.platform_specific_identifier = lambda: "ab" * 36
    pkt = build_bncs("accté", "pub", 5121, 12345)
    assert pkt[18] == len("accté".encode()), pkt[18]
    refuses(build_bncs, "a" * 256, "pub", 5121, 1)
    refuses(build_bncs, "acct", "pub", 65536, 1)
    refuses(build_bncs, "acct", "pub", 5121, -1)
    refuses(build_bncs, "acct", "pub", 5121, 2 ** 32)
    refuses(build_bncs, "acct", "pub", 5121, 1, conn_byte=0x40)
    refuses(build_bncs, "", "pub", 5121, 1)
    ok = build_bncs("acct", "pub", 5121, 1,
                    conn_byte=BNCS_CONN_BYTE)
    assert ok[6] == BNCS_CONN_BYTE

    # BNVS field injection
    refuses(build_bnvs, "a b", "c", "d")
    refuses(build_bnvs, "", "c", "d")
    refuses(build_player_bnvs, "a\nb", "c")
    assert build_bnvs("PUBID123" + "a" * 32, "b" * 32,
                      "c" * 32).startswith(b"BNVS")
    refuses(bnvs_strings, KEY41, "pub id", "pw", CH)
    refuses(bnvs_strings, KEY41, "pub", "pw", CH[:2])
    refuses(bnvs_strings, KEY41, "pub", "pw",
            ["A" * 32] + CH[1:])

    # load_cdkey_token anchored to [CDKEY] Key1
    with tempfile.TemporaryDirectory() as td:
        ini = os.path.join(td, "cdkey.ini")
        with open(ini, "w") as fh:
            fh.write("; decoy DECOYTOKEN-12345678 here\n"
                     "[OTHER]\nKey1=WRONGTOKEN-1234567\n"
                     "[CDKEY]\nKey1=" + KEY41 + "\n")
        assert load_cdkey_token(ini) == KEY41
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=has space token here\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "wb") as fh:
            fh.write(b"[CDKEY]\nKey1=\xff\xfe\xfd\n")
        refuses(load_cdkey_token, ini)

    # build_message / fragment_byte
    refuses(build_message, 256, 1, b"")
    refuses(build_message, True, 1, b"")
    refuses(build_message, 9, 1, "text")
    assert build_message(9, 1, b"x")[0:3] == b"p\x09\x01"
    refuses(fragment_byte, "abc")
    refuses(fragment_byte, [1, 0])
    refuses(fragment_byte, [True] * 6)
    # 5 BOOLs: count 3+5=8 wraps the 3-bit header to 0 (wire
    # form, pinned); BOOL bits still land MSB-first.
    assert fragment_byte([True] * 5) == 0x1F
    assert fragment_byte([True]) == 0x90

    print("test_login_frame_304_residual: PASS")


if __name__ == "__main__":
    main()
