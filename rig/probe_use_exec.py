#!/usr/bin/env python3
"""Use executor probe -- LANE 3 (2026-12-07, Saskia).

Passes 5-7 proved: a settled Use on a far target queues action 40
and the node vanishes within ~6 s with no walk and no effect, on a
creature target and on the scripted Heroes' Stone. Desk work this
lane (INTERACT.md ninth pass) shows AIActionUseObject, when NOT in
use range, CONVERTS the action: it front-loads a Use copy (40),
action 49, action 17 and a MoveToPoint (action 1) via
AddMoveToPointActionToFront, then returns COMPLETE for the original
node. So the drop is inside the front-loaded walk sequence or in a
queue flush -- this probe traces that sequence end to end under the
tap (rig/use_exec_trace.py, creature-filtered never-stopping BPs):
executor entries, the range verdict, every AddActionToFront, the
move executor entries, node destructors, and an UpdateActionQueue
watcher, plus queue dumps at +3/+10/+25/+50 s.

Target: the Heroes' Stone (tag x3_plc_gg001, (35.41, 47.39) in
dmfi_start_area) via bridge inspect (PR #30, live). Seat:
taptest3/legalplayer3 only, landing wherever LOCPERSIST left it
(entry cluster ~31 m from the stone, or the dais ~23 m -- either is
far outside use range). Settle >= 20 s before the Use. Witnesses:
the tap trace (ground truth), queue dumps, DB heartbeat position
(walk = execution), census kinds (dialog frames = the stone
conversation opened), server texts.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import math
import os
import re
import signal
import sqlite3
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork"
CHARNAME = "Tharivol Ironhelm"
LOG = "/tmp/probe-use-exec.log"
ENTRY = "dmfi_start_area:40.7:17:0"
STONE_TAG = "x3_plc_gg001"
STONE_XY = (35.41, 47.39)
TAPLOG = "/home/saskia/tapwork/capture_cast.log"
FIFOIN = "/home/saskia/tapwork/gdb.in"
TARGETFILE = "/home/saskia/tapwork/dump_target.txt"
GDBPID = 2075078


class CensusSession(PlayerSession):
    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}

    def _handle_data_payload(self, payload):
        now = time.time()
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = self.kind_counts.get(key, 0) + 1
            if key in ((0x36, 0x02),):
                continue
            self.census.append({
                "at": now, "dir": d, "major": maj, "minor": mino,
                "body": payload[off + 7:off + total].hex()})
        super()._handle_data_payload(payload)


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def tap_mark():
    try:
        return os.path.getsize(TAPLOG)
    except Exception:
        return 0


def tap_lines_since(mark, keep_pred):
    try:
        with open(TAPLOG, "rb") as f:
            f.seek(mark)
            data = f.read().decode(errors="replace")
    except Exception as e:
        return ["ERR %s" % e]
    return [ln for ln in data.splitlines() if keep_pred(ln)]


def gdb_cmd(cmdline, expect, timeout=30):
    # FIFO + SIGINT pattern (tap lane, proved in gdb.out7): write the
    # command + continue to the FIFO, then SIGINT the controlling
    # gdb. The server pauses only while gdb is at the prompt.
    with open(FIFOIN, "w") as f:
        f.write(cmdline + "\ncontinue\n")
    os.kill(GDBPID, signal.SIGINT)
    t0 = time.time()
    mark = tap_mark()
    while time.time() - t0 < timeout:
        time.sleep(1)
        lines = tap_lines_since(mark, lambda ln: expect in ln)
        if lines:
            return lines
    return []


def trigger_dump():
    return gdb_cmd("python dump_actionq()", "AQDUMP")


def connect_a():
    # Seat contention: a parallel lane cycles taptest3 in ~90 s
    # probes. Retry until the seat is free and in-world.
    from nwn_dm_mcp.session import SessionError
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = CensusSession()
        try:
            st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA",
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer3")
        except SessionError as e:
            log("connect A attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect A attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat A after retries")


def wait_stream(s, timeout=40.0):
    t0 = time.time()
    last, stable = -1, 0
    while time.time() - t0 < timeout:
        n = len(s.object_stream_snapshot())
        if n == last and n > 0:
            stable += 1
            if stable >= 3:
                break
        else:
            stable, last = 0, n
        time.sleep(1.0)
    log("stream objects: %s" % last)
    return last


def db_pos():
    try:
        con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
        rows = con.execute(
            "SELECT account, x, y, z, updated_at"
            " FROM arc1_player_location WHERE charname = ?",
            (CHARNAME,)).fetchall()
        con.close()
        return rows
    except Exception as e:
        return [("ERR", str(e))]


def stream_entry(s, oid):
    for e in s.object_stream_snapshot():
        if e["object_id"] == oid:
            return e
    return None


def entry_pos(s, oid):
    e = stream_entry(s, oid)
    return e["position"] if e else None


def bridge_move(location, wait_s=45):
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag="RGX_IRONHELM",
                       location=location)
    row = None
    for _ in range(wait_s // 2):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    return row


def dist(p, q):
    if not p or not q:
        return None
    return math.hypot(p[0] - q[0], p[1] - q[1])


def main():
    t_start = time.time()
    result = {"phase": "use_exec", "steps": []}

    # 1. Bridge inspect for the stone oid (resolves during settle).
    q = BridgeQueue(DB)
    inspect_id = q.enqueue("inspect", target_tag=STONE_TAG)
    log("inspect row %s queued for tag %s" % (inspect_id, STONE_TAG))
    q.close()

    a = connect_a()
    t_a_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    own_a = a.perception_snapshot()["own"]["object_id"]
    log("A own oid: 0x%08x" % own_a)

    age = time.time() - t_a_inworld
    if age < 20:
        time.sleep(20 - age)
        age = time.time() - t_a_inworld
    log("A in-world age: %.1f s (settle threshold 15 s)" % age)

    # 2. Read the inspect row.
    q = BridgeQueue(DB)
    inspect_row = None
    for _ in range(15):
        time.sleep(2)
        inspect_row = q.row(inspect_id)
        if inspect_row and inspect_row["status"] != "pending":
            break
    q.close()
    log("inspect row: %s" % inspect_row)
    result["steps"].append({"inspect_row": inspect_row})
    if not inspect_row or inspect_row["status"] != "done":
        log("ABORT: inspect did not resolve to done")
        result["fatal"] = "inspect-not-done"
        with open(OUT + "/use_exec.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        a.disconnect()
        log("DONE-ABORTED")
        return
    m = re.search(r"oid:\s*(?:0x)?([0-9a-fA-F]+)",
                  inspect_row.get("result") or "")
    if not m:
        log("ABORT: inspect done but no oid in result")
        result["fatal"] = "inspect-no-oid"
        with open(OUT + "/use_exec.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        a.disconnect()
        log("DONE-ABORTED")
        return
    stone_oid = int(m.group(1), 16)
    log("stone oid: 0x%08x" % stone_oid)
    result["steps"].append({"stone_oid": "0x%08x" % stone_oid})

    # 3. Arm the executor trace BEFORE the Use.
    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/use_exec_trace.py",
                    "use_exec trace armed")
    log("arm use_exec trace: %s" % ("OK" if armed else "TIMEOUT"))
    result["steps"].append({"tap_armed": bool(armed)})

    # 4. Baseline position (DB row is the carrying witness).
    log("A db pos at Use: %s" % db_pos())
    pos0 = entry_pos(a, own_a)
    log("A stream pos at Use: %s dist-to-stone %s"
        % (pos0, dist(pos0, STONE_XY) if pos0 else None))

    # 5. The Use: shipped default bit 0x40.
    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    t_use = time.time()
    w = a.use_object_witnessed(stone_oid, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40) on stone: %s" % w)
    result["steps"].append({"use_witness": w,
                            "a_age_s": round(age, 1)})

    # Creature pointer from the USEEXEC_ADD tap line.
    creature = None
    for _ in range(10):
        for ln in tap_lines_since(mark0, lambda l: "USEEXEC_ADD" in l):
            mm = re.search(r"creature=0x([0-9a-fA-F]+)", ln)
            if mm:
                creature = mm.group(1)
        if creature:
            break
        time.sleep(1)
    if creature:
        log("creature pointer from tap: 0x%s" % creature)
        with open(TARGETFILE, "w") as f:
            f.write("0x%s\n" % creature)
    else:
        log("WARN: no USEEXEC_ADD line in tap window")
    result["steps"].append({"creature": creature})

    # 6. Queue dumps at +3/+10/+25/+50 s after the Use, with DB
    # position samples every 5 s across a 75 s watch.
    dumps = {}
    dump_at = {3: "dump1", 10: "dump2", 25: "dump3", 50: "dump4"}
    samples = []
    elapsed = 0
    while elapsed < 75:
        time.sleep(1)
        elapsed = int(time.time() - t_use)
        if elapsed in dump_at:
            name = dump_at.pop(elapsed)
            log("%s (+%ds):" % (name, elapsed))
            d = trigger_dump()
            for ln in d:
                log("  " + ln)
            dumps[name] = d
        if elapsed % 5 == 0:
            pa = entry_pos(a, own_a)
            samples.append({"t": elapsed, "a_pos": pa,
                            "dist_stone_m": dist(pa, STONE_XY)
                            if pa else None,
                            "db": db_pos()})
            log("watch +%ds: A %s dist-stone %s"
                % (elapsed, pa, samples[-1]["dist_stone_m"]))
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    trace = tap_lines_since(mark0, lambda l: "USEEXEC" in l
                            or "AQDUMP" in l)
    log("kinds delta over Use window: %s" % kinds)
    log("server texts over Use window: %s" % texts)
    log("trace lines captured: %d" % len(trace))
    for ln in trace:
        log("  T " + ln)
    result["steps"].append({"watch_samples": samples,
                            "kinds_delta": kinds,
                            "texts": texts,
                            "new_events": a.census[mark_census:],
                            "dumps": dumps,
                            "trace": trace})
    d1 = samples[-1]["dist_stone_m"] if samples else None
    dialog_kinds = {k: v for k, v in kinds.items()
                    if k not in ("5,1", "54,2", "3,3")}
    if dialog_kinds or texts:
        result["verdict"] = "executes-effect"
        log("VERDICT: dialog/text evidence in window - Use EXECUTED")
    elif d1 is not None and d1 < 3.0:
        result["verdict"] = "executes-walk"
        log("VERDICT: A arrived at the stone - Use EXECUTED (walk)")
    else:
        result["verdict"] = "no-execution-observed"
        log("VERDICT: no walk/effect in 75 s - see trace for the drop")

    # 7. Disarm my trace, restore the seat, disconnect.
    off = gdb_cmd("python use_exec_off()", "use_exec trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT (check tap log)"))
    row2 = bridge_move(ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back_row": row2,
                            "a_pos_end": entry_pos(a, own_a)})
    with open(OUT + "/use_exec.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
