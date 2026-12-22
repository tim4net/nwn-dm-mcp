#!/usr/bin/env python3
"""dm_spawn effective-tag contract (#90 residual 3).

The consumer (module-scripts/rgx_bridge_dm.nss DoDmSpawn) creates
the creature with an explicit Tag: the caller target_tag, or
RGX_SPAWN_<rowid> when omitted. The resref is not the Tag -
inspecting by resref refused "no such tag" in the #39 witness
(bridge row 627). tool_spawn must therefore name the effective
tag in its queued reply so no caller has to guess.

Audit-hardened (#538): every verdict goes through check() /
check_eq() with an explicit counter, so the verdict survives
python3 -O (bare asserts vanish there and the old PASS print was
unconditional); an AST self-check pins zero bare asserts in this
file. Replies are pinned as exact full text bound to the exact
row id, every bridge row column is selected and pinned per leg
(actor_tag/location storage forms included), refusals pin the
exact ToolError message with the row count unchanged, and the
bridge-failure / db-precedence / registry / consumer-default
surfaces are witnessed instead of inferred.

Residuals pinned as-is so a change is a visible diff, not
endorsed as contract: a whitespace-only or space-containing
resref still queues (the consumer then refuses it as a missing
template - a doomed row the reply still promises a tag for),
and an explicit target_tag colliding with the RGX_SPAWN_<id>
pattern, or duplicated across spawns, queues verbatim (the
consumer same-resref already-spawned / tag-exists verdicts,
cross-checked below, are where that resolves).

Run: python3 tests/test_dm_spawn_tag.py
"""
import ast
import os
import re
import shutil
import sqlite3
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.server import ToolError  # noqa: E402

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + str(label))


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "check failed: %s\n got: %r\nwant: %r"
            % (label, got, want))


def _rows(path):
    if not os.path.exists(path):
        return []
    con = sqlite3.connect(path)
    try:
        return con.execute(
            "SELECT id, created_at, actor_tag, action,"
            " target_tag, location, message, param, status,"
            " result, sent_at"
            " FROM bridge_action_queue ORDER BY id"
        ).fetchall()
    finally:
        con.close()


def _pin_row(row, row_id, actor, target, location, param, label):
    check_eq(len(row), 11, label + " row width")
    check_eq(row[0], row_id, label + " id")
    check(re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",
                       row[1]) is not None,
          label + " created_at shape %r" % (row[1],))
    check_eq(row[2], actor, label + " actor_tag")
    check_eq(row[3], "spawn", label + " action")
    check_eq(row[4], target, label + " target_tag")
    check_eq(row[5], location, label + " location")
    check_eq(row[6], None, label + " message")
    check_eq(row[7], param, label + " param")
    check_eq(row[8], "pending", label + " status")
    check_eq(row[9], None, label + " result")
    check_eq(row[10], None, label + " sent_at")


def _reply_text(res, label):
    check_eq(sorted(res.keys()), ["content", "isError"],
             label + " reply keys")
    check(type(res["isError"]) is bool,
          label + " isError is bool")
    check_eq(len(res["content"]), 1, label + " content blocks")
    check_eq(sorted(res["content"][0].keys()), ["text", "type"],
             label + " content keys")
    check_eq(res["content"][0]["type"], "text",
             label + " content type")
    check(type(res["content"][0]["text"]) is str,
          label + " text is str")
    return res["content"][0]["text"]


def _expected_reply(row_id, db, effective, resref, default):
    return (
        "Queued bridge action 'spawn' as row #%d "
        "(status 'pending') in %s. A server-side consumer "
        "executes or refuses it on its heartbeat; the row's "
        "status/result fields record the outcome. "
        "Effective spawn tag: '%s'%s - the creature carries "
        "that Tag, not its resref '%s'. Once the row is "
        "'done', reach it by tag with dm_inspect / "
        "player_resolve_tag target_tag='%s' (resolving by "
        "resref refuses); the oid from seat perception is "
        "the other handle."
        % (row_id, db, effective,
           " (consumer default for this row; no target_tag "
           "given)" if default else "",
           resref, effective))


def _spawn_ok(args, db, row_id, actor, target, location, label):
    before = _rows(db)
    res = server.tool_spawn(args)
    check_eq(res["isError"], False, label + " isError")
    rows = _rows(db)
    check_eq(len(rows), len(before) + 1, label + " one new row")
    check_eq(rows[:-1], before, label + " prior rows untouched")
    _pin_row(rows[-1], row_id, actor, target, location,
             args["resref"], label)
    effective = target if target else "RGX_SPAWN_%d" % row_id
    check_eq(_reply_text(res, label),
             _expected_reply(row_id, db, effective,
                             args["resref"], not target),
             label + " exact reply bound to row")
    return rows[-1]


def _refuses(args, db, want_msg, label):
    before = _rows(db)
    try:
        server.tool_spawn(args)
    except ToolError as e:
        check_eq(str(e), want_msg, label + " exact message")
    else:
        raise AssertionError(label + " did not refuse")
    check_eq(_rows(db), before, label + " no row enqueued")


def _bridge_error(args, want_text, label):
    res = server.tool_spawn(args)
    check_eq(res["isError"], True, label + " isError")
    check_eq(_reply_text(res, label), want_text,
             label + " exact error text")


def _surrogate_msg(key, value):
    return ("dm_spawn %r must be valid Unicode text (no lone "
            "surrogates - it cannot be encoded for the wire "
            "or the bridge DB), got %r" % (key, value))


def main():
    # AST self-check: no bare assert may carry a verdict.
    with open(os.path.realpath(__file__),
              encoding="utf-8") as f:
        tree = ast.parse(f.read())
    check_eq([n.lineno for n in ast.walk(tree)
              if isinstance(n, ast.Assert)], [],
             "zero bare asserts in this file")

    # Registry surface: one dm_spawn entry, exact schema,
    # description contract, handler identity.
    entries = [t for t in server.TOOLS
               if t["name"] == "dm_spawn"]
    check_eq(len(entries), 1, "exactly one dm_spawn registry entry")
    entry = entries[0]
    check(entry["handler"] is server.tool_spawn,
          "registry handler is tool_spawn")
    check(server._TOOL_MAP["dm_spawn"] is entry,
          "tool map entry identity")
    check_eq(entry["inputSchema"], {
        "type": "object",
        "properties": {
            "resref": {"type": "string"},
            "target_tag": {"type": "string"},
            "location": {"type": "string"},
            "actor_tag": {"type": "string"},
        },
        "required": ["resref"],
    }, "registry inputSchema exact")
    check_eq(entry["description"],
             "Queue a server-side bridge action: spawn "
             "a template resref (optionally at a "
             "location, with a tag). The creature "
             "carries target_tag as its Tag, or "
             "RGX_SPAWN_<row id> when target_tag is "
             "omitted - never its resref; the queued "
             "reply names the effective tag, which "
             "dm_inspect / player_resolve_tag reach "
             "once the row is 'done' (#90). Writes "
             "one 'pending' row to "
             "bridge_action_queue.",
             "registry description exact")

    # Consumer cross-check: the .nss default the reply
    # promises, explicit-Tag creation, and the collision /
    # refusal verdicts the queue side defers to it.
    with open(os.path.join(
            ROOT, "module-scripts", "rgx_bridge_dm.nss"),
            encoding="utf-8") as f:
        whole_nss = f.read()
    start = whole_nss.index("string DoDmSpawn(")
    end = whole_nss.index("\n// freeze", start)
    nss = whole_nss[start:end]
    check_eq(whole_nss.count("RGX_SPAWN_"), 1,
             "consumer default prefix appears once in file")
    for needle, label in [
            ('if (sTag == "") sTag = "RGX_SPAWN_" + '
             "IntToString(nRowId);", "consumer default tag"),
            ("CreateObject(OBJECT_TYPE_CREATURE, sParam, "
             "lSpawn, FALSE, sTag)", "consumer explicit Tag"),
            ('return "tag already exists: " + sTag;',
             "consumer collision refusal"),
            ('" (already spawned)"',
             "consumer same-resref collision"),
            ('if (sParam == "") return "spawn needs a '
             'resref in param";', "consumer empty resref"),
            ('if (GetStringLength(sParam) > 16) return '
             '"bad resref: " + sParam;',
             "consumer long resref"),
            ('return "no such actor: " + sActorTag;',
             "consumer actor refusal"),
            ('return "bad location: " + sLocation;',
             "consumer location refusal")]:
        check_eq(nss.count(needle), 1, label + " exactly once")
    check_eq(nss.count("RGX_SPAWN_"), 1,
             "consumer default prefix once in DoDmSpawn")

    tmp = tempfile.mkdtemp(prefix="dm-spawn-tag-")
    db = os.path.join(tmp, "bridge.sqlite3")
    old_db = server.CTX.bridge_db
    old_env = os.environ.pop("NWN_BRIDGE_DB", None)
    server.CTX.bridge_db = db
    try:
        # Default tag, explicit tag with every column set,
        # explicit-None omission: exact reply + full row.
        _spawn_ok({"resref": "commoner003"}, db, 1,
                  "", None, None, "default tag")
        _spawn_ok({"resref": "nw_goblin",
                   "target_tag": "spike_goblin",
                   "location": "area1:-1.5:.5:5.",
                   "actor_tag": "DM One"},
                  db, 2, "DM One", "spike_goblin",
                  "area1:-1.5:.5:5.", "explicit tag full row")
        _spawn_ok({"resref": "nw_goblin", "target_tag": None,
                   "location": None, "actor_tag": None},
                  db, 3, "", None, None, "explicit None omission")
        # Legal-empty location stores "" (distinct from the
        # None above); empty/whitespace actor stores "".
        _spawn_ok({"resref": "nw_goblin", "location": "",
                   "actor_tag": ""},
                  db, 4, "", None, "", "legal-empty location")
        _spawn_ok({"resref": "nw_goblin", "actor_tag": "  \t"},
                  db, 5, "", None, None, "whitespace actor omission")
        # Exactly-16 resref boundary: row param + reply tag.
        _spawn_ok({"resref": "a" * 16}, db, 6,
                  "", None, None, "16-char resref boundary")
        # Quoting: quote/newline/unicode and edge-space tags
        # ride verbatim into row and reply.
        _spawn_ok({"resref": "nw_goblin",
                   "target_tag": "a'b\nc\u00e9"},
                  db, 7, "", "a'b\nc\u00e9", None,
                  "quoted unicode target_tag")
        _spawn_ok({"resref": "nw_goblin",
                   "target_tag": " my tag "},
                  db, 8, "", " my tag ", None,
                  "edge-space target_tag verbatim")
        # Collision-pattern and duplicate explicit tags
        # queue verbatim (residual, see docstring).
        _spawn_ok({"resref": "nw_goblin",
                   "target_tag": "RGX_SPAWN_1"},
                  db, 9, "", "RGX_SPAWN_1", None,
                  "collision-pattern target_tag")
        _spawn_ok({"resref": "nw_goblin",
                   "target_tag": "RGX_SPAWN_1"},
                  db, 10, "", "RGX_SPAWN_1", None,
                  "duplicate target_tag")
        # Area tag with spaces: format only is refused
        # here, existence is the consumer call.
        _spawn_ok({"resref": "nw_goblin",
                   "location": "my area:1:2:3"},
                  db, 11, "", None, "my area:1:2:3",
                  "area tag with spaces")
        # Residual pinned as-is: whitespace / space-bearing
        # resrefs queue; the consumer refuses the template.
        _spawn_ok({"resref": "   "}, db, 12,
                  "", None, None, "whitespace resref residual")
        _spawn_ok({"resref": "nw goblin"}, db, 13,
                  "", None, None, "space resref residual")
        check_eq(len(_rows(db)), 13, "13 queued rows")

        # Refusal matrices: exact message, no row.
        target_msg = ("dm_spawn 'target_tag' must be a "
                      "non-empty string when given (omit it "
                      "for the consumer default tag)")
        for bad in ("", " ", " \t\n", 7, True, 1.5,
                    ["x"], {"x": 1}):
            _refuses({"resref": "nw_goblin", "target_tag": bad},
                     db, target_msg,
                     "target_tag %r refuses" % (bad,))
        _refuses({"resref": "nw_goblin",
                  "target_tag": "\ud800"},
                 db, _surrogate_msg("target_tag", "\ud800"),
                 "target_tag surrogate refuses")

        needs_msg = ("dm_spawn needs 'resref' "
                     "(the template to spawn)")
        for args, label in [({}, "missing resref"),
                            ({"resref": ""}, "empty resref"),
                            ({"resref": None}, "None resref"),
                            ({"resref": 0}, "zero resref"),
                            ({"resref": False}, "False resref")]:
            _refuses(args, db, needs_msg, label + " refuses")
        for bad in ("a" * 17, 7, True, 1.5,
                    ["nw_goblin"], {"x": 1}):
            _refuses({"resref": bad}, db,
                     "dm_spawn 'resref' must be a string of "
                     "at most 16 characters (the consumer "
                     "refuses longer resrefs outright); "
                     "got %r" % (bad,),
                     "resref %r refuses" % (bad,))
        _refuses({"resref": "\ud800"}, db,
                 _surrogate_msg("resref", "\ud800"),
                 "resref surrogate refuses")

        for bad in ("area:1:2", "area:1:2:3:4", ":1:2:3",
                    "area:x:2:3", "area:1e3:2:3",
                    "area:+1:2:3", "area: 1:2:3",
                    "area:1 :2:3", "area:nan:2:3",
                    "area:inf:2:3", "area:-inf:2:3",
                    "area:-:2:3", "area:.:2:3",
                    "area:1.2.3:2:3", "area:--1:2:3",
                    7, True, False, 0, [], {"x": 1}):
            _refuses({"resref": "nw_goblin", "location": bad},
                     db,
                     "dm_spawn 'location' must be "
                     "'area_tag:x:y:z' with numeric "
                     "coordinates (the consumer refuses "
                     "any other shape outright); "
                     "got %r" % (bad,),
                     "location %r refuses" % (bad,))
        _refuses({"resref": "nw_goblin",
                  "location": "\ud800:1:2:3"},
                 db, _surrogate_msg("location", "\ud800:1:2:3"),
                 "location surrogate refuses")

        for bad in (7, True, 1.5, ["x"], {"x": 1}, 0, False):
            _refuses({"resref": "nw_goblin", "actor_tag": bad},
                     db,
                     "dm_spawn 'actor_tag' must be a string "
                     "tag, got %r - a non-string tag coerces "
                     "in the TEXT row column to a tag the "
                     "caller never named" % (bad,),
                     "actor_tag %r refuses" % (bad,))
        _refuses({"resref": "nw_goblin",
                  "actor_tag": "\ud800"},
                 db, _surrogate_msg("actor_tag", "\ud800"),
                 "actor_tag surrogate refuses")

        # Validator order: resref, target_tag, location,
        # actor_tag - the first defect names the refusal.
        _refuses({"resref": "a" * 17, "target_tag": ""},
                 db,
                 "dm_spawn 'resref' must be a string of at "
                 "most 16 characters (the consumer refuses "
                 "longer resrefs outright); got %r"
                 % ("a" * 17,),
                 "resref validated before target_tag")
        _refuses({"resref": "nw_goblin", "target_tag": "",
                  "location": "bad"},
                 db, target_msg,
                 "target_tag validated before location")
        _refuses({"resref": "nw_goblin", "location": "bad",
                  "actor_tag": 7},
                 db,
                 "dm_spawn 'location' must be "
                 "'area_tag:x:y:z' with numeric "
                 "coordinates (the consumer refuses any "
                 "other shape outright); got 'bad'",
                 "location validated before actor_tag")
        check_eq(len(_rows(db)), 13,
                 "refusals enqueued nothing")

        # Dispatch surface: unknown keys and non-dict
        # arguments refuse pre-handler; omitted arguments
        # reach the handler missing-resref refusal.
        resp = server._handle({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "dm_spawn", "arguments": {
                "resref": "nw_goblin", "bogus": 1}}})
        check_eq(resp, {
            "jsonrpc": "2.0", "id": 1,
            "error": {"code": -32602,
                      "message": "invalid params: unknown "
                      "argument(s) for dm_spawn: bogus "
                      "(allowed: actor_tag, location, "
                      "resref, target_tag)"}},
            "dispatch unknown argument exact")
        for bad_args in ([], "nw_goblin", 7, False):
            resp = server._handle({
                "jsonrpc": "2.0", "id": 2,
                "method": "tools/call",
                "params": {"name": "dm_spawn",
                           "arguments": bad_args}})
            check_eq(resp, {
                "jsonrpc": "2.0", "id": 2,
                "error": {"code": -32602,
                          "message": "invalid params: "
                          "arguments must be an object"}},
                "dispatch non-dict arguments %r exact"
                % (bad_args,))
        resp = server._handle({
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": "dm_spawn"}})
        check_eq(resp["result"]["isError"], True,
                 "dispatch omitted arguments isError")
        check_eq(_reply_text(resp["result"], "dispatch omitted"),
                 needs_msg, "dispatch omitted arguments text")
        check_eq(len(_rows(db)), 13,
                 "dispatch refusals enqueued nothing")

        # Bridge failures: isError text, no row, and
        # validation still precedes the bridge.
        no_db_text = ("No bridge DB configured: set "
                      "NWN_BRIDGE_DB or pass bridge_db to "
                      "dm_connect. Nothing was queued.")
        server.CTX.bridge_db = os.path.join(
            tmp, "missing-dir", "bridge.sqlite3")
        _bridge_error({"resref": "nw_goblin"},
                      "bridge DB directory does not exist: "
                      + os.path.join(tmp, "missing-dir"),
                      "missing bridge directory")
        check(not os.path.exists(
            os.path.join(tmp, "missing-dir")),
            "missing directory not created")

        corrupt = os.path.join(tmp, "corrupt.sqlite3")
        with open(corrupt, "wb") as f:
            f.write(b"not a database at all" * 10)
        server.CTX.bridge_db = corrupt
        _bridge_error({"resref": "nw_goblin"},
                      "cannot open bridge DB %r: file is "
                      "not a database" % corrupt,
                      "corrupt bridge file")

        wrong = os.path.join(tmp, "wrong.sqlite3")
        con = sqlite3.connect(wrong)
        con.execute("CREATE TABLE bridge_action_queue "
                    "(id INTEGER PRIMARY KEY, note TEXT)")
        con.commit()
        con.close()
        server.CTX.bridge_db = wrong
        _bridge_error({"resref": "nw_goblin"},
                      "bridge_action_queue in %r has an "
                      "incompatible schema ['id', 'note']; "
                      "refusing to queue into the wrong "
                      "database" % wrong,
                      "incompatible bridge schema")
        con = sqlite3.connect(wrong)
        try:
            check_eq(con.execute(
                "SELECT COUNT(*) FROM bridge_action_queue"
            ).fetchone()[0], 0,
                "wrong-schema db gained no spawn row")
        finally:
            con.close()

        server.CTX.bridge_db = db
        _bridge_error(
            {"resref": "nw_goblin",
             "location": "area:" + "9" * 400 + ":2:3"},
            "bridge location exceeds 256 chars",
            "overflow location bridge refusal")
        check_eq(len(_rows(db)), 13,
                 "overflow location enqueued nothing")

        server.CTX.bridge_db = False
        _bridge_error({"resref": "nw_goblin"}, no_db_text,
                      "explicitly cleared bridge db")
        _refuses({"resref": "a" * 17}, db,
                 "dm_spawn 'resref' must be a string of at "
                 "most 16 characters (the consumer refuses "
                 "longer resrefs outright); got %r"
                 % ("a" * 17,),
                 "validation precedes bridge failure")
        server.CTX.bridge_db = None
        _bridge_error({"resref": "nw_goblin"}, no_db_text,
                      "unset bridge db without env")
        os.environ["NWN_BRIDGE_DB"] = "   "
        _bridge_error({"resref": "nw_goblin"}, no_db_text,
                      "whitespace env is unset")
        del os.environ["NWN_BRIDGE_DB"]

        # Db precedence both ways: env alone queues into
        # the env db; a committed CTX path wins over env;
        # explicitly cleared wins over env; empty CTX
        # string falls through to env; padded env strips.
        env_db = os.path.join(tmp, "env.sqlite3")
        os.environ["NWN_BRIDGE_DB"] = env_db
        server.CTX.bridge_db = None
        _spawn_ok({"resref": "nw_goblin"}, env_db, 1,
                  "", None, None, "env-only bridge db")
        check_eq(len(_rows(db)), 13,
                 "env-only leg left CTX db untouched")
        server.CTX.bridge_db = db
        _spawn_ok({"resref": "nw_goblin"}, db, 14,
                  "", None, None, "CTX path wins over env")
        check_eq(len(_rows(env_db)), 1,
                 "CTX leg left env db untouched")
        server.CTX.bridge_db = False
        _bridge_error({"resref": "nw_goblin"}, no_db_text,
                      "cleared CTX wins over env")
        server.CTX.bridge_db = ""
        _spawn_ok({"resref": "nw_goblin"}, env_db, 2,
                  "", None, None,
                  "empty CTX string falls through to env")
        server.CTX.bridge_db = None
        os.environ["NWN_BRIDGE_DB"] = "  " + env_db + "  "
        _spawn_ok({"resref": "nw_goblin"}, env_db, 3,
                  "", None, None, "padded env path strips")
        del os.environ["NWN_BRIDGE_DB"]
        server.CTX.bridge_db = "   "
        _bridge_error({"resref": "nw_goblin"},
                      "bridge DB path must name a real "
                      "database file, got '   '",
                      "whitespace CTX path refused by bridge")
    finally:
        server.CTX.bridge_db = old_db
        if old_env is not None:
            os.environ["NWN_BRIDGE_DB"] = old_env
        else:
            os.environ.pop("NWN_BRIDGE_DB", None)
        shutil.rmtree(tmp, ignore_errors=True)
    check(server.CTX.bridge_db is old_db
          or server.CTX.bridge_db == old_db,
          "CTX bridge_db restored")
    check_eq(os.environ.get("NWN_BRIDGE_DB"), old_env,
             "NWN_BRIDGE_DB restored")
    check(not os.path.exists(tmp),
          "temp directory and sidecars removed")
    print("test_dm_spawn_tag: PASS (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
