#!/usr/bin/env python3
"""Character-entry / roster residual validators (#319):
resref builders refuse truncation, empty, space, control and
non-ASCII resrefs (shared validator, both builders); the
select flag routes through _byte_field; the vault-list
parser returns None (never a partial list) on any malformed
entry, validates the 25-byte tail and its portrait marker
before appending, decodes UTF-8 names, screens resref fields
strictly (charset + all-NUL padding), checks direction and
declared length, refuses trailing garbage past the one
fragment byte the captures carry, and refuses duplicate
resrefs; the roster parser validates the opaque u16, tail
constants, PC-range object id, non-empty strict-UTF-8 name
and portrait, direction/declared length and trailing bytes.
A well-formed zero-count list still returns [] so the DM
empty-by-construction direct load and the player upload cue
keep working; a malformed list must trigger neither.
Legal forms stay byte-identical to the live captures.

Run: python3 tests/test_character_entry_319_residual.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_character_select, build_login_ifo,
    build_login_load_character, parse_character_list,
    parse_play_module_character)
from nwn_dm_mcp.session import (  # noqa: E402
    DM_LOGIN_IFO, DMSession, PlayerSession)

CAPTURE_NO_LASTNAME = bytes.fromhex(
    "501102770000000200060000006b6974746568000000006b69747465"
    "680000000000000000000011ffff706f5f73686b697473756e653974"
    "5f00010300000001060000004c6567616c31000000006c6567616c70"
    "6c61796572310000000011ffff706f5f73686b697473756e6539745f"
    "00010300000001e1")
MERRICK = bytes.fromhex(
    "50310339000000"
    "fcffff7f070000004d65727269636b0a00000064752050656c61646573"
    "ffff706f5f68755f6d5f31345f0000000000010701d1")


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


def server_msg(major, minor, body, direction=b"P"):
    return (direction + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    raw = text if isinstance(text, bytes) else text.encode()
    return struct.pack("<I", len(raw)) + raw


def entry(first, last, resref, tail=None):
    if tail is None:
        tail = (b"\x11\xff\xff"
                + b"po_hu_m_01".ljust(16, b"\x00")
                + b"\x01\x03\x00\x00\x00\x01")
    field = resref if isinstance(resref, bytes) else \
        resref.encode().ljust(16, b"\x00")
    return exo(first) + exo(last) + field + tail


def char_list(entries, trailing=b"\xe1"):
    body = struct.pack("<H", len(entries)) + b"".join(entries)
    return server_msg(0x11, 0x02, body + trailing)


def roster(oid=0x7FFFFFFC, first="Merrick", last="du Pelades",
           opaque=b"\xff\xff", portrait=b"po_hu_m_14_",
           tail=bytes([0x01, 0x07, 0x01, 0xD1]), trailing=b""):
    field = portrait if len(portrait) == 16 else \
        portrait.ljust(16, b"\x00")
    body = (struct.pack("<I", oid) + exo(first) + exo(last)
            + opaque + field + tail + trailing)
    return server_msg(0x31, 0x03, body)


def main():
    # 1/2. Builders: shared resref validator + flag gate.
    assert build_character_select(0, "a" * 16)
    assert build_login_load_character("legalplayer1")
    for bad in ("a" * 17, "", " ", "a b", "a\x00b", "a\tb",
                "caf\u00e9", "a-b", "a.b", None, b"resref", 123):
        assert raises(build_character_select, 0, bad), bad
        assert raises(build_login_load_character, bad), bad
    for bad_flag in (True, False, 256, -1, "0"):
        assert raises(build_character_select, bad_flag,
                      "resref"), bad_flag
    # Minor: DM bare IFO form is not the length-fielded form.
    assert DM_LOGIN_IFO == b"p\x02\x0f"
    assert build_login_ifo() == server_msg(
        0x02, 0x0F, b"", direction=b"p")
    assert build_login_ifo() != DM_LOGIN_IFO

    # Legal captures still parse exactly.
    assert parse_character_list(CAPTURE_NO_LASTNAME) == [
        ("kitteh", "kitteh"), ("Legal1", "legalplayer1")]
    assert parse_play_module_character(MERRICK)["name"] == \
        "Merrick du Pelades"
    assert parse_character_list(char_list([])) == []
    assert parse_character_list(char_list([], trailing=b"")) == []

    # 3. Partial list is None, never selectable survivors.
    good = entry("Kitteh", "", "kitteh")
    broken = exo("Broken") + exo("") + b"\x00" * 16 + b"\x11" * 25
    assert parse_character_list(
        char_list([good, broken])) is None
    assert parse_character_list(
        server_msg(0x11, 0x02, struct.pack("<H", 3) + good)) is None
    for garbage in (b"", b"P\x11\x03", b"P\x11\x02\x01\x00",
                    None, "P\x11\x02"):
        assert parse_character_list(garbage) is None, garbage

    # 4. Tail validated before append: truncated tail and
    # wrong portrait marker refuse the whole list.
    short_tail = entry("Kitteh", "", "kitteh", tail=b"\x11\xff\xff")
    assert parse_character_list(char_list([short_tail])) is None
    bad_marker = entry(
        "Kitteh", "", "kitteh",
        tail=b"\x00" * 25)
    assert parse_character_list(char_list([bad_marker])) is None
    bad_portrait = entry(
        "Kitteh", "", "kitteh",
        tail=b"\x11\xff\xff" + b"\x00" * 16 + b"\x00" * 6)
    assert parse_character_list(
        char_list([bad_portrait])) is None

    # 5. UTF-8 names parse and following entries survive;
    # resref field screening is strict.
    accented = entry("Ren\u00e9e", "C\u00f4t\u00e9", "renee")
    parsed = parse_character_list(char_list([accented, good]))
    assert parsed == [("Ren\u00e9e C\u00f4t\u00e9", "renee"),
                      ("Kitteh", "kitteh")], parsed
    junk_pad = b"kitteh\x00junk\x00\x00\x00\x00\x00"
    assert len(junk_pad) == 16
    assert parse_character_list(
        char_list([entry("Kitteh", "", junk_pad)])) is None
    for bad_field in (b" ".ljust(16, b"\x00"),
                      b"a b".ljust(16, b"\x00"),
                      b"caf\xc3\xa9".ljust(16, b"\x00")):
        assert parse_character_list(
            char_list([entry("Kitteh", "", bad_field)])) is None
    # Invalid UTF-8 / control / empty first name refuse.
    for bad_name in (b"\xff\xfe", b"a\x01b", "", "   "):
        assert parse_character_list(
            char_list([entry(bad_name, "", "kitteh")])) is None

    # 6. Direction, declared length, trailing garbage.
    body = struct.pack("<H", 1) + good + b"\xe1"
    assert parse_character_list(
        server_msg(0x11, 0x02, body, direction=b"p")) is None
    lied = bytearray(char_list([good]))
    lied[3] += 1
    assert parse_character_list(bytes(lied)) is None
    assert parse_character_list(
        char_list([good], trailing=b"\xe1\xe1")) is None
    assert parse_character_list(
        char_list([], trailing=b"\x00" * 8)) is None

    # Minor: duplicate resrefs (case-insensitive) refuse.
    dup = entry("Other", "", "KITTEH")
    assert parse_character_list(char_list([good, dup])) is None

    # 7. Roster witness validation.
    assert parse_play_module_character(roster()) is not None
    for bad in (
            roster(opaque=b"\x00\x00"),
            roster(tail=bytes([0x00, 0x07, 0x01, 0xD1])),
            roster(tail=bytes([0x01, 0x07, 0x00, 0xD1])),
            roster(tail=bytes([0x01, 0x07, 0x01, 0x00])),
            roster(oid=0),
            roster(oid=0x80000000),
            roster(oid=0xFFFFFFFF),
            roster(first=""),
            roster(first="   "),
            roster(first=b"\xff\xfe"),
            roster(first=b"a\x01b"),
            roster(portrait=b""),
            roster(portrait=b"po\x00junkjunkjunk"),
            roster(trailing=b"\x00"),
            server_msg(0x31, 0x03, roster()[7:],
                       direction=b"p"),
            b"", b"P\x31\x03", None):
        assert parse_play_module_character(bad) is None, bad
    lied = bytearray(roster())
    lied[3] += 1
    assert parse_play_module_character(bytes(lied)) is None
    # UTF-8 roster name still parses.
    e = parse_play_module_character(roster(first="Ren\u00e9e"))
    assert e is not None and e["first_name"] == "Ren\u00e9e", e

    # Session: malformed list triggers neither DM direct
    # load, select, nor player upload; well-formed empty
    # list still triggers DM direct load and player upload.
    class FakeDM(DMSession):
        def __init__(self):
            super().__init__()
            self.sent = []

        def _send_data(self, ftype, payload):
            self.sent.append((ftype, payload))
            return 0.0

    dm = FakeDM()
    dm._want_character = "testdm"
    dm._handle_data_payload(char_list([good, broken]))
    assert dm.sent == [] and dm.characters == [], dm.sent
    dm._handle_data_payload(char_list([]))
    assert dm.sent and dm.sent[0][1] == \
        build_login_load_character("testdm"), dm.sent

    player = PlayerSession()
    sent = []
    player._send_data = lambda f, p: sent.append(p)
    player._want_upload = b"BIC V3.2" + b"\x00" * 100
    player._handle_data_payload(char_list([good, broken]))
    assert sent == [] and not player._upload_sent, sent
    player._handle_data_payload(char_list([]))
    assert len([p for p in sent if p[1:3] == b"\x02\x13"]) == 1

    print("test_character_entry_319_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
