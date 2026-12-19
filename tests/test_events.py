#!/usr/bin/env python3
"""Seat event test: qualification rules (events.qualify_chat),
the JSONL sink (sequence continuity, never-raise), and the
session recorders' frame-time emission on bare sessions -
a tell / a naming shout / a roster push land in the seat's
stream the moment they are recorded, and non-qualifying
traffic does not.

Run: python3 tests/test_events.py
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.events import (  # noqa: E402
    DM_ALWAYS_CHANNELS, PLAYER_ALWAYS_CHANNELS, EventSink,
    SeatEventConfig, config_from_env, qualify_chat)
from nwn_dm_mcp.session import DMSession, PlayerSession  # noqa: E402

OID = 0x7FFFFFFB


def msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def exo(text):
    b = text.encode()
    return struct.pack("<I", len(b)) + b


def loc(text, lang=0):
    b = text.encode()
    sub = struct.pack("<II", lang, len(b)) + b
    total = 4 + 4 + len(sub)
    return struct.pack("<III", total, 0xFFFFFFFF, 1) + sub


def short(minor, oid, text):
    return msg(0x09, minor, struct.pack("<I", oid) + exo(text))


def full(minor, oid, text, name="Tharivol", name2="Ironhelm"):
    body = struct.pack("<I", oid) + exo(text)
    body += struct.pack("<fff", 10.5, 20.25, 0.5)
    body += b"\x01" + loc(name) + loc(name2) + b"\x00"
    body += exo("")
    return msg(0x09, minor, body)


# Captured on the spike, byte for byte (test_roster_parse).
MERRICK = bytes.fromhex(
    "50310339000000"
    "fcffff7f070000004d65727269636b0a00000064752050656c61646573"
    "ffff706f5f68755f6d5f31345f0000000000010701d1")
LEGAL1 = bytes.fromhex(
    "5031032e000000"
    "fbffff7f060000004c6567616c3100000000"
    "ffff706f5f73686b697473756e6539745f00010301d1")


def entry(channel, minor, text, speaker="Tharivol",
          speaker2="Ironhelm", **kw):
    e = {"channel": channel, "minor": minor,
         "speaker_id": OID, "speaker_name": speaker,
         "speaker_name2": speaker2, "text": text}
    e.update(kw)
    return e


def dm_config():
    return SeatEventConfig(
        seat="saskia-dm",
        own_names=("Merrick du Pelades", "Merrick", "Saskia"),
        mention_names=("Saskia", "Merrick"),
        always_channels=DM_ALWAYS_CHANNELS)


def player_config():
    return SeatEventConfig(
        seat="playbot1-player",
        own_names=("Legal1",),
        mention_names=("Legal1",),
        always_channels=PLAYER_ALWAYS_CHANNELS)


def test_qualify():
    dm = dm_config()
    # Addressed channels qualify on arrival alone.
    ev = qualify_chat(dm, entry("tell", 0x04, "psst, DM"))
    assert ev and ev["reason"] == "addressed", ev
    assert ev["kind"] == "chat" and ev["seat"] == "saskia-dm", ev
    assert ev["speaker"] == "Tharivol", ev
    assert qualify_chat(dm, entry("DM talk", 0x11, "hear me"))
    assert qualify_chat(dm, entry("DM whisper", 0x13, "hear me"))
    assert qualify_chat(dm, entry("server tell", 0x05, "restart",
                                  speaker=None, speaker2=None))
    # Even unparsed: a tell that reached the seat is news.
    ev = qualify_chat(dm, entry("tell", 0x04, None, unparsed=True))
    assert ev and ev.get("unparsed") is True, ev
    # Ambient channels qualify only when they name the seat.
    assert qualify_chat(dm, entry("shout", 0x02,
                                  "Saskia, to the dais!"))["reason"] \
        == "mention"
    assert qualify_chat(dm, entry("talk", 0x01,
                                  "has anyone seen merrick?"))
    assert qualify_chat(dm, entry("party", 0x06,
                                  "ask Saskia")) is not None
    assert qualify_chat(dm, entry("shout", 0x02,
                                  "nice weather")) is None
    assert qualify_chat(dm, entry("talk", 0x01,
                                  "unrelated")) is None
    # The seat's own echo never qualifies, even self-naming.
    assert qualify_chat(dm, entry("shout", 0x02, "Saskia here",
                                  speaker="Merrick",
                                  speaker2="du Pelades")) is None
    # Position rides along when the tail carried one.
    ev = qualify_chat(dm, entry("tell", 0x04, "here",
                                position=(1.234, 2.345, 0.0)))
    assert ev["position"] == [1.23, 2.35, 0.0], ev

    pl = player_config()
    # A player seat: tells qualify, DM channels do not (they
    # are not in its always set) unless they name the seat.
    assert qualify_chat(pl, entry("tell", 0x04, "hi"))
    assert qualify_chat(pl, entry("DM talk", 0x11,
                                  "settle down")) is None
    assert qualify_chat(pl, entry("DM talk", 0x11,
                                  "Legal1, settle down"))
    assert qualify_chat(pl, entry("shout", 0x02,
                                  "LEGAL1!")) is not None

    # Mention matching can be switched off per seat.
    quiet = SeatEventConfig(seat="q", mention=False,
                            always_channels=PLAYER_ALWAYS_CHANNELS)
    assert qualify_chat(quiet, entry("shout", 0x02,
                                     "anyone")) is None
    assert qualify_chat(quiet, entry("tell", 0x04, "x"))
    # No config, no events.
    assert qualify_chat(None, entry("tell", 0x04, "x")) is None


def test_sink():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "sub", "events.jsonl")
        sink = EventSink(path)
        a = sink.emit({"seat": "s", "kind": "chat"})
        b = sink.emit({"seat": "s", "kind": "join"})
        assert (a["seq"], b["seq"]) == (1, 2), (a, b)
        assert a["ts"] <= b["ts"]
        # A fresh sink on the same file continues the
        # sequence - a consumer's `since` survives restarts.
        sink2 = EventSink(path)
        c = sink2.emit({"seat": "s", "kind": "chat"})
        assert c["seq"] == 3, c
        with open(path) as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        assert [e["seq"] for e in lines] == [1, 2, 3], lines
        st = sink2.stats()
        assert st["emitted"] == 1 and st["last_seq"] == 3, st
    # An unwritable path drops quietly, never raises: a
    # regular file standing where the directory should be
    # defeats both the makedirs and the append.
    with tempfile.TemporaryDirectory() as d:
        blocker = os.path.join(d, "blocker")
        with open(blocker, "w") as f:
            f.write("not a directory")
        sink = EventSink(os.path.join(blocker, "events.jsonl"))
        assert sink.emit({"seat": "s", "kind": "chat"}) is None
        assert sink.stats()["dropped"] == 1
    # Partial last line on restart (#258): a writer died
    # mid-write, leaving an unterminated tail. The next
    # emit must isolate it with a separator, not fuse the
    # new event onto it (which silently lost both).
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"seq": 1, "kind": "chat"}\n')
            f.write(b'{"seq": 2, "kind": "cha')
        sink = EventSink(path)
        ev = sink.emit({"seat": "s", "kind": "join"})
        # Seq recovers from the last stamped line (#296),
        # not the physical line count: the partial line was
        # never a complete event a consumer could see, so
        # the next seq is 2 - no gap, no reuse of a seen
        # cursor.
        assert ev["seq"] == 2, ev
        with open(path, "rb") as f:
            raw_lines = f.read().split(b"\n")
        parsed = []
        for ln in raw_lines:
            try:
                parsed.append(json.loads(ln))
            except ValueError:
                pass
        assert [e["seq"] for e in parsed] == [1, 2], parsed
        # Complete-but-unterminated tail is preserved too.
        path2 = os.path.join(d, "events2.jsonl")
        with open(path2, "wb") as f:
            f.write(b'{"seq": 1, "kind": "chat"}')
        sink = EventSink(path2)
        ev = sink.emit({"seat": "s", "kind": "join"})
        assert ev["seq"] == 2, ev
        with open(path2) as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        assert [e["seq"] for e in lines] == [1, 2], lines
    # Non-serializable field (#260): counted drop, no raise,
    # seq/mirror/file unchanged, next good emit takes the
    # immediately following seq (no gap, no reuse on reopen).
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "events.jsonl")
        sink = EventSink(path)
        assert sink.emit({"seat": "s", "kind": "chat"})["seq"] == 1
        assert sink.emit({"seat": "s", "kind": "party",
                          "body": b"\x01\x02"}) is None
        st = sink.stats()
        assert st["dropped"] == 1 and st["emitted"] == 1, st
        assert st["last_seq"] == 1, st
        assert [e["seq"] for e in sink.events] == [1]
        assert sink.emit({"seat": "s", "kind": "join"})["seq"] == 2
        sink2 = EventSink(path)
        assert sink2.emit({"seat": "s", "kind": "chat"})["seq"] == 3
        with open(path) as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        assert [e["seq"] for e in lines] == [1, 2, 3], lines
    # Memory-only mode rejects the same event the same way,
    # so the mirror stays json.dumps()-able.
    sink = EventSink()
    assert sink.emit({"seat": "s", "body": {1, 2}}) is None
    assert sink.stats()["dropped"] == 1
    assert sink.events == []
    json.dumps(sink.events)


def test_config_from_env():
    keys = ("NWN_DM_EVENTS_FILE", "NWN_DM_SEAT_NAME",
            "NWN_DM_OWN_NAMES", "NWN_DM_MENTION_NAMES")
    saved = {k: os.environ.get(k) for k in keys}
    try:
        for k in keys:
            os.environ.pop(k, None)
        config, sink = config_from_env("NWN_DM", "saskia-dm",
                                       dm=True)
        assert config is None and sink is None
        with tempfile.TemporaryDirectory() as d:
            os.environ["NWN_DM_EVENTS_FILE"] = \
                os.path.join(d, "e.jsonl")
            os.environ["NWN_DM_OWN_NAMES"] = \
                "Merrick du Pelades, Merrick"
            config, sink = config_from_env("NWN_DM", "saskia-dm",
                                           dm=True)
            assert config.seat == "saskia-dm", config
            assert config.own_names == ("Merrick du Pelades",
                                        "Merrick"), config
            # Mentions fall back to the own names.
            assert config.mention_names == config.own_names
            assert "DM talk" in config.always_channels
            assert sink is not None
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_session_emission():
    sink = EventSink()
    dm = DMSession()
    dm.configure_events(dm_config(), sink)
    # A tell, a naming shout, and an unrelated shout walk in.
    dm._record_chat(full(0x04, OID, "DM, a word"))
    dm._record_chat(full(0x02, OID, "Saskia! Over here"))
    dm._record_chat(full(0x02, OID, "lovely evening"))
    kinds = [(e["kind"], e.get("channel")) for e in sink.events]
    assert kinds == [("chat", "tell"), ("chat", "shout")], kinds
    assert all(e["seat"] == "saskia-dm" for e in sink.events)
    assert all("ts" in e and "seq" in e for e in sink.events)

    # Roster: first sighting is a join, refresh is not, and
    # the seat's own character is tagged self.
    dm._record_roster(MERRICK)
    dm._record_roster(MERRICK)      # refresh: no second event
    dm._record_roster(LEGAL1)
    joins = [e for e in sink.events if e["kind"] == "join"]
    assert [j["character"] for j in joins] == \
        ["Merrick du Pelades", "Legal1"], joins
    assert joins[0]["self"] is True, joins
    assert joins[1]["self"] is False, joins

    # Party traffic emits when enabled.
    dm._record_party(msg(0x0E, 0x09, b"\x01\x02\x03"))
    parties = [e for e in sink.events if e["kind"] == "party"]
    assert len(parties) == 1 and parties[0]["major"] == 0x0E, \
        parties

    # Unconfigured sessions stay silent.
    bare = PlayerSession()
    bare._record_chat(full(0x04, OID, "DM, a word"))
    bare._record_roster(LEGAL1)
    assert bare.event_sink is None


def main():
    test_qualify()
    test_sink()
    test_config_from_env()
    test_session_emission()
    print("test_events: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
