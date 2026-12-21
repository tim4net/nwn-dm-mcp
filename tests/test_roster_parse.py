#!/usr/bin/env python3
"""Roster parse test: parse_play_module_character against two
(31, 03) messages captured live on the test server
(2026-12-02) - the DM character and the ELC-legal player
fixture - plus the request constant and garbage rejection.

Also pins the #319 validation surface in this file (the
roster-parse home): every documented constant gets a
mutation negative, both fixtures get a full prefix-
truncation sweep, and the result shape/types, class_id
boundaries, name-join and input-type edges, fixture
length/checksum pins, module identity, and the
request-vs-response distinction are all witnessed.

The verdict is an explicit failure counter, not bare
asserts, so `python3 -O` cannot strip the checks and
still print PASS (#473).

Run: python3 tests/test_roster_parse.py
"""
import hashlib
import os
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import protocol  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    PLAY_MODULE_LIST_REQUEST, parse_play_module_character)

# Captured on the spike, byte for byte (headers included).
MERRICK = bytes.fromhex(
    "50310339000000"
    "fcffff7f070000004d65727269636b0a00000064752050656c61646573"
    "ffff706f5f68755f6d5f31345f0000000000010701d1")
LEGAL1 = bytes.fromhex(
    "5031032e000000"
    "fbffff7f060000004c6567616c3100000000"
    "ffff706f5f73686b697473756e6539745f00010301d1")

FAILURES = []


def check(label, cond):
    if not cond:
        FAILURES.append(label)
        print("FAIL: %s" % label)


def exo(raw):
    if isinstance(raw, str):
        raw = raw.encode("utf-8")
    return struct.pack("<I", len(raw)) + raw


def portrait_field(raw):
    if isinstance(raw, str):
        raw = raw.encode("ascii")
    return raw + b"\x00" * (16 - len(raw))


def build(oid=0x7FFFFFFC, first="Merrick", last="du Pelades",
          opaque=b"\xff\xff", portrait="po_hu_m_14_",
          tail=bytes([0x01, 0x07, 0x01, 0xD1]),
          direction=0x50, major=0x31, minor=0x03,
          declared=None, trailing=b""):
    """Hand-built (31, 03) message. Anchored byte-for-byte
    against both captured fixtures in main() before any
    mutation case relies on it."""
    if isinstance(portrait, str) or len(portrait) != 16:
        portrait = portrait_field(portrait)
    body = (struct.pack("<I", oid) + exo(first) + exo(last)
            + opaque + portrait + tail + trailing)
    if declared is None:
        declared = 6 + len(body)
    return (bytes([direction, major, minor])
            + struct.pack("<I", declared) + body)


def rejects(label, payload):
    check(label, parse_play_module_character(payload) is None)


def parses(label, payload):
    entry = parse_play_module_character(payload)
    check(label, entry is not None)
    return entry


def main():
    # Module identity: the imported protocol module is the
    # one in this repo src tree, not a stray install.
    check("protocol module identity",
          os.path.realpath(protocol.__file__) == os.path.realpath(
              os.path.join(ROOT, "src", "nwn_dm_mcp",
                           "protocol.py")))

    # Fixture provenance pins: length, declared length and
    # checksum tie each blob to the 2026-12-02 capture.
    for label, blob, length, sha in (
            ("MERRICK", MERRICK, 58,
             "516540a7218974cffc76db7667fa14a"
             "1687a0c30fdb50314b72d4a1d41fc9133"),
            ("LEGAL1", LEGAL1, 47,
             "2264c7f7c7cfad7b0939c9d54ca28cd0"
             "a79b216832f26d1aa8f8712519475f9a")):
        check(label + " fixture length", len(blob) == length)
        check(label + " fixture sha256",
              hashlib.sha256(blob).hexdigest() == sha)
        check(label + " declared length matches blob",
              int.from_bytes(blob[3:7], "little") == len(blob) - 1)

    # Builder anchors: hand-built defaults reproduce both
    # captures byte for byte.
    check("builder reproduces MERRICK", build() == MERRICK)
    check("builder reproduces LEGAL1", build(
        oid=0x7FFFFFFB, first="Legal1", last="",
        portrait="po_shkitsune9t_",
        tail=bytes([0x01, 0x03, 0x01, 0xD1])) == LEGAL1)

    # Request constant, and request-vs-response distinction:
    # the request bytes must not parse as a roster entry.
    check("request constant",
          PLAY_MODULE_LIST_REQUEST == b"p\x31\x01")
    rejects("request bytes do not parse as response",
            PLAY_MODULE_LIST_REQUEST)
    check("request distinct from response header",
          PLAY_MODULE_LIST_REQUEST[:3] != MERRICK[:3])

    # Golden parses, exact shape and types.
    expected_keys = {"object_id", "first_name", "last_name",
                     "name", "portrait", "class_id"}
    for label, blob, want in (
            ("Merrick", MERRICK, {
                "object_id": 0x7FFFFFFC, "first_name": "Merrick",
                "last_name": "du Pelades",
                "name": "Merrick du Pelades",
                "portrait": "po_hu_m_14_", "class_id": 7}),
            ("Legal1", LEGAL1, {
                "object_id": 0x7FFFFFFB, "first_name": "Legal1",
                "last_name": "", "name": "Legal1",
                "portrait": "po_shkitsune9t_", "class_id": 3})):
        entry = parses(label + " sample parses", blob)
        if entry is None:
            continue
        check(label + " exact dict", entry == want)
        check(label + " exact key set",
              set(entry) == expected_keys)
        check(label + " types",
              type(entry["object_id"]) is int
              and type(entry["class_id"]) is int
              and type(entry["first_name"]) is str
              and type(entry["last_name"]) is str
              and type(entry["name"]) is str
              and type(entry["portrait"]) is str)

    # Full prefix-truncation sweep on both fixtures: every
    # proper prefix is rejected, inside every field.
    for label, blob in (("MERRICK", MERRICK), ("LEGAL1", LEGAL1)):
        for cut in range(len(blob)):
            if parse_play_module_character(blob[:cut]) is not None:
                check("%s prefix %d rejected" % (label, cut), False)

    # Header / framing negatives.
    rejects("empty input", b"")
    rejects("header only", b"P\x31\x03")
    rejects("wrong direction byte", build(direction=0x70))
    rejects("wrong major", build(major=0x11, minor=0x02))
    rejects("wrong minor", build(minor=0x02))
    rejects("declared length one short",
            build(declared=len(MERRICK) - 2))
    rejects("declared length one long",
            build(declared=len(MERRICK)))
    rejects("declared length zero", build(declared=0))
    rejects("trailing byte, stale declared length",
            MERRICK + b"\x00")
    rejects("trailing byte, corrected declared length",
            build(trailing=b"\x00"))
    rejects("trailing roster-shaped bytes",
            build(trailing=MERRICK))

    # Object-id range: edges parse, outside rejects.
    for oid in (1, 0x7FFFFFFF):
        entry = parses("object_id %d parses" % oid, build(oid=oid))
        if entry is not None:
            check("object_id %d value" % oid,
                  entry["object_id"] == oid)
    for oid in (0, 0x80000000, 0xFFFFFFFF):
        rejects("object_id %#x rejected" % oid, build(oid=oid))

    # Opaque u16 and fixed tail bytes: each mutated alone.
    rejects("opaque low byte mutated", build(opaque=b"\x00\xff"))
    rejects("opaque high byte mutated", build(opaque=b"\xff\x00"))
    rejects("opaque zeroed", build(opaque=b"\x00\x00"))
    for idx, bad in ((0, 0x00), (0, 0x02), (2, 0x00),
                     (2, 0x02), (3, 0x00), (3, 0xD0)):
        tail = bytearray([0x01, 0x07, 0x01, 0xD1])
        tail[idx] = bad
        rejects("tail[%d]=%#x rejected" % (idx, bad),
                build(tail=bytes(tail)))

    # class_id is an unchecked byte: boundaries parse and
    # report verbatim.
    for class_id in (0, 1, 255):
        entry = parses("class_id %d parses" % class_id, build(
            tail=bytes([0x01, class_id, 0x01, 0xD1])))
        if entry is not None:
            check("class_id %d value" % class_id,
                  entry["class_id"] == class_id)

    # Name validation: emptiness, whitespace, UTF-8, control.
    rejects("empty first name", build(first="", last="Pelades"))
    rejects("whitespace-only first name", build(first="   "))
    rejects("tab-only first name", build(first="\t"))
    rejects("invalid UTF-8 first name", build(first=b"\xff\xfe"))
    rejects("invalid UTF-8 last name", build(last=b"\xc3\x28"))
    rejects("NUL in first name", build(first=b"Mer\x00rick"))
    rejects("control in first name", build(first=b"Mer\x01rick"))
    rejects("control in last name", build(last=b"du\x7fPelades"))
    # String length cap 256: at cap parses, over cap rejects
    # even with the bytes present, in either name field.
    entry = parses("256-byte first name parses",
                   build(first="A" * 256, last=""))
    if entry is not None:
        check("256-byte first name value",
              entry["first_name"] == "A" * 256)
    rejects("257-byte first name", build(first="A" * 257))
    rejects("257-byte last name", build(last="B" * 257))

    # Name-join edges: outer strip only, inner spacing kept;
    # whitespace last name collapses to the first name alone;
    # multi-byte UTF-8 names parse verbatim.
    entry = parses("padded names parse",
                   build(first="  Merrick ", last=" du Pelades  "))
    if entry is not None:
        check("padded first kept verbatim",
              entry["first_name"] == "  Merrick ")
        check("padded join strips outer only",
              entry["name"] == "Merrick   du Pelades")
    entry = parses("whitespace last name parses",
                   build(first="Merrick", last="   "))
    if entry is not None:
        check("whitespace last join", entry["name"] == "Merrick")
    entry = parses("UTF-8 name parses",
                   build(first="Renée", last="Chêne"))
    if entry is not None:
        check("UTF-8 name value", entry["name"] == "Renée Chêne")

    # Portrait resref strictness.
    rejects("empty portrait", build(portrait=b""))
    rejects("all-NUL portrait", build(portrait=b"\x00" * 16))
    rejects("junk after portrait NUL",
            build(portrait=b"po_hu\x00junkjunkju"))
    rejects("space in portrait", build(portrait="po hu m"))
    rejects("dash in portrait", build(portrait="po-hu-m"))
    rejects("non-ASCII portrait", build(portrait=b"po_hu_\xff"))
    entry = parses("full 16-char portrait parses",
                   build(portrait="po_hu_m_14_abcde"))
    if entry is not None:
        check("full portrait value",
              entry["portrait"] == "po_hu_m_14_abcde")
    entry = parses("underscore/digit portrait parses",
                   build(portrait="_9"))
    if entry is not None:
        check("short portrait value", entry["portrait"] == "_9")

    # Input-type surface: bytearray accepted, other types
    # rejected; the returned dict is independent of later
    # mutation of a bytearray input.
    entry = parses("bytearray input parses", bytearray(MERRICK))
    if entry is not None:
        check("bytearray parse value", entry["name"]
              == "Merrick du Pelades")
    mutable = bytearray(MERRICK)
    entry = parses("mutable input parses", mutable)
    mutable[:] = b"\x00" * len(mutable)
    if entry is not None:
        check("dict independent of input mutation",
              entry["name"] == "Merrick du Pelades"
              and entry["object_id"] == 0x7FFFFFFC)
    for label, bad in (("str", MERRICK.decode("latin-1")),
                       ("None", None),
                       ("memoryview", memoryview(MERRICK)),
                       ("list", list(MERRICK)),
                       ("int", 0x31)):
        rejects(label + " input rejected", bad)

    if FAILURES:
        print("test_roster_parse: FAIL (%d): %s"
              % (len(FAILURES), ", ".join(FAILURES)))
        return 1
    print("test_roster_parse: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
