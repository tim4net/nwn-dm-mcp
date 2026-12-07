#!/usr/bin/env python3
"""Use executor probe, creature target -- LANE 3 (2026-12-07).

Companion to rig/probe_use_exec.py (stone target). The stone run
showed the far Use converting into a MoveToPoint re-queue LOOP
(~320 cycles in 75 s, creature never moved). But pass 6 (13:05 CT,
creature target, A bridge-moved to the dais, B at the entry cluster)
showed the queue EMPTY at +6 s -- a different fate that the loop
does not explain. This probe reproduces pass 6 geometry exactly,
with the full executor trace armed (rig/use_exec_trace.py):
A = taptest3/legalplayer3 bridge-moved to the dais (54, 34),
B = bot4/legalplayer4 at the entry cluster (40.7, 17.0), ~21 m
apart, A settled >= 20 s, Use (6,0x0B, bit 0x40) on B's roster oid.
Queue dumps at +3/+10/+25 s; 45 s watch; DB heartbeat positions.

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
LOG = "/tmp/probe-use-exec-creature.log"
DAIS = "dmfi_start_area:54:34:0"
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


def _connect(account, pubkey, botdir, character, label):
    # Seat contention: a parallel lane cycles these same seats in
    # ~90 s probes. Retry the connect until the seat is free and
    # the session actually reaches in-world.
    from nwn_dm_mcp.session import SessionError
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/%s/cdkey.ini" % botdir)
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = CensusSession()
        try:
            st = s.connect("127.0.0.1", 51220, account, pubkey, "",
                           cdkey, flood, in_world_timeout=45.0,
                           character=character)
        except SessionError as e:
            log("connect %s attempt %d refused: %s"
                % (label, attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect %s attempt %d: %s %s"
            % (label, attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat %s after retries" % label)


def connect_a():
    return _connect("taptest3", "N6DCP6YA", "playbot3",
                    "legalplayer3", "A taptest3")


def connect_b():
    return _connect("bot4", "ADTMLW9U", "bot4",
                    "legalplayer4", "B bot4")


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
    result = {"phase": "use_exec_creature", "steps": []}
    a = connect_a()
    t_a_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    own_a = a.perception_snapshot()["own"]["object_id"]
    log("A own oid: 0x%08x" % own_a)
    b = connect_b()
    roster_b = None
    for _ in range(10):
        time.sleep(2)
        for e in a.roster_snapshot():
            if "legal4" in (e.get("name") or "").lower():
                roster_b = e
        if roster_b:
            break
    log("B roster entry in A: %s" % roster_b)
    if not roster_b:
        log("ABORT: B not in A roster")
        result["fatal"] = "B not in A roster"
        with open(OUT + "/use_exec_creature.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        b.disconnect()
        a.disconnect()
        log("DONE-ABORTED")
        return
    oid_b = roster_b["object_id"]
    log("B oid: 0x%08x" % oid_b)

    row = bridge_move(DAIS)
    log("bridge move A -> dais: %s" % row)
    time.sleep(10)
    pos_a = entry_pos(a, own_a)
    pos_b = entry_pos(a, oid_b)
    log("after move: A pos %s B pos %s dist %s db %s"
        % (pos_a, pos_b, dist(pos_a, pos_b), db_pos()))
    result["steps"].append({
        "move_out_row": row, "a_pos": pos_a, "b_pos": pos_b,
        "dist_m": dist(pos_a, pos_b), "db": db_pos()})

    age = time.time() - t_a_inworld
    if age < 20:
        time.sleep(20 - age)
        age = time.time() - t_a_inworld
    log("A in-world age at Use: %.1f s" % age)

    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/use_exec_trace.py",
                    "use_exec trace armed")
    log("arm use_exec trace: %s" % ("OK" if armed else "TIMEOUT"))
    result["steps"].append({"tap_armed": bool(armed)})

    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    t_use = time.time()
    w = a.use_object_witnessed(oid_b, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40) on B: %s" % w)
    result["steps"].append({"use_witness": w, "a_age_s": round(age, 1)})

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

    dumps = {}
    dump_at = {3: "dump1", 10: "dump2", 25: "dump3"}
    samples = []
    elapsed = 0
    while elapsed < 45:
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
            pb = entry_pos(a, oid_b)
            samples.append({"t": elapsed, "a_pos": pa, "b_pos": pb,
                            "dist_m": dist(pa, pb), "db": db_pos()})
            log("watch +%ds: A %s B %s dist %s"
                % (elapsed, pa, pb, samples[-1]["dist_m"]))
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    trace = tap_lines_since(mark0, lambda l: "USEEXEC" in l
                            or "AQDUMP" in l)
    log("kinds delta over Use window: %s" % kinds)
    log("server texts over Use window: %s" % texts)
    log("trace lines captured: %d" % len(trace))
    result["steps"].append({"watch_samples": samples,
                            "kinds_delta": kinds,
                            "texts": texts,
                            "new_events": a.census[mark_census:],
                            "dumps": dumps,
                            "trace": trace})
    off = gdb_cmd("python use_exec_off()", "use_exec trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT (check tap log)"))
    row2 = bridge_move(ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back_row": row2,
                            "a_pos_end": entry_pos(a, own_a)})
    with open(OUT + "/use_exec_creature.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
