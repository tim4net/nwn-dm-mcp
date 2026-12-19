#!/usr/bin/env python3
"""QuickChat test: build_player_quickchat wire shape,
the 0..48 tool-layer resolver, and the session verb
queue behaviour on a bare session. No connection.

The frame pinned here is arithmetic from
docs/quickchat-builder-spec.md (#129), NOT a capture:
voice_id 34 (HELLO candidate) ->
70 16 00 09 00 00 00 22 00 00. Whether the server
accepts this body form, and whether WORD equals the
VOICE_CHAT_* index, is Leg B observer-witness work;
this test only locks the desk spec byte-for-byte so a
silent drift fails loudly.

Run: python3 tests/test_quickchat.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    build_player_quickchat, parse_quickchat_bark,
    resolve_quickchat_voice_id)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


def main():
    # byte-assert: spec frame for HELLO (34)
    m = build_player_quickchat(34)
    assert m == bytes.fromhex("70160009000000220000"), m.hex()
    assert m[0:1] == b"p" and m[1] == 0x16 and m[2] == 0x00
    (length,) = struct.unpack_from("<I", m, 3)
    assert length == len(m) - 1 == 9, (length, len(m))
    (word,) = struct.unpack_from("<H", m, 7)
    assert word == 34 and m[9] == 0x00, m.hex()

    # boundary ids build; the sourced 0..48 bound is
    # enforced in the builder itself (#315), never masks
    assert build_player_quickchat(0)[7:9] == b"\x00\x00"
    assert build_player_quickchat(48)[7] == 48
    assert raises(build_player_quickchat, 49)
    assert raises(build_player_quickchat, 65535)
    assert raises(build_player_quickchat, -1)
    assert raises(build_player_quickchat, 65536)
    assert raises(build_player_quickchat, True)
    assert raises(build_player_quickchat, "34")

    # resolver: names, numeric, agreement, refusals
    assert resolve_quickchat_voice_id(name="hello") == 34
    assert resolve_quickchat_voice_id(name=" Laugh ") == 42
    assert resolve_quickchat_voice_id(voice_id=7) == 7
    assert resolve_quickchat_voice_id(35, "yes") == 35
    assert raises(resolve_quickchat_voice_id)
    assert raises(resolve_quickchat_voice_id, voice_id=49)
    assert raises(resolve_quickchat_voice_id, voice_id=-1)
    assert raises(resolve_quickchat_voice_id, voice_id=True)
    assert raises(resolve_quickchat_voice_id, name="sit")
    assert raises(resolve_quickchat_voice_id, 34, "yes")

    # session verb: refuses off-world, queues in-world
    s = PlayerSession()
    try:
        s.quickchat(34)
        raise AssertionError("quickchat off-world must refuse")
    except Exception:
        pass
    s.state = "in-world"
    s.quickchat(34)
    assert s._raw_queue.get_nowait() == m

    # Inbound bark (22, 0) re-pin (#129 Leg B,
    # 2026-12-16): captured ambient bodies near Celie
    # (INTERACT.md pass 13) decode oid + WORD voice +
    # tail byte. This is the observer witness surface
    # - not (9, 7), not talk text.
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00802a0061")) == {
            "speaker_id": 0x4DE6,
            "wire_oid": 0x80004DE6,
            "voice_id": 42, "out_of_table": False,
            "tail_byte": 0x61, "tail_byte_validated": True}
    assert parse_quickchat_bark(bytes.fromhex(
        "e84d0080240063"))["voice_id"] == 36
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d0080230061"))["voice_id"] == 35
    # Unpinned shapes refuse, never guess.
    assert parse_quickchat_bark(b"") is None
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00802a00")) is None
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00002a0061")) is None
    # Out-of-table voice id on a bark-shaped frame is
    # flagged, not conflated with garbage (#315).
    bark = parse_quickchat_bark(bytes.fromhex(
        "e64d0080310061"))
    assert bark["voice_id"] == 49, bark
    assert bark["out_of_table"] is True, bark
    # 8-byte trailing-byte variant decodes, byte retained
    # undecoded (Glimmer wart on PR #153, 2026-12-16);
    # 9 bytes still refuses, guards still apply at 8.
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00802a006100")) == {
            "speaker_id": 0x4DE6,
            "wire_oid": 0x80004DE6,
            "voice_id": 42, "out_of_table": False,
            "tail_byte": 0x61, "tail_byte_validated": True,
            "trailing_byte": 0x00}
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00802a0061ff"))["trailing_byte"] == 0xFF
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00802a00610000")) is None
    assert parse_quickchat_bark(bytes.fromhex(
        "e64d00002a006100")) is None
    bark = parse_quickchat_bark(bytes.fromhex(
        "e64d008031006100"))
    assert bark["out_of_table"] is True, bark
    assert bark["trailing_byte"] == 0x00, bark

    # Session: a (22, 0) broadcast lands in the chat
    # ring as channel quickchat naming speaker + voice,
    # so player_chat on an observer seat witnesses it.
    # An unpinned body still records raw.
    obs = PlayerSession()
    bark_msg = (bytes([0x50, 0x16, 0x00])
                + (13).to_bytes(4, "little")
                + bytes.fromhex("fbffffff220061"))
    obs._handle_data_payload(bark_msg)
    entries = obs.chat_snapshot()
    assert len(entries) == 1, entries
    assert entries[0]["channel"] == "quickchat", entries
    assert entries[0]["speaker_id"] == 0x7FFFFFFB, entries
    assert entries[0]["voice_id"] == 34, entries
    bad_msg = (bytes([0x50, 0x16, 0x00])
               + (9).to_bytes(4, "little")
               + b"\x01\x02\x03")
    obs._handle_data_payload(bad_msg)
    entries = obs.chat_snapshot()
    assert len(entries) == 2, entries
    assert entries[1].get("unparsed") is True, entries
    # 8-byte variant lands parsed in the ring, not raw.
    trail_msg = (bytes([0x50, 0x16, 0x00])
                 + (14).to_bytes(4, "little")
                 + bytes.fromhex("fbffffff22006100"))
    obs._handle_data_payload(trail_msg)
    entries = obs.chat_snapshot()
    assert len(entries) == 3, entries
    assert entries[2]["voice_id"] == 34, entries
    assert entries[2]["trailing_byte"] == 0x00, entries
    assert not entries[2].get("unparsed"), entries

    # Separate caps (Glimmer wart on #153, 2026-12-16):
    # ambient barks share no ring with real chat, so a
    # bark flood (parsed AND unparsed (22, 0) alike)
    # cannot evict chat text, and a chat flood cannot
    # evict the bark witness. chat_snapshot still merges
    # both rings in seq order.
    def talk_msg(text):
        body = (struct.pack("<I", 0x7FFFFFFB)
                + struct.pack("<I", len(text))
                + text.encode())
        return (bytes([0x50, 0x09, 0x01])
                + (6 + len(body)).to_bytes(4, "little")
                + body)

    flood = PlayerSession()
    flood._handle_data_payload(talk_msg("keep me"))
    for _ in range(205):
        flood._handle_data_payload(bark_msg)
    for _ in range(5):
        flood._handle_data_payload(bad_msg)
    entries = flood.chat_snapshot(limit=500)
    assert len(entries) == 201, len(entries)
    assert entries[0]["text"] == "keep me", entries[0]
    assert sum(1 for e in entries
               if e["channel"] == "quickchat") == 200
    assert [e["seq"] for e in entries] == sorted(
        e["seq"] for e in entries)
    # since_seq still polls across both rings.
    tail = flood.chat_snapshot(
        limit=500, since_seq=entries[-2]["seq"])
    assert len(tail) == 1, tail
    assert tail[0].get("unparsed") is True, tail

    flood2 = PlayerSession()
    flood2._handle_data_payload(bark_msg)
    for i in range(205):
        flood2._handle_data_payload(talk_msg(f"m{i}"))
    entries = flood2.chat_snapshot(limit=500)
    assert len(entries) == 201, len(entries)
    assert entries[0]["channel"] == "quickchat", entries[0]
    assert entries[0]["voice_id"] == 34, entries[0]
    assert entries[1]["text"] == "m5", entries[1]
    assert entries[-1]["text"] == "m204", entries[-1]

    print("test_quickchat: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
