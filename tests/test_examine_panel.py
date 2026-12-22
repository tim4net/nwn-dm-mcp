#!/usr/bin/env python3
"""Examine panel-body parser test: parse_examine_reply's
creature (0x03) panel against the Lane 2 golden fixture
(INTERACT.md passes 10 and 13).

The fixture (tests/fixtures/examine_lane2d_buffers.hex)
holds a full captured connection with three byte-identical
self-examine replies of Eltharion Moonwatcher (348-byte
bodies). The parser must name every field the fixture pins
- target oid, description, first/last name, the 0xFFFE
marker, the portrait resref, the 12-byte tail as positional
primitives, and the trailing bit-region byte - and stay
quiet (no panel key, no crash) on short or non-creature
bodies. The tail semantics are open; the test pins the
exact bytes so a future non-self body or .bic ground truth
can settle them.

Audit fix (#529): every verdict goes through check() with
an explicit counter (PASS survives python3 -O, AST
no-bare-assert self-check); all three golden replies are
exact-dict pinned; a distinct synthetic body varies every
field; fixture line/buffer/expansion/frame/submessage
counts are pinned and the frame walker raises on
truncation instead of silently returning; refusal, lying
length, marker, portrait, tail-length, truncation-boundary
and minor matrices are exact, including the exact
panel_refused strings and fallback strings.

Run: python3 tests/test_examine_panel.py
"""
import ast
import hashlib
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_examine_creature_panel, parse_examine_reply)
from nwn_dm_mcp.session import NWNSession  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


FIXTURE = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "fixtures", "examine_lane2d_buffers.hex")

DESCRIPTION = (
    "The wild, empty savannah is not enough to satisfy your "
    "natural curiosity about the world for any length of "
    "time. Forsaking your own pride, at least for the time "
    "being, your wanderings have brought you in contact with "
    "the puny Two-Legs who leap so boldly into the face of "
    "adventure.")

GOLDEN_PANEL = {
    "target_oid": 0xFFFFFFB2,
    "description": DESCRIPTION,
    "first_name": "Eltharion",
    "last_name": "Moonwatcher",
    "name": "Eltharion Moonwatcher",
    "marker": 0xFFFE,
    "portrait": "po_shkitsune9t_",
    "tail_hex": "01010000803f02002c002b00",
    "tail_fields": {"u8_0": 1, "u8_1": 1, "f32": 1.0,
                    "u16_0": 2, "u16_1": 44, "u16_2": 43},
    "trailing": 0x86,
}
GOLDEN_SHA256 = (
    "34a3f39973d9dcb48455a1c4a982fe562e00c47308c57f487e727"
    "af310f83bc0")


def walk_frames(buf):
    """Yield (type, payload) per frame in a buffer, using
    the expander's walk rules (test_compressed_frames).
    Loud on truncation: a short trailing fragment or a
    length overrunning the buffer raises ValueError
    instead of silently ending the walk (#529)."""
    pos, n = 0, len(buf)
    while pos < n:
        if pos + 12 > n:
            raise ValueError(
                "truncated frame header at %d of %d" % (pos, n))
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if ftype in (0x0F, 0x08) and lenf == 0:
            plen = n - (pos + 12)
        else:
            plen = lenf
        if plen < 0 or pos + 12 + plen > n:
            raise ValueError(
                "frame at %d overruns buffer: type %#x "
                "plen %d of %d" % (pos, ftype, plen, n))
        yield ftype, buf[pos + 12:pos + 12 + plen]
        pos += 12 + plen


def examine_payloads(buffers, stats=None):
    """Full P-message payloads for every (0x1B) reply in
    the expanded buffers. When stats is a dict, every
    walker count is recorded there so silent truncation
    in the submessage walk is pinned, not hidden."""
    if stats is None:
        stats = {}
    for key in ("buffers", "empty", "non_m", "frames",
                "p_frames", "submessages", "bad_submessages",
                "residual_payloads", "residual_bytes",
                "examine"):
        stats.setdefault(key, 0)
    replies = []
    for buf in buffers:
        stats["buffers"] += 1
        if not buf:
            stats["empty"] += 1
            continue
        if buf[0] != 0x4D:
            stats["non_m"] += 1
            continue
        for ftype, payload in walk_frames(buf):
            stats["frames"] += 1
            if ftype in (0x0A, 0x4A) and payload[:1] == b"P":
                stats["p_frames"] += 1
                pos = 0
                while pos + 7 <= len(payload):
                    mlen = int.from_bytes(
                        payload[pos + 3:pos + 7], "little")
                    if mlen < 6 or pos + 1 + mlen > len(payload):
                        stats["bad_submessages"] += 1
                        break
                    stats["submessages"] += 1
                    msg = payload[pos:pos + 1 + mlen]
                    if len(msg) >= 3 and msg[1] == 0x1B:
                        stats["examine"] += 1
                        replies.append(msg)
                    pos += 1 + mlen
                if pos != len(payload):
                    stats["residual_payloads"] += 1
                    stats["residual_bytes"] += len(payload) - pos
    return replies


def exo(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def make_body(oid=0x11223344, description=b"desc",
              first=b"Ada", last=b"Lovelace", marker=0xFFFE,
              portrait=b"po_ada", tail=bytes(range(12)),
              extra=b""):
    field = portrait.ljust(16, b"\x00")[:16] \
        if len(portrait) <= 16 else portrait
    return (struct.pack("<I", oid) + exo(description)
            + exo(first) + exo(last)
            + struct.pack("<H", marker) + field + tail + extra)


def make_payload(minor, body, major=0x1B, direction=0x50,
                 declared=None):
    if declared is None:
        declared = 6 + len(body)
    return (bytes([direction, major, minor])
            + struct.pack("<I", declared) + body)


def tail_fields(raw):
    return {"u8_0": raw[0], "u8_1": raw[1],
            "f32": struct.unpack("<f", raw[2:6])[0],
            "u16_0": struct.unpack("<H", raw[6:8])[0],
            "u16_1": struct.unpack("<H", raw[8:10])[0],
            "u16_2": struct.unpack("<H", raw[10:12])[0]}


def test_golden():
    with open(FIXTURE) as f:
        lines = f.read().splitlines()
    # Fixture shape pinned exactly: no silent line loss.
    check_eq(len(lines), 129, "fixture line count")
    check_eq(sum(1 for ln in lines if not ln.strip()), 0,
             "fixture blank lines")
    check_eq([ln for ln in lines if ln.startswith("#")],
             ["# Captured 2026-12-07 (lane 2): every "
              "recv_plaintext buffer of a",
              "# playbot2 spike connection, login through "
              "three self examines.",
              "# One decrypted buffer per line, hex. See "
              "INTERACT.md pass 9."],
             "fixture comment lines")
    buffers = [bytes.fromhex(ln.strip()) for ln in lines
               if ln.strip() and not ln.startswith("#")]
    check_eq(len(buffers), 126, "fixture buffer count")
    check_eq(sum(1 for b in buffers if b[:1] == b"M"), 124,
             "fixture M buffers")
    check_eq(sum(1 for b in buffers if b[:1] == b"B"), 2,
             "fixture B buffers")
    sess = NWNSession("127.0.0.1", 51220)
    try:
        out = [sess._expand_compressed(b) for b in buffers]
    finally:
        sess.close()
    # Expansion effect pinned: which buffers changed, and
    # the four that expand to empty fragments.
    check_eq([i for i in range(len(buffers))
              if buffers[i] != out[i]],
             [78, 79, 80, 81, 85, 86, 87, 89, 90, 91, 92, 94,
              101, 103, 104, 105, 106, 107, 108, 112, 117, 122],
             "expanded buffer indices")
    check_eq([i for i, b in enumerate(out) if not b],
             [78, 79, 80, 85], "empty expanded buffers")
    check_eq(sum(len(b) for b in buffers), 12116,
             "fixture total bytes")
    check_eq(sum(len(b) for b in out), 29294,
             "expanded total bytes")
    stats = {}
    replies = examine_payloads(out, stats)
    check_eq(stats,
             {"buffers": 126, "empty": 4, "non_m": 2,
              "frames": 148, "p_frames": 58,
              "submessages": 56, "bad_submessages": 8,
              "residual_payloads": 19, "residual_bytes": 258,
              "examine": 3},
             "walker stats")
    check_eq(len(replies), 3, "golden reply count")
    for idx, reply in enumerate(replies):
        check_eq(len(reply), 355, "golden reply len %d" % idx)
        check_eq(reply[:7].hex(), "501b0362010000",
                 "golden reply header %d" % idx)
        check_eq(hashlib.sha256(reply).hexdigest(),
                 GOLDEN_SHA256, "golden reply sha %d" % idx)
        # Exact parsed dict for every reply, not just the
        # first: extra keys, extra/reordered strings, or a
        # drifted panel field all fail here.
        check_eq(parse_examine_reply(reply), {
            "minor": 0x03, "kind": "creature",
            "raw": reply[7:].hex(),
            "target_oid": 0xFFFFFFB2,
            "strings": [(4, DESCRIPTION),
                        (289, "Eltharion"),
                        (302, "Moonwatcher")],
            "strings_heuristic": True,
            "panel": GOLDEN_PANEL,
        }, "golden parsed dict %d" % idx)
        check_eq(parse_examine_creature_panel(reply[7:]),
                 GOLDEN_PANEL, "golden panel dict %d" % idx)
    print("test_examine_panel golden: PASS "
          "(3 identical self-examine panels)")


def test_distinct_body():
    # A second, distinct (synthetic, non-self) body varying
    # every field: oid, description, both names, marker,
    # portrait, tail primitives and trailing byte.
    tail = b"\x07\x09" + struct.pack("<f", -2.5) \
        + struct.pack("<HHH", 300, 4000, 65535)
    body = make_body(oid=0x01020304,
                     description="A non-self body.".encode(),
                     first=b"Grace", last=b"Hopper",
                     marker=0xFFFF, portrait=b"po_grace9",
                     tail=tail, extra=b"\x5a")
    want_panel = {
        "target_oid": 0x01020304,
        "description": "A non-self body.",
        "first_name": "Grace", "last_name": "Hopper",
        "name": "Grace Hopper", "marker": 0xFFFF,
        "portrait": "po_grace9", "tail_hex": tail.hex(),
        "tail_fields": {"u8_0": 7, "u8_1": 9, "f32": -2.5,
                        "u16_0": 300, "u16_1": 4000,
                        "u16_2": 65535},
        "trailing": 0x5A,
    }
    check_eq(parse_examine_creature_panel(body), want_panel,
             "distinct body panel")
    check_eq(parse_examine_reply(make_payload(0x03, body)), {
        "minor": 0x03, "kind": "creature", "raw": body.hex(),
        "target_oid": 0x01020304,
        "strings": [(4, "A non-self body."),
                    (24, "Grace"), (33, "Hopper")],
        "strings_heuristic": True, "panel": want_panel,
    }, "distinct body reply")

    # Empty description/names/portrait, empty tail.
    check_eq(parse_examine_creature_panel(make_body(
        description=b"", first=b"", last=b"", portrait=b"",
        tail=b"")), {
        "target_oid": 0x11223344, "description": "",
        "first_name": "", "last_name": "", "name": "",
        "marker": 0xFFFE, "portrait": "", "tail_hex": "",
        "tail_incomplete": True,
    }, "empty fields panel")
    # Name joining: one-sided names carry no stray space.
    for first, last, want in [(b"Ada", b"", "Ada"),
                              (b"", b"Lovelace", "Lovelace"),
                              (b"Ada", b"Lovelace",
                               "Ada Lovelace")]:
        panel = parse_examine_creature_panel(
            make_body(first=first, last=last))
        check_eq(panel["name"], want,
                 "name join %r %r" % (first, last))
    # Non-ASCII UTF-8 description and name, roster marker.
    panel = parse_examine_creature_panel(make_body(
        description="café — naïve".encode("utf-8"),
        first="Zoë".encode("utf-8"), last=b"",
        marker=0xFFFF, portrait=b"po_x9_"))
    check_eq((panel["description"], panel["first_name"],
              panel["name"], panel["marker"],
              panel["portrait"]),
             ("café — naïve", "Zoë", "Zoë", 0xFFFF, "po_x9_"),
             "non-ascii panel")
    # Long descriptions: 600 and the 4096 cap pass, 4097
    # refuses even when the bytes are present.
    for size in (600, 4096):
        panel = parse_examine_creature_panel(
            make_body(description=b"x" * size))
        check_eq(panel["description"], "x" * size,
                 "long description %d" % size)
    check_eq(parse_examine_creature_panel(
        make_body(description=b"x" * 4097)), None,
        "description over cap refused")
    # Portrait lengths 1, 15 and a full 16 with no NUL.
    for portrait in (b"a", b"abcdefghijklmno",
                     b"abcdefghijklmnop"):
        panel = parse_examine_creature_panel(
            make_body(portrait=portrait))
        check_eq(panel["portrait"], portrait.decode(),
                 "portrait length %d" % len(portrait))
    print("test_examine_panel distinct: PASS")


def test_walker():
    def frame(ftype, payload, declared=None):
        head = bytearray(12)
        head[0] = 0x4D
        head[7] = ftype
        ln = len(payload) if declared is None else declared
        head[10:12] = ln.to_bytes(2, "big")
        return bytes(head) + payload

    check_eq(list(walk_frames(b"")), [], "walker empty")
    check_eq(list(walk_frames(frame(0x0A, b"abc")
                              + frame(0x10, b""))),
             [(0x0A, b"abc"), (0x10, b"")], "walker two frames")
    # 0x0F/0x08 with zero length field consume the rest.
    for ftype in (0x0F, 0x08):
        check_eq(list(walk_frames(frame(ftype, b"rest",
                                        declared=0))),
                 [(ftype, b"rest")],
                 "walker consume-rest %#x" % ftype)
    # Truncation is loud, never a silent short walk.
    for label, buf in [
            ("short header", b"\x4d\x00\x00"),
            ("trailing fragment", frame(0x0A, b"abc") + b"xy"),
            ("overrun", frame(0x0A, b"abc", declared=99)),
            ("overrun empty", frame(0x0A, b"", declared=1))]:
        try:
            list(walk_frames(buf))
        except ValueError:
            check(True, "walker loud: " + label)
        else:
            check(False, "walker loud: " + label)
    # Submessage stats on synthetic buffers: bad lengths and
    # residuals are counted, examine replies still surface.
    good = make_payload(0x03, make_body())
    pbuf = frame(0x0A, good + b"\x01\x02")
    stats = {}
    check_eq(examine_payloads([pbuf, b"", b"Bxyz"], stats),
             [good], "synthetic examine payloads")
    check_eq(stats, {"buffers": 3, "empty": 1, "non_m": 1,
                     "frames": 1, "p_frames": 1,
                     "submessages": 1, "bad_submessages": 0,
                     "residual_payloads": 1,
                     "residual_bytes": 2, "examine": 1},
             "synthetic walker stats")
    print("test_examine_panel walker: PASS")


def test_robustness():
    body = make_body(extra=b"\x86")
    # Header refusals: direction, major, declared length,
    # short payloads and short bodies, each exact.
    for label, payload in [
            ("wrong direction",
             make_payload(0x03, body, direction=0x70)),
            ("wrong major",
             make_payload(0x03, body, major=0x1A)),
            ("wrong major ff",
             make_payload(0x03, body, major=0xFF)),
            ("declared short",
             make_payload(0x03, body, declared=5)),
            ("declared long",
             make_payload(0x03, body, declared=999)),
            ("declared zero",
             make_payload(0x03, body, declared=0)),
            ("empty payload", b""),
            ("one byte", b"P"),
            ("six bytes", b"P\x1b\x03\x06\x00\x00"),
            ("body 0", make_payload(0x03, b"")),
            ("body 1", make_payload(0x03, b"\x01")),
            ("body 3", make_payload(0x03, b"\x01\x02\x03"))]:
        check_eq(parse_examine_reply(payload), None,
                 "header refusal: " + label)
    # A 4-byte body parses the fallback dict exactly, with
    # the exact refusal string.
    check_eq(parse_examine_reply(
        make_payload(0x03, b"abcd")), {
        "minor": 0x03, "kind": "creature", "raw": "61626364",
        "target_oid": 0x64636261, "strings": [],
        "strings_heuristic": True, "panel": None,
        "panel_refused": "creature panel body refused",
    }, "four byte body reply")
    # Truncated creature body: exact fallback dict, exact
    # refusal reason, fallback strings asserted.
    tbody = (struct.pack("<I", 0xFFFFFFB2) + exo(b"desc")
             + exo(b"Eltharion"))
    check_eq(parse_examine_reply(make_payload(0x03, tbody)), {
        "minor": 0x03, "kind": "creature", "raw": tbody.hex(),
        "target_oid": 0xFFFFFFB2,
        "strings": [(4, "desc"), (12, "Eltharion")],
        "strings_heuristic": True, "panel": None,
        "panel_refused": "creature panel body refused",
    }, "truncated creature reply")

    # Truncation boundary walk: every cut of a complete
    # 62-byte body. Below the portrait field end (49) the
    # panel refuses; 49..60 keeps the partial tail flagged
    # incomplete; 61 completes the tail; 62 adds trailing.
    full = make_body(extra=b"\x86")
    check_eq(len(full), 62, "synthetic body length")
    for cut in range(len(full) + 1):
        panel = parse_examine_creature_panel(full[:cut])
        if cut < 49:
            check_eq(panel, None, "cut %d refused" % cut)
        elif cut < 61:
            check_eq(panel, {
                "target_oid": 0x11223344,
                "description": "desc", "first_name": "Ada",
                "last_name": "Lovelace",
                "name": "Ada Lovelace", "marker": 0xFFFE,
                "portrait": "po_ada",
                "tail_hex": bytes(range(cut - 49)).hex(),
                "tail_incomplete": True,
            }, "cut %d incomplete tail" % cut)
        elif cut == 61:
            check_eq(panel, {
                "target_oid": 0x11223344,
                "description": "desc", "first_name": "Ada",
                "last_name": "Lovelace",
                "name": "Ada Lovelace", "marker": 0xFFFE,
                "portrait": "po_ada",
                "tail_hex": bytes(range(12)).hex(),
                "tail_fields": tail_fields(bytes(range(12))),
            }, "cut 61 complete tail")
        else:
            check_eq(panel["trailing"], 0x86, "cut 62 trailing")
            check_eq(sorted(panel),
                     ["description", "first_name", "last_name",
                      "marker", "name", "portrait",
                      "tail_fields", "tail_hex", "target_oid",
                      "trailing"],
                     "cut 62 exact keys")

    # Lying length fields per string slot, invalid UTF-8
    # and control characters refuse; tab/CR/LF pass.
    oid = struct.pack("<I", 7)
    for label, bad in [
            ("description overrun",
             oid + struct.pack("<I", 100) + b"short"),
            ("first overrun",
             oid + exo(b"d") + struct.pack("<I", 100) + b"Ada"),
            ("last overrun",
             oid + exo(b"d") + exo(b"A")
             + struct.pack("<I", 100) + b"L"),
            ("description huge length",
             oid + struct.pack("<I", 0xFFFFFFFF) + b"x"),
            ("description invalid utf8",
             make_body(description=b"\xff\xfe")),
            ("first invalid utf8", make_body(first=b"\xc3")),
            ("last invalid utf8", make_body(last=b"\x80")),
            ("description control",
             make_body(description=b"a\x01b")),
            ("first control", make_body(first=b"A\x00da")),
            ("last control", make_body(last=b"L\x1f"))]:
        check_eq(parse_examine_creature_panel(bad), None,
                 "string refusal: " + label)
    panel = parse_examine_creature_panel(
        make_body(description=b"a\tb\nc\r"))
    check_eq(panel["description"], "a\tb\nc\r",
             "tab cr lf description")

    # Marker matrix: only the two known values parse.
    for marker in (0x0000, 0x0001, 0x1234, 0xFFFD, 0xFF00):
        check_eq(parse_examine_creature_panel(
            make_body(marker=marker)), None,
            "marker refused %#x" % marker)
    for marker in (0xFFFE, 0xFFFF):
        check_eq(parse_examine_creature_panel(
            make_body(marker=marker))["marker"], marker,
            "marker accepted %#x" % marker)

    # Portrait matrix: resref charset and NUL padding exact.
    for label, portrait in [
            ("upper", b"Po_ada"), ("dash", b"po-ada"),
            ("dot", b"po.ada"), ("space", b"po ada"),
            ("garbage after nul", b"po\x00junkjunkjunk"),
            ("non ascii", b"po_\xff")]:
        check_eq(parse_examine_creature_panel(
            make_body(portrait=portrait)), None,
            "portrait refusal: " + label)

    # Tail-length ladder 0..15 plus the extra_hex cap.
    for size in range(16):
        tail = bytes(range(1, size + 1))
        panel = parse_examine_creature_panel(
            make_body(tail=tail))
        if size < 12:
            check_eq((panel["tail_hex"],
                      panel.get("tail_incomplete"),
                      "tail_fields" in panel,
                      "trailing" in panel),
                     (tail.hex(), True, False, False),
                     "tail ladder %d" % size)
        elif size == 12:
            check_eq((panel["tail_hex"],
                      panel["tail_fields"],
                      "trailing" in panel,
                      "extra_hex" in panel),
                     (tail.hex(), tail_fields(tail),
                      False, False), "tail ladder 12")
        elif size == 13:
            check_eq(panel["trailing"], 13, "tail ladder 13")
        else:
            check_eq(panel["extra_hex"], tail[12:].hex(),
                     "tail ladder %d extra" % size)
            check("trailing" not in panel,
                  "tail ladder %d no trailing" % size)
    for size, capped in [(64, False), (65, True), (70, True)]:
        extra = bytes(range(size))
        panel = parse_examine_creature_panel(
            make_body(extra=extra))
        check_eq(panel["extra_hex"], extra[:64].hex(),
                 "extra cap %d" % size)
        check_eq(panel.get("extra_truncated"), True if capped
                 else None, "extra truncated %d" % size)
        check_eq(panel.get("extra_len"),
                 size if capped else None,
                 "extra len %d" % size)
    # Non-finite tail f32 refuses.
    for label, value in [("nan", float("nan")),
                         ("inf", float("inf")),
                         ("-inf", float("-inf"))]:
        tail = b"\x01\x01" + struct.pack("<f", value) \
            + bytes(6)
        check_eq(parse_examine_creature_panel(
            make_body(tail=tail)), None,
            "tail f32 refusal: " + label)

    # Bytes-like contract for both parsers.
    for label, value in [("none", None), ("str", "x"),
                         ("int", 7), ("list", [])]:
        check_eq(parse_examine_creature_panel(value), None,
                 "panel type refusal: " + label)
        check_eq(parse_examine_reply(value), None,
                 "reply type refusal: " + label)
    for label, wrap in [("bytearray", bytearray),
                        ("memoryview", memoryview)]:
        check_eq(parse_examine_creature_panel(wrap(body)),
                 parse_examine_creature_panel(body),
                 "panel bytes-like: " + label)
        check_eq(parse_examine_reply(
            wrap(make_payload(0x03, body))),
            parse_examine_reply(make_payload(0x03, body)),
            "reply bytes-like: " + label)

    # Raw cap: a body over 1024 bytes caps raw exactly and
    # says so, strings and panel stay complete.
    big = make_body(description=b"x" * 2000)
    reply = parse_examine_reply(make_payload(0x03, big))
    check_eq(sorted(reply),
             ["kind", "minor", "panel", "raw", "raw_len",
              "raw_truncated", "strings", "strings_heuristic",
              "target_oid"], "big reply exact keys")
    check_eq((len(reply["raw"]), reply["raw_len"],
              reply["raw_truncated"]),
             (2048, len(big), True), "big reply raw cap")
    check_eq(reply["strings"][0], (4, "x" * 2000),
             "big reply description string")
    print("test_examine_panel robustness: PASS")


def test_minors():
    # Minor matrix over the whole byte: only 0x02..0x06
    # parse, each with its exact kind and panel behaviour
    # on the same placeable-shaped body.
    pname = b"The Real Heroes' Stone"
    pbody = (struct.pack("<I", 0x11223344) + b"\x01"
             + exo(pname))
    kinds = {0x02: "item", 0x03: "creature",
             0x04: "placeable", 0x05: "trap", 0x06: "door"}
    for minor in range(256):
        reply = parse_examine_reply(make_payload(minor, pbody))
        if minor not in kinds:
            check_eq(reply, None, "minor refused %#x" % minor)
            continue
        check_eq((reply["minor"], reply["kind"],
                  reply["target_oid"], reply["strings"],
                  reply["strings_heuristic"], reply["raw"]),
                 (minor, kinds[minor], 0x11223344,
                  [(5, "The Real Heroes' Stone")], True,
                  pbody.hex()),
                 "minor fields %#x" % minor)
        if minor == 0x02:
            check_eq(reply["panel"], {
                "target_oid": 0x11223344,
                "strings": [{"offset": 5,
                             "text": "The Real Heroes' Stone"}],
                "strings_heuristic": True,
                "identified_state": "undecoded",
                "body_len": len(pbody),
            }, "item panel exact")
            check("panel_refused" not in reply,
                  "item panel not refused")
        elif minor == 0x03:
            check_eq((reply["panel"], reply["panel_refused"]),
                     (None, "creature panel body refused"),
                     "creature minor on placeable body")
        else:
            # Placeable/trap/door: no panel key at all, and
            # oid + strings preserved exactly (asserted
            # above for every minor).
            check("panel" not in reply,
                  "minor %#x mints no panel" % minor)
            check("panel_refused" not in reply,
                  "minor %#x no refusal key" % minor)
    # Item panel refusal is exact too.
    check_eq(parse_examine_reply(
        make_payload(0x02, b"abcd")), {
        "minor": 0x02, "kind": "item", "raw": "61626364",
        "target_oid": 0x64636261, "strings": [],
        "strings_heuristic": True, "panel": None,
        "panel_refused": "item panel body refused",
    }, "item refusal exact")
    print("test_examine_panel minors: PASS")


def main():
    # AST self-check: no bare assert verdicts anywhere, so
    # python3 -O evaluates the same checks.
    with open(os.path.realpath(__file__)) as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(bare, [], "no bare assert nodes")
    test_golden()
    test_distinct_body()
    test_walker()
    test_robustness()
    test_minors()
    check(math.isfinite(CHECKS[0]), "counter finite")
    check(CHECKS[0] > 400, "check count floor")
    print("test_examine_panel: PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
