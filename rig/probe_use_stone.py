#!/usr/bin/env python3
"""Stone Use probe (2026-12-07 campaign session, 13:35 CT).

The settled-Use split LANDED at 13:05 CT as reading (b): a Use on a
21 m-distant creature queues (AddAction 40 fired, gate open) and is
removed within ~6 s with no walk, no server text, no effect. The
named next probe (INTERACT.md, Glimmer 13:17 CT: holding until the
examine follow-up or a door/stone Use probe): a Use on a SCRIPTED
target, where execution has an observable effect.

Target: the Heroes' Stone in dmfi_start_area -- "The Real Heroes'
Stone", tag x3_plc_gg001, module-data coords (35.41, 47.39). A GUI
Use on it opens the stone conversation (Lueur, Dec 3), so a
protocol-seat Use that executes should show either a walk toward
the stone or a dialog-family frame in the census (the dialog family
was never recorded for a protocol seat; the census shows its
major/minor whether or not we parse it yet).

Route to the oid: bridge `inspect` (PR #30, live in 65c83fc2 per
the test-script walk-check; needs no actor; result spells
RESULT:oid:... type:... loc:...). The inspect row is queued BEFORE
connecting so the poller (~6 s/heartbeat, queue empty) resolves it
during the settle. If inspect refuses, that is itself the verdict
(PR #30 not live, or the tag wrong) and the probe aborts cleanly.

Seat: A = taptest3/legalplayer3 only (no B needed). A lands at the
dais (54, 34) via LOCPERSIST, ~24 m from the stone. Settle >= 20 s
before the Use (cast settle threshold (12, 15] s; 20 s is the client
fix). Witnesses: queue witness (may miss -- the stone is not
stream-tracked, so a silent queue is expected per the method's own
docstring), A's stream-entry position + DB heartbeat row sampled
every 5 s (walk = execution), kinds delta over the Use window
(dialog frames = execution), server texts.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220). Tap-free by
design: queueing is already proven for Use; this probe asks only
whether the scripted effect fires.
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import math
import re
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
LOG = "/tmp/probe-use-stone.log"
DAIS = "dmfi_start_area:54:34:0"
ENTRY = "dmfi_start_area:40.7:17:0"
STONE_TAG = "x3_plc_gg001"
STONE_XY = (35.41, 47.39)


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
    result = {"phase": "use_stone", "steps": []}

    # 1. Bridge inspect for the stone oid (queue empty, ~6 s/row).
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

    # 2. Settle check: A must be >= 20 s in-world before the Use.
    age = time.time() - t_a_inworld
    log("A in-world age: %.1f s (settle threshold 15 s)" % age)
    if age < 20:
        time.sleep(20 - age)
        age = time.time() - t_a_inworld
        log("waited; A in-world age now %.1f s" % age)

    # 3. Read the inspect row.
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
        log("ABORT: inspect did not resolve to done "
            "(PR #30 inspect not live, or tag %s wrong)" % STONE_TAG)
        result["fatal"] = "inspect-not-done"
        result["verdict"] = "inspect-not-live"
        with open(OUT + "/use_stone.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        a.disconnect()
        log("DONE-ABORTED")
        return
    m = re.search(r"oid:\s*(?:0x)?([0-9a-fA-F]+)",
                  inspect_row.get("result") or "")
    if not m:
        log("ABORT: inspect done but no oid in result: %s"
            % inspect_row.get("result"))
        result["fatal"] = "inspect-no-oid"
        result["verdict"] = "inspect-no-oid"
        with open(OUT + "/use_stone.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        a.disconnect()
        log("DONE-ABORTED")
        return
    stone_oid = int(m.group(1), 16)
    log("stone oid: 0x%08x (result: %s)"
        % (stone_oid, inspect_row.get("result")))
    lm = re.search(r"loc:\s*([-\d.]+)[,: ]\s*([-\d.]+)",
                   inspect_row.get("result") or "")
    stone_xy = (float(lm.group(1)), float(lm.group(2))) if lm else STONE_XY
    log("stone loc: %s (module-data fallback %s)" % (stone_xy, STONE_XY))
    result["steps"].append({"stone_oid": "0x%08x" % stone_oid,
                            "stone_xy": stone_xy})

    # 4. Baseline: A at the dais, distance to the stone.
    pos0 = entry_pos(a, own_a)
    d0 = dist(pos0, stone_xy) if pos0 else None
    log("A pos at Use: %s ; dist to stone: %s ; db %s"
        % (pos0, d0, db_pos()))

    # 5. The Use: shipped default bit 0x40. The stone is not
    # stream-tracked, so the queue witness may miss -- witness the
    # effect instead (walk, dialog frames, location record).
    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_texts = len(list(a.server_messages))
    w = a.use_object_witnessed(stone_oid, bit_byte=0x40, timeout=4.0)
    log("use_object_witnessed (bits 0x40) on stone: %s" % w)
    result["steps"].append({"use_witness": w, "a_age_s": age})

    samples = []
    for i in range(12):
        time.sleep(5)
        pa = entry_pos(a, own_a)
        samples.append({"t": round(time.time() - t_start, 1),
                        "a_pos": pa,
                        "dist_stone_m": dist(pa, stone_xy),
                        "db": db_pos()})
        log("watch +%ds: A %s dist-stone %s"
            % (samples[-1]["t"], pa, samples[-1]["dist_stone_m"]))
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
    d1 = samples[-1]["dist_stone_m"]
    log("dist A-stone at Use: %s ; after 60 s: %s" % (d0, d1))
    walked = d0 is not None and d1 is not None and (d0 - d1) > 2.0
    arrived = d1 is not None and d1 < 3.0
    # Dialog-family frames: any kind outside the baseline tick set.
    dialog_kinds = {k: v for k, v in kinds.items()
                    if k not in ("5,1", "54,2", "3,3")}
    if walked or arrived:
        log("VERDICT: A WALKED toward the stone (closed %.1f m) "
            "- Use EXECUTES" % (d0 - d1))
        result["verdict"] = "executes-walk"
    elif dialog_kinds or texts:
        log("VERDICT: new kinds %s / texts %s in the Use window "
            "- Use EXECUTES (effect observed, no walk)" % (dialog_kinds, texts))
        result["verdict"] = "executes-effect"
    else:
        log("VERDICT: no walk, no new kinds, no server text in 60 s "
            "- no Use execution observed on the scripted stone")
        result["verdict"] = "no-execution-observed"
    result["steps"].append({"dist_at_use": d0, "dist_after_60s": d1,
                            "dialog_kinds": dialog_kinds})

    # Cleanup: A back to the entry cluster, seat out.
    row2 = bridge_move(ENTRY)
    log("bridge move A -> entry: %s" % row2)
    time.sleep(6)
    result["steps"].append({"move_back_row": row2,
                            "a_pos_end": entry_pos(a, own_a)})
    with open(OUT + "/use_stone.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
