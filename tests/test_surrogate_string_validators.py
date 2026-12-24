#!/usr/bin/env python3
"""Lone-surrogate string validators: JSON can carry an
unpaired surrogate escape that json.loads turns into a
str no UTF-8 encoder accepts. It passed every isinstance
check, then dm_say/player_say queued it and reported
success - and the hold-loop encode raised
UnicodeEncodeError, whose outer handler disconnected
the seat. Bridge tags/resrefs/locations hit the same
wall as a bare UnicodeEncodeError from the sqlite
insert (not sqlite3.Error, so it escaped the
BridgeError wrap), and shout/tell/party builders
raised it bare in the tool thread.

All string validators (_str_arg, _tag_arg, resref,
location, spawn target_tag) now refuse ToolError
pre-queue; session chat methods refuse SessionError
pre-queue; BridgeQueue wraps the encode failure as
BridgeError. Valid Unicode - astral planes included
(a JSON surrogate pair decodes to one codepoint) -
sends exactly as before.

Hardened for the #610 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, so the printed count is
identical plain and -O (class 1). Refusals pin the
exact tool/key surrogate message, session refusals
the exact what-text, bridge refusals the insert
wrap (class 2). The refusal matrix covers every
_refuse_lone_surrogates call site and _str_arg
consumer family: text/script/setvar, give/spawn/
jump/freeze/inspect/resolve tags+resref+location+
actor, level-up names, connect-family fields on
dm_connect/dm_who/player_connect/player_create,
seat-events fields, name lists, always_channels,
player world config (class 3). Bad inputs span the
range boundaries, reversed/doubled pairs, trailing
surrogates, and json.loads-sourced unpaired escapes;
0xD7FF/0xE000 stay legal (class 4). Legal legs run
per tool with exact stub call lists and exact bridge
rows (class 5). Session legs cover say/party_say/
shout/tell refusal+legal, state-order (encodable
check before in-world), and queue census (class 6).
Bridge legs put a surrogate in every enqueue field,
pin exact row census/contents, fail-after-success,
and close/reopen persistence (class 7). The bridge
DB is an explicit temp path with NWN_BRIDGE_DB
cleared, refusal legs assert zero rows, and the load
path resolves via realpath (class 8).

Run: python3 tests/test_surrogate_string_validators.py
     python3 -O tests/test_surrogate_string_validators.py
"""
import json
import os
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.bridge import BridgeError, BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    DMSession, PlayerSession, SessionError)

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


HI = chr(0xD800)
LO = chr(0xDFFF)
# Class 4: range boundaries, reversed/doubled pairs,
# trailing surrogate, json.loads-sourced unpaired
# escapes (the wire shape this guard exists for).
BAD = [
    HI, "a" + HI + "b", LO + "x", "x" + chr(0xDC00),
    chr(0xDBFF), "x" + HI, LO + HI, HI + HI,
    json.loads('"\\ud800"'),
    json.loads('"x\\udfff"'),
    json.loads('"\\udc00\\ud800"'),
]
# A paired escape in JSON is one astral codepoint: legal.
ASTRAL = json.loads('"\\ud83d\\udd25"')
LEGAL = "hello " + ASTRAL + " caf\u00e9"
LEGAL_BOUNDARY = chr(0xD7FF) + chr(0xE000)


class Stub:
    def __init__(self):
        self.calls = []
        self.event_config = None
        self.event_sink = None

    def __getattr__(self, name):
        def record(*a, **kw):
            self.calls.append((name, a, kw))
            if name == "status":
                return {"host": None, "port": None,
                        "account": None}
            if name == "level_up":
                return {"outcome": "ok", "elapsed_s": 0,
                        "confirmation": None,
                        "phase": "in-world",
                        "submission_sent": True,
                        "begin_reply": None, "events": []}
            return None
        return record


def expect_tool_error(fn, args, tool, key, bad):
    """Refusal must be THE surrogate refusal for this
    tool/key (class 2), not any ToolError."""
    try:
        fn(args)
    except server.ToolError as e:
        want = (f"{tool} {key!r} must be valid Unicode "
                f"text (no lone surrogates - it cannot "
                f"be encoded for the wire or the bridge "
                f"DB), got {bad!r}")
        check(str(e) == want,
              f"{tool} {key}: {e!r} != {want!r}")
        return
    raise AssertionError(f"accepted {args!r}")


def row_count(db):
    if not os.path.exists(db):
        return 0
    con = sqlite3.connect(db)
    try:
        return con.execute(
            "SELECT COUNT(*) FROM bridge_action_queue"
        ).fetchone()[0]
    finally:
        con.close()


def all_rows(db):
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in con.execute(
            "SELECT * FROM bridge_action_queue "
            "ORDER BY id")]
    finally:
        con.close()


def main():
    check(len(ASTRAL) == 1 and ord(ASTRAL) > 0xFFFF,
          "astral pair must decode to one codepoint")
    check(LEGAL_BOUNDARY.encode("utf-8"),
          "0xD7FF/0xE000 boundary must stay legal")
    for bad in BAD:
        try:
            bad.encode("utf-8")
        except UnicodeEncodeError:
            check(True, "bad input unencodable")
        else:
            raise AssertionError(f"BAD leg encodable {bad!r}")

    saved_ctx = (server.CTX.session, server.CTX.player,
                 server.CTX.bridge_db)
    env_keys = [k for k in os.environ
                if k.startswith(("NWN_DM_", "NWN_PLAYER_",
                                 "NWN_BRIDGE_DB",
                                 "NWN_ACCOUNT",
                                 "NWN_PUBLIC_ID",
                                 "NWN_CDKEY_INI",
                                 "NWN_FLOOD_FILE"))]
    saved_env = {k: os.environ.pop(k) for k in env_keys}
    dm, player = Stub(), Stub()
    with tempfile.TemporaryDirectory() as td:
        bridge_db = os.path.join(td, "bridge.db")
        pass_file = os.path.join(td, "pass.txt")
        with open(pass_file, "w") as f:
            f.write("x\n")
        bic_file = os.path.join(td, "char.bic")
        with open(bic_file, "wb") as f:
            f.write(b"\x00" * 200)
        server.CTX.session, server.CTX.player = dm, player
        # Class 8: explicit temp DB, env cleared above,
        # so a regressed validator enqueues here (and
        # the zero-row census catches it), never into
        # an env-configured real DB.
        server.CTX.bridge_db = bridge_db
        try:
            refusal_legs(td, pass_file, bic_file)
            check(dm.calls == [("status", (), {})] * 3,
                  f"refusal legs dispatched: {dm.calls}")
            check(player.calls == [],
                  f"refusal legs dispatched: {player.calls}")
            check(row_count(bridge_db) == 0,
                  "refusal legs enqueued bridge rows")
            dm.calls.clear()
            legal_legs(bridge_db)
        finally:
            (server.CTX.session, server.CTX.player,
             server.CTX.bridge_db) = saved_ctx
            os.environ.update(saved_env)

    session_legs()
    bridge_legs()
    print("test_surrogate_string_validators ok "
          f"({CHECKS[0]} checks)")


def refusal_legs(td, pass_file, bic_file):
    # Text/script/setvar family (full BAD matrix).
    text_tools = [
        (server.tool_say, "dm_say", {}),
        (server.tool_player_say, "player_say", {}),
        (server.tool_player_shout, "player_shout", {}),
        (server.tool_player_tell, "player_tell",
         {"player_id": 0}),
        (server.tool_player_party_say, "player_party_say",
         {}),
    ]
    for fn, tool, extra in text_tools:
        for bad in BAD:
            expect_tool_error(fn, {"text": bad, **extra},
                              tool, "text", bad)
    for bad in BAD:
        expect_tool_error(server.tool_dm_runscript,
                          {"script": bad},
                          "dm_runscript", "script", bad)
        expect_tool_error(server.tool_dm_setvar,
                          {"name": bad},
                          "dm_setvar", "name", bad)

    # Bridge tag/resref/location/actor family, incl.
    # freeze/inspect and every actor_tag (class 3).
    # One representative bad per leg here; the full
    # matrix already ran on the text family and the
    # validator is shared.
    bad = "a" + HI + "b"
    legs = [
        (server.tool_give,
         {"resref": bad, "target_tag": "T"},
         "dm_give", "resref"),
        (server.tool_give,
         {"resref": "nw_it_mpotion001",
          "target_tag": bad}, "dm_give", "target_tag"),
        (server.tool_give,
         {"resref": "nw_it_mpotion001",
          "target_tag": "T", "actor_tag": bad},
         "dm_give", "actor_tag"),
        (server.tool_spawn, {"resref": bad},
         "dm_spawn", "resref"),
        (server.tool_spawn,
         {"resref": "nw_goblin", "target_tag": bad},
         "dm_spawn", "target_tag"),
        (server.tool_spawn,
         {"resref": "nw_goblin", "actor_tag": bad},
         "dm_spawn", "actor_tag"),
        (server.tool_spawn,
         {"resref": "nw_goblin",
          "location": bad + ":1:2:3"},
         "dm_spawn", "location", bad + ":1:2:3"),
        (server.tool_jump, {"target_tag": bad},
         "dm_jump", "target_tag"),
        (server.tool_jump,
         {"target_tag": "T", "actor_tag": bad},
         "dm_jump", "actor_tag"),
        (server.tool_jump, {"location": bad + ":1:2:3"},
         "dm_jump", "location", bad + ":1:2:3"),
        (server.tool_freeze, {"target_tag": bad},
         "dm_freeze", "target_tag"),
        (server.tool_freeze,
         {"target_tag": "T", "actor_tag": bad},
         "dm_freeze", "actor_tag"),
        (server.tool_inspect, {"target_tag": bad},
         "dm_inspect", "target_tag"),
        (server.tool_inspect,
         {"target_tag": "T", "actor_tag": bad},
         "dm_inspect", "actor_tag"),
        (server.tool_player_resolve_tag, {"tag": bad},
         "player_resolve_tag", "tag"),
        (server.tool_player_resolve_tag,
         {"target_tag": bad},
         "player_resolve_tag", "target_tag"),
        (server.tool_player_resolve_tag,
         {"tag": "T", "bridge_db": bad},
         "player_resolve_tag", "bridge_db"),
        # Level-up names (class 3).
        (server.tool_player_level_up,
         {"class_id": 1, "hit_die": 8,
          "familiar_name": bad},
         "player_level_up", "familiar_name"),
        (server.tool_player_level_up,
         {"class_id": 1, "hit_die": 8,
          "companion_name": bad},
         "player_level_up", "companion_name"),
    ]
    for leg in legs:
        fn, args, tool, key = leg[:4]
        expect_tool_error(fn, args, tool, key,
                          leg[4] if len(leg) > 4 else bad)

    # Connect family (class 3): earlier fields legal,
    # target field bad, refusal before any file/socket.
    base = {"host": "h", "account": "a",
            "public_id": "p", "character": "c"}
    for fn, tool, fields in [
            (server.tool_connect, "dm_connect",
             ["host", "account", "public_id",
              "character", "password_file"]),
            (server.tool_player_connect, "player_connect",
             ["host", "account", "public_id",
              "character", "password_file"]),
            (server.tool_who, "dm_who",
             ["host", "account", "public_id"])]:
        for field in fields:
            args = dict(base)
            args[field] = bad
            expect_tool_error(fn, args, tool, field, bad)
    # dm_connect fields past the password read.
    args = dict(base, password_file=pass_file,
                cdkey_ini=bad)
    expect_tool_error(server.tool_connect, args,
                      "connect", "cdkey_ini", bad)
    # Shared cdkey/flood loader (player_connect/create).
    expect_tool_error(server._load_cdkey_and_flood,
                      {"cdkey_ini": bad},
                      "connect", "cdkey_ini", bad)
    # player_create: bic_file first, then connect fields
    # behind a legal bic.
    expect_tool_error(server.tool_player_create,
                      {"bic_file": bad},
                      "player_create", "bic_file", bad)
    for field in ["host", "account", "public_id",
                  "password_file"]:
        args = dict(base, bic_file=bic_file)
        args[field] = bad
        expect_tool_error(server.tool_player_create, args,
                          "player_create", field, bad)
    # dm_connect bridge_db sits behind flood loading;
    # pin its validator directly at the consumer call.
    expect_tool_error(
        lambda a: server._connect_str_arg(
            a, "bridge_db", "dm_connect"),
        {"bridge_db": bad}, "dm_connect", "bridge_db",
        bad)
    expect_tool_error(
        lambda a: server._connect_str_arg(
            a, "flood_file", "connect"),
        {"flood_file": bad}, "connect", "flood_file",
        bad)

    # Seat-events fields + name lists + always_channels.
    sess = Stub()
    for field in ["events_file", "seat_name",
                  "own_names", "mention_names",
                  "always_channels"]:
        expect_tool_error(
            lambda a: server._configure_seat_events(
                sess, "NWN_DM", a, "seat", dm=True),
            {field: bad}, "connect", field, bad)
    check(sess.calls == [],
          f"seat-events refusals dispatched {sess.calls}")
    # Player world config fields.
    expect_tool_error(
        lambda a: server._player_world_config(a, "a", "c"),
        {"world_db": bad}, "player_connect", "world_db",
        bad)
    for field in ["bridge_tag", "entry_area"]:
        expect_tool_error(
            lambda a: server._player_world_config(
                a, "a", "c"),
            {"world_db": os.path.join(td, "w.db"),
             field: bad},
            "player_connect", field, bad)


def legal_legs(bridge_db):
    # Class 5: legal leg per tool, exact call lists.
    dm, player = server.CTX.session, server.CTX.player
    server.tool_say({"text": " " + LEGAL + " "})
    server.tool_say({"text": LEGAL_BOUNDARY})
    server.tool_dm_runscript({"script": "rgx_" + ASTRAL})
    server.tool_dm_setvar({"name": "var_" + ASTRAL})
    check(dm.calls == [
        ("say", (LEGAL,), {}),
        ("say", (LEGAL_BOUNDARY,), {}),
        ("run_script", ("rgx_" + ASTRAL, 0), {}),
        ("set_var_int", (0, "var_" + ASTRAL, 0), {}),
    ], f"dm legal calls {dm.calls}")

    server.tool_player_say({"text": LEGAL})
    server.tool_player_shout({"text": LEGAL})
    server.tool_player_tell({"text": LEGAL,
                             "player_id": 3})
    server.tool_player_party_say({"text": LEGAL})
    server.tool_player_level_up(
        {"class_id": 1, "hit_die": 8,
         "familiar_name": " Pip " + ASTRAL,
         "companion_name": "Rex " + ASTRAL})
    names = [(n, a) for n, a, _ in player.calls[:4]]
    check(names == [
        ("say", (LEGAL,)), ("shout", (LEGAL,)),
        ("tell", (3, LEGAL)), ("party_say", (LEGAL,)),
    ], f"player legal calls {player.calls}")
    check(all(kw == {} for _, _, kw in player.calls[:4]),
          f"player legal kwargs {player.calls}")
    lu = player.calls[4]
    check(lu[0] == "level_up"
          and lu[2]["familiar_name"] == "Pip " + ASTRAL
          and lu[2]["companion_name"] == "Rex " + ASTRAL,
          f"level_up legal call {lu}")
    check(len(player.calls) == 5,
          f"extra player calls {player.calls}")

    # Legal bridge tools: exact rows land (class 5).
    server.tool_give({"resref": "nw_it_mpotion001",
                      "target_tag": "T" + ASTRAL,
                      "actor_tag": "A" + ASTRAL})
    server.tool_spawn({"resref": "nw_goblin",
                       "target_tag": "S" + ASTRAL,
                       "actor_tag": "A",
                       "location": "area" + ASTRAL
                       + ":1:2:3"})
    server.tool_jump({"location": "area:1:2:3",
                      "actor_tag": "A" + ASTRAL})
    server.tool_freeze({"target_tag": "F" + ASTRAL,
                        "actor_tag": "A"})
    server.tool_inspect({"target_tag": "I" + ASTRAL,
                         "actor_tag": "A"})
    server.tool_player_resolve_tag(
        {"tag": "R" + ASTRAL, "bridge_db": bridge_db,
         "wait_s": 0})
    rows = all_rows(bridge_db)
    got = [(r["action"], r["actor_tag"], r["target_tag"],
            r["location"], r["message"], r["param"],
            r["status"]) for r in rows]
    check(got == [
        ("give", "A" + ASTRAL, "T" + ASTRAL, None, "1",
         "nw_it_mpotion001", "pending"),
        ("spawn", "A", "S" + ASTRAL,
         "area" + ASTRAL + ":1:2:3", None, "nw_goblin",
         "pending"),
        ("jump", "A" + ASTRAL, None, "area:1:2:3", None,
         None, "pending"),
        ("inspect", "", "A" + ASTRAL, None, None, None,
         "pending"),
        ("freeze", "A", "F" + ASTRAL, None, None, None,
         "pending"),
        ("inspect", "A", "I" + ASTRAL, None, None, None,
         "pending"),
        ("inspect", "", "R" + ASTRAL, None, None, None,
         "pending"),
    ], f"legal bridge rows {got}")
    check([r["id"] for r in rows]
          == list(range(1, len(rows) + 1)),
          f"bridge row ids {rows}")


def session_legs():
    # Class 6: per-method refusal+legal, state order,
    # queue census. say is DMSession; party/shout/tell
    # are PlayerSession methods.
    cases = [
        (DMSession, "say", "chat text",
         lambda s, t: s.say(t)),
        (PlayerSession, "party_say", "party chat text",
         lambda s, t: s.party_say(t)),
        (PlayerSession, "shout", "shout text",
         lambda s, t: s.shout(t)),
        (PlayerSession, "tell", "tell text",
         lambda s, t: s.tell(0, t)),
    ]
    for cls, name, what, call in cases:
        sess = cls()
        sess.state = "in-world"
        for bad in BAD:
            try:
                call(sess, bad)
            except SessionError as e:
                want = (f"{what} must be valid Unicode "
                        f"text (no lone surrogates), "
                        f"got {bad!r}")
                check(str(e) == want,
                      f"{name}: {e!r} != {want!r}")
            else:
                raise AssertionError(
                    f"{name} accepted {bad!r}")
        check(sess._chat_queue.qsize() == 0
              and sess._raw_queue.qsize() == 0
              and sess.state == "in-world",
              f"{name} refusal touched session state")
        # State order: encodable check fires before the
        # in-world check; legal text not in-world gets
        # the state refusal, queues untouched.
        sess.state = "disconnected"
        try:
            call(sess, "a" + HI)
        except SessionError as e:
            check("no lone surrogates" in str(e),
                  f"{name} state-order {e!r}")
        else:
            raise AssertionError(
                f"{name} accepted bad while disconnected")
        try:
            call(sess, LEGAL)
        except SessionError as e:
            check("disconnected" in str(e)
                  and "no lone surrogates" not in str(e),
                  f"{name} legal state refusal {e!r}")
        else:
            raise AssertionError(
                f"{name} accepted legal while disconnected")
        check(sess._chat_queue.qsize() == 0
              and sess._raw_queue.qsize() == 0,
              f"{name} disconnected legs queued")
        # Legal leg queues exactly one item carrying
        # the legal text.
        sess.state = "in-world"
        call(sess, LEGAL)
        if name == "say":
            check(sess._chat_queue.qsize() == 1
                  and sess._raw_queue.qsize() == 0
                  and sess._chat_queue.get_nowait()
                  == LEGAL,
                  "say legal queue census")
        else:
            frame = sess._raw_queue.get_nowait()
            check(sess._chat_queue.qsize() == 0
                  and sess._raw_queue.qsize() == 0
                  and LEGAL.encode("utf-8") in frame,
                  f"{name} legal frame {frame!r}")


def bridge_legs():
    # Class 7: surrogate per enqueue field, exact
    # census/contents, fail-after-success, reopen.
    bad = "a" + HI
    with tempfile.TemporaryDirectory() as td:
        db = os.path.join(td, "bridge.db")
        q = BridgeQueue(db)
        try:
            field_legs = [
                ("action", {"action": bad}),
                ("actor_tag",
                 {"action": "inspect", "actor_tag": bad}),
                ("target_tag",
                 {"action": "inspect", "target_tag": bad}),
                ("location",
                 {"action": "inspect", "location": bad}),
                ("message",
                 {"action": "inspect", "message": bad}),
                ("param",
                 {"action": "inspect", "param": bad}),
            ]
            for field, kw in field_legs:
                try:
                    q.enqueue(**kw)
                except BridgeError as e:
                    check(str(e).startswith(
                        f"bridge {field} is not "
                        f"encodable text:")
                        and "surrogates not allowed"
                        in str(e),
                        f"bridge refusal {kw} {e!r}")
                else:
                    raise AssertionError(
                        f"enqueue accepted {kw}")
            check(row_count(db) == 0,
                  "bridge refusal legs landed rows")
            row_id = q.enqueue(
                "inspect", actor_tag="A" + ASTRAL,
                target_tag=LEGAL, location="area:1:2:3",
                message="m" + ASTRAL, param="p")
            row = q.row(row_id)
            check(row_id == 1 and row["id"] == 1
                  and row["actor_tag"] == "A" + ASTRAL
                  and row["action"] == "inspect"
                  and row["target_tag"] == LEGAL
                  and row["location"] == "area:1:2:3"
                  and row["message"] == "m" + ASTRAL
                  and row["param"] == "p"
                  and row["status"] == "pending"
                  and row["result"] is None
                  and row["sent_at"] is None
                  and len(row["created_at"]) == 19,
                  f"legal bridge row {row}")
            check(q.row(row_id - 1) is None
                  and q.row(row_id + 1) is None
                  and row_count(db) == 1,
                  "bridge row census after legal insert")
            # Fail after success: no phantom row, queue
            # still usable.
            try:
                q.enqueue("inspect", target_tag=bad)
            except BridgeError:
                check(True, "fail-after-success refused")
            else:
                raise AssertionError(
                    "enqueue accepted surrogate post-legal")
            check(row_count(db) == 1,
                  "fail-after-success landed a row")
        finally:
            q.close()
        # Close/reopen persistence.
        q = BridgeQueue(db)
        try:
            row = q.row(1)
            check(row is not None
                  and row["target_tag"] == LEGAL
                  and row_count(db) == 1,
                  f"reopen persistence {row}")
            row_id = q.enqueue("inspect",
                               target_tag="second")
            check(row_id == 2 and row_count(db) == 2,
                  "enqueue after reopen")
        finally:
            q.close()


if __name__ == "__main__":
    main()
