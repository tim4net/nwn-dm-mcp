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

Audit fix (#523): every verdict goes through check() /
expect_raises() with an explicit counter, so the PASS
survives python3 -O; builder boundary/refusal matrices,
tail-field combinations, capture header/trailing pins,
upload size boundaries, the upload-trigger matrix, the
Begin-gate outcome matrix (deterministic queue-hook
feeds, no wall-clock sleeps except the short timeout
legs), and exact recorder witnesses are pinned below.

Run: python3 tests/test_levelup_create.py
"""
import math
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

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + label)


def expect_raises(exc, fn, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if needle is not None and needle not in str(e):
            raise AssertionError(
                label + ": wrong message " + repr(str(e)))
        return
    raise AssertionError(label + ": did not raise")


def check_message(msg, major, minor):
    check(msg[0:1] == b"p", "dir byte p: " + msg.hex())
    check(msg[1] == major and msg[2] == minor,
          "major/minor: " + msg.hex())
    (length,) = struct.unpack_from("<I", msg, 3)
    check(length == len(msg) - 1,
          "length field %r vs %r" % (length, len(msg)))
    return msg[7:]


def s2c(major, minor, body=b""):
    """A server->client message (dir 'P')."""
    m = build_message(major, minor, body)
    return b"P" + m[1:]


def sub_body(*args, **kw):
    return check_message(build_levelup_submission(*args, **kw),
                         0x1D, 0x00)


def bic_of(size):
    return b"BIC V3.2" + b"\x00" * (size - 8)


def char_list(entries):
    """Well-formed (11, 02) vault list for (first, resref)."""
    body = struct.pack("<H", len(entries))
    for first, resref in entries:
        name = first.encode()
        body += struct.pack("<I", len(name)) + name
        body += struct.pack("<I", 0)            # last name
        body += resref.encode().ljust(16, b"\x00")
        body += b"\x11\xff\xff"                  # portrait marker
        body += b"portrait".ljust(16, b"\x00")
        body += b"\x00" * 6
    body += b"\x00"                              # fragment byte
    return s2c(0x11, 0x02, body)


class HookQueue:
    """Raw queue whose put() feeds synthetic replies back
    into the session synchronously - deterministic gate
    legs with no feeder thread and no sleeps."""

    def __init__(self, session, on_begin=None, on_sub=None):
        self.items = []
        self.session = session
        self.on_begin = on_begin
        self.on_sub = on_sub

    def put(self, item):
        self.items.append(item)
        if item == b"p\x1d\x04" and self.on_begin:
            for minor, body in self.on_begin:
                self.session._record_levelup(
                    s2c(0x1D, minor, body))
        elif item[1:3] == b"\x1d\x00" and self.on_sub:
            for minor, body in self.on_sub:
                self.session._record_levelup(
                    s2c(0x1D, minor, body))


def gate_session(on_begin=None, on_sub=None):
    s = PlayerSession()
    s.state = "in-world"
    s._raw_queue = HookQueue(s, on_begin, on_sub)
    return s


def main():
    # ---- Begin: the bare form, exactly 3 bytes
    check(build_levelup_begin() == b"p\x1d\x04",
          "begin bare form")

    # ---- Submission, minimal (Wizard 10, d4, nothing else)
    body = sub_body(10, 4)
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
    check(body == expect, "minimal submission bytes")

    # ---- Submission against the real client's captured
    # submission (Glimmer's Lueur, Wizard 1->2, tap
    # 2026-12-04T13:09:19Z; the handler buffer below is
    # the tap dump). Her capture is the builder's layout
    # with ONE extra 0x00 inserted at body offset 9,
    # between the skill CHARs and the points WORD.
    buf = bytes.fromhex(
        "470000000a04820001000101010003000000000242000000"
        "a10100000000000000000000000000000000000000060000"
        "00060000004d6f75636865000000000000000000")
    # Capture header/length/trailing pinned, not discarded:
    # pin exactly what the dump carries.
    check(len(buf) == 68, "capture dump length")
    check(buf[:4] == bytes.fromhex("47000000"),
          "capture header bytes")
    check(struct.unpack_from("<I", buf, 0)[0] == 0x47,
          "capture header value")
    cap_body = buf[4:]
    check(len(cap_body) == 64, "capture body length")
    check(cap_body[9] == 0, "capture extra byte at offset 9")
    check(cap_body[-1] == 0, "capture trailing byte value")
    ours = build_levelup_submission(
        10, 4, skill_changes={1: 1, 7: 1, 16: 1},
        skill_points_remaining=3, feats=[],
        spells_added={1: [66, 417]}, school=0,
        familiar_type=6, familiar_name="Mouche",
        companion_type=0, companion_name="")
    ours_body = check_message(ours, 0x1D, 0x00)
    # The capture ends at the school byte (0); the builder
    # appends the trailing bit-region byte after it. Pin
    # both explicitly: school matches the capture last
    # byte, trailing byte is the builder extra 0x00.
    check(ours_body[-2] == cap_body[-1] == 0,
          "school byte matches capture last byte")
    check(ours_body[-1] == 0, "builder trailing byte explicit")
    check(ours_body[:-1] == cap_body[:9] + cap_body[10:],
          "builder reproduces capture minus extra byte")

    # ---- Submission, full (Cleric, ability due, skills,
    # feats, spells, familiar, domains; no school)
    body = sub_body(
        2, 8, skill_changes={0: 4, 5: 2, 17: -1},
        skill_points_remaining=7, feats=[55, 300],
        spells_added={1: [101, 102]}, spells_removed={0: [55]},
        ability_gain=3, familiar_type=3, familiar_name="Imp",
        companion_type=-1, companion_name="", domains=[14, 22],
        school=None)
    pos = 0
    check(body[pos] == 2, "full class"); pos += 1
    check(body[pos] == 3, "full ability"); pos += 1
    check(body[pos] == 8, "full hit die"); pos += 1
    (mask,) = struct.unpack_from("<I", body, pos); pos += 4
    check(mask == (1 << 0) | (1 << 5) | (1 << 17), "full mask")
    changes = [struct.unpack_from("<b", body, pos + i)[0]
               for i in range(3)]
    check(changes == [4, 2, -1], "full skill changes ascending")
    pos += 3
    (sp,) = struct.unpack_from("<H", body, pos); pos += 2
    check(sp == 7, "full points before feats")
    check(body[pos] == 2, "full feat count"); pos += 1
    feats = [struct.unpack_from("<H", body, pos + 2 * i)[0]
             for i in range(2)]
    check(feats == [55, 300], "full feats")
    pos += 4
    for lvl in range(10):
        na = body[pos]; pos += 1
        adds = [struct.unpack_from("<I", body, pos + 4 * i)[0]
                for i in range(na)]
        pos += 4 * na
        nr = body[pos]; pos += 1
        rems = [struct.unpack_from("<I", body, pos + 4 * i)[0]
                for i in range(nr)]
        pos += 4 * nr
        if lvl == 0:
            check(adds == [] and rems == [55], "full spells lvl0")
        elif lvl == 1:
            check(adds == [101, 102] and rems == [],
                  "full spells lvl1")
        else:
            check(adds == [] and rems == [],
                  "full spells lvl%d empty" % lvl)
    (ft,) = struct.unpack_from("<i", body, pos); pos += 4
    check(ft == 3, "full familiar type")
    (fn,) = struct.unpack_from("<I", body, pos); pos += 4
    check(body[pos:pos + fn] == b"Imp", "full familiar name")
    pos += fn
    (ct,) = struct.unpack_from("<i", body, pos); pos += 4
    check(ct == -1, "full companion type")
    (cn,) = struct.unpack_from("<I", body, pos); pos += 4
    check(cn == 0, "full companion name empty")
    check(body[pos] == 14 and body[pos + 1] == 22,
          "full domains tail")
    pos += 2
    check(body[pos] == 0x00, "full trailing byte"); pos += 1
    check(pos == len(body), "full body consumed exactly")

    # ---- School at the TAIL, domains/school class gates,
    # and the combined-tail refusal: domains are read only
    # for Cleric (2) and school only for Wizard (10), so a
    # combined domains+school tail can never be emitted -
    # pin both gate refusals instead of a golden that the
    # handler would misalign.
    body = sub_body(10, 4, school=6)
    check(body[-2] == 6 and body[-1] == 0x00, "school tail")
    body = sub_body(10, 4, school=0)
    check(body[-2] == 0 and len(body) == len(expect) + 1,
          "school 0 present, one byte longer than absent")
    body = sub_body(2, 8, domains=[0, 255])
    check(body[-3:-1] == b"\x00\xff" and body[-1] == 0,
          "domains edge values tail")
    expect_raises(
        ValueError,
        lambda: build_levelup_submission(2, 8, domains=[14, 22],
                                         school=6),
        "cleric with school refuses", "school")
    expect_raises(
        ValueError,
        lambda: build_levelup_submission(10, 4, domains=[14, 22],
                                         school=6),
        "wizard with domains refuses", "domains")
    expect_raises(
        ValueError,
        lambda: build_levelup_submission(0, 6, domains=[1, 2]),
        "domains wrong class", "domains")
    expect_raises(
        ValueError,
        lambda: build_levelup_submission(0, 6, school=1),
        "school wrong class", "school")
    for bad_domains, label in (
            ([], "domains empty is not absent"),
            ([14], "domains single"),
            ([14, 22, 3], "domains triple"),
            ([14, 14], "domains duplicate"),
            ("ab", "domains string"),
            ([-1, 22], "domain below byte"),
            ([14, 256], "domain above byte"),
            ([True, 22], "domain bool")):
        expect_raises(
            ValueError,
            lambda d=bad_domains: build_levelup_submission(
                2, 8, domains=d),
            label)
    # ability_gain 0 is present; None is absent.
    with0 = sub_body(10, 4, ability_gain=0)
    without = sub_body(10, 4, ability_gain=None)
    check(len(with0) == len(without) + 1,
          "ability 0 adds exactly one byte")
    check(with0[0] == 10 and with0[1] == 0 and with0[2] == 4,
          "ability 0 byte position")
    check(without[0] == 10 and without[1] == 4,
          "ability absent position")

    # ---- Builder boundary / refusal matrix (#523 class 2).
    # Valid edges first, pinned to exact bytes.
    body = sub_body(0, 0)
    check(body[0] == 0 and body[1] == 0, "class/hitdie low edge")
    body = sub_body(255, 255, ability_gain=255)
    check(body[:3] == b"\xff\xff\xff", "class/ability/hitdie high")
    body = sub_body(10, 4, skill_changes={0: -128, 31: 127},
                    skill_points_remaining=65535)
    (mask,) = struct.unpack_from("<I", body, 2)
    check(mask == (1 << 0) | (1 << 31), "skill rows 0 and 31 mask")
    check(body[6:8] == b"\x80\x7f", "skill CHAR edges")
    check(struct.unpack_from("<H", body, 8)[0] == 65535,
          "points WORD high edge")
    body = sub_body(10, 4, feats=[0, 65535])
    check(body[8] == 2
          and struct.unpack_from("<HH", body, 9) == (0, 65535),
          "feat id edges")
    body = sub_body(10, 4, feats=list(range(255)))
    check(body[8] == 255, "feat count BYTE high edge")
    body = sub_body(10, 4, spells_added={0: [0],
                                         9: [0xFFFFFFFF]},
                    spells_removed={9: [1]})
    check(struct.pack("<I", 0xFFFFFFFF) in body,
          "spell id DWORD high edge at level 9")
    body = sub_body(10, 4, spells_added={3: list(range(255))})
    check(len(body) > 255 * 4, "spell count BYTE high edge builds")
    body = sub_body(10, 4, familiar_type=0x7FFFFFFF,
                    familiar_name="x" * 256,
                    companion_type=-0x80000000,
                    companion_name="")
    check(struct.pack("<i", 0x7FFFFFFF) in body
          and b"x" * 256 in body, "familiar type/name high edges")
    body = sub_body(10, 4, familiar_type=1,
                    familiar_name="é" * 128)
    check(("é" * 128).encode() in body,
          "familiar name 256 utf-8 bytes")
    # Refusals: exact exception type ValueError throughout.
    refusals = [
        ("class 256", lambda: build_levelup_submission(256, 4)),
        ("class -1", lambda: build_levelup_submission(-1, 4)),
        ("class bool", lambda: build_levelup_submission(True, 4)),
        ("class float", lambda: build_levelup_submission(10.0, 4)),
        ("class str", lambda: build_levelup_submission("10", 4)),
        ("hit die 256", lambda: build_levelup_submission(10, 256)),
        ("hit die -1", lambda: build_levelup_submission(10, -1)),
        ("ability 256", lambda: build_levelup_submission(
            10, 4, ability_gain=256)),
        ("ability -1", lambda: build_levelup_submission(
            10, 4, ability_gain=-1)),
        ("school 256", lambda: build_levelup_submission(
            10, 4, school=256)),
        ("points 65536", lambda: build_levelup_submission(
            10, 4, skill_points_remaining=65536)),
        ("points -1", lambda: build_levelup_submission(
            10, 4, skill_points_remaining=-1)),
        ("points bool", lambda: build_levelup_submission(
            10, 4, skill_points_remaining=True)),
        ("skill row 32", lambda: build_levelup_submission(
            10, 4, skill_changes={32: 1})),
        ("skill row -1", lambda: build_levelup_submission(
            10, 4, skill_changes={-1: 1})),
        ("skill delta 128", lambda: build_levelup_submission(
            10, 4, skill_changes={1: 128})),
        ("skill delta -129", lambda: build_levelup_submission(
            10, 4, skill_changes={1: -129})),
        ("skill delta 0", lambda: build_levelup_submission(
            10, 4, skill_changes={1: 0})),
        ("skill changes list", lambda: build_levelup_submission(
            10, 4, skill_changes=[(1, 1)])),
        ("feats not list", lambda: build_levelup_submission(
            10, 4, feats=55)),
        ("feat 65536", lambda: build_levelup_submission(
            10, 4, feats=[65536])),
        ("feat -1", lambda: build_levelup_submission(
            10, 4, feats=[-1])),
        ("feat duplicate", lambda: build_levelup_submission(
            10, 4, feats=[55, 55])),
        ("feat count 256", lambda: build_levelup_submission(
            10, 4, feats=list(range(256)))),
        ("spell level 10", lambda: build_levelup_submission(
            10, 4, spells_added={10: [1]})),
        ("spell level -1", lambda: build_levelup_submission(
            10, 4, spells_removed={-1: [1]})),
        ("spell id -1", lambda: build_levelup_submission(
            10, 4, spells_added={1: [-1]})),
        ("spell id dword+1", lambda: build_levelup_submission(
            10, 4, spells_added={1: [0x100000000]})),
        ("spell ids not list", lambda: build_levelup_submission(
            10, 4, spells_added={1: 66})),
        ("spells not dict", lambda: build_levelup_submission(
            10, 4, spells_added=[66])),
        ("spell duplicate", lambda: build_levelup_submission(
            10, 4, spells_added={1: [66, 66]})),
        ("spell count 256", lambda: build_levelup_submission(
            10, 4, spells_added={1: list(range(256))})),
        ("spell add+remove", lambda: build_levelup_submission(
            10, 4, spells_added={1: [66]},
            spells_removed={1: [66]})),
        ("familiar type overflow", lambda: build_levelup_submission(
            10, 4, familiar_type=0x80000000, familiar_name="Imp")),
        ("companion type underflow",
         lambda: build_levelup_submission(
             10, 4, companion_type=-0x80000001)),
        ("familiar name not str", lambda: build_levelup_submission(
            10, 4, familiar_type=1, familiar_name=b"Imp")),
        ("familiar name NUL", lambda: build_levelup_submission(
            10, 4, familiar_type=1, familiar_name="Im\x00p")),
        ("familiar name control", lambda: build_levelup_submission(
            10, 4, familiar_type=1, familiar_name="Im\x1fp")),
        ("companion name DEL", lambda: build_levelup_submission(
            10, 4, companion_type=1, companion_name="Wo\x7ff")),
        ("familiar name overlong", lambda: build_levelup_submission(
            10, 4, familiar_type=1, familiar_name="x" * 257)),
        ("familiar name utf8 overlong",
         lambda: build_levelup_submission(
             10, 4, familiar_type=1, familiar_name="é" * 129)),
        ("familiar type without name",
         lambda: build_levelup_submission(
             10, 4, familiar_type=3, familiar_name="")),
        ("familiar name without type",
         lambda: build_levelup_submission(
             10, 4, familiar_type=0, familiar_name="Imp")),
        ("companion name negative type",
         lambda: build_levelup_submission(
             10, 4, companion_type=-1, companion_name="Wolf")),
    ]
    for label, fn in refusals:
        expect_raises(ValueError, fn, "refusal " + label)

    # ---- Upload builder: size boundaries + refusals.
    # DWORD length + raw bytes + bit-region byte 0x60.
    bic = b"BIC V3.2" + bytes(range(256)) * 3
    body = check_message(build_login_new_character(bic),
                         0x02, 0x13)
    (n,) = struct.unpack_from("<I", body, 0)
    check(n == len(bic), "upload length field")
    check(body[4:4 + n] == bic, "upload payload exact")
    check(body[4 + n] == 0x60, "upload trailing 0x60")
    check(len(body) == 4 + n + 1, "upload body length exact")
    for size in (56, 57, 4096, 1 << 20):
        payload = bic_of(size)
        body = check_message(build_login_new_character(payload),
                             0x02, 0x13)
        check(struct.unpack_from("<I", body, 0)[0] == size
              and body[4:4 + size] == payload
              and body[4 + size] == 0x60
              and len(body) == size + 5,
              "upload size %d golden" % size)
    body = check_message(
        build_login_new_character(bytearray(bic_of(56))),
        0x02, 0x13)
    check(body[4:60] == bic_of(56), "upload bytearray accepted")
    body = check_message(
        build_login_new_character(memoryview(bic_of(56))),
        0x02, 0x13)
    check(body[4:60] == bic_of(56), "upload memoryview accepted")
    for label, bad in (
            ("empty", b""), ("tiny", b"BIC V3.2"),
            ("55 bytes", bic_of(55)),
            ("over 1 MiB", bic_of((1 << 20) + 1)),
            ("bad type tag", b"XXX V3.2" + b"\x00" * 48),
            ("bad version", b"BIC V9.9" + b"\x00" * 48),
            ("int", 108), ("list", [66, 73, 67]),
            ("str", "BIC V3.2" + "x" * 48), ("None", None)):
        expect_raises(
            ValueError,
            lambda b=bad: build_login_new_character(b),
            "upload refusal " + label)

    # ---- Session: level_up refuses off-world, exact message,
    # queue installed and left empty, every non-world state.
    for state in ("disconnected", "connecting", "connected"):
        s = PlayerSession()
        s.state = state
        s._raw_queue = HookQueue(s)
        expect_raises(
            SessionError, lambda s=s: s.level_up(10, 4),
            "level_up refuses " + state,
            "cannot level up while session is " + state)
        check(s._raw_queue.items == [],
              "refusal queues nothing " + state)

    # Invalid timeout / builder args refuse BEFORE Begin.
    for bad_timeout in (0, -1, True, "5", math.nan, math.inf):
        s = gate_session()
        expect_raises(
            ValueError,
            lambda s=s, t=bad_timeout: s.level_up(
                10, 4, timeout=t),
            "timeout refusal %r" % (bad_timeout,))
        check(s._raw_queue.items == [],
              "timeout refusal queues nothing")
    s = gate_session()
    expect_raises(ValueError, lambda: s.level_up(256, 4),
                  "builder refusal before Begin")
    check(s._raw_queue.items == [],
          "builder refusal queues nothing")

    # ---- Begin-reply gate outcome matrix. Deterministic
    # queue-hook feeds; only no-reply / no-verdict legs wait
    # out a short timeout.
    # No reply: submission NEVER queued (L2 crash guard).
    s = gate_session()
    res = s.level_up(10, 4, timeout=0.3)
    check(res["outcome"] == "no-begin-reply", "gate no reply")
    check(res["confirmation"] is None and res["phase"] is None
          and res["submission_sent"] is False
          and res["verdict_minor"] is None
          and res["begin_reply"] is None
          and res["applied"] is None, "gate no reply fields")
    check(s._raw_queue.items == [b"p\x1d\x04"],
          "gate no reply queue exact")
    # Wrong minor only (LevelUpButtonOn 03) is not a reply.
    s = gate_session(on_begin=[(0x03, b"")])
    res = s.level_up(10, 4, timeout=0.3)
    check(res["outcome"] == "no-begin-reply",
          "gate wrong minor no reply")
    check(s._raw_queue.items == [b"p\x1d\x04"],
          "gate wrong minor queue exact")
    # Stale events from a prior call do not satisfy the gate.
    s = gate_session()
    s._record_levelup(s2c(0x1D, 0x04, bytes.fromhex("ff5f")))
    s._record_levelup(s2c(0x1D, 0x01))
    res = s.level_up(10, 4, timeout=0.3)
    check(res["outcome"] == "no-begin-reply",
          "gate stale events ignored")
    check(res["events"] == [], "gate stale events not reported")
    check(s._raw_queue.items == [b"p\x1d\x04"],
          "gate stale queue exact")
    # Failure Confirmation during Begin wait: denial, no sub.
    s = gate_session(on_begin=[(0x02, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    check(res["outcome"] == "denied"
          and res["confirmation"] == "failure"
          and res["phase"] == "begin"
          and res["submission_sent"] is False
          and res["verdict_minor"] == 0x02, "gate begin denial")
    check(s._raw_queue.items == [b"p\x1d\x04"],
          "gate begin denial queue exact")
    # Begin mask covers class 10 and its bit is clear.
    s = gate_session(on_begin=[(0x04, b"\xff\x03")])
    res = s.level_up(10, 4, timeout=5.0)
    check(res["outcome"] == "class-not-offered"
          and res["class_offered"] is False
          and res["offered_classes"] == list(range(10))
          and res["submission_sent"] is False,
          "gate class not offered")
    check(s._raw_queue.items == [b"p\x1d\x04"],
          "gate class-not-offered queue exact")
    # Happy path: exact forwarded submission, all kwargs.
    kw = dict(skill_changes={1: 2}, skill_points_remaining=5,
              feats=[55], spells_added={1: [66]}, school=6,
              familiar_type=6, familiar_name="Mouche")
    s = gate_session(on_begin=[(0x04, bytes.fromhex("ff5f"))],
                     on_sub=[(0x01, b"")])
    res = s.level_up(10, 4, timeout=5.0, **kw)
    check(res["outcome"] == "confirmed"
          and res["confirmation"] == "success"
          and res["phase"] == "submission"
          and res["submission_sent"] is True
          and res["verdict_minor"] == 0x01
          and res["applied"] is None
          and res["begin_reply"] == bytes.fromhex("ff5f")
          and res["class_offered"] is True
          and 10 in res["offered_classes"], "gate confirmed fields")
    check(s._raw_queue.items == [
        b"p\x1d\x04",
        build_levelup_submission(10, 4, **kw)],
        "gate confirmed queue exact bytes")
    check([ev["minor"] for ev in res["events"]] == [0x04, 0x01],
          "gate confirmed events")
    # Failure verdict after submission.
    s = gate_session(on_begin=[(0x04, b"")],
                     on_sub=[(0x02, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    check(res["outcome"] == "denied"
          and res["confirmation"] == "failure"
          and res["phase"] == "submission"
          and res["submission_sent"] is True
          and res["class_offered"] is None
          and res["offered_classes"] is None,
          "gate submission denial fields")
    check(len(s._raw_queue.items) == 2,
          "gate submission denial queue")
    # Begin reply but no verdict before timeout.
    s = gate_session(on_begin=[(0x04, bytes.fromhex("ff5f"))])
    res = s.level_up(10, 4, timeout=0.4)
    check(res["outcome"] == "no-verdict"
          and res["confirmation"] is None
          and res["phase"] == "submission"
          and res["submission_sent"] is True
          and res["verdict_minor"] is None, "gate no verdict")
    check(len(s._raw_queue.items) == 2, "gate no verdict queue")
    # Duplicate replies: first verdict wins.
    s = gate_session(
        on_begin=[(0x04, bytes.fromhex("ff5f")),
                  (0x04, bytes.fromhex("ff5f"))],
        on_sub=[(0x01, b""), (0x02, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    check(res["outcome"] == "confirmed"
          and res["verdict_minor"] == 0x01,
          "gate duplicate first verdict wins")
    check([ev["minor"] for ev in res["events"]]
          == [0x04, 0x04, 0x01, 0x02], "gate duplicate events")

    # ---- Recorders: exact event list, dict shape, login
    # accumulation, hand-built malformed frames.
    s = PlayerSession()
    s._record_levelup(s2c(0x1D, 0x04, b"\x03\x00"))
    s._record_levelup(s2c(0x1D, 0x01))
    s._record_levelup(s2c(0x09, 0x02, b"noise"))
    s._record_levelup(b"p" + s2c(0x1D, 0x02, b"x")[1:])
    got = [(ev["minor"], ev["body"]) for ev in s.levelup_events]
    check(got == [(0x04, b"\x03\x00"), (0x01, b"")],
          "levelup recorder exact events")
    check(all(set(ev) == {"minor", "body", "at"}
              for ev in s.levelup_events),
          "levelup recorder dict shape")
    # Bundled hand-built frames both record, in order.
    hand = (b"P\x1d\x04" + struct.pack("<I", 8) + b"ab"
            + b"P\x1d\x02" + struct.pack("<I", 7) + b"c")
    s._record_levelup(hand)
    got = [(ev["minor"], ev["body"]) for ev in s.levelup_events]
    check(got[-2:] == [(0x04, b"ab"), (0x02, b"c")],
          "levelup recorder bundled hand-built")
    # Truncated / undersized length frames record nothing.
    before = len(s.levelup_events)
    s._record_levelup(b"P\x1d\x04" + struct.pack("<I", 100) + b"ab")
    s._record_levelup(b"P\x1d\x04" + struct.pack("<I", 5) + b"ab")
    s._record_levelup(b"P\x1d")
    s._record_levelup(b"")
    check(len(s.levelup_events) == before,
          "levelup recorder malformed frames ignored")
    # Login replies accumulate 05/06/12 only.
    s._record_login_replies(s2c(0x02, 0x05, b"ok"))
    s._record_login_replies(s2c(0x02, 0x06, b"no"))
    s._record_login_replies(s2c(0x02, 0x12, struct.pack("<I", 7)))
    s._record_login_replies(s2c(0x02, 0x11, b"skip"))
    s._record_login_replies(s2c(0x03, 0x05, b"wrong major"))
    s._record_login_replies(b"p" + s2c(0x02, 0x05, b"dir")[1:])
    got = [(mino, body) for mino, body, _at in s.login_replies]
    check(got == [(0x05, b"ok"), (0x06, b"no"),
                  (0x12, struct.pack("<I", 7))],
          "login recorder exact accumulation")

    # ---- Upload trigger matrix. Exact sent list (frame type
    # + payload), upload/direct-load flags separately.
    want = bic_of(108)
    empty_list = s2c(0x11, 0x02, b"\x00\x00\x00")
    full_list = char_list([("Hero", "hero")])
    malformed_list = s2c(0x11, 0x02, b"\x01\x00\x00")

    def trigger_session(want_upload):
        sess = PlayerSession()
        sent = []
        sess._send_data = lambda ftype, payload: sent.append(
            (ftype, payload))
        sess._want_upload = want_upload
        return sess, sent

    # Empty list + wanted upload: exactly one exact upload.
    s2, sent = trigger_session(want)
    s2._handle_data_payload(empty_list)
    check(sent == [(0x4A, build_login_new_character(want))],
          "trigger empty+want exact sent")
    check(s2._upload_sent is True and s2._direct_load_sent is True,
          "trigger empty+want flags")
    s2._handle_data_payload(empty_list)
    check(len(sent) == 1, "trigger one-shot latch")
    # Reset flags, relist: fires again (latch is the flag).
    s2._upload_sent = False
    s2._direct_load_sent = False
    s2._handle_data_payload(empty_list)
    check(len(sent) == 2
          and sent[1] == (0x4A, build_login_new_character(want)),
          "trigger reset-then-relist refires")
    # Non-empty list + wanted upload: upload, never select.
    s2, sent = trigger_session(want)
    s2._handle_data_payload(full_list)
    check(sent == [(0x4A, build_login_new_character(want))],
          "trigger non-empty+want exact sent")
    check(s2._upload_sent is True, "trigger non-empty+want flag")
    # Malformed list + wanted upload: no cue, nothing sent;
    # a later well-formed list still fires.
    s2, sent = trigger_session(want)
    s2._handle_data_payload(malformed_list)
    check(sent == [] and s2._upload_sent is False
          and s2._direct_load_sent is False,
          "trigger malformed+want silent")
    s2._handle_data_payload(empty_list)
    check(sent == [(0x4A, build_login_new_character(want))],
          "trigger malformed then empty fires")
    # Empty list, no wanted upload: nothing at all.
    s2, sent = trigger_session(None)
    s2._handle_data_payload(empty_list)
    check(sent == [] and s2._upload_sent is False
          and s2._direct_load_sent is False,
          "trigger empty no-want silent")
    # Non-empty list, no wanted upload: select + direct load,
    # no upload.
    s2, sent = trigger_session(None)
    s2._handle_data_payload(full_list)
    kinds = [(ftype, payload[1:3]) for ftype, payload in sent]
    check(kinds == [(0x4A, b"\x11\x03"), (0x4A, b"\x02\x11")],
          "trigger non-empty no-want select+load")
    check(s2._upload_sent is False
          and s2._direct_load_sent is True,
          "trigger non-empty no-want flags")
    # Malformed list, no wanted upload: nothing.
    s2, sent = trigger_session(None)
    s2._handle_data_payload(malformed_list)
    check(sent == [] and s2._upload_sent is False
          and s2._direct_load_sent is False,
          "trigger malformed no-want silent")

    print("test_levelup_create: PASS (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
