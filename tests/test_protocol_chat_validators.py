#!/usr/bin/env python3
"""Protocol chat/party/quickchat builder+parser validators
(#315): tell player_id must not mask to another recipient,
generic minor builders must not fire unnamed verbs, chat
text builders refuse empty/control/oversize/non-str, the
chat parser validates its header length and normalizes
speaker_id like the bark parser, tail parsing flags decode
loss / unvalidated trailing bytes / non-finite positions,
quickchat builder enforces the sourced 0..48 bound, and
character select refuses a truncating resref.

Run: python3 tests/test_protocol_chat_validators.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_character_select, build_chat_shout, build_chat_tell,
    build_cheat_runscript, build_dm_chat, build_dm_setvar_int,
    build_dm_targeted, build_message, build_party_action,
    build_party_chat, build_player_chat, build_player_quickchat,
    parse_chat_message, parse_quickchat_bark)


def raises(fn, *a):
    try:
        fn(*a)
    except ValueError:
        return True
    return False


def msg(minor, body, length=None):
    if length is None:
        length = 2 + 4 + len(body)
    return (b"P" + bytes([0x09, minor])
            + struct.pack("<I", length) + body)


def exo_raw(b):
    return struct.pack("<I", len(b)) + b


def exo(text):
    return exo_raw(text.encode())


def loc(subs):
    body = b""
    for lang, text in subs:
        b = text if isinstance(text, bytes) else text.encode()
        body += struct.pack("<II", lang, len(b)) + b
    total = 8 + len(body)
    return struct.pack("<III", total, 0xFFFFFFFF,
                       len(subs)) + body


def main():
    # 1. Tell player_id: no masking to another recipient.
    for bad in (2 ** 32, -1, True, "3", 1.5, None):
        assert raises(build_chat_tell, bad, "hi"), bad
    assert build_chat_tell(0, "hi")
    assert build_chat_tell(0xFFFFFFFF, "hi")

    # 2. Generic minor builders: named verbs only.
    for bad in (0x00, 0x23, 0x86, True, "32", 256):
        assert raises(build_dm_targeted, bad, 0), bad
    for ok in (0x20, 0x21, 0x22, 0x28):
        assert build_dm_targeted(ok, 0x7FFFF002)
    for bad in (0, 1, 10, 12, 13, True, "9", 256):
        assert raises(build_party_action, bad, 0), bad
    # Party-list pins oid 0; targeted party verbs name a
    # real object (#337).
    assert build_party_action(2, 0)
    for ok in (7, 8, 9, 11):
        assert build_party_action(ok, 0x7FFFF002)
    # build_message major/minor/body already validated (#304);
    # pin it here so the slice stays closed.
    assert raises(build_message, True, 1, b"")
    assert raises(build_message, 9, True, b"")
    assert raises(build_message, 9, 1, "text")

    # 3. Chat text builders: one validator everywhere.
    builders = [build_dm_chat, build_player_chat,
                build_chat_shout, build_party_chat]
    for fn in builders:
        for bad in ("", "a\x00b", "a\x01b", "a\x7fb",
                    b"bytes", None, ["x"], 123,
                    "x" * 16385):
            assert raises(fn, bad), (fn.__name__, bad)
        assert fn("hello")
        assert fn("x" * 16384)
    assert raises(build_chat_tell, 1, "")
    assert raises(build_chat_tell, 1, "a\x00b")
    assert raises(build_cheat_runscript, "")
    assert raises(build_cheat_runscript, "a\x00b")
    assert raises(build_cheat_runscript, None)
    assert build_cheat_runscript("rgx_script", 0)
    assert raises(build_dm_setvar_int, 0, "", 1)
    assert raises(build_dm_setvar_int, 0, "N\x00", 1)
    assert raises(build_dm_setvar_int, 0, None, 1)
    for bad in (2 ** 31, -2 ** 31 - 1, True, "1", 1.5):
        assert raises(build_dm_setvar_int, 0, "N", bad), bad
    assert build_dm_setvar_int(0, "N", -2 ** 31)
    assert build_dm_setvar_int(0, "N", 2 ** 31 - 1)

    # 4. Header length validated; speaker normalized.
    body = struct.pack("<I", 0xFFFFFFFB) + exo("hello")
    e = parse_chat_message(msg(0x01, body))
    assert e["speaker_id"] == 0x7FFFFFFB, e
    assert e["wire_oid"] == 0xFFFFFFFB, e
    assert e["decode_lossy"] is False, e
    assert parse_chat_message(
        msg(0x01, body, length=999)) is None
    assert parse_chat_message(
        msg(0x01, body, length=6)) is None
    # Chat and bark agree on speaker for the same wire oid.
    bark = parse_quickchat_bark(
        struct.pack("<IH", 0xFFFFFFFB, 34) + b"\x61")
    assert bark["speaker_id"] == e["speaker_id"], bark
    # Server tell gets tail accounting.
    e = parse_chat_message(msg(0x05, exo("server says")))
    assert e["tail_ok"] is True, e
    e = parse_chat_message(msg(0x05, exo("server says")
                               + b"\x00"))
    assert e["tail_ok"] is True, e
    e = parse_chat_message(msg(0x05, exo("server says")
                               + b"\x07\x08"))
    assert e["tail_ok"] is False, e

    # 5. Tail/name honesty.
    # Invalid UTF-8 text is flagged, not silently replaced.
    body = struct.pack("<I", 0x7FFFFFFB) + exo_raw(b"bad \xff")
    e = parse_chat_message(msg(0x01, body))
    assert e["decode_lossy"] is True, e
    # Live-form tail: observed trailing bytes validate,
    # anything else is reported unvalidated, names kept.
    def full_tail(trailing, pos=(1.0, 2.0, 3.0),
                  name=b"First", name2=b"Last"):
        b = struct.pack("<I", 0xFFFFFFFB) + exo("hi")
        b += struct.pack("<fff", *pos)
        b += exo_raw(name) + exo_raw(name2) + trailing
        return msg(0x02, b)
    e = parse_chat_message(full_tail(b"\xd1"))
    assert e["tail_ok"] is True, e
    assert e["speaker_name"] == "First", e
    e = parse_chat_message(full_tail(b"\x00"))
    assert e["tail_ok"] is False, e
    assert e["trailing_byte_unvalidated"] is True, e
    assert e["speaker_name"] == "First", e
    # Non-finite position: tail does not validate.
    e = parse_chat_message(full_tail(
        b"\xd1", pos=(math.nan, 0.0, 0.0)))
    assert e["tail_ok"] is False, e
    e = parse_chat_message(full_tail(
        b"\xd1", pos=(math.inf, 0.0, 0.0)))
    assert e["tail_ok"] is False, e
    # Lossy name bytes flagged through the tail.
    e = parse_chat_message(full_tail(b"\xd1", name=b"F\xff"))
    assert e["decode_lossy"] is True, e
    # Fallback LocString form: language-0 substring wins
    # regardless of order; multi-language without lang 0
    # does not validate; count=0 is empty, not missing.
    def loc_tail(name_loc, name2_loc):
        b = struct.pack("<I", 0xFFFFFFFB) + exo("hi")
        b += struct.pack("<fff", 1.0, 2.0, 3.0)
        b += b"\x01" + name_loc + name2_loc + b"\x00"
        b += exo("")
        return msg(0x02, b)
    e = parse_chat_message(loc_tail(
        loc([(2, "Zwei"), (0, "First")]), loc([(0, "Last")])))
    assert e["tail_ok"] is True, e
    assert e["speaker_name"] == "First", e
    e = parse_chat_message(loc_tail(
        loc([(2, "Zwei"), (1, "Uno")]), loc([(0, "Last")])))
    assert e["tail_ok"] is False, e
    e = parse_chat_message(loc_tail(
        loc([]), loc([(0, "Last")])))
    assert e["tail_ok"] is True, e
    assert e["speaker_name"] == "", e
    assert e["speaker_name_empty"] is True, e
    # Fallback BOOL content is validated.
    b = struct.pack("<I", 0xFFFFFFFB) + exo("hi")
    b += struct.pack("<fff", 1.0, 2.0, 3.0)
    b += b"\x07" + loc([(0, "First")]) + loc([(0, "Last")])
    b += b"\x00" + exo("")
    e = parse_chat_message(msg(0x02, b))
    assert e["tail_ok"] is False, e

    # 6. Quickchat bound in the builder; flagged bark.
    assert build_player_quickchat(0)
    assert build_player_quickchat(48)
    for bad in (49, 65535, -1, True, "34"):
        assert raises(build_player_quickchat, bad), bad
    bark = parse_quickchat_bark(
        struct.pack("<IH", 0x80004DE6, 49) + b"\x61")
    assert bark is not None, bark
    assert bark["voice_id"] == 49, bark
    assert bark["out_of_table"] is True, bark
    bark = parse_quickchat_bark(
        struct.pack("<IH", 0x80004DE6, 42) + b"\x61")
    assert bark["out_of_table"] is False, bark
    assert bark["tail_byte_validated"] is True, bark
    bark = parse_quickchat_bark(
        struct.pack("<IH", 0x80004DE6, 42) + b"\x00")
    assert bark["tail_byte_validated"] is False, bark
    # Non-bark shapes still return None.
    assert parse_quickchat_bark(b"") is None
    assert parse_quickchat_bark(
        struct.pack("<IH", 0x4DE6, 42) + b"\x61") is None

    # 7. Character select: no silent resref truncation.
    assert build_character_select(0, "a" * 16)
    for bad in ("a" * 17, "", "a\x00b", None, b"resref", 123):
        assert raises(build_character_select, 0, bad), bad
    assert raises(build_character_select, True, "resref")
    assert raises(build_character_select, 256, "resref")

    print("test_protocol_chat_validators: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
