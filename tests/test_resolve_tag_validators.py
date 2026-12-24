#!/usr/bin/env python3
"""player_resolve_tag validators: the wait_s /
bridge_db sibling of the dm_roster wait_s wart
closed in PR #165 and the connect family in
PR #166. Bare float() made wait_s=True a 1 s poll
and wait_s=nan a 0 s no-wait via the clamp - both
read back as a flat still-pending false negative,
indistinguishable from a consumer heartbeat that
has not landed. A non-string bridge_db crashed
bare TypeError in os.path.expanduser outside the
tool wrap. Both now refuse pre-enqueue; wait_s=0
(real no-wait), numeric strings, and the 120 s
clamp for large finite waits stay legal. A falsy
non-string bridge_db ([], 0, False) also refuses
(it once slipped the or-chain and silently fell
through to the next DB source while ["x"]
refused), None/"" keeps the omission chain, and
a whitespace-only tag refuses like a missing
one. The tag itself now goes through _tag_arg
(#90): a whitespace-only tag is an omission, so
a real target_tag alias gets its turn instead
of being shadowed by the truthy " " (Glimmer
read pass, Dec 16), and a non-string tag
refuses pre-enqueue rather than falling through
to the alias. A real tag still wins verbatim.

Hardened for the #618 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative
control, so the printed count is identical plain
and -O (class 1). Refusals pin the exact
branch message and prove pre-enqueue on a
configured DB (the file is not even created;
after a legal row, refusals mint nothing and
leave the id sequence undisturbed) (class 2).
wait_s gets the two-sided type/string matrix
plus literal 45.0 default / 120.0 clamp pins via
a fake clock on the pending path (class 3).
bridge_db source precedence is pinned per source
(arg, player_world, CTX.bridge_db,
NWN_BRIDGE_DB, NWN_PLAYER_WORLD_DB), including
the CTX False clear, whitespace/tilde/
nonexistent degradation, and the non-string
second guard for a DB arriving from player_world
(class 4). Tag/alias get full type, blank,
surrogate matrices per spelling, an explicit
shadowed-alias pin (a real tag short-circuits:
the alias is never validated), and exact output
pins (class 5). nth gets its bad/legal matrix
(0 and 999999999 legal, bool/float/string/
overflow refuse) plus the enqueue-param and
resolved-line pins (class 6). The configured-DB
path is witnessed end to end: enqueue row shape,
pending timeout, processing-then-done, refused,
done-with-oid, done-without-oid, and
done-garbage outcomes (class 7).

Run: python3 tests/test_resolve_tag_validators.py
     python3 -O tests/test_resolve_tag_validators.py
"""
import os
import re
import sqlite3
import sys
import tempfile
import threading
import time as real_time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]
NAN = float("nan")
INF = float("inf")
TOOL = "player_resolve_tag"


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(msg)


def static_none(tag):
    return (
        "Static area directory has no authored "
        f"instance of tag '{tag}' either - check the "
        "spelling, or the object is spawned at "
        "runtime. A dm_spawn creature carries its "
        "effective spawn tag (the target_tag given, "
        "or RGX_SPAWN_<spawn row id> when omitted), "
        "never its resref - resolve that tag, or use "
        "the oid from seat perception (#90).")


def no_db_text(tag):
    return (
        "No bridge DB configured (pass bridge_db, "
        "connect the player seat with world_db, or "
        "set NWN_BRIDGE_DB): no live oid can be "
        "resolved from here.\n" + static_none(tag))


def pending_text(tag, row, wait):
    return (
        f"Bridge inspect row #{row} still 'pending' "
        f"after {wait:g} s - the consumer heartbeat "
        "has not landed it; read the row later or "
        "retry with a longer wait_s.\n"
        + static_none(tag))


def exact_out(args, text, is_error, label):
    out = server.tool_player_resolve_tag(args)
    check(out == {"content": [{"type": "text",
                               "text": text}],
                  "isError": is_error},
          f"{label}: {out!r} != {text!r} "
          f"isError={is_error}")
    return out


def rows(path):
    """Full queue tuples, or None if no DB file."""
    if not os.path.exists(path):
        return None
    conn = sqlite3.connect(path)
    try:
        return conn.execute(
            "SELECT id, actor_tag, action, target_tag,"
            " location, message, param, status, result"
            " FROM bridge_action_queue ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


def refusal(args, msg, label, absent=None,
            unchanged=None):
    try:
        out = server.tool_player_resolve_tag(args)
    except server.ToolError as e:
        check(str(e) == msg,
              f"{label}: {str(e)!r} != {msg!r}")
    else:
        check(False, f"{label}: accepted {args!r} "
                     f"-> {out!r}")
    if absent is not None:
        check(not os.path.exists(absent),
              f"{label}: DB file created pre-refusal "
              f"at {absent}")
    if unchanged is not None:
        path, want = unchanged
        check(rows(path) == want,
              f"{label}: queue mutated "
              f"{rows(path)!r} != {want!r}")


def wait_msg(value, lo=False):
    return (f"{TOOL} 'wait_s' must be a finite "
            "number" + (" >= 0" if lo else "")
            + f", got {value!r}")


def tag_msg(key, value):
    return (f"{TOOL} {key!r} must be a string tag, "
            f"got {value!r} - a non-string tag "
            "coerces in the TEXT row column to a tag "
            "the caller never named")


def surrogate_msg(key, value):
    return (f"{TOOL} {key!r} must be valid Unicode "
            "text (no lone surrogates - it cannot be "
            "encoded for the wire or the bridge DB), "
            f"got {value!r}")


NEEDS = (f"{TOOL} needs 'tag' (the object Tag to "
         "resolve)")
NTH_MSG = (f"{TOOL} 'nth' must be an integer "
           "between 0 and 999999999 (the consumer "
           "refuses a longer nth outright)")

BAD_TYPES = [123, -7, 0, True, False, 1.5, -2.5,
             NAN, INF, -INF, ["x"], ("x",), {"x"},
             {"x": 1}, b"x", bytearray(b"x")]
BLANKS = [" ", "   ", "\t", "\n", "\r", "\v", "\f",
          "\u00a0", "\u2003", " \t\n "]


class FakeClock:
    """First time() is the deadline base; every
    later call is past any clamped deadline, so
    the pending leg reports its wait without
    really waiting. sleep() must never fire."""

    def __init__(self):
        self.calls = 0
        self.sleeps = []

    def time(self):
        self.calls += 1
        return 1000.0 if self.calls == 1 else 99999.0

    def sleep(self, secs):
        self.sleeps.append(secs)


def outcome_leg(tmp, name, status, result, label,
                want_text, want_error, nth=2,
                via_processing=False):
    """Fresh DB; a consumer thread lands the row
    outcome while the tool polls it."""
    path = os.path.join(tmp, name)
    done = []

    def consumer():
        deadline = real_time.time() + 10
        while real_time.time() < deadline:
            if os.path.exists(path):
                try:
                    conn = sqlite3.connect(path)
                    try:
                        got = conn.execute(
                            "SELECT id FROM "
                            "bridge_action_queue"
                        ).fetchall()
                        if got:
                            if via_processing:
                                conn.execute(
                                    "UPDATE "
                                    "bridge_action_queue"
                                    " SET status="
                                    "'processing' "
                                    "WHERE id=?",
                                    (got[-1][0],))
                                conn.commit()
                                real_time.sleep(0.7)
                            conn.execute(
                                "UPDATE "
                                "bridge_action_queue "
                                "SET status=?, "
                                "result=? WHERE id=?",
                                (status, result,
                                 got[-1][0]))
                            conn.commit()
                            done.append(got[-1][0])
                            return
                    finally:
                        conn.close()
                except sqlite3.Error:
                    pass
            real_time.sleep(0.02)

    thread = threading.Thread(target=consumer)
    thread.start()
    try:
        exact_out({"tag": "RGX_NOPE",
                   "bridge_db": path,
                   "wait_s": 10, "nth": nth},
                  want_text, want_error, label)
    finally:
        thread.join(timeout=12)
    check(done == [1],
          f"{label}: consumer landed {done!r}")
    check(rows(path) == [(
        1, "", "inspect", "RGX_NOPE", None, None,
        str(nth), status, result)],
        f"{label}: row {rows(path)!r}")


def main():
    # Class 1 negative control: check() raises.
    saved_checks = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check() did not raise")
    CHECKS[0] = saved_checks
    check(True, "negative control raised")

    env_keys = ("NWN_BRIDGE_DB", "NWN_PLAYER_WORLD_DB",
                "HOME")
    saved_env = {k: os.environ.get(k)
                 for k in env_keys}
    saved_ctx = (server.CTX.bridge_db,
                 server.CTX.player_world)
    saved_time = server.time
    for k in ("NWN_BRIDGE_DB", "NWN_PLAYER_WORLD_DB"):
        os.environ.pop(k, None)
    server.CTX.bridge_db = None
    server.CTX.player_world = None
    try:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = os.path.realpath(tmp)
            guard = os.path.join(tmp, "guard.db")

            # Class 2/3: wait_s bad matrix, exact
            # branch messages, pre-enqueue proof
            # (configured DB file never created).
            wait_bad = [
                (True, False), (False, False),
                (NAN, True), (INF, True), (-INF, True),
                (-1, True), (-0.5, True),
                ([], False), ({}, False),
                ("soon", False), ("", False),
                (" ", False), ("-1", True),
                ("nan", True), ("inf", True),
                ("-inf", True), ("1e999", True),
                (10 ** 400, False),
            ]
            for value, lo in wait_bad:
                refusal(
                    {"tag": "RGX_NOPE",
                     "bridge_db": guard,
                     "wait_s": value},
                    wait_msg(value, lo),
                    f"wait_s bad {value!r}",
                    absent=guard)

            # Class 2/4: bridge_db arg bad matrix.
            for value in BAD_TYPES:
                refusal(
                    {"tag": "RGX_NOPE",
                     "bridge_db": value},
                    f"{TOOL} 'bridge_db' must be a "
                    f"string, got {value!r}",
                    f"bridge_db bad {value!r}",
                    absent=guard)
            for value in ("\ud800", "db\udfff",
                          "\udc00x"):
                refusal(
                    {"tag": "RGX_NOPE",
                     "bridge_db": value},
                    surrogate_msg("bridge_db", value),
                    f"bridge_db surrogate {value!r}",
                    absent=guard)

            # Class 2/5: tag/target_tag bad matrix
            # per spelling; a non-string tag refuses
            # instead of falling through to a real
            # alias, and vice versa when the primary
            # is an omission form.
            for value in BAD_TYPES:
                refusal(
                    {"tag": value,
                     "target_tag": "RGX_ALIAS",
                     "bridge_db": guard},
                    tag_msg("tag", value),
                    f"tag bad {value!r}", absent=guard)
                refusal(
                    {"tag": " ",
                     "target_tag": value,
                     "bridge_db": guard},
                    tag_msg("target_tag", value),
                    f"alias bad {value!r}",
                    absent=guard)
            for value in ("\ud800", "tag\udfff"):
                refusal(
                    {"tag": value,
                     "bridge_db": guard},
                    surrogate_msg("tag", value),
                    f"tag surrogate {value!r}",
                    absent=guard)
                refusal(
                    {"target_tag": value,
                     "bridge_db": guard},
                    surrogate_msg("target_tag", value),
                    f"alias surrogate {value!r}",
                    absent=guard)
            # Blank/missing on both spellings.
            for args in ([{}] + [{"tag": b}
                                 for b in BLANKS]
                         + [{"target_tag": b}
                            for b in BLANKS]
                         + [{"tag": b1,
                             "target_tag": b2}
                            for b1, b2 in zip(
                                BLANKS,
                                reversed(BLANKS))]
                         + [{"tag": None},
                            {"tag": ""}]):
                refusal({**args, "bridge_db": guard},
                        NEEDS, f"missing tag {args!r}",
                        absent=guard)

            # Class 2/6: nth bad matrix (0 is legal;
            # the consumer bound is 0..999999999).
            for value in (-1, -999999999, 1000000000,
                          10 ** 30, True, False, 1.0,
                          2.5, NAN, INF, "0", "2", "",
                          [], {}, b"2"):
                refusal(
                    {"tag": "RGX_NOPE", "nth": value,
                     "bridge_db": guard},
                    NTH_MSG, f"nth bad {value!r}",
                    absent=guard)

            # Class 5: legal no-DB legs, exact full
            # output. Omission forms fall back to a
            # real alias; a real tag wins verbatim,
            # padded spaces included; a real tag
            # shadows the alias entirely - a bad or
            # surrogate alias is never validated
            # (pinned current behaviour).
            legal = [
                ({"tag": "RGX_NOPE"}, "RGX_NOPE"),
                ({"tag": " ", "target_tag": "RGX_A"},
                 "RGX_A"),
                ({"tag": "\t\n", "target_tag": "RGX_A"},
                 "RGX_A"),
                ({"tag": "", "target_tag": "RGX_A"},
                 "RGX_A"),
                ({"tag": None, "target_tag": "RGX_A"},
                 "RGX_A"),
                ({"target_tag": "RGX_A"}, "RGX_A"),
                ({"tag": "RGX_PRIMARY",
                  "target_tag": "RGX_A"}, "RGX_PRIMARY"),
                ({"tag": "RGX_PRIMARY",
                  "target_tag": 123}, "RGX_PRIMARY"),
                ({"tag": "RGX_PRIMARY",
                  "target_tag": "\ud800"},
                 "RGX_PRIMARY"),
                ({"tag": " RGX_PAD "}, " RGX_PAD "),
            ]
            for args, want in legal:
                exact_out(args, no_db_text(want), True,
                          f"legal no-db {args!r}")
            # Legal wait/bridge_db/nth shapes on the
            # no-DB path answer identically.
            for extra in ({"wait_s": 0},
                          {"wait_s": "0"},
                          {"wait_s": 0.5},
                          {"wait_s": "0.5"},
                          {"wait_s": 120},
                          {"wait_s": 999},
                          {"wait_s": None},
                          {"bridge_db": ""},
                          {"bridge_db": None},
                          {"nth": 0}, {"nth": 1},
                          {"nth": 999999999},
                          {"nth": None}):
                exact_out({"tag": "RGX_NOPE", **extra},
                          no_db_text("RGX_NOPE"), True,
                          f"legal shape {extra!r}")

            # Class 3: default/clamp/fractional pins
            # on the configured pending path, fake
            # clock so no leg really waits.
            clock_cases = [
                ({}, 45.0), ({"wait_s": None}, 45.0),
                ({"wait_s": 0}, 0.0),
                ({"wait_s": 0.5}, 0.5),
                ({"wait_s": "2.5"}, 2.5),
                ({"wait_s": 120}, 120.0),
                ({"wait_s": 120.000001}, 120.0),
                ({"wait_s": 999}, 120.0),
                ({"wait_s": "999"}, 120.0),
                # Audit correction: float() accepts a
                # numeric bytes wait, so b"2.5" is a
                # legal 2.5 s wait, pinned as current
                # behaviour rather than a refusal.
                ({"wait_s": b"2.5"}, 2.5),
            ]
            for i, (extra, want_wait) in enumerate(
                    clock_cases):
                path = os.path.join(
                    tmp, f"clock{i}.db")
                clock = FakeClock()
                server.time = clock
                try:
                    exact_out(
                        {"tag": "RGX_NOPE",
                         "bridge_db": path, **extra},
                        pending_text("RGX_NOPE", 1,
                                     want_wait),
                        True, f"clock {extra!r}")
                finally:
                    server.time = saved_time
                check(clock.sleeps == [],
                      f"clock {extra!r}: slept "
                      f"{clock.sleeps!r}")
                check(rows(path) == [(
                    1, "", "inspect", "RGX_NOPE",
                    None, None, None, "pending",
                    None)],
                    f"clock {extra!r}: row "
                    f"{rows(path)!r}")

            # Class 4: bridge_db precedence, peeling
            # one source at a time. Each leg uses
            # fresh DB paths; only the winning
            # source file may be created.
            def precedence(label, setup, winner):
                paths = {
                    k: os.path.join(
                        tmp, f"{label}-{k}.db")
                    for k in ("arg", "world", "ctx",
                              "envb", "envw")}
                server.CTX.bridge_db = paths["ctx"]
                server.CTX.player_world = {
                    "db": paths["world"]}
                os.environ["NWN_BRIDGE_DB"] = (
                    paths["envb"])
                os.environ["NWN_PLAYER_WORLD_DB"] = (
                    paths["envw"])
                args = {"tag": "RGX_NOPE",
                        "bridge_db": paths["arg"],
                        "wait_s": 0}
                setup(paths, args)
                try:
                    if winner is None:
                        exact_out(
                            args,
                            no_db_text("RGX_NOPE"),
                            True, f"precedence {label}")
                    else:
                        exact_out(
                            args,
                            pending_text("RGX_NOPE",
                                         1, 0.0),
                            True, f"precedence {label}")
                finally:
                    server.CTX.bridge_db = None
                    server.CTX.player_world = None
                    os.environ.pop("NWN_BRIDGE_DB",
                                   None)
                    os.environ.pop(
                        "NWN_PLAYER_WORLD_DB", None)
                for key, path in paths.items():
                    if key == winner:
                        check(rows(path) == [(
                            1, "", "inspect",
                            "RGX_NOPE", None, None,
                            None, "pending", None)],
                            f"precedence {label}: "
                            f"winner row {rows(path)!r}")
                    else:
                        check(not os.path.exists(path),
                              f"precedence {label}: "
                              f"{key} file created")

            precedence("all", lambda p, a: None, "arg")
            precedence(
                "noarg",
                lambda p, a: a.update(
                    bridge_db=""), "world")
            precedence(
                "noworld",
                lambda p, a: (
                    a.update(bridge_db=None),
                    setattr(server.CTX, "player_world",
                            {})),
                "ctx")
            precedence(
                "noctx",
                lambda p, a: (
                    a.update(bridge_db=""),
                    setattr(server.CTX, "player_world",
                            None),
                    setattr(server.CTX, "bridge_db",
                            None)),
                "envb")
            # CTX False is an explicit clear: it
            # suppresses NWN_BRIDGE_DB and the chain
            # falls to NWN_PLAYER_WORLD_DB.
            precedence(
                "ctxfalse",
                lambda p, a: (
                    a.update(bridge_db=""),
                    setattr(server.CTX, "player_world",
                            None),
                    setattr(server.CTX, "bridge_db",
                            False)),
                "envw")
            precedence(
                "envwonly",
                lambda p, a: (
                    a.update(bridge_db=""),
                    setattr(server.CTX, "player_world",
                            None),
                    setattr(server.CTX, "bridge_db",
                            None),
                    os.environ.__setitem__(
                        "NWN_BRIDGE_DB", "  ")),
                "envw")
            precedence(
                "none",
                lambda p, a: (
                    a.update(bridge_db=""),
                    setattr(server.CTX, "player_world",
                            None),
                    setattr(server.CTX, "bridge_db",
                            None),
                    os.environ.__setitem__(
                        "NWN_BRIDGE_DB", "  "),
                    os.environ.__setitem__(
                        "NWN_PLAYER_WORLD_DB", "\t")),
                None)
            # Env values strip edge whitespace.
            strip_path = os.path.join(tmp, "strip.db")
            os.environ["NWN_PLAYER_WORLD_DB"] = (
                f"  {strip_path}  ")
            try:
                exact_out({"tag": "RGX_NOPE",
                           "wait_s": 0},
                          pending_text("RGX_NOPE", 1,
                                       0.0),
                          True, "env strip")
            finally:
                os.environ.pop("NWN_PLAYER_WORLD_DB",
                               None)
            check(rows(strip_path) is not None
                  and len(rows(strip_path)) == 1,
                  "env strip: row missing")

            # Class 4: falsy player_world db falls
            # through; truthy non-string hits the
            # second guard pre-enqueue; a non-string
            # CTX.bridge_db is ignored by _bridge_db
            # and the env source supplies the DB.
            for falsy in ("", None, False, 0, [], {}):
                server.CTX.player_world = {"db": falsy}
                try:
                    exact_out({"tag": "RGX_NOPE"},
                              no_db_text("RGX_NOPE"),
                              True,
                              f"world falsy {falsy!r}")
                finally:
                    server.CTX.player_world = None
            for bad in (123, ["x"], True, 1.5):
                server.CTX.player_world = {"db": bad}
                try:
                    refusal(
                        {"tag": "RGX_NOPE"},
                        f"{TOOL} 'bridge_db' must be "
                        f"a path string, got {bad!r} - "
                        "a non-string crashed bare in "
                        "expanduser outside the tool "
                        "wrap, before any row was "
                        "queued",
                        f"world db bad {bad!r}",
                        absent=guard)
                finally:
                    server.CTX.player_world = None
            ctx_env = os.path.join(tmp, "ctx-env.db")
            server.CTX.bridge_db = 123
            os.environ["NWN_BRIDGE_DB"] = ctx_env
            try:
                exact_out({"tag": "RGX_NOPE",
                           "wait_s": 0},
                          pending_text("RGX_NOPE", 1,
                                       0.0),
                          True, "ctx non-string ignored")
            finally:
                server.CTX.bridge_db = None
                os.environ.pop("NWN_BRIDGE_DB", None)
            check(len(rows(ctx_env) or []) == 1,
                  "ctx non-string: env row missing")

            # Class 4: whitespace-only arg does NOT
            # fall through - it is a real (bad) path
            # and degrades to Bridge-unavailable;
            # tilde expands against HOME; a missing
            # parent dir degrades the same way, no
            # file minted either way.
            world_path = os.path.join(tmp, "ws-world.db")
            server.CTX.player_world = {"db": world_path}
            try:
                exact_out(
                    {"tag": "RGX_NOPE",
                     "bridge_db": " "},
                    "Bridge inspect unavailable: "
                    "bridge DB path must name a real "
                    "database file, got ' '\n"
                    + static_none("RGX_NOPE"),
                    True, "whitespace bridge_db")
            finally:
                server.CTX.player_world = None
            check(not os.path.exists(world_path),
                  "whitespace bridge_db fell through")
            os.environ["HOME"] = tmp
            try:
                exact_out(
                    {"tag": "RGX_NOPE",
                     "bridge_db": "~/tilde.db",
                     "wait_s": 0},
                    pending_text("RGX_NOPE", 1, 0.0),
                    True, "tilde bridge_db")
            finally:
                if saved_env["HOME"] is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = saved_env["HOME"]
            check(len(rows(os.path.join(
                tmp, "tilde.db")) or []) == 1,
                "tilde bridge_db: row missing")
            missing_parent = os.path.join(
                tmp, "no-such-dir", "q.db")
            exact_out(
                {"tag": "RGX_NOPE",
                 "bridge_db": missing_parent},
                "Bridge inspect unavailable: bridge "
                "DB directory does not exist: "
                + os.path.dirname(missing_parent)
                + "\n" + static_none("RGX_NOPE"),
                True, "missing parent bridge_db")
            check(not os.path.exists(missing_parent),
                  "missing parent: file minted")

            # Class 6/7: enqueue shape + nth param
            # pins, duplicate legal calls queue
            # twice, refusals interleaved after legal
            # rows mint nothing and leave ids alone.
            main_db = os.path.join(tmp, "main.db")
            for nth, param in ((None, None), (0, "0"),
                               (999999999,
                                "999999999")):
                args = {"tag": "RGX_NOPE",
                        "bridge_db": main_db,
                        "wait_s": 0}
                if nth is not None:
                    args["nth"] = nth
                row_id = len(rows(main_db) or []) + 1
                exact_out(
                    args,
                    pending_text("RGX_NOPE", row_id,
                                 0.0),
                    True, f"enqueue nth {nth!r}")
                check(rows(main_db)[-1] == (
                    row_id, "", "inspect", "RGX_NOPE",
                    None, None, param, "pending",
                    None),
                    f"enqueue nth {nth!r}: "
                    f"{rows(main_db)[-1]!r}")
            before = rows(main_db)
            for args, msg, label in (
                    ({"tag": "RGX_NOPE",
                      "bridge_db": main_db,
                      "wait_s": NAN},
                     wait_msg(NAN, True),
                     "refusal after legal wait"),
                    ({"tag": 123,
                      "bridge_db": main_db},
                     tag_msg("tag", 123),
                     "refusal after legal tag"),
                    ({"tag": "RGX_NOPE", "nth": -1,
                      "bridge_db": main_db},
                     NTH_MSG,
                     "refusal after legal nth")):
                refusal(args, msg, label,
                        unchanged=(main_db, before))
            exact_out({"tag": "RGX_NOPE",
                       "bridge_db": main_db,
                       "wait_s": 0},
                      pending_text("RGX_NOPE",
                                   len(before) + 1,
                                   0.0),
                      True, "legal after refusals")
            stamps_conn = sqlite3.connect(main_db)
            try:
                stamps = [r[0] for r in
                          stamps_conn.execute(
                              "SELECT created_at FROM "
                              "bridge_action_queue "
                              "ORDER BY id")]
            finally:
                stamps_conn.close()
            check(len(stamps) == len(before) + 1,
                  f"created_at count {len(stamps)}")
            check(all(
                isinstance(s, str) and re.fullmatch(
                    r"\d{4}-\d{2}-\d{2} "
                    r"\d{2}:\d{2}:\d{2}", s)
                for s in stamps),
                f"created_at shapes {stamps!r}")

            # Class 7: configured outcomes.
            outcome_leg(
                tmp, "done.db", "done",
                "RESULT:oid:00000123 type:1 "
                "loc:AreaTag:1.00:2.50:-3.00 nth:2",
                "done oid",
                "Tag 'RGX_NOPE' nth 2 resolves LIVE "
                "to object 0x00000123 (291), type 1, "
                "at AreaTag:1.00:2.50:-3.00 (bridge "
                "inspect row #1, server-side "
                "GetObjectByTag at the consumer "
                "heartbeat). Use this oid for "
                "player_attack / player_use / cast "
                "targets.",
                False)
            outcome_leg(
                tmp, "processing.db", "done",
                "oid:0000002a",
                "processing then done bare oid",
                "Tag 'RGX_NOPE' nth 2 resolves LIVE "
                "to object 0x0000002a (42) (bridge "
                "inspect row #1, server-side "
                "GetObjectByTag at the consumer "
                "heartbeat). Use this oid for "
                "player_attack / player_use / cast "
                "targets.",
                False, via_processing=True)
            outcome_leg(
                tmp, "refused.db", "refused",
                "no such tag", "refused outcome",
                "Tag 'RGX_NOPE' does not resolve "
                "live: bridge inspect row #1 "
                "refused: no such tag\n"
                + static_none("RGX_NOPE"), True)
            outcome_leg(
                tmp, "garbage.db", "done", "garbage",
                "done garbage",
                "Bridge inspect row #1 finished but "
                "its result carries no oid: "
                "'garbage'\n"
                + static_none("RGX_NOPE"), True)
            no_oid = ("done: inspect type=creature "
                      "tag=RGX_NOPE name=\"Nope\" "
                      "resref=commoner003 "
                      "area=AreaTag pos=(1.0,2.0,3.0) "
                      "hp=5/5 pc=0 nth=2")
            outcome_leg(
                tmp, "no-oid.db", "done", no_oid,
                "done no oid",
                "Tag 'RGX_NOPE' exists LIVE "
                "(creature at AreaTag:1.00:2.00:"
                "3.00, bridge inspect row #1) but "
                "the deployed consumer result "
                "carries NO oid - tag->oid cannot "
                "complete until the consumer "
                "reports it again (the oid: form). "
                f"Raw: {no_oid}\n"
                + static_none("RGX_NOPE"),
                True)
    finally:
        server.time = saved_time
        (server.CTX.bridge_db,
         server.CTX.player_world) = saved_ctx
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check(server.CTX.bridge_db == saved_ctx[0],
          "CTX.bridge_db not restored")
    check(server.CTX.player_world == saved_ctx[1],
          "CTX.player_world not restored")
    check(server.time is saved_time,
          "server.time not restored")
    for k, v in saved_env.items():
        check(os.environ.get(k) == v,
              f"{k} not restored")
    print("test_resolve_tag_validators ok "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
