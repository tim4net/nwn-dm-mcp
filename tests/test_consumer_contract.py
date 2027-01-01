#!/usr/bin/env python3
"""Consumer contract tests for the module-side DM-action consumer.

Run: python3 tests/test_consumer_contract.py

Pins the contract between the MCP bridge tools and the NWScript
consumer in module-scripts/ (design: docs/dm-action-consumer-design.md
§6, VM-runnable set):

1. Enqueue-shape coverage: every action string the four MCP handlers
   emit is in the consumer's handled set (parsed from the NWScript
   sources, not restated here); spawn's resref and freeze's duration
   ride in `param`, asserted on the handler AST and on BridgeQueue
   rows.
2. Static dispatch coverage: each DM verb is dispatched to its
   handler, every §3 refusal string appears verbatim in source, the
   five inhabitant verbs are still handled, and the DM branch (and
   the claim step before it) sits before the stand-in actor gate.
3. Verdict-lifecycle simulation: the claim/verdict/reset SQL shapes
   are extracted from the NWScript sources, then run against a
   SQLite fixture with the exact schema.
4. Spike-run polish pins (Saskia's matrix run 4): the init requeue
   count comes from a pre-count, not GetAffectedRows; the verdict
   write is read back and verified before any done/refused log line,
   with a delayed retry on failure; the spike matrix resref is a
   parameter, recorded in the state file.

Honest scope: these tests prove the sources claim the design's
behavior and that the SQL contract holds; they do not execute
NWScript. Engine agreement is the spike matrix's job (design §6).
"""
import ast
import os
import re
import sqlite3
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.bridge import BridgeQueue, parse_inspect_result  # noqa: E402

SCRIPTS = os.path.join(ROOT, "module-scripts")
SERVER_PY = os.path.join(ROOT, "src", "nwn_dm_mcp", "server.py")

DM_VERBS = ["jump", "spawn", "freeze", "inspect", "give",
            "area_objects", "pcattack"]
INHABITANT_VERBS = ["move", "speak", "follow", "wait", "attack"]

# §3 refusal strings, verbatim as they must appear in rgx_bridge_dm.nss
# (dynamic parts are concatenated after these literals).
DM_REFUSALS = [
    "jump needs target_tag or location",
    "no such target: ",
    "jump target is the actor",
    "bad location: ",
    "no such actor: ",
    "jump actor is not a creature: ",
    "no DM avatar in world",
    "spawn needs a resref in param",
    "bad resref: ",
    "resref not found: ",
    "spawn needs a location (no actor to spawn at)",
    "tag already exists: ",
    "freeze needs target_tag",
    "freeze target is not a creature: ",
    "bad duration: ",
    "inspect needs target_tag",
    "bad nth: ",
    "inspect nth must be >= 0",
    "give needs a resref in param",
    "give needs target_tag",
    "bad stack: ",
    "stack too large: ",
    "no such recipient: ",
    "give recipient is not a creature: ",
    "area_objects needs target_tag (area tag)",
    "bad type filter: ",
    "bad offset: ",
    "area_objects offset must be >= 0",
    "no such area: ",
    "pcattack needs actor_tag",
    "pcattack needs target_tag",
    "pcattack nth must be >= 0",
    "pcattack actor is not a player character: ",
    "pcattack target is not a creature: ",
    "pcattack target is the actor",
    "pcattack target is in another area: ",
    "pcattack target is dead: ",
]

# Success-detail fragments the verdict text is composed from.
DM_DETAIL_FRAGMENTS = [
    " (already spawned)",
    "RGX_SPAWN_",
    "inspect type=",
    '" oid:" + ObjectToString(oObj)',
    '"inspect type=area oid:" + ObjectToString(oArea)',
    "type=area",
    " frozen=",
    " hp=",
    "frozen indefinite ",
    "frozen ",
    "unfrozen ",
    "queued jump ",
    "RGX_GIVE_",
    " (already given)",
    "GetItemStackSize(oItem)",
    " nth=",
    "area_objects area=",
    " entries=[",
    " scan_truncated=",
    " trap=",
    "GetFirstObjectInArea(oArea)",
    "pcattack script-forced actor=",
    "ActionAttack(oTarget)",
    "ClearAllActions()",
]


def read_script(name):
    path = os.path.join(SCRIPTS, name)
    assert os.path.isfile(path), f"missing consumer script: {path}"
    with open(path, encoding="utf-8") as f:
        return f.read()


def handled_verbs():
    """Verb literals the consumer sources dispatch on."""
    dm = read_script("rgx_bridge_dm.nss")
    poll = read_script("rgx_bridge_poll.nss")
    dm_verbs = set(re.findall(r'sAction == "(\w+)"', dm))
    inhabitant = set(re.findall(r'sAction == "(\w+)"', poll))
    return dm_verbs, inhabitant


def handler_actions():
    """Action strings + field keys the seven MCP handlers enqueue.

    The first enqueue call per handler is its primary action:
    tool_jump also queues a follow-up inspect row (the landing
    verdict, #29) via _bridge_enqueue_id, which must not overwrite
    the jump shape. Both enqueue helpers count.
    """
    with open(SERVER_PY, encoding="utf-8") as f:
        tree = ast.parse(f.read())
    out = {}
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        if node.name not in ("tool_jump", "tool_spawn",
                             "tool_freeze", "tool_inspect",
                             "tool_give", "tool_area_objects",
                             "tool_pcattack"):
            continue
        for sub in ast.walk(node):
            if node.name in out:
                break
            if (isinstance(sub, ast.Call)
                    and isinstance(sub.func, ast.Name)
                    and sub.func.id in ("_bridge_enqueue",
                                        "_bridge_enqueue_id")):
                action = sub.args[0].value
                fields = {}
                for key, val in zip(sub.args[1].keys,
                                    sub.args[1].values):
                    fields[key.value] = val
                out[node.name] = (action, fields)
    return out


def check_enqueue_shape():
    handlers = handler_actions()
    assert set(handlers) == {"tool_jump", "tool_spawn",
                             "tool_freeze", "tool_inspect",
                             "tool_give",
                             "tool_area_objects",
                             "tool_pcattack"}, handlers
    actions = {name: a for name, (a, _) in handlers.items()}
    assert actions == {"tool_jump": "jump", "tool_spawn": "spawn",
                       "tool_freeze": "freeze",
                       "tool_inspect": "inspect",
                       "tool_give": "give",
                       "tool_area_objects": "area_objects",
                       "tool_pcattack": "pcattack"}, actions

    # Column mapping pinned on the handler AST: spawn's resref and
    # freeze's duration ride in `param`.
    spawn_param = handlers["tool_spawn"][1]["param"]
    assert isinstance(spawn_param, ast.Subscript), ast.dump(spawn_param)
    assert spawn_param.slice.value == "resref", ast.dump(spawn_param)
    assert "param" in handlers["tool_freeze"][1], handlers["tool_freeze"]
    assert "target_tag" in handlers["tool_jump"][1]
    assert "location" in handlers["tool_jump"][1]
    assert "target_tag" in handlers["tool_inspect"][1]
    # pcattack: actor and target tags plus nth-in-param, the
    # inspect carriage; actor_tag is required (no DM default).
    assert "actor_tag" in handlers["tool_pcattack"][1]
    assert "target_tag" in handlers["tool_pcattack"][1]
    assert "param" in handlers["tool_pcattack"][1]

    # Every emitted action is in the consumer's handled set, parsed
    # from the NWScript sources, and every handled DM verb has an
    # enqueue tool (dm_give landed in #79, the reconciled consumer
    # in #80) - no handled-but-not-emitted remainder.
    dm_verbs, inhabitant = handled_verbs()
    assert dm_verbs == set(DM_VERBS), dm_verbs
    assert dm_verbs - set(actions.values()) == set(), dm_verbs
    assert inhabitant == set(INHABITANT_VERBS), inhabitant
    for action in actions.values():
        assert action in dm_verbs, f"{action} not handled by consumer"

    # The same carriage, asserted on real BridgeQueue rows.
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    try:
        q = BridgeQueue(path)
        spawn_id = q.enqueue("spawn", target_tag="spike_goblin",
                             location="area1:1:2:3", param="nw_goblin")
        freeze_id = q.enqueue("freeze", target_tag="spike_goblin",
                              param="10")
        spawn_row = q.row(spawn_id)
        freeze_row = q.row(freeze_id)
        assert spawn_row["param"] == "nw_goblin", spawn_row
        assert spawn_row["status"] == "pending", spawn_row
        assert freeze_row["param"] == "10", freeze_row
        q.close()
    finally:
        if os.path.exists(path):
            os.unlink(path)


def check_dispatch_coverage():
    dm = read_script("rgx_bridge_dm.nss")
    inc = read_script("rgx_bridge_inc.nss")
    poll = read_script("rgx_bridge_poll.nss")
    init = read_script("rgx_bridge_init.nss")

    # Each DM verb dispatched to its handler function.
    for verb, fn in [("jump", "DoDmJump"), ("spawn", "DoDmSpawn"),
                     ("freeze", "DoDmFreeze"),
                     ("inspect", "DoDmInspect"),
                     ("give", "DoDmGive"),
                     ("area_objects", "DoDmAreaObjects"),
                     ("pcattack", "DoDmPcAttack")]:
        assert f'sAction == "{verb}"' in dm, verb
        assert f"string {fn}(" in dm, fn
        assert f"return {fn}(" in dm, fn

    # Every §3 refusal string verbatim, plus detail fragments.
    for s in DM_REFUSALS:
        assert f'"{s}"' in dm or f'"{s}' in dm, f"missing refusal: {s!r}"
    for s in DM_DETAIL_FRAGMENTS:
        assert s in dm, f"missing detail fragment: {s!r}"

    # Reconciliation pins (pack-order points 2/3/5): give
    # idempotency tag + stack bound + actual-stack verdict, nth
    # garbage refusal before resolution, queued-jump and
    # freeze-mode verdict shapes, integer validator in the include.
    assert "CreateItemOnObject(sParam, oTarget, nStack, sTag)" in dm
    assert "if (nStack > 100)" in dm
    assert dm.index("bad nth: ") < dm.index("ResolveBridgeObjectNth(sTargetTag, nNth)"), \
        "nth garbage must refuse before resolution"
    assert dm.index("bad stack: ") < dm.index("CreateItemOnObject"), \
        "stack garbage must refuse before creation"
    assert "int IsIntegerString(string s)" in inc
    assert "IsIntegerString(sParam)" in dm
    assert "IsIntegerString(sMessage)" in dm
    # Digit cap: an uncapped huge digit string overflows StringToInt
    # and can wrap into the stack/nth bounds checked after it.
    assert "if (nLen - i > 9) return FALSE;" in inc
    # Already-given verdict names the item's actual possessor, not
    # the row recipient (the item may have moved since first run).
    assert "GetItemPossessor(oExisting)" in dm
    assert '" held_by=" + sHeldBy' in dm
    # Actor bypass set is exactly the seven DM verbs.
    assert 'sAction == "give"' in dm
    assert 'sAction == "area_objects"' in dm
    assert 'sAction == "pcattack"' in dm
    # pcattack guards fire before the attack queues: empty
    # actor (no DM-avatar default), non-PC actor, dead target
    # all refuse before ClearAllActions/ActionAttack.
    assert dm.index("pcattack needs actor_tag") < \
        dm.index("ActionAttack(oTarget)")
    assert dm.index("pcattack actor is not a player character") < \
        dm.index("ActionAttack(oTarget)")
    assert dm.index("ClearAllActions()") < \
        dm.index("ActionAttack(oTarget)")
    # OBJECT_TYPE_SOUND is not an NWScript constant (compile
    # gate, Dec 27 2026); area_objects must not reference it
    # or offer a sound filter the consumer cannot honor.
    assert "== OBJECT_TYPE_SOUND" not in dm
    assert "return OBJECT_TYPE_SOUND" not in dm
    assert 'sFilter == "sound"' not in dm
    # Duplicate-PC-tag guard (#27): ambiguity refusal lives in the
    # include and fires before actor resolution at all four sites
    # (jump, spawn explicit actor, pcattack, inhabitant gate) - first-match
    # resolution acted on the wrong seat and reported done.
    assert "string ActorTagAmbiguity(string sTag)" in inc
    assert '"ambiguous actor tag: " + sTag' in inc
    assert "if (nMatches > 1)" in inc
    assert dm.count("ActorTagAmbiguity(sActorTag)") == 3
    assert dm.index("ActorTagAmbiguity(sActorTag)") < \
        dm.index("ResolveDmActor(sActorTag)"), \
        "jump ambiguity must refuse before resolution"
    assert "ActorTagAmbiguity(sActorTag)" in poll
    assert poll.index("ActorTagAmbiguity(sActorTag)") < \
        poll.index("GetObjectByTag(sActorTag)"), \
        "inhabitant ambiguity must refuse before resolution"

    # Freeze mechanism + state tracking pinned to the design.
    assert "EffectCutsceneImmobilize()" in dm
    assert "EFFECT_TYPE_CUTSCENEIMMOBILIZE" in dm
    assert '"RGX_FROZEN"' in dm
    assert "IsNumericString(sParam)" in dm

    # Inhabitant path preserved: verbs + gate + fallback vocabulary.
    for verb in INHABITANT_VERBS:
        assert f'sAction == "{verb}"' in poll, verb
    assert '"no stand-in in world (tag "' in poll
    assert '"unknown action: "' in poll
    assert '"done: " + sAction' in poll

    # Ordering: claim, then DM branch, then the stand-in actor gate.
    i_claim = poll.index("ClaimRow(nId)")
    i_dm = poll.index("IsDmVerb(sAction)")
    i_gate = poll.index("no stand-in in world")
    assert i_claim < i_dm < i_gate, (i_claim, i_dm, i_gate)
    assert '" claim lost"' in poll

    # Claim + hardened parse + area resolution in the include.
    assert "NWNX_SQL_GetAffectedRows()" in inc
    assert "IsNumericString(sX)" in inc
    assert "IsNumericString(sY)" in inc
    assert "IsNumericString(sZ)" in inc
    assert "GetFirstArea()" in inc
    assert "GetNextArea()" in inc
    assert '"processing"' in inc
    assert '"pending"' in inc

    # Load-time reset of stuck processing rows in init.
    assert '"processing"' in init
    assert '"pending"' in init
    assert "UPDATE bridge_action_queue SET status = ?" in init


def check_verdict_lifecycle():
    # Extract the SQL shapes from source first: if the claim/reset
    # statements leave the scripts, this check fails before simulating.
    inc = read_script("rgx_bridge_inc.nss")
    init = read_script("rgx_bridge_init.nss")
    claim = re.search(
        r'UPDATE bridge_action_queue SET status = \? WHERE id = "'
        r" \+ IntToString\(nId\) \+ \" AND status = \?\"", inc)
    assert claim, "claim UPDATE shape not found in rgx_bridge_inc.nss"
    assert 'NWNX_SQL_PreparedString(0, "processing")' in inc
    assert 'NWNX_SQL_PreparedString(1, "pending")' in inc
    reset = re.search(
        r'UPDATE bridge_action_queue SET status = \? '
        r'WHERE status = \?"', init)
    assert reset, "reset UPDATE shape not found in rgx_bridge_init.nss"
    verdict = re.search(
        r"UPDATE bridge_action_queue SET status = \?, result = \?, "
        r"sent_at = CURRENT_TIMESTAMP WHERE id = ", inc)
    assert verdict, "verdict UPDATE shape not found in rgx_bridge_inc.nss"

    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    try:
        q = BridgeQueue(path)
        first = q.enqueue("spawn", target_tag="spike_goblin",
                          location="area1:1:2:3", param="nw_goblin")
        second = q.enqueue("freeze", target_tag="spike_goblin",
                           param="10")
        conn = sqlite3.connect(path)

        # Oldest pending is the first row (poller SELECT shape).
        row = conn.execute(
            "SELECT id FROM bridge_action_queue WHERE status = ?"
            " ORDER BY id ASC LIMIT 1", ("pending",)).fetchone()
        assert row[0] == first, row

        # Claim affects exactly one row; a second claim affects none.
        cur = conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", first, "pending"))
        assert cur.rowcount == 1, cur.rowcount
        cur = conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", first, "pending"))
        assert cur.rowcount == 0, cur.rowcount

        # Verdict: terminal status + result + sent_at stamp.
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?, result = ?,"
            " sent_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("done", "done: spawn nw_goblin as spike_goblin"
             " in area1", first))
        conn.commit()
        done = q.row(first)
        assert done["status"] == "done", done
        assert done["result"].startswith("done: spawn"), done
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}",
                            done["sent_at"]), done

        # Refused verdict shape.
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", second, "pending"))
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?, result = ?,"
            " sent_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("refused", "bad duration: abc", second))
        conn.commit()
        refused = q.row(second)
        assert refused["status"] == "refused", refused
        assert refused["result"] == "bad duration: abc", refused
        assert refused["sent_at"], refused

        # Load-reset: a stuck processing row returns to pending.
        stuck = q.enqueue("inspect", target_tag="spike_goblin")
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", stuck, "pending"))
        cur = conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE status = ?", ("pending", "processing"))
        assert cur.rowcount == 1, cur.rowcount
        conn.commit()
        assert q.row(stuck)["status"] == "pending"

        # Terminal-state invariant across the whole fixture.
        statuses = [r[0] for r in conn.execute(
            "SELECT status FROM bridge_action_queue")]
        assert set(statuses) <= {"pending", "processing",
                                 "done", "refused"}, statuses
        terminal = conn.execute(
            "SELECT COUNT(*) FROM bridge_action_queue"
            " WHERE status IN ('done', 'refused')"
            " AND (sent_at IS NULL OR result IS NULL)").fetchone()
        assert terminal[0] == 0, terminal
        q.close()
    finally:
        if os.path.exists(path):
            os.unlink(path)


def check_spike_polish():
    inc = read_script("rgx_bridge_inc.nss")
    init = read_script("rgx_bridge_init.nss")
    poll = read_script("rgx_bridge_poll.nss")
    with open(os.path.join(SCRIPTS, "spike_matrix.py"),
              encoding="utf-8") as f:
        matrix_src = f.read()

    # Nit 1: the requeue count is a pre-count SELECT, and the lying
    # GetAffectedRows read is gone from init.
    count_sql = "SELECT COUNT(*) FROM bridge_action_queue " \
                "WHERE status = ?"
    assert count_sql in init, "init pre-count SELECT missing"
    init_code = "\n".join(
        line for line in init.splitlines()
        if not line.strip().startswith("//"))
    assert "NWNX_SQL_GetAffectedRows()" not in init_code, \
        "init still trusts GetAffectedRows for the requeue count"
    assert 'PrintString("BRIDGE: requeued " + IntToString(nStuck)' \
        in init, "requeue log line must print the pre-count"
    assert init.index(count_sql) < init.index(
        "UPDATE bridge_action_queue SET status = ?"), \
        "pre-count must run before the requeue UPDATE"

    # Nit 2: verdict writes are read back and verified; the
    # done/refused log line is gated on that verify, and a failed
    # write schedules a delayed retry instead of logging done.
    readback = re.search(
        r'SELECT status FROM bridge_action_queue WHERE id = "'
        r" \+ IntToString\(nId\)", inc)
    assert readback, "verdict readback SELECT shape not in inc"
    assert "NWNX_SQL_ReadDataInActiveRow(0) == sStatus" in inc
    assert "int WriteVerdict(int nId, string sStatus, " \
           "string sResult)" in inc
    finish = inc[inc.index("void FinishRow("):]
    assert finish.index("WriteVerdict(") < finish.index(
        "LogBridge(sAction, nId, sLogTail)"), \
        "FinishRow logs the outcome before verifying the write"
    assert '" verdict write failed, retrying"' in inc
    assert '" verdict write failed (row left processing for ' \
           'load requeue)"' in inc
    assert "DelayCommand(2.0, RetryFinishRow(" in inc
    assert "void RetryFinishRow(int nId, string sAction, " \
           "string sStatus, string sResult, string sLogTail, " \
           "int nAttemptsLeft);" in inc, "retry prototype missing"
    # The poller routes every verdict through FinishRow and keeps no
    # unconditional done/refused logging of its own (claim-lost only).
    # 6 = DM done/refused, ambiguous-actor refused (#27),
    # no-stand-in refused, inhabitant done/refused.
    assert poll.count("FinishRow(nId, sAction") == 6, \
        poll.count("FinishRow(nId, sAction")
    assert poll.count("LogBridge(") == 1, poll.count("LogBridge(")

    # Readback semantics, simulated on the fixture: a landed verdict
    # reads back as its status; a write that touched no row reads
    # back as the old status, which is what makes WriteVerdict
    # return FALSE and the retry fire.
    fd, path = tempfile.mkstemp(suffix=".sqlite3")
    os.close(fd)
    os.unlink(path)
    try:
        q = BridgeQueue(path)
        row_id = q.enqueue("inspect", target_tag="spike_goblin")
        conn = sqlite3.connect(path)
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", row_id, "pending"))
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?, result = ?,"
            " sent_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("done", "done: inspect", row_id))
        conn.commit()
        got = conn.execute(
            "SELECT status FROM bridge_action_queue WHERE id = ?",
            (row_id,)).fetchone()[0]
        assert got == "done", got
        stuck = q.enqueue("freeze", target_tag="spike_goblin",
                          param="10")
        conn.execute(
            "UPDATE bridge_action_queue SET status = ?"
            " WHERE id = ? AND status = ?",
            ("processing", stuck, "pending"))
        # The locked-DB shape: the verdict UPDATE lands on no row.
        cur = conn.execute(
            "UPDATE bridge_action_queue SET status = ?, result = ?,"
            " sent_at = CURRENT_TIMESTAMP WHERE id = ?",
            ("done", "done: freeze", stuck + 999))
        assert cur.rowcount == 0, cur.rowcount
        conn.commit()
        got = conn.execute(
            "SELECT status FROM bridge_action_queue WHERE id = ?",
            (stuck,)).fetchone()[0]
        assert got == "processing" and got != "done", got
        q.close()
    finally:
        if os.path.exists(path):
            os.unlink(path)

    # Matrix resref parameterization: build_rows honors the resref,
    # queue records it, check reads the recorded value.
    assert "param=args.resref" in matrix_src
    assert '"resref": args.resref' in matrix_src
    assert 'state.get("resref", "nw_goblin")' in matrix_src
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "spike_matrix", os.path.join(SCRIPTS, "spike_matrix.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rows = mod.build_rows("RiverthrowVillageSquare:10:10:0",
                          "spike_door", "commoner003")
    assert rows[0][1]["param"] == "commoner003", rows[0]
    assert rows[0][3] == "spawn commoner003 as spike_goblin", rows[0]
    assert rows[5][1]["param"] == "commoner003", rows[5]
    assert "nw_goblin" not in repr(rows), rows
    default_rows = mod.build_rows("area1:10:10:0", "spike_door")
    assert default_rows[0][1]["param"] == "nw_goblin", default_rows[0]
    # Reconciliation matrix rows: give + refusal legs + nth legs +
    # unfreeze-by-0, with the single verdict shape.
    labels = [r[0] for r in default_rows]
    for want in ("15 give potion x3", "16 give oversize stack",
                 "19 inspect garbage nth", "21 unfreeze by 0"):
        assert want in labels, labels
    give_row = default_rows[labels.index("15 give potion x3")]
    assert give_row[1]["action"] == "give", give_row
    assert give_row[1]["message"] == "3", give_row
    assert "RGX_GIVE_" in give_row[3], give_row


def check_inspect_oid_parse():
    # Tag->oid contract: the reconciled consumer's done-form
    # inspect verdict carries oid:<hex> and parse_inspect_result
    # must return it WITHOUT dropping area/position/nth (the
    # RESULT pattern matching the oid field alone was the trap).
    got = parse_inspect_result(
        'done: inspect type=creature oid:7ffffffe tag=RGX_X '
        'name="Maria" resref=commoner003 '
        'area=TheReachingWoodsSouth pos=(28.7,117.7,0.0) '
        'hp=10/10 pc=0 dm=0 frozen=0 nth=0')
    assert got == {"oid": 0x7FFFFFFE, "type": "creature",
                   "area_tag": "TheReachingWoodsSouth",
                   "position": (28.7, 117.7, 0.0), "nth": 0}, got
    # Pre-fix consumer rows (no oid field) still parse, oid None.
    got = parse_inspect_result(
        'done: inspect type=creature tag=RGX_X name="Maria" '
        'resref=commoner003 area=Hall pos=(1.0,2.0,0.0) '
        'hp=10/10 pc=0 dm=0 frozen=0 nth=2')
    assert got["oid"] is None and got["nth"] == 2, got
    assert got["area_tag"] == "Hall", got
    # Area-form verdict carries the area oid, no position.
    got = parse_inspect_result(
        'done: inspect type=area oid:80001987 tag=Hall '
        'name="Hall" creatures=3 placeables=5 nth=0')
    assert got == {"oid": 0x80001987, "type": "area",
                   "area_tag": "Hall", "position": None,
                   "nth": 0}, got
    # Old consumer RESULT form and refusals unchanged.
    got = parse_inspect_result(
        "oid:7ffffffe type:1 "
        "loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0")
    assert got["oid"] == 0x7FFFFFFE and got["type"] == 1, got
    assert parse_inspect_result("no such target: foo") is None


CHECKS = [
    ("inspect oid parse", check_inspect_oid_parse),
    ("enqueue-shape coverage", check_enqueue_shape),
    ("static dispatch coverage", check_dispatch_coverage),
    ("verdict-lifecycle simulation", check_verdict_lifecycle),
    ("spike-run polish pins", check_spike_polish),
]


def main():
    failures = []
    for name, fn in CHECKS:
        try:
            fn()
        except AssertionError as e:
            failures.append(name)
            print(f"consumer contract: FAIL {name}: {e}")
        else:
            print(f"consumer contract: PASS {name}")
    if failures:
        print(f"consumer contract test: FAIL ({len(failures)} of "
              f"{len(CHECKS)} checks failed)")
        return 1
    print(f"consumer contract test: PASS ({len(CHECKS)} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
