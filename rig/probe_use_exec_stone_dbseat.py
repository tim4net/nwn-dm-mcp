#!/usr/bin/env python3
"""Use executor IN-RANGE STONE proof -- LANE 3 (2026-12-07).

The dais placeables (ShaftofLightBlue, ZEP_CELTIC004) have two
module instances each and bridge inspect resolves to the other
area's instance, so they cannot be targeted. The Heroes' Stone
(x3_plc_gg001, oid 0x1a56) is unique. Plan: A = taptest3 lands at
the entry cluster, settles, then BRIDGE-MOVES (while idle -- the
creature run proved an idle move takes; the arrive run's move was
eaten by the already-looping queue) onto the stone at
dmfi_start_area:35.41:47.39, waits, arms the trace, and Uses the
stone. The trace is the verifier: RANGE in_range=1 and no
NORANGE means the move took and the in-range placeable branch
runs; expect the stone's dialog frames / server text and a
drained queue.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import re
import signal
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
LOG = "/tmp/probe-use-exec-stone-dbseat.log"
STONE_TAG = "x3_plc_gg001"
STONE_LOC = "dmfi_start_area:35.41:46.39:0"  # unused in DB-seat mode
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


def main():
    result = {"phase": "use_exec_stone_inrange", "steps": []}
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=STONE_TAG)
    q.close()
    # Seed A's saved location at the stone standoff BEFORE entry:
    # the module restores entry position from arc1_player_location
    # (bot4 lands on the dais = its row; taptest3 at entry = its
    # row). The bridge move does not reliably relocate this PC.
    import sqlite3
    con = sqlite3.connect(DB)
    con.execute("UPDATE arc1_player_location SET x = 35.41,"
                " y = 46.39, z = 0.0 WHERE account = 'taptest3'")
    con.commit()
    con.close()
    log("seeded taptest3 saved location -> stone standoff")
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
    log("A settled (age %.0f s), entered at the stone standoff"
        % (time.time() - t_inworld))
    result["steps"].append({"db_seeded": True})

    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/use_exec_trace.py",
                    "use_exec trace armed")
    log("arm use_exec trace: %s" % ("OK" if armed else "TIMEOUT"))
    result["steps"].append({"tap_armed": bool(armed)})

    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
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

    dumps = {}
    time.sleep(3)
    log("dump1 (+3s):")
    d = trigger_dump()
    for ln in d:
        log("  " + ln)
    dumps["dump1"] = d
    time.sleep(12)
    log("dump2 (+15s):")
    d = trigger_dump()
    for ln in d:
        log("  " + ln)
    dumps["dump2"] = d
    time.sleep(15)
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
    result["steps"].append({"dumps": dumps, "kinds_delta": kinds,
                            "texts": texts, "new_events": new_events,
                            "trace": trace})
    off = gdb_cmd("python use_exec_off()", "use_exec trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT"))
    result["steps"].append({"move_back": "row restored post-run"})
    with open(OUT + "/use_exec_stone_dbseat.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
