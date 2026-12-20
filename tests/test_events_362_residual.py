#!/usr/bin/env python3
"""events.py residual audit (#362): direct-construction config
validation, frozen config, sink path/seq/emit verdicts,
qualify/join/party field contracts, env deafening spellings.

Run: python3 tests/test_events_362_residual.py
"""
import json
import math
import os
import sys
import tempfile
import time
from unittest import mock

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import events  # noqa: E402
from nwn_dm_mcp.events import (  # noqa: E402
    EventSink, SeatEventConfig, config_from_env, join_event,
    parse_always_channels, party_event, qualify_chat)


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


def cfg(**kw):
    base = dict(seat="s", own_names=("Hero", "Hero Prime"),
                mention_names=("Hero",),
                always_channels=frozenset(("tell",)))
    base.update(kw)
    return SeatEventConfig(**base)


def test_direct_construction_validation():
    # Typo channel refused on direct construction, not just env.
    assert raises(ValueError, lambda: cfg(
        always_channels=frozenset(("telepathy",))))
    # Capitalization / padding normalize to canonical channel.
    c = cfg(always_channels=frozenset((" Tell ", "DM Talk")))
    assert c.always_channels == frozenset(("tell", "DM talk")), c
    # Explicit empty set stays allowed: the connect layer uses
    # it as an explicit clear (server.py), it is not a typo.
    assert cfg(always_channels=frozenset()).always_channels \
        == frozenset()
    # Padded names normalize and match.
    c = cfg(own_names=(" Hero ",), mention_names=(" hero ",))
    assert c.own_names == ("Hero",), c
    assert c.is_self_name("Hero") is True
    assert c.mentions_seat("hey hero") is True
    # Whitespace seat / blank names refuse.
    assert raises(ValueError, lambda: cfg(seat="   "))
    assert raises(ValueError, lambda: cfg(own_names=("  ",)))
    assert raises(ValueError, lambda: cfg(mention_names=("",)))
    assert cfg(seat=" s ").seat == "s"


def test_frozen_config_and_self_check():
    c = cfg()
    for field_name, value in (
            ("own_names", ("Other",)),
            ("mention_names", ("Other",)),
            ("always_channels", frozenset(("shout",))),
            ("mention", False), ("seat", "x")):
        assert raises(Exception, lambda f=field_name, v=value:
                      setattr(c, f, v)), field_name
    # Folded caches still agree with the visible fields.
    assert c.is_self_name("Hero") is True
    assert c.mentions_seat("hero!") is True
    # Last name alone can be the self name; padding tolerated.
    c2 = cfg(own_names=("Prime",))
    assert c2.is_self_name("Hero", "Prime") is True
    assert c2.is_self_name(" Hero ", " Prime ") is True
    # Oid self-check where the caller supplies both ids.
    assert c.is_self_name(None, None, speaker_id=7,
                          own_object_id=7) is True
    assert c.is_self_name(None, None, speaker_id=7,
                          own_object_id=8) is False
    assert c.is_self_name(None, None, speaker_id=True,
                          own_object_id=True) is False
    base = {"channel": "tell", "minor": 4, "speaker_id": 7,
            "speaker_name": None, "speaker_name2": None,
            "text": "echo"}
    assert qualify_chat(c, dict(base), own_object_id=7) is None
    assert qualify_chat(c, dict(base), own_object_id=8) \
        is not None


def test_sink_path_validation():
    assert raises(TypeError, lambda: EventSink(7))
    assert raises(TypeError, lambda: EventSink(b"/tmp/x.jsonl"))
    assert raises(ValueError, lambda: EventSink("   "))
    with tempfile.TemporaryDirectory() as d:
        # Existing directory: construction survives, stats name
        # the misconfiguration, emits count as drops.
        sink = EventSink(d)
        st = sink.stats()
        assert st["path_error"], st
        json.dumps(st)
        assert sink.emit({"kind": "chat"}) is None
        assert sink.stats()["dropped"] == 1
        # Relative path is absolutized at construction so stats
        # never depend on a later cwd.
        rel = os.path.relpath(os.path.join(d, "e.jsonl"))
        sink = EventSink(rel)
        assert os.path.isabs(sink.stats()["file"]), sink.stats()
        assert sink.stats()["path_error"] is None


def test_seq_recovery_max_and_bounds():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "e.jsonl")
        with open(path, "w") as f:
            f.write('{"seq": 9, "kind": "chat"}\n')
            f.write('{"seq": 3, "kind": "chat"}\n')
        sink = EventSink(path)
        # Out-of-order tail recovers the max, never reuses 4..9.
        assert sink.emit({"kind": "join"})["seq"] == 10
        assert sink.stats()["seq_out_of_order"] >= 1, sink.stats()
        # Foreign line without an event kind does not hijack.
        path2 = os.path.join(d, "e2.jsonl")
        with open(path2, "w") as f:
            f.write('{"seq": 5, "kind": "chat"}\n')
            f.write('{"seq": 999}\n')
        assert EventSink(path2).emit({"kind": "j"})["seq"] == 6
        # Absurd stamps are not stamps.
        path3 = os.path.join(d, "e3.jsonl")
        with open(path3, "w") as f:
            f.write('{"seq": 5, "kind": "chat"}\n')
            f.write('{"seq": %d, "kind": "chat"}\n' % (2 ** 63))
        assert EventSink(path3).emit({"kind": "j"})["seq"] == 6


def test_emit_verdicts():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "e.jsonl")
        sink = EventSink(path)
        # Caller seq/ts keys refuse instead of silent overwrite;
        # non-str keys refuse instead of silent stringify.
        assert sink.emit({"kind": "chat", "seq": 99}) is None
        assert sink.emit({"kind": "chat", "ts": 1}) is None
        assert sink.emit({"kind": "chat", 7: "x"}) is None
        assert sink.emit({"kind": "chat",
                          "nested": {7: "x"}}) is None
        # ts range sanity: negative / far-future refuse.
        assert sink.emit({"kind": "chat"}, ts=-1) is None
        assert sink.emit({"kind": "chat"},
                         ts=time.time() + 10 * 365 * 86400) is None
        st = sink.stats()
        assert st["dropped"] == 6 and st["last_seq"] == 0, st
        assert sink.emit({"kind": "chat"})["seq"] == 1
        # Payload cap: huge text truncates with a marker, the
        # line stays bounded, the wake still lands.
        out = sink.emit({"kind": "chat", "text": "x" * 500000})
        assert out is not None and out.get("_truncated") is True
        with open(path, "rb") as f:
            lines = f.read().splitlines()
        assert max(len(ln) for ln in lines) \
            <= events.MAX_EVENT_PAYLOAD_BYTES, len(lines[-1])
        assert sink.stats()["emitted"] == 2

    # fsync failure after a full write: delivered verdict is
    # consistent across file, mirror, and stats.
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "e.jsonl")
        sink = EventSink(path)
        with mock.patch.object(events.os, "fsync",
                               side_effect=OSError("disk")):
            out = sink.emit({"kind": "chat", "text": "hi"})
        assert out is not None and out["seq"] == 1, out
        st = sink.stats()
        assert st["emitted"] == 1 and st["dropped"] == 0, st
        assert st["fsync_failures"] == 1, st
        assert [e["seq"] for e in sink.events] == [1]
        with open(path) as f:
            assert [json.loads(ln)["seq"]
                    for ln in f] == [1]
        assert sink.emit({"kind": "chat"})["seq"] == 2

    # Partial write then failure: not delivered, but the seq is
    # consumed so it is never reused over the partial line.
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "e.jsonl")
        sink = EventSink(path)
        real_open = open

        class PartialFile:
            def __init__(self, raw):
                self.raw = raw

            def __enter__(self):
                return self

            def __exit__(self, *a):
                self.raw.close()
                return False

            def write(self, data):
                self.raw.write(data[:10])
                self.raw.flush()
                raise OSError("short write")

            def flush(self):
                pass

            def fileno(self):
                return self.raw.fileno()

        def fake_open(p, mode="rb", *a, **kw):
            raw = real_open(p, mode, *a, **kw)
            return PartialFile(raw) if "ab" in mode else raw

        with mock.patch("builtins.open", fake_open):
            assert sink.emit({"kind": "chat"}) is None
        st = sink.stats()
        assert st["dropped"] == 1 and st["emitted"] == 0, st
        assert st["partial_writes"] == 1, st
        assert st["last_seq"] == 1, st
        assert sink.events == []
        # Next good emit isolates the partial and takes seq 2.
        assert sink.emit({"kind": "join"})["seq"] == 2
        with open(path, "rb") as f:
            parsed = []
            for ln in f.read().split(b"\n"):
                try:
                    parsed.append(json.loads(ln))
                except ValueError:
                    pass
        assert [e["seq"] for e in parsed] == [2], parsed


def test_qualify_field_contracts():
    c = cfg()
    base = {"channel": "tell", "minor": 4, "speaker_id": 1,
            "speaker_name": "Other", "speaker_name2": None,
            "text": "hi hero"}
    assert qualify_chat(c, dict(base)) is not None
    # Non-config config is a no-match, never AttributeError.
    assert qualify_chat(object(), dict(base)) is None
    assert qualify_chat("cfg", dict(base)) is None
    # Field types refuse at qualify, not as sink-side drops.
    for bad in ({"channel": 7}, {"channel": None},
                {"minor": math.nan}, {"minor": "4"},
                {"minor": True}, {"minor": 256}, {"minor": -1},
                {"speaker_id": {"x": 1}},
                {"speaker_id": math.nan},
                {"speaker_id": -1},
                {"speaker_id": 2 ** 32}):
        assert qualify_chat(c, dict(base, **bad)) is None, bad
    # Huge-int coordinate: no-match position, never OverflowError.
    ev = qualify_chat(c, dict(base, position=(10 ** 400, 0, 0)))
    assert ev is not None and "position" not in ev, ev
    # Position arity pinned to exactly 3.
    for pos in ((1.0,), (1.0, 2.0), (1.0, 2.0, 3.0, 4.0)):
        ev = qualify_chat(c, dict(base, position=pos))
        assert ev is not None and "position" not in ev, pos
    ev = qualify_chat(c, dict(base, position=(1.0, 2.0, 3.0)))
    assert ev["position"] == [1.0, 2.0, 3.0], ev
    # Truthy junk does not stamp unparsed; only True does.
    ev = qualify_chat(c, dict(base, unparsed="yes"))
    assert "unparsed" not in ev, ev
    ev = qualify_chat(c, dict(base, unparsed=True))
    assert ev["unparsed"] is True, ev
    # Text is capped with a marker, wake preserved.
    ev = qualify_chat(c, dict(base, text="y" * 100000))
    assert len(ev["text"]) <= events.MAX_CHAT_TEXT_CHARS, ev
    assert ev.get("text_truncated") is True, ev.keys()


def test_join_party_contracts():
    c = cfg()
    assert join_event(object(), {"name": "Other"}) is None
    for bad in ({"object_id": math.nan}, {"object_id": {}},
                {"object_id": True}, {"object_id": -1},
                {"class_id": "x"}, {"class_id": 256},
                {"class_id": math.inf}):
        entry = {"name": "Other", "object_id": 1, "class_id": 2}
        entry.update(bad)
        assert join_event(c, entry) is None, bad
    ev = join_event(c, {"name": "N" * 10000, "object_id": 1,
                        "class_id": 2})
    assert len(ev["character"]) <= events.MAX_NAME_CHARS, ev
    assert ev.get("character_truncated") is True, ev.keys()
    # Self by oid where supplied.
    ev = join_event(c, {"name": None, "object_id": 7,
                        "class_id": 2}, own_object_id=7)
    assert ev["self"] is True, ev
    # Party major/minor are bytes, validated here.
    for major, minor in ((math.nan, 9), (14, "9"), (256, 9),
                         (14, -1), (True, 9)):
        assert party_event(c, major, minor, b"\x01") is None, \
            (major, minor)
    assert party_event(object(), 14, 9, b"\x01") is None
    # Oversize body capped without materializing the whole body:
    # a memoryview slice is taken before any copy.
    big = memoryview(b"\xab" * 1000000)
    ev = party_event(c, 14, 9, big)
    assert ev["body_len"] == 1000000 and ev["body_truncated"]
    assert len(ev["body"]) == 2 * events.MAX_PARTY_BODY_BYTES


def env_config(d, **env):
    keys = [k for k in os.environ if k.startswith("EV362_")]
    saved = {k: os.environ.pop(k) for k in keys}
    try:
        os.environ["EV362_EVENTS_FILE"] = os.path.join(d, "e.jsonl")
        for k, v in env.items():
            os.environ["EV362_" + k] = v
        return config_from_env("EV362", "seat", dm=False)
    finally:
        for k in [k for k in os.environ
                  if k.startswith("EV362_")]:
            os.environ.pop(k)
        os.environ.update(saved)


def test_env_deafening_spellings():
    with tempfile.TemporaryDirectory() as d:
        # Commas-only channels follow the unset doctrine.
        config, _ = env_config(d, ALWAYS_CHANNELS=",")
        assert "tell" in config.always_channels, config
        config, _ = env_config(d, ALWAYS_CHANNELS=" , , ")
        assert "tell" in config.always_channels, config
        assert "tell" in parse_always_channels(",", dm=False)
        assert "tell" in parse_always_channels(" , ", dm=False)
        # Blank mention names fall back to own names.
        for raw in ("", "   ", ","):
            config, _ = env_config(
                d, OWN_NAMES="Hero", MENTION_NAMES=raw)
            assert config.mention_names == ("Hero",), raw
        # Non-str inputs refuse by name, not AttributeError.
        assert raises(TypeError,
                      lambda: parse_always_channels(7, dm=False))
        assert raises(TypeError,
                      lambda: parse_always_channels("tell", dm=1))
        assert raises(TypeError, lambda: events._split_names(7))
        assert raises(TypeError,
                      lambda: events._split_channels(7, frozenset()))
        assert raises(TypeError, lambda: config_from_env(
            7, "seat", dm=False))
        assert raises(TypeError, lambda: config_from_env(
            "EV362", "seat", dm="yes"))
        # Events-file path spelling preserved (no strip mangle);
        # whitespace-only still means unset.
        keys = [k for k in os.environ if k.startswith("EV362_")]
        for k in keys:
            os.environ.pop(k)
        try:
            os.environ["EV362_EVENTS_FILE"] = "   "
            assert config_from_env("EV362", "seat",
                                   dm=False) == (None, None)
            padded = os.path.join(d, " e.jsonl ")
            os.environ["EV362_EVENTS_FILE"] = padded
            config, sink = config_from_env("EV362", "seat",
                                           dm=False)
            assert sink.stats()["file"].endswith(" e.jsonl "), \
                sink.stats()
        finally:
            for k in [k for k in os.environ
                      if k.startswith("EV362_")]:
                os.environ.pop(k)


def main():
    test_direct_construction_validation()
    print("direct construction: PASS")
    test_frozen_config_and_self_check()
    print("frozen config: PASS")
    test_sink_path_validation()
    print("sink path: PASS")
    test_seq_recovery_max_and_bounds()
    print("seq recovery: PASS")
    test_emit_verdicts()
    print("emit verdicts: PASS")
    test_qualify_field_contracts()
    print("qualify contracts: PASS")
    test_join_party_contracts()
    print("join/party contracts: PASS")
    test_env_deafening_spellings()
    print("env spellings: PASS")
    print("test_events_362_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
