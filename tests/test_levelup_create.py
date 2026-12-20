#!/usr/bin/env python3
"""Level-up + creation test: the (1D, 04) Begin builder,
the (1D, 00) submission builder's exact field order, the
(02, 0x13) .bic upload builder, and the PlayerSession
verbs that drive them (record + wait logic on synthetic
server messages; the upload trigger on the vault list).

The Begin message is the BARE form ('p', major, minor -
no length field): the real client's Begin is 3 bytes on
the tap (Glimmer's Lueur capture, 2026-12-04), and the
length-fielded form dies in the handler's underflow
check. The submission field order is the HANDLER's
read order, read instruction-by-instruction from the
binary and proven live 2026-12-04 (legalplayer3,
Druid 1->2->3 applied): class, [ability gain], hit
die, skill mask + per-bit CHAR changes, skill points
left (WORD, BEFORE the feats), feat count + WORD ids,
spell adds/removes x10 levels, familiar INT +
CExoString, companion INT + CExoString, [domains],
[school], trailing bit-region byte - parsed back
below independently of the builder, so a field-order
slip fails byte-for-byte. (An earlier version of
this test pinned the order to Glimmer's GUI capture;
her capture differs from the handler order by one
extra 0x00 at body offset 9 - the capture case below
pins that relationship exactly instead.)

The session gate is pinned too: level_up must NOT send
a submission when no Begin reply arrives (the L2 crash
guard).

Run: python3 tests/test_levelup_create.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (build_levelup_begin,  # noqa: E402
                                 build_levelup_submission,
                                 build_login_new_character,
                                 build_message)
from nwn_dm_mcp.session import PlayerSession, SessionError  # noqa: E402


def check_message(msg, major, minor):
    assert msg[0:1] == b"p", msg.hex()
    assert msg[1] == major and msg[2] == minor, msg.hex()
    (length,) = struct.unpack_from("<I", msg, 3)
    assert length == len(msg) - 1, (length, len(msg))
    return msg[7:]


def s2c(major, minor, body=b""):
    """A server->client message (dir 'P')."""
    m = build_message(major, minor, body)
    return b"P" + m[1:]


def main():
    # ---- Begin: the bare form, exactly 3 bytes
    assert build_levelup_begin() == b"p\x1d\x04", \
        build_levelup_begin().hex()

    # ---- Submission, minimal (Wizard 10, d4, nothing else)
    body = check_message(build_levelup_submission(10, 4),
                         0x1D, 0x00)
    expect = (
        b"\x0a"                    # class 10
        b"\x04"                    # hit die 4 (no ability byte)
        + struct.pack("<I", 0)     # skill mask: none
        + struct.pack("<H", 0)     # skill points left (BEFORE feats)
        + b"\x00"                  # feat count 0
        + b"\x00\x00" * 10         # spell adds/removes, 10 lvls
        + struct.pack("<i", 0) + struct.pack("<I", 0)  # familiar
        + struct.pack("<i", 0) + struct.pack("<I", 0)  # companion
        + b"\x00"                  # trailing bit-region byte
    )
    assert body == expect, (body.hex(), expect.hex())

    # ---- Submission against the real client's captured
    # submission (Glimmer's Lueur, Wizard 1->2, tap
    # 2026-12-04T13:09:19Z; the handler buffer below is
    # the tap dump). Her capture is the builder's layout
    # with ONE extra 0x00 inserted at body offset 9,
    # between the skill CHARs and the points WORD - a
    # byte the handler's read sequence does not account
    # for (see build_levelup_submission's docstring).
    # With that byte removed, the fixed builder
    # reproduces her submission byte-exact: points 3,
    # feats [], spells added [66, 417] at level 1,
    # familiar 6 "Mouche", companion 0 "", school 0.
    buf = bytes.fromhex(
        "470000000a04820001000101010003000000000242000000"
        "a10100000000000000000000000000000000000000060000"
        "00060000004d6f75636865000000000000000000")
    cap_body = buf[4:]
    assert cap_body[9] == 0, cap_body.hex()
    ours = build_levelup_submission(
        10, 4, skill_changes={1: 1, 7: 1, 16: 1},
        skill_points_remaining=3, feats=[],
        spells_added={1: [66, 417]}, school=0,
        familiar_type=6, familiar_name="Mouche",
        companion_type=0, companion_name="")
    ours_body = check_message(ours, 0x1D, 0x00)
    assert ours_body[-1] == 0     # trailing bit-region byte
    assert ours_body[:-1] == cap_body[:9] + cap_body[10:], \
        (ours_body.hex(), cap_body.hex())

    # ---- Submission, full (Cleric, ability due, skills,
    # feats, spells, familiar, domains; no school)
    body = check_message(build_levelup_submission(
        2, 8, skill_changes={0: 4, 5: 2, 17: -1},
        skill_points_remaining=7, feats=[55, 300],
        spells_added={1: [101, 102]}, spells_removed={0: [55]},
        ability_gain=3, familiar_type=3, familiar_name="Imp",
        companion_type=-1, companion_name="", domains=[14, 22],
        school=None), 0x1D, 0x00)
    pos = 0
    assert body[pos] == 2; pos += 1            # class
    assert body[pos] == 3; pos += 1            # ability gain
    assert body[pos] == 8; pos += 1            # hit die
    (mask,) = struct.unpack_from("<I", body, pos); pos += 4
    assert mask == (1 << 0) | (1 << 5) | (1 << 17), hex(mask)
    changes = [struct.unpack_from("<b", body, pos + i)[0]
               for i in range(3)]
    assert changes == [4, 2, -1], changes       # ascending rows
    pos += 3
    (sp,) = struct.unpack_from("<H", body, pos); pos += 2
    assert sp == 7, sp                          # points BEFORE feats
    assert body[pos] == 2; pos += 1            # feat count
    feats = [struct.unpack_from("<H", body, pos + 2 * i)[0]
             for i in range(2)]
    assert feats == [55, 300], feats
    pos += 4
    for lvl in range(10):                      # spell changes
        na = body[pos]; pos += 1
        adds = [struct.unpack_from("<I", body, pos + 4 * i)[0]
                for i in range(na)]
        pos += 4 * na
        nr = body[pos]; pos += 1
        rems = [struct.unpack_from("<I", body, pos + 4 * i)[0]
                for i in range(nr)]
        pos += 4 * nr
        if lvl == 0:
            assert adds == [] and rems == [55], (adds, rems)
        elif lvl == 1:
            assert adds == [101, 102] and rems == [], (adds, rems)
        else:
            assert adds == [] and rems == [], (lvl, adds, rems)
    (ft,) = struct.unpack_from("<i", body, pos); pos += 4
    assert ft == 3, ft
    (fn,) = struct.unpack_from("<I", body, pos); pos += 4
    assert body[pos:pos + fn] == b"Imp"; pos += fn
    (ct,) = struct.unpack_from("<i", body, pos); pos += 4
    assert ct == -1, ct
    (cn,) = struct.unpack_from("<I", body, pos); pos += 4
    assert cn == 0
    assert body[pos] == 14 and body[pos + 1] == 22; pos += 2
    assert body[pos] == 0x00; pos += 1         # trailing byte
    assert pos == len(body), (pos, len(body))

    # ---- School sits at the TAIL (after the companion,
    # gated on the class-rules +0x4f8 flag in the
    # handler), not before the spell section: it is the
    # last field byte, just before the trailing
    # bit-region byte.
    body = check_message(build_levelup_submission(
        10, 4, school=6), 0x1D, 0x00)
    assert body[-2] == 6, body.hex()
    assert body[-1] == 0x00

    # ---- Skill rows the DWORD mask cannot express refuse
    try:
        build_levelup_submission(10, 4, skill_changes={32: 1})
        raise AssertionError("skill row 32 must refuse")
    except ValueError:
        pass

    # ---- Upload builder: DWORD length + raw bytes + the
    # bit-region byte 0x60 (the native writer's seeded
    # 3-bit write puts the valid-bit count 3 in the top
    # three bits; byte-verified against NWNClientRewrite's
    # characterBlobRequest 2026-12-04 - the buffers differ
    # in exactly this byte, and 0x00 died at every size)
    bic = b"BIC V3.2" + bytes(range(256)) * 3
    body = check_message(build_login_new_character(bic),
                         0x02, 0x13)
    (n,) = struct.unpack_from("<I", body, 0)
    assert n == len(bic), n
    assert body[4:4 + n] == bic
    assert body[4 + n] == 0x60
    assert len(body) == 4 + n + 1

    # ---- Session: level_up refuses off-world
    s = PlayerSession()
    try:
        s.level_up(10, 4)
        raise AssertionError("level_up off-world must refuse")
    except SessionError:
        pass

    # ---- Session: the Begin-reply gate. With no Begin
    # reply the submission must NEVER be queued (the L2
    # crash guard); with a reply it goes out and the
    # verdict is reported.
    import threading

    class FakeQueue:
        def __init__(self):
            self.items = []

        def put(self, item):
            self.items.append(item)

    s3 = PlayerSession()
    s3.state = "in-world"
    s3._raw_queue = FakeQueue()
    res = s3.level_up(10, 4, timeout=1.5)
    assert res["outcome"] == "no-begin-reply", res
    assert s3._raw_queue.items == [b"p\x1d\x04"], \
        [i.hex() for i in s3._raw_queue.items]

    s4 = PlayerSession()
    s4.state = "in-world"
    s4._raw_queue = FakeQueue()

    def feed():
        import time as _t
        _t.sleep(0.3)
        s4._record_levelup(s2c(0x1D, 0x04, bytes.fromhex("ff5f")))
        _t.sleep(0.3)
        s4._record_levelup(s2c(0x1D, 0x01))

    threading.Thread(target=feed, daemon=True).start()
    res = s4.level_up(10, 4, timeout=5.0)
    assert res["outcome"] == "confirmed", res
    assert res["confirmation"] == "success", res
    assert len(s4._raw_queue.items) == 2
    assert s4._raw_queue.items[0] == b"p\x1d\x04"
    sub = check_message(s4._raw_queue.items[1], 0x1D, 0x00)
    assert sub[0] == 10 and sub[1] == 4

    # ---- Session: recorders keep the verdicts
    s._record_levelup(s2c(0x1D, 0x04, b"\x03\x00"))
    s._record_levelup(s2c(0x1D, 0x01))
    s._record_levelup(s2c(0x09, 0x02, b"noise"))
    minors = [ev["minor"] for ev in s.levelup_events]
    assert minors == [0x04, 0x01], minors
    assert s.levelup_events[0]["body"] == b"\x03\x00"
    s._record_login_replies(s2c(0x02, 0x12,
                                struct.pack("<I", 7)))
    assert s.login_replies[0][0] == 0x12
    assert s.login_replies[0][1] == struct.pack("<I", 7)

    # ---- Session: the upload trigger fires on the list
    # message and sends exactly one (02, 0x13)
    s2 = PlayerSession()
    sent = []
    s2._send_data = lambda ftype, payload: sent.append(payload)
    s2._want_upload = b"BIC V3.2" + b"\x00" * 100
    # Well-formed empty list: u16 count 0 + fragment byte.
    empty_list = s2c(0x11, 0x02, b"\x00\x00\x00")
    s2._handle_data_payload(empty_list)
    uploads = [p for p in sent if p[1:3] == b"\x02\x13"]
    assert len(uploads) == 1, [p.hex() for p in sent]
    assert s2._upload_sent and s2._direct_load_sent
    s2._handle_data_payload(empty_list)   # no second upload
    uploads = [p for p in sent if p[1:3] == b"\x02\x13"]
    assert len(uploads) == 1

    print("test_levelup_create: PASS")


if __name__ == "__main__":
    main()
