#!/usr/bin/env python3
"""events.py residual audit (#296): config/env validation,
emit never-raises completion, allow_nan=False, seq recovery
from last stamped line, input guards, mirror copies.

Run: python3 tests/test_events_296_residual.py
"""
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.events import (  # noqa: E402
    EventSink, SeatEventConfig, config_from_env, join_event,
    party_event, qualify_chat)


def raises(exc, fn):
    try:
        fn()
    except exc:
        return True
    return False


def test_config_bare_string_refused():
    for kw in ({"own_names": "Hero"},
               {"mention_names": "Saskia"},
               {"always_channels": "tell"},
               {"own_names": b"Hero"},
               {"own_names": ("Hero", 7)},
               {"mention_names": (None,)},
               {"always_channels": ("tell", 4)},
               {"seat": 7},
               {"seat": ""},
               {"mention": "yes"},
               {"emit_joins": 1},
               {"emit_party": "0"}):
        seat = kw.pop("seat", "s")
        assert raises((TypeError, ValueError),
                      lambda kw=kw, seat=seat:
                      SeatEventConfig(seat=seat, **kw)), kw
    ok = SeatEventConfig(seat="s", own_names=["Hero"],
                         always_channels=["tell"])
    assert ok.own_names == ("Hero",)
    assert ok.always_channels == frozenset(("tell",))


def env_config(d, **env):
    keys = [k for k in os.environ if k.startswith("EV296_")]
    saved = {k: os.environ.pop(k) for k in keys}
    try:
        os.environ["EV296_EVENTS_FILE"] = os.path.join(
            d, "e.jsonl")
        for k, v in env.items():
            os.environ["EV296_" + k] = v
        return config_from_env("EV296", "seat", dm=False)
    finally:
        for k in [k for k in os.environ
                  if k.startswith("EV296_")]:
            os.environ.pop(k)
        os.environ.update(saved)


def test_env_validation():
    with tempfile.TemporaryDirectory() as d:
        # Capitalized channel normalizes to canonical name.
        config, _ = env_config(d, ALWAYS_CHANNELS="Tell, DM Talk")
        assert config.always_channels == frozenset(
            ("tell", "DM talk")), config
        # Unknown channel refuses loudly, never silently deaf.
        assert raises(ValueError, lambda: env_config(
            d, ALWAYS_CHANNELS="tell,telepathy"))
        # Boolean parse: strip + casefold + off.
        for raw in ("False", "NO", "off", " 0 ", "false"):
            config, _ = env_config(d, MENTION=raw)
            assert config.mention is False, raw
        for raw in ("True", "YES", "on", " 1 "):
            config, _ = env_config(d, MENTION=raw)
            assert config.mention is True, raw
        assert raises(ValueError,
                      lambda: env_config(d, MENTION="maybe"))
        # emit_joins / emit_party env switches exist.
        config, _ = env_config(d, EMIT_JOINS="off",
                               EMIT_PARTY="0")
        assert config.emit_joins is False
        assert config.emit_party is False
        config, _ = env_config(d)
        assert config.emit_joins is True
        assert config.emit_party is True


def test_emit_never_raises():
    sink = EventSink()
    assert sink.emit({"kind": "chat"}, ts="soon") is None
    assert sink.emit({"kind": "chat"}, ts=math.nan) is None
    assert sink.emit({"kind": "chat"}, ts=math.inf) is None
    assert sink.emit({"kind": "chat"}, ts=True) is None
    assert sink.emit("not-a-dict") is None
    assert sink.emit(None) is None
    assert sink.emit([("kind", "chat")]) is None
    deep = cur = {}
    for _ in range(20000):
        cur["n"] = {}
        cur = cur["n"]
    assert sink.emit({"kind": "chat", "deep": deep}) is None
    st = sink.stats()
    assert st["dropped"] == 8 and st["emitted"] == 0, st
    assert st["last_seq"] == 0 and sink.events == []
    # Next good emit takes seq 1: no gap, no reuse.
    assert sink.emit({"kind": "chat"})["seq"] == 1


def test_non_finite_never_reaches_file():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "e.jsonl")
        sink = EventSink(path)
        assert sink.emit({"v": math.nan}) is None
        assert sink.emit({"v": math.inf}) is None
        assert sink.emit({"v": [1.0, -math.inf]}) is None
        assert sink.emit({"v": 1.5})["seq"] == 1
        with open(path) as f:
            raw = f.read()
        assert "NaN" not in raw and "Infinity" not in raw
        assert [json.loads(ln)["seq"]
                for ln in raw.splitlines()] == [1]
        assert sink.stats()["dropped"] == 3


def test_seq_recovery_last_stamped():
    with tempfile.TemporaryDirectory() as d:
        # Partial + separator + garbage/blank lines do not
        # inflate seq past the last stamped value.
        path = os.path.join(d, "e.jsonl")
        with open(path, "wb") as f:
            f.write(b'{"seq": 1, "kind": "chat"}\n')
            f.write(b'{"seq": 2, "kind": "cha\n')
            f.write(b"\nnot json\n")
        sink = EventSink(path)
        assert sink.emit({"kind": "join"})["seq"] == 2
        # A file whose stamped seqs run ahead of its line
        # count (rotated head) continues from the stamp,
        # not the count: no reuse of a passed cursor.
        path2 = os.path.join(d, "e2.jsonl")
        with open(path2, "w") as f:
            f.write('{"seq": 41, "kind": "chat"}\n')
            f.write('{"seq": 42, "kind": "chat"}\n')
        sink2 = EventSink(path2)
        assert sink2.emit({"kind": "join"})["seq"] == 43
        # Bool / non-int seq stamps are not stamps.
        path3 = os.path.join(d, "e3.jsonl")
        with open(path3, "w") as f:
            f.write('{"seq": 5, "kind": "chat"}\n')
            f.write('{"seq": true, "kind": "chat"}\n')
            f.write('{"seq": "9", "kind": "chat"}\n')
        sink3 = EventSink(path3)
        assert sink3.emit({"kind": "join"})["seq"] == 6
        # No parseable stamp at all: start at 1.
        path4 = os.path.join(d, "e4.jsonl")
        with open(path4, "w") as f:
            f.write("garbage\nmore garbage\n")
        assert EventSink(path4).emit({"k": 1})["seq"] == 1


def test_input_guards():
    cfg = SeatEventConfig(
        seat="s", own_names=("Hero", "Hero Prime"),
        mention_names=("Hero",),
        always_channels=frozenset(("tell",)))
    base = {"channel": "tell", "minor": 4, "speaker_id": 1,
            "speaker_name": "Other", "speaker_name2": None,
            "text": "hi"}
    assert qualify_chat(cfg, dict(base)) is not None
    assert qualify_chat(cfg, dict(base, speaker_name=7)) is None
    assert qualify_chat(cfg, dict(base, text=b"hi")) is None
    assert qualify_chat(cfg, dict(base, channel=["tell"])) \
        is None
    assert qualify_chat(cfg, "not-a-dict") is None
    assert qualify_chat(cfg, None) is None
    assert cfg.is_self_name(7) is False
    assert cfg.is_self_name("Hero", 7) is True
    assert cfg.mentions_seat(7) is False
    assert cfg.mentions_seat(None) is False
    # Position: exactly 3 finite numbers, else dropped
    # (#362 superseded the truncate-to-3 pin: silent
    # truncation misstated where the speaker stood).
    ev = qualify_chat(cfg, dict(
        base, position=(1.0, 2.0, 3.0, 4.0, 5.0)))
    assert ev is not None and "position" not in ev, ev
    ev = qualify_chat(cfg, dict(
        base, position=(1.0, 2.0, 3.0)))
    assert ev["position"] == [1.0, 2.0, 3.0], ev
    for bad in ((math.inf, 0.0, 0.0), (math.nan, 0.0, 0.0),
                {"x": 1}, "abc", (True, 0.0, 0.0), (1.0, "x")):
        ev = qualify_chat(cfg, dict(base, position=bad))
        assert ev is not None and "position" not in ev, bad
    # Party: bytes-like coerced, capped, non-bytes refused.
    ev = party_event(cfg, 14, 9, memoryview(b"\x01\x02"))
    assert ev["body"] == "0102", ev
    ev = party_event(cfg, 14, 9, bytearray(b"\x03"))
    assert ev["body"] == "03", ev
    ev = party_event(cfg, 14, 9, b"\x00" * 100000)
    assert len(ev["body"]) <= 8192, len(ev["body"])
    assert ev.get("body_truncated") is True, ev.keys()
    assert ev.get("body_len") == 100000, ev
    assert party_event(cfg, 14, 9, "text") is None
    assert party_event(cfg, 14, 9, None) is None
    # Join: self falls back to the joined name.
    ev = join_event(cfg, {"name": "Hero Prime",
                          "object_id": 1, "class_id": 2})
    assert ev["self"] is True, ev
    ev = join_event(cfg, {"name": "Other", "object_id": 1,
                          "class_id": 2})
    assert ev["self"] is False, ev
    assert join_event(cfg, "not-a-dict") is None


def test_mirror_copies():
    sink = EventSink()
    original = {"kind": "chat", "text": "hi"}
    out = sink.emit(original)
    out["text"] = "mutated"
    original["text"] = "also mutated"
    assert sink.events[0]["text"] == "hi", sink.events
    snap = sink.events
    snap[0]["text"] = "snapshot mutation"
    assert sink.events[0]["text"] == "hi", sink.events


def main():
    test_config_bare_string_refused()
    print("config validation: PASS")
    test_env_validation()
    print("env validation: PASS")
    test_emit_never_raises()
    print("emit never-raises: PASS")
    test_non_finite_never_reaches_file()
    print("non-finite JSONL: PASS")
    test_seq_recovery_last_stamped()
    print("seq recovery: PASS")
    test_input_guards()
    print("input guards: PASS")
    test_mirror_copies()
    print("mirror copies: PASS")
    print("test_events_296_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
