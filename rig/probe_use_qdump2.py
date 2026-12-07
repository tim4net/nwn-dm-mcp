#!/usr/bin/env python3
"""Settled Use + queue-dump probe, round 2 (2026-12-07 open-loops session, 13:05 CT).

Follow-up to rig/probe_use_qdump.py (same session): round 1 showed NO
Use node in the queue at +5 s or +25 s, no walk, and the client-side
queue witness did NOT fire (unlike the 12:05 probe, where it fired in
0.5 s). That leaves the split open: AddUseObjectAction may have
returned 0 on its +0xec gate (never queued) or the node may have been
queued and removed within 5 s. Round 2 closes it:
  - an AddAction trace breakpoint logging action 40 only (AQADD40):
    fires iff AddUseObjectAction really reached the queue call;
  - the queue dump now also reads creature+0xec (f_ec): the gate
    AddUseObjectAction checks before queueing;
  - DUMP 1 moves to ~+6 s after the Use (2 s after the 4 s witness
    window closes), to catch a fast-removing node.
Verdict: AQADD40 + node at +6 s = sits (a); AQADD40 + no node at +6 s
= queued then removed within 6 s, no walk (b, completes/dropped
silently); no AQADD40 = never queued (gate; f_ec says whether it was
closed).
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
LOG = "/tmp/probe-use-qdump2.log"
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
    # FIFO + SIGINT pattern (tap lane, proved in gdb.out7): write the
    # command + continue to the FIFO, then SIGINT the controlling gdb.
    # The server pauses only while gdb is at the prompt (seconds).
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
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer3")
    log("connect A taptest3: %s %s" % (st.get("phase"), st.get("state")))
    return s


def connect_b():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, "bot4", "ADTMLW9U", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer4")
    log("connect B bot4: %s %s" % (st.get("phase"), st.get("state")))
    return s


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
    result = {"phase": "use_qdump2", "steps": []}
    a = connect_a()
    t_a_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    own_a = a.perception_snapshot()["own"]["object_id"]
    log("A own oid: 0x%08x" % own_a)
    b = connect_b()
    time.sleep(3)
    roster_b = None
    for e in a.roster_snapshot():
        if "legal4" in (e.get("name") or "").lower():
            roster_b = e
    log("B roster entry in A: %s" % roster_b)
    if not roster_b:
        log("ABORT: B not in A roster")
        result["fatal"] = "B not in A roster"
        with open(OUT + "/use_qdump2.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        b.disconnect()
        a.disconnect()
        log("DONE-ABORTED")
        return
    oid_b = roster_b["object_id"]
    log("B oid: 0x%08x" % oid_b)

    # Move A to the dais, ~21 m from B at the entry cluster.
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

    # Arm the tap-side Use trace before the Use.
    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/use_qdump.py",
                    "use_qdump armed")
    log("arm USEADD/dump: %s" % ("OK " + armed[0][:120] if armed else
                                 "TIMEOUT (no armed marker in 30s)"))
    result["steps"].append({"tap_armed": bool(armed)})

    # Settle check: A must be >= 20 s in-world before the Use.
    age = time.time() - t_a_inworld
    log("A in-world age at Use: %.1f s (settle threshold 15 s)" % age)
    if age < 20:
        time.sleep(20 - age)
        age = time.time() - t_a_inworld
        log("waited; A in-world age now %.1f s" % age)

    # The Use: shipped default bit 0x40, queue witness first.
    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    w = a.use_object_witnessed(oid_b, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40): %s" % w)
    result["steps"].append({"use_witness": w,
                            "a_age_s": age})
    # Creature pointer from the USEADD tap line for this Use.
    creature = None
    for ln in tap_lines_since(mark0, lambda l: "USEADD" in l):
        m = re.search(r"creature=0x([0-9a-fA-F]+)", ln)
        if m:
            creature = m.group(1)
    if creature:
        log("creature pointer from tap: 0x%s" % creature)
        with open(TARGETFILE, "w") as f:
            f.write("0x%s\n" % creature)
        result["steps"].append({"creature": "0x%s" % creature})
    else:
        log("WARN: no USEADD line in tap window")
        result["steps"].append({"creature": None})

    pos0 = entry_pos(a, own_a)
    dumps = {}
    # DUMP 1 two seconds after the witness window closes (~6 s after
    # the Use was sent): catch a fast-removing node before it can leave.
    time.sleep(2)
    log("DUMP 1 (+2s after witness, ~+6s after Use):")
    d1 = trigger_dump()
    for ln in d1:
        log("  " + ln)
    dumps["dump1"] = d1
    samples = []
    for i in range(12):
        time.sleep(5)
        pa = entry_pos(a, own_a)
        pb = entry_pos(a, oid_b)
        samples.append({"t": round(time.time() - t_start, 1),
                        "a_pos": pa, "b_pos": pb,
                        "dist_m": dist(pa, pb), "db": db_pos()})
        log("watch +%ds: A %s B %s dist %s"
            % (samples[-1]["t"], pa, pb, samples[-1]["dist_m"]))
        if i == 4:
            log("DUMP 2 (+25s):")
            d2 = trigger_dump()
            for ln in d2:
                log("  " + ln)
            dumps["dump2"] = d2
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    log("kinds delta over Use window: %s" % kinds)
    log("server texts over Use window: %s" % texts)
    result["steps"].append({"watch_samples": samples,
                            "kinds_delta": kinds,
                            "texts": texts,
                            "new_events": a.census[mark_census:],
                            "dumps": dumps})
    d0 = dist(pos0, pos_b)
    d1 = dist(samples[-1]["a_pos"], samples[-1]["b_pos"])
    log("dist A-B at Use: %s ; after 60 s: %s" % (d0, d1))
    walked = d0 is not None and d1 is not None and (d0 - d1) > 2.0
    arrived = d1 is not None and d1 < 3.0
    # Node verdict from the dumps: action=40 present at +2 s / +25 s?
    def node40(dump_lines):
        for ln in dump_lines or []:
            if "AQDUMP node" in ln and "action=40" in ln:
                return ln.strip()
        return None
    n1 = node40(dumps.get("dump1"))
    n2 = node40(dumps.get("dump2"))
    log("Use node (action=40) in DUMP 1: %s" % (n1 or "ABSENT"))
    log("Use node (action=40) in DUMP 2: %s" % (n2 or "ABSENT"))
    # Did AddUseObjectAction reach the queue call at all?
    aqadd40 = tap_lines_since(mark0, lambda l: "AQADD40" in l)
    log("AQADD40 lines: %s" % (" | ".join(aqadd40) if aqadd40 else "(none)"))
    fec = None
    for ln in (dumps.get("dump1") or []) + (dumps.get("dump2") or []):
        m = re.search(r"f_ec=(\d+)", ln)
        if m:
            fec = int(m.group(1))
    log("creature f_ec (+0xec): %s" % fec)
    result["steps"].append({"node40_dump1": n1, "node40_dump2": n2,
                            "aqadd40": aqadd40, "f_ec": fec})
    if walked or arrived:
        log("VERDICT: A WALKED toward B - Use EXECUTES")
        result["verdict"] = "executes-walk"
    elif aqadd40 and n1:
        log("VERDICT: AddAction(40) fired and the Use node sits in the queue at +2 s - reading (a) EXECUTOR GAP")
        result["verdict"] = "node-sits-unexecuted"
    elif aqadd40 and not n1:
        log("VERDICT: AddAction(40) fired but NO node at +2 s, no walk - queued then removed within 2 s (completes/dropped silently, reading (b))")
        result["verdict"] = "queued-removed-fast"
    else:
        log("VERDICT: AddAction(40) NEVER fired - AddUseObjectAction returned 0 without queueing (f_ec=%s); Use never queued this login" % fec)
        result["verdict"] = "never-queued"
    result["steps"].append({"dist_at_use": d0, "dist_after_60s": d1})

    # Disarm the tap trace, then cleanup: A back to the entry cluster.
    off = gdb_cmd("python use_off()", "use_qdump trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT (check tap log)"))
    row2 = bridge_move(ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back_row": row2,
                            "a_pos_end": entry_pos(a, own_a)})
    with open(OUT + "/use_qdump2.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
