#!/usr/bin/env python3
"""Settled Use probe (2026-12-07 open-loops session, 12:05 CT).

The cast arc closed at a post-login settle window (12, 15] s on
GetGameObject for the seat's own oid). Use (6, 0x0B) is proven to
QUEUE at the wire level (pass 3: a (5,1) mask 0x42 record with the
target oid) but execution was never witnessed - the pair run's
targets were co-located, so no walk could show.

This probe: A (taptest3/legalplayer3) + B (bot4/legalplayer4) in
dmfi_start_area, A bridge-moved to the dais (54, 34) ~21 m from B
at the entry cluster, A well settled (minutes in-world, recorded),
then A Uses B with the shipped default bit 0x40 and watches 60 s.
Witnesses: the queue witness (use_object_witnessed), A's own
stream-entry position sampled every 5 s (walk = execution), kinds
deltas, server texts, B's stream entry, spike DB location rows.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import math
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
LOG = "/tmp/probe-use-settled.log"
DAIS = "dmfi_start_area:54:34:0"
ENTRY = "dmfi_start_area:40.7:17:0"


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
    result = {"phase": "use_settled", "steps": []}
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
        with open(OUT + "/use_settled.json", "w") as f:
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
    pos0 = entry_pos(a, own_a)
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
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    log("kinds delta over Use window: %s" % kinds)
    log("server texts over Use window: %s" % texts)
    result["steps"].append({"watch_samples": samples,
                            "kinds_delta": kinds,
                            "texts": texts,
                            "new_events": a.census[mark_census:]})
    d0 = dist(pos0, pos_b)
    d1 = dist(samples[-1]["a_pos"], samples[-1]["b_pos"])
    log("dist A-B at Use: %s ; after 60 s: %s" % (d0, d1))
    if d0 is not None and d1 is not None and (d0 - d1) > 2.0:
        log("VERDICT: A WALKED toward B (closed %.1f m) - Use EXECUTES" % (d0 - d1))
        result["verdict"] = "executes-walk"
    elif d1 is not None and d1 < 3.0:
        log("VERDICT: A arrived at B - Use EXECUTES")
        result["verdict"] = "executes-arrived"
    else:
        log("VERDICT: A did NOT move toward B in 60 s - Use queues but never executes")
        result["verdict"] = "queues-no-execute"
    result["steps"].append({"dist_at_use": d0, "dist_after_60s": d1})

    # Cleanup: A back to the entry cluster, both seats out.
    row2 = bridge_move(ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back_row": row2,
                            "a_pos_end": entry_pos(a, own_a)})
    with open(OUT + "/use_settled.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
