#!/usr/bin/env python3
"""#322 residual: levelup/upload builders + session flow.

Classes pinned (desk/static audit #322):
1. submission scalars masked instead of validated
2. Begin reply waited for but never read (class not
   checked against the offered-class bitmask; domains /
   school tail vs class)
3. submission built after Begin sent; timeout unvalidated
4. mapping coercion collisions, bare struct.error, zero
   rank change signalling a changed skill
5. duplicate/contradictory list entries; string feats
6. familiar/companion unbounded, uncross-checked
7. upload accepts anything bytes()-able, no size/magic

Run: python3 tests/test_levelup_322_residual.py
"""
import os
import sys
import threading
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (build_levelup_submission,  # noqa: E402
                                 build_login_new_character,
                                 build_message)
from nwn_dm_mcp.session import PlayerSession  # noqa: E402


def refuses(fn, label):
    try:
        fn()
    except ValueError:
        return
    raise AssertionError(f"{label} must refuse with ValueError")


def s2c(major, minor, body=b""):
    m = build_message(major, minor, body)
    return b"P" + m[1:]


class FakeQueue:
    def __init__(self):
        self.items = []

    def put(self, item):
        self.items.append(item)


def session():
    s = PlayerSession()
    s.state = "in-world"
    s._raw_queue = FakeQueue()
    return s


def feed(s, steps):
    def run():
        for delay, minor, body in steps:
            time.sleep(delay)
            s._record_levelup(s2c(0x1D, minor, body))
    threading.Thread(target=run, daemon=True).start()


def main():
    sub = build_levelup_submission
    # Legal submissions still build (byte shape pinned in
    # test_levelup_create).
    sub(10, 4)
    sub(2, 8, domains=[14, 22], familiar_type=3,
        familiar_name="Imp", companion_type=-1)
    sub(10, 4, school=6, familiar_type=6,
        familiar_name="Mouche")

    # 1. Scalars validated, not masked/coerced.
    for label, kw in [
            ("class 256", dict(class_id=256)),
            ("class -1", dict(class_id=-1)),
            ("class True", dict(class_id=True)),
            ("class 1.9", dict(class_id=1.9)),
            ("class str", dict(class_id="10")),
            ("hit_die -1", dict(hit_die=-1)),
            ("hit_die 256", dict(hit_die=256)),
            ("ability 256", dict(ability_gain=256)),
            ("ability True", dict(ability_gain=True)),
            ("points 65536",
             dict(skill_points_remaining=65536)),
            ("points -1", dict(skill_points_remaining=-1)),
            ("feat 65536", dict(feats=[65536])),
            ("feat 1.9", dict(feats=[1.9])),
            ("spell -1", dict(spells_added={1: [-1]})),
            ("spell huge", dict(spells_added={1: [1 << 32]})),
            ("domain 256", dict(domains=[256, 1])),
            ("school 256", dict(school=256)),
    ]:
        args = {"class_id": 10, "hit_die": 4}
        args.update(kw)
        if "domains" in kw:
            args["class_id"] = 2
        refuses(lambda a=args: sub(**a), label)

    # 2. Domains/school tail only for the gated class.
    refuses(lambda: sub(10, 4, domains=[1, 2]),
            "domains for Wizard")
    refuses(lambda: sub(2, 8, school=1), "school for Cleric")
    refuses(lambda: sub(3, 8, domains=[1, 2]),
            "domains for Druid")

    # 4. Mapping coercion / range / zero change.
    refuses(lambda: sub(10, 4, skill_changes={1.9: 1}),
            "float skill row")
    refuses(lambda: sub(10, 4, skill_changes={True: 1}),
            "bool skill row")
    refuses(lambda: sub(10, 4, skill_changes={"1": 1}),
            "str skill row")
    refuses(lambda: sub(10, 4, skill_changes={1: 1.9}),
            "float rank change")
    refuses(lambda: sub(10, 4, skill_changes={1: 128}),
            "rank change 128")
    refuses(lambda: sub(10, 4, skill_changes={1: -129}),
            "rank change -129")
    refuses(lambda: sub(10, 4, skill_changes={1: 0}),
            "zero rank change")
    refuses(lambda: sub(10, 4, skill_changes=[(1, 1)]),
            "skill_changes list")
    refuses(lambda: sub(10, 4, spells_added={"1": [5]}),
            "str spell level")
    refuses(lambda: sub(10, 4, spells_added={1: "12"}),
            "str spell ids")
    refuses(lambda: sub(10, 4, spells_added=[1]),
            "spells_added list")

    # 5. Duplicates / contradictions / containers.
    refuses(lambda: sub(10, 4, feats=[5, 5]), "dup feats")
    refuses(lambda: sub(10, 4, feats="12"), "str feats")
    refuses(lambda: sub(10, 4, spells_added={1: [5, 5]}),
            "dup added spells")
    refuses(lambda: sub(10, 4, spells_removed={1: [5, 5]}),
            "dup removed spells")
    refuses(lambda: sub(10, 4, spells_added={1: [5]},
                        spells_removed={1: [5]}),
            "spell added and removed")
    refuses(lambda: sub(2, 8, domains=[5, 5]), "dup domains")
    refuses(lambda: sub(2, 8, domains="12"), "str domains")
    refuses(lambda: sub(2, 8, domains=[1]), "one domain")
    # Same spell at different levels is not a contradiction.
    sub(10, 4, spells_added={1: [5]}, spells_removed={2: [5]})

    # 6. Familiar/companion validation.
    refuses(lambda: sub(10, 4, familiar_type=1.9),
            "float familiar type")
    refuses(lambda: sub(10, 4, familiar_type=True),
            "bool familiar type")
    refuses(lambda: sub(10, 4, familiar_type=1 << 31),
            "familiar type overflow")
    refuses(lambda: sub(10, 4, familiar_type=6,
                        familiar_name=None), "None name")
    refuses(lambda: sub(10, 4, familiar_type=6,
                        familiar_name=7), "int name")
    refuses(lambda: sub(10, 4, familiar_type=6,
                        familiar_name="x" * 300), "long name")
    refuses(lambda: sub(10, 4, familiar_type=6,
                        familiar_name="a\x00b"), "NUL name")
    refuses(lambda: sub(10, 4, familiar_type=6,
                        familiar_name="a\nb"), "control name")
    refuses(lambda: sub(10, 4, familiar_name="Pip"),
            "name with type 0")
    refuses(lambda: sub(10, 4, familiar_type=6),
            "type with empty name")
    refuses(lambda: sub(10, 4, companion_type=-1,
                        companion_name="Pip"),
            "name with negative type")

    # 7. Upload type/size/magic.
    good = b"BIC V3.2" + b"\x00" * 200
    build_login_new_character(good)
    build_login_new_character(bytearray(good))
    refuses(lambda: build_login_new_character(100),
            "int upload")
    refuses(lambda: build_login_new_character([66, 73]),
            "list upload")
    refuses(lambda: build_login_new_character(b""),
            "empty upload")
    refuses(lambda: build_login_new_character(b"BIC V3.2"),
            "header-only upload")
    refuses(lambda: build_login_new_character(
        b"FAKEBIC!" + b"\x00" * 200), "wrong magic")
    refuses(lambda: build_login_new_character(
        b"BIC V9.9" + b"\x00" * 200), "wrong version")
    refuses(lambda: build_login_new_character(
        b"BIC V3.2" + b"\x00" * (2 << 20)), "oversize upload")

    # 3. Session: builder refusal happens BEFORE Begin is
    # queued; bad timeouts refuse pre-wire too.
    s = session()
    refuses(lambda: s.level_up(256, 4, timeout=5.0),
            "session class 256")
    assert s._raw_queue.items == [], s._raw_queue.items
    for bad in (-1.0, 0, float("nan"), float("inf"), True,
                "20"):
        s = session()
        refuses(lambda b=bad: s.level_up(10, 4, timeout=b),
                f"timeout {bad!r}")
        assert s._raw_queue.items == [], s._raw_queue.items

    # 2. Session: Begin bitmask gates the class. Live
    # sample ff5f offers classes 0-12 and 14.
    s = session()
    feed(s, [(0.2, 0x04, bytes.fromhex("ff5f")),
             (0.2, 0x01, b"")])
    res = s.level_up(10, 4, timeout=5.0)
    assert res["outcome"] == "confirmed", res
    assert res["class_offered"] is True, res
    assert 10 in res["offered_classes"], res
    assert len(s._raw_queue.items) == 2

    s = session()
    feed(s, [(0.2, 0x04, bytes.fromhex("ff5f"))])
    res = s.level_up(13, 4, timeout=5.0)
    assert res["outcome"] == "class-not-offered", res
    assert res["submission_sent"] is False, res
    assert res["class_offered"] is False, res
    assert s._raw_queue.items == [b"p\x1d\x04"], \
        s._raw_queue.items

    # Out-of-bitmask-range class (prestige) is not gated
    # on a 2-byte body; empty body does not gate either.
    s = session()
    feed(s, [(0.2, 0x04, bytes.fromhex("ff5f")),
             (0.2, 0x01, b"")])
    res = s.level_up(28, 4, timeout=5.0)
    assert res["outcome"] == "confirmed", res
    assert res["class_offered"] is None, res

    print("test_levelup_322_residual: PASS")


if __name__ == "__main__":
    main()
