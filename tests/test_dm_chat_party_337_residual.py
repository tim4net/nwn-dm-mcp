#!/usr/bin/env python3
"""DM/chat/party/death residual validators (#337): sentinel
or module targets must not ship in targeted DM and party
verbs, cheat/setvar refuse OBJECT_INVALID while keeping the
module default, party-list refuses a nonzero oid, chat
speaker identity is flagged when the wire oid fails the bark
gate, chat/bark parsers return None on non-bytes instead of
raising, the live-form tail does not overclaim tail_ok on a
missing trailing byte / empty names / out-of-range position,
duplicate language-0 loc substrings and ref-only loc names
are reported distinctly, quickchat names must be str, and
chat text refuses whitespace-only / C1 / format characters.
Legal forms stay byte-identical.

Run: python3 tests/test_dm_chat_party_337_residual.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    PARTY_MINOR_ACCEPT, PARTY_MINOR_INVITE, PARTY_MINOR_LIST,
    build_cheat_runscript, build_dm_chat, build_dm_goto,
    build_dm_heal, build_dm_kill, build_dm_select,
    build_dm_setvar_int, build_dm_targeted, build_party_accept,
    build_party_action, build_party_invite, build_party_list,
    build_party_remove, build_party_transfer, build_player_chat,
    parse_chat_message, parse_quickchat_bark,
    resolve_quickchat_voice_id)

OID = 0x7FFFF002
INVALID = -1
INVALID_WIRE = 0xFFFFFFFF


def raises(fn, *a, **kw):
    try:
        fn(*a, **kw)
    except ValueError:
        return True
    return False


def msg(minor, body):
    return (b"P" + bytes([0x09, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo_raw(b):
    return struct.pack("<I", len(b)) + b


def exo(text):
    return exo_raw(text.encode())


def loc(subs, ref=0xFFFFFFFF):
    body = b""
    for lang, text in subs:
        b = text.encode()
        body += struct.pack("<II", lang, len(b)) + b
    return struct.pack("<III", 8 + len(body), ref,
                       len(subs)) + body


def chat(wire, minor=0x01):
    return parse_chat_message(
        msg(minor, struct.pack("<I", wire) + exo("hello")))


def full_tail(trailing=b"\xd1", pos=(1.0, 2.0, 3.0),
              name=b"First", name2=b"Last"):
    b = struct.pack("<I", 0xFFFFFFFB) + exo("hi")
    b += struct.pack("<fff", *pos)
    b += exo_raw(name) + exo_raw(name2) + trailing
    return parse_chat_message(msg(0x02, b))


def loc_tail(name_loc, name2_loc):
    b = struct.pack("<I", 0xFFFFFFFB) + exo("hi")
    b += struct.pack("<fff", 1.0, 2.0, 3.0)
    b += b"\x01" + name_loc + name2_loc + b"\x00" + exo("")
    return parse_chat_message(msg(0x02, b))


def main():
    # 1. Sentinel/module targets refuse in targeted verbs.
    for fn in (build_dm_heal, build_dm_kill, build_dm_goto,
               build_dm_select, build_party_invite,
               build_party_transfer, build_party_accept,
               build_party_remove):
        for bad in (0, INVALID, INVALID_WIRE):
            assert raises(fn, bad), (fn.__name__, bad)
        assert fn(OID), fn.__name__
    for minor in (0x20, 0x21, 0x22, 0x28):
        assert raises(build_dm_targeted, minor, 0), minor
        assert build_dm_targeted(minor, OID), minor
    # Accept naming the decline stored-inviter sentinel is
    # not naming the inviter.
    assert raises(build_party_accept, 0x7F000000)
    assert raises(build_party_action, PARTY_MINOR_ACCEPT,
                  0x7F000000)
    # Party-list: oid pinned 0, generic form included.
    assert build_party_list()
    assert build_party_action(PARTY_MINOR_LIST, 0)
    for bad in (OID, INVALID, INVALID_WIRE, 1):
        assert raises(build_party_action, PARTY_MINOR_LIST,
                      bad), bad
    assert raises(build_party_action, PARTY_MINOR_INVITE, 0)
    # Cheat/setvar: module 0 stays legal, OBJECT_INVALID not.
    assert build_cheat_runscript("rgx_script", 0)
    assert build_cheat_runscript("rgx_script")
    assert build_dm_setvar_int(0, "RGX_X", 1)
    for bad in (INVALID, INVALID_WIRE):
        assert raises(build_cheat_runscript, "rgx_script",
                      bad), bad
        assert raises(build_dm_setvar_int, bad, "RGX_X", 1), bad

    # 2. Speaker identity: bark gate flags, sentinels mint
    # no speaker, text witness survives.
    e = chat(0xFFFFFFFB)
    assert e["speaker_id"] == 0x7FFFFFFB, e
    assert e["speaker_id_validated"] is True, e
    for wire in (0, 0x80000000, INVALID_WIRE):
        e = chat(wire)
        assert e is not None and e["text"] == "hello", e
        assert e["speaker_id"] is None, e
        assert e["speaker_id_validated"] is False, e
    e = chat(5)
    assert e["speaker_id"] == 5, e
    assert e["speaker_id_validated"] is False, e
    e = parse_chat_message(msg(0x05, exo("server says")))
    assert e["speaker_id"] is None, e
    assert e["speaker_id_validated"] is False, e

    # 3. Non-bytes parsers return None; bytearray/memoryview
    # parse like bytes.
    good_chat = msg(0x01, struct.pack("<I", 0xFFFFFFFB)
                    + exo("hello"))
    good_bark = struct.pack("<IH", 0x80004DE6, 42) + b"\x61"
    for bad in (None, "text", 123, ["x"], {"x": 1}):
        assert parse_chat_message(bad) is None, bad
        assert parse_quickchat_bark(bad) is None, bad
    assert parse_chat_message(
        bytearray(good_chat))["text"] == "hello"
    assert parse_chat_message(
        memoryview(good_chat))["text"] == "hello"
    assert parse_quickchat_bark(
        bytearray(good_bark))["voice_id"] == 42
    assert parse_quickchat_bark(
        memoryview(good_bark))["voice_id"] == 42

    # 4. Live-form tail honesty.
    e = full_tail(b"\xd1")
    assert e["tail_ok"] is True, e
    e = full_tail(b"")
    assert e["tail_ok"] is False, e
    assert e["trailing_byte_missing"] is True, e
    assert e["speaker_name"] == "First", e
    e = full_tail(b"\xd1", name=b"", name2=b"")
    assert e["speaker_name_empty"] is True, e
    assert e["speaker_name2_empty"] is True, e
    e = full_tail(b"\xd1", pos=(3e38, 0.0, 0.0))
    assert e["tail_ok"] is False, e
    assert e["position_out_of_range"] is True, e
    assert e["speaker_name"] == "First", e

    # 5. LocString duplicate language-0 and ref-only names.
    e = loc_tail(loc([(0, "First"), (0, "Other")]),
                 loc([(0, "Last")]))
    assert e["tail_ok"] is False, e
    e = loc_tail(loc([], ref=12345), loc([(0, "Last")]))
    assert e["tail_ok"] is False, e
    assert e["speaker_name_ref_unresolved"] is True, e
    assert not e.get("speaker_name_empty"), e
    # The no-ref sentinel and zero ref stay plain empty.
    for ref in (0xFFFFFFFF, 0):
        e = loc_tail(loc([], ref=ref), loc([(0, "Last")]))
        assert e["tail_ok"] is True, e
        assert e["speaker_name_empty"] is True, e

    # 6. Name/text coercion residuals.
    class FakeName:
        def __str__(self):
            return "hello"

    for bad in (FakeName(), b"hello", 34, ["hello"], True):
        assert raises(resolve_quickchat_voice_id, name=bad), bad
    # Str leniency already pinned by test_quickchat stays.
    assert resolve_quickchat_voice_id(name=" Laugh ") == 42
    assert resolve_quickchat_voice_id(name="hello") == 34
    for fn in (build_player_chat, build_dm_chat):
        for bad in (" ", "   ", "\t", "a\u0085b", "a\u009fb",
                    "a\u200bb", "a\u202eb", "a\u2066b",
                    "a\ufeffb", "\u200b"):
            assert raises(fn, bad), (fn.__name__, repr(bad))
        assert fn("hello world")
        assert fn(" padded but real ")

    print("test_dm_chat_party_337_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
