#!/usr/bin/env python3
"""Use executor ARRIVAL test -- LANE 3 (2026-12-07).

Stone runs 1+2 pinned the far-Use fate: AIActionUseObject takes
the NORANGE branch and converts the Use into a front-loaded walk
sequence [MoveToPoint(1), 17, 49, Use-copy(40)] (group 1), and
AIActionMoveToPoint then RE-QUEUES that sequence ~340 times in
75 s without the creature ever moving and without ever entering
its forced-action branch (ForceMoveToPoint: 0 hits). Hypothesis:
for a PC the walk leg is client-driven -- the server executor
waits for the creature to ARRIVE (position updates are the
client's job); arrival by any means should let the queued
Use-copy execute.

Test: A = taptest3/legalplayer3 at the entry cluster, settled,
trace armed, Use (6,0x0B, bit 0x40) on the Heroes' Stone
(oid 0x1a56, dmfi_start_area:35.41:47.39). Confirm the loop is
running (queue dump at +3 s), then BRIDGE-MOVE A onto the stone
and watch 30 s: does the move node complete, does the Use-copy
fire AIActionUseObject with in_range=1, does the stone dialog /
server text arrive, does the queue drain?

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
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork"
CHARNAME = "Tharivol Ironhelm"
LOG = "/tmp/probe-use-exec-arrive.log"
STONE_TAG = "x3_plc_gg001"
STONE_LOC = "dmfi_start_area:35.41:47.39:0"
ENTRY = "dmfi_start_area:40.7:17:0"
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


def entry_pos(s, oid):
    for e in s.object_stream_snapshot():
        if e["object_id"] == oid:
            return e["position"]
    return None


def bridge(action, location=None, target_tag=None, wait_s=45):
    q = BridgeQueue(DB)
    row_id = q.enqueue(action, actor_tag="RGX_IRONHELM",
                       target_tag=target_tag, location=location)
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
    result = {"phase": "use_exec_arrive", "steps": []}
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=STONE_TAG)
    q.close()
    a = connect_a()
    t_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    own = a.perception_snapshot()["own"]["object_id"]
    log("A own oid: 0x%08x" % own)
    q = BridgeQueue(DB)
    row = q.row(insp_id)
    q.close()
    log("inspect row: %s" % row)
    result["steps"].append({"inspect": row})
    mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
    stone_oid = int(mm.group(1), 16)
    log("stone oid: 0x%08x" % stone_oid)

    age = time.time() - t_inworld
    if age < 20:
        time.sleep(20 - age)
    log("A settled; db pos: %s" % db_pos())

    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/use_exec_trace.py",
                    "use_exec trace armed")
    log("arm use_exec trace: %s" % ("OK" if armed else "TIMEOUT"))
    result["steps"].append({"tap_armed": bool(armed)})

    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    t_use = time.time()
    w = a.use_object_witnessed(stone_oid, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40) on stone: %s" % w)
    result["steps"].append({"use_witness": w})

    creature = None
    for _ in range(10):
        for ln in tap_lines_since(mark0, lambda l: "USEEXEC_ADD" in l):
            m2 = re.search(r"creature=0x([0-9a-fA-F]+)", ln)
            if m2:
                creature = m2.group(1)
        if creature:
            break
        time.sleep(1)
    if creature:
        log("creature pointer from tap: 0x%s" % creature)
        with open(TARGETFILE, "w") as f:
            f.write("0x%s\n" % creature)
    result["steps"].append({"creature": creature})

    time.sleep(3)
    log("dump loop-check (+3s):")
    for ln in trigger_dump():
        log("  " + ln)

    row_mv = bridge("move", location=STONE_LOC)
    log("bridge move A -> stone: %s" % row_mv)
    result["steps"].append({"move_to_stone": row_mv})

    samples = []
    dumps = {}
    t_arr = time.time()
    elapsed = 0
    while elapsed < 30:
        time.sleep(1)
        elapsed = int(time.time() - t_arr)
        if elapsed in (5, 15):
            name = "dump_arr%d" % elapsed
            log("%s:" % name)
            d = trigger_dump()
            for ln in d:
                log("  " + ln)
            dumps[name] = d
        if elapsed % 5 == 0:
            pa = entry_pos(a, own)
            samples.append({"t": elapsed, "a_pos": pa,
                            "dist_stone": dist(pa, (35.41, 47.39, 0.0)),
                            "db": db_pos()})
            log("watch +%ds: A %s dist-stone %s"
                % (elapsed, pa, samples[-1]["dist_stone"]))
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    new_events = a.census[mark_census:]
    trace = tap_lines_since(mark0, lambda l: "USEEXEC" in l
                            or "AQDUMP" in l)
    log("kinds delta: %s" % kinds)
    log("server texts: %s" % texts)
    log("trace lines: %d" % len(trace))
    result["steps"].append({"watch_samples": samples, "dumps": dumps,
                            "kinds_delta": kinds, "texts": texts,
                            "new_events": new_events, "trace": trace})
    off = gdb_cmd("python use_exec_off()", "use_exec trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT"))
    row2 = bridge("move", location=ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back": row2})
    with open(OUT + "/use_exec_arrive.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
