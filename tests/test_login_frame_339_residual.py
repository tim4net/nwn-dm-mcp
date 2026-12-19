#!/usr/bin/env python3
"""#339 residual: protocol.py login/frame slice, second pass.

Run: python3 tests/test_login_frame_339_residual.py
"""
import array
import hashlib
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

import nwn_dm_mcp.protocol as protocol  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_bncs, build_bnvs, build_frame, build_frame_multi,
    build_player_bnvs, bnvs_strings, bnvs_strings_player,
    community_name_response, crc_block, frame_checksum,
    load_cdkey_token, md5hex, parse_bncr, parse_bnvr,
    parse_frame)

CH = ["a" * 32, "b" * 32, "c" * 32]
# Synthetic 41-char stored-key shape (7 groups of 5); not a
# real key, never used against a server.
KEY41 = "ABCDE-12345-FGHIJ-67890-KLMNP-QRSTU-VWXYZ"
assert len(KEY41) == 41
S1 = "PUBID123" + "a" * 32
S2 = "b" * 32
S3 = "c" * 32


def refuses(fn, *args, **kw):
    try:
        fn(*args, **kw)
    except ValueError:
        return
    except Exception as exc:  # noqa: BLE001
        raise AssertionError(
            f"{fn.__name__}{args!r} raised "
            f"{type(exc).__name__}, not ValueError")
    raise AssertionError(f"{fn.__name__}{args!r} did not refuse")


def main():
    # 1. parse_frame round-trips the capped single-frame form
    for size in (0, 5, 255, 256, 300, 948):
        payload = bytes((i * 7) & 0xFF for i in range(size))
        frame = build_frame(9, 0xFFFF, 0x4A, payload)
        fr = parse_frame(frame)
        assert fr["payload"] == payload, (size, fr)
        assert fr["checksum_ok"] is True, (size, fr)
        assert fr["length_fallback"] is False, (size, fr)
        assert fr["total_frames"] == 1, (size, fr)
        assert fr["oversize"] is False, (size, fr)
        assert fr["length_capped"] is (size > 255), (size, fr)
    # Batched: capped frame 1 followed by frame 2 parses to
    # frame 1 payload only, checksum over frame 1.
    big = bytes((i * 3) & 0xFF for i in range(300))
    f1 = build_frame(7, 0, 0x4A, big)
    f2 = build_frame(8, 0, 0x4A, b"world!")
    fr = parse_frame(f1 + f2)
    assert fr["payload"] == big, fr
    assert fr["checksum_ok"] is True, fr
    assert fr["frame_length"] == len(f1), fr
    # Multi form reports its total; oversize is flagged.
    fm = build_frame_multi(7, 0, 0x4A, b"hello", 5)
    fr = parse_frame(fm)
    assert fr["total_frames"] == 5 and fr["payload"] == b"hello"
    assert fr["oversize"] is False and fr["length_capped"] is False
    over = bytearray(b"\x4d\x00\x00" + struct.pack(">HH", 1, 0)
                     + b"\x4a" + struct.pack(">HH", 1, 1000)
                     + bytes(1000))
    cks = frame_checksum(bytes(over))
    over[1:3] = cks.to_bytes(2, "big")
    fr = parse_frame(bytes(over))
    assert fr["oversize"] is True, fr
    assert fr["payload"] == bytes(1000), fr
    # Control frame: total 0, empty payload, not capped.
    fr = parse_frame(build_frame(0, 0xFFFF, 0x10))
    assert fr["total_frames"] == 0 and fr["payload"] == b""
    assert fr["checksum_ok"] is True

    # 2. Frame type pinned; multi refuses control and total 1
    for bad_type in (0x00, 0x11, 0xFF, True, 0x4A + 256):
        refuses(build_frame, 1, 0, bad_type, b"x")
        refuses(build_frame_multi, 1, 0, bad_type, b"x", 2)
    refuses(build_frame_multi, 1, 0, 0x10, b"x", 2)
    refuses(build_frame_multi, 1, 0, 0x4A, b"x", 1)
    assert build_frame(1, 0, 0x0A, b"x")[7] == 0x0A
    assert build_frame_multi(1, 0, 0x0A, b"x", 2)[7] == 0x0A

    # 3. BNVS role shapes pinned, legal forms byte-identical
    assert build_bnvs(S1, S2, S3) == (
        b"BNVS\x50\x01\x28" + S1.encode() + b" "
        + S2.encode() + b" " + S3.encode())
    assert build_player_bnvs(S1, S3) == (
        b"BNVS\x56\x01\x28" + S1.encode() + b" "
        + S3.encode())
    refuses(build_bnvs, "a", "b", "c")
    refuses(build_bnvs, S1, "b" * 31, S3)
    refuses(build_bnvs, S1, S2, "C" * 32)
    refuses(build_bnvs, "PUBID123" + "g" * 32, S2, S3)
    refuses(build_bnvs, "pub\x7fid" + "a" * 32, S2, S3)
    refuses(build_bnvs, "pub\x80id" + "a" * 32, S2, S3)
    refuses(build_bnvs, "pub\xe9id" + "a" * 32, S2, S3)
    refuses(build_bnvs, "x" * 256 + "a" * 32, S2, S3)
    refuses(build_bnvs, "a" * 32, S2, S3)  # no public_id prefix
    refuses(build_player_bnvs, S1, "c" * 33)
    refuses(build_player_bnvs, S2, S3)
    # bnvs_strings pins cdkey/public_id shapes
    s1, s2, s3 = bnvs_strings(KEY41, "PUBID123", "pw", CH)
    assert s1.startswith("PUBID123") and len(s1) == 40
    assert s2 == md5hex(md5hex("") + CH[2])
    assert s3 == md5hex("pw" + CH[0])
    assert build_bnvs(s1, s2, s3).startswith(b"BNVS")
    p1, p3 = bnvs_strings_player(KEY41, "PUBID123", "pw", CH[:2])
    assert build_player_bnvs(p1, p3).startswith(b"BNVS")
    refuses(bnvs_strings, "key", "PUBID123", "pw", CH)
    refuses(bnvs_strings, KEY41[:-1], "PUBID123", "pw", CH)
    refuses(bnvs_strings, KEY41, "pub id", "pw", CH)
    refuses(bnvs_strings, KEY41, "pub\x7fid", "pw", CH)
    refuses(bnvs_strings, KEY41, "pub\xe9id", "pw", CH)
    refuses(bnvs_strings, KEY41, "PUBID123", "pw\ud800", CH)
    refuses(bnvs_strings_player, "key", "PUBID123", "pw", CH[:2])
    # md5hex / community_name_response guards
    assert md5hex("") == hashlib.md5(b"").hexdigest()
    refuses(md5hex, 123)
    refuses(md5hex, None)
    refuses(md5hex, "bad\ud800")
    assert community_name_response("", CH[0]) == \
        md5hex(md5hex("") + CH[0])
    refuses(community_name_response, "", "")
    refuses(community_name_response, "", "z" * 32)
    refuses(community_name_response, "", "A" * 32)
    refuses(community_name_response, 5, CH[0])
    refuses(community_name_response, "", None)

    # 4. load_cdkey_token: BOM, duplicates, truncation, shape
    with tempfile.TemporaryDirectory() as td:
        ini = os.path.join(td, "cdkey.ini")
        with open(ini, "wb") as fh:
            fh.write(b"\xef\xbb\xbf[CDKEY]\nKey1="
                     + KEY41.encode() + b"\n")
        assert load_cdkey_token(ini) == KEY41
        assert load_cdkey_token(Path(ini)) == KEY41
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=" + KEY41
                     + "\nKey1=" + KEY41 + "\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=" + KEY41
                     + "\n[CDKEY]\nKey1=" + KEY41 + "\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=" + KEY41 + "\n[CDKEY]\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "w") as fh:
            fh.write("; " + "x" * 70000
                     + "\n[CDKEY]\nKey1=" + KEY41 + "\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=SHORT-1234\n")
        refuses(load_cdkey_token, ini)
        with open(ini, "w") as fh:
            fh.write("[CDKEY]\nKey1=" + KEY41.replace("-", "")
                     + "\n")
        refuses(load_cdkey_token, ini)
        refuses(load_cdkey_token, os.path.join(td, "missing.ini"))
        refuses(load_cdkey_token, td)
        refuses(load_cdkey_token, 123)
        refuses(load_cdkey_token, None)

    # 5. build_bncs public_id/conn_byte/udp_port/PSI guards
    protocol.platform_specific_identifier = lambda: "ab" * 36
    pkt = build_bncs("acct\xe9", "PUBID123", 5121, 12345)
    assert pkt[18] == len("acct\xe9".encode())
    for bad_pub in ("pub id", "pub\x7fid", "pub\x80id",
                    "pub\xe9id", "pub\tid"):
        refuses(build_bncs, "acct", bad_pub, 5121, 1)
    refuses(build_bncs, "acct", "PUBID123", 5121, 1,
            conn_byte=32.0)
    refuses(build_bncs, "acct", "PUBID123", 5121, 1,
            conn_byte=True)
    refuses(build_bncs, "acct", "PUBID123", 0, 1)
    protocol.platform_specific_identifier = lambda: "a" * 256
    refuses(build_bncs, "acct", "PUBID123", 5121, 1)
    protocol.platform_specific_identifier = lambda: 12345
    refuses(build_bncs, "acct", "PUBID123", 5121, 1)
    protocol.platform_specific_identifier = lambda: "ab" * 36

    # 6. BNCR/BNVR memoryview, duplicate challenges, code flag
    dm = b"BNCR" + b"\x02\x14P " + " ".join(CH).encode()
    assert parse_bncr(memoryview(dm)) == CH
    dup = b"BNCR" + b"\x02\x14P " + " ".join(
        [CH[0], CH[0], CH[1]]).encode()
    refuses(parse_bncr, dup)
    dup_pl = b"BNCR" + b"\x02\x14V " + " ".join(
        [CH[0], CH[0]]).encode()
    refuses(parse_bncr, dup_pl)
    refuses(parse_bncr, memoryview(array.array("H", [1, 2])))
    assert parse_bnvr(memoryview(
        b"BNVR" + b"\x41" + bytes(16))) == ("success", None)
    assert parse_bnvr(memoryview(b"BNVR" + b"R\x03")) == \
        ("rejected", 3)
    assert parse_bnvr(b"BNVR" + b"R\x0c") == ("rejected", 12)
    assert parse_bnvr(b"BNVR" + b"R\x00") == \
        ("rejected_unknown_code", 0)
    assert parse_bnvr(b"BNVR" + b"R\x7f") == \
        ("rejected_unknown_code", 127)
    refuses(parse_bnvr, "BNVRxxxx")
    refuses(parse_bnvr, {"packet": 1})
    refuses(parse_bnvr, 12345)
    refuses(parse_bnvr, None)
    assert parse_bnvr(b"XXXX" + bytes(17))[0] == "unknown"

    # 7. crc helpers and payload memoryview format guard
    assert crc_block(b"abc") == crc_block(bytearray(b"abc"))
    assert crc_block(b"abc") == crc_block(memoryview(b"abc"))
    refuses(crc_block, "abc")
    refuses(crc_block, 123)
    refuses(crc_block, [97, 98, 99])
    refuses(crc_block, memoryview(array.array("H", [1, 2])))
    refuses(frame_checksum, b"")
    refuses(frame_checksum, b"\x4d\x00")
    refuses(frame_checksum, "abc")
    refuses(build_frame, 1, 0, 0x4A,
            memoryview(array.array("H", [1, 2])))
    ok = build_frame(1, 0, 0x4A, memoryview(b"hello"))
    assert parse_frame(ok)["payload"] == b"hello"
    refuses(parse_frame, memoryview(array.array("H", [1] * 8)))

    print("test_login_frame_339_residual: PASS")


if __name__ == "__main__":
    main()
