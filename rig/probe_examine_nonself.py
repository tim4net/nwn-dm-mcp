#!/usr/bin/env python3
"""Non-self examine under the tap -- #6 examine follow-up (2026-12-07 open-loops session, 14:05 CT).

Pass 4 (tap session, 09:03 CT) proved the examine case executes end to
end for a SELF creature -- dispatcher, oid read, target resolution,
CreatureData sender ENTERED -- yet zero (0x1B) replies reach the seat.
Two legs were still open: (1) a NON-SELF creature target under the tap
(all productive runs examined the seat's own creature), and (2) the
exact early return INSIDE the sender after entry. This probe runs both.

Desk work first (this session, objdump of /tmp/nwserver.bin md5
0fa8c362): the sender has exactly three silent early returns after
entry, all converging on +0x9f (0x5ce48f): (A) GetGameObject != SUCCESS,
(B) vtable+0x68 returns NULL, (C) GetWriteMessage returns 0. The
PlayerInfo+0x24 flag (r15) only selects an extra write block at
+0x380 -- it does NOT gate the send. The sender-internal trace
(rig/examine_sender_trace.py, sourced via the FIFO + SIGINT pattern)
logs SND_ENTER / SND_GGO_OK / SND_68_OK / SND_FLAG / SND_SEND /
SND_FAIL, and the sequence names the death: ENTER without GGO_OK = (A);
GGO_OK without 68_OK = (B); both OK without SEND = (C); SEND logged =
the reply left the server (client recorder is then the suspect).

Setup mirrors rig/probe_use_qdump.py: A (taptest3/legalplayer3) +
B (bot4/legalplayer4) in dmfi_start_area, B in A roster + stream.
A examines B three times, 10 s apart, with the sender trace armed.
Witnesses: (0x1B) replies in A.examine_replies, raw-frame census
kinds delta (a 0x1B frame with empty examine_replies = recorder
misclassification), SND tap lines per examine.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import signal
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, _walk_messages)

hydrogen.load()

OUT = "/home/saskia/tapwork"
LOG = "/tmp/probe-examine-nonself.log"
TAPLOG = "/home/saskia/tapwork/capture_cast.log"
FIFOIN = "/home/saskia/tapwork/gdb.in"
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


def main():
    t_start = time.time()
    result = {"phase": "examine_nonself", "steps": []}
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
    stream_b = None
    for e in a.object_stream_snapshot():
        if roster_b and e["object_id"] == roster_b["object_id"]:
            stream_b = e
    log("B stream entry in A: %s" % stream_b)
    if not roster_b:
        log("ABORT: B not in A roster")
        result["fatal"] = "B not in A roster"
        with open(OUT + "/examine_nonself.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        b.disconnect()
        a.disconnect()
        log("DONE-ABORTED")
        return
    oid_b = roster_b["object_id"]
    log("B oid: 0x%08x" % oid_b)
    result["steps"].append({"b_oid": "0x%08x" % oid_b,
                            "b_in_stream": bool(stream_b)})

    # Arm the sender-internal trace before the examines.
    mark0 = tap_mark()
    armed = gdb_cmd("source /home/saskia/tapwork/examine_sender_trace.py",
                    "sender trace armed")
    log("arm sender trace: %s" % ("OK " + armed[0][:120] if armed else
                                  "TIMEOUT (no armed marker in 30s)"))
    result["steps"].append({"tap_armed": bool(armed)})

    age = time.time() - t_a_inworld
    if age < 10:
        time.sleep(10 - age)
        log("waited; A in-world age now %.1f s" % (time.time() - t_a_inworld))

    # Three non-self examines, 10 s apart.
    runs = []
    for i in range(3):
        mark_kinds = dict(a.kind_counts)
        mark_replies = len(a.examine_replies)
        mark_census = len(a.census)
        t_ex = time.time()
        a.examine(oid_b)
        log("examine %d sent on B 0x%08x at %.1f s" % (i + 1, oid_b, t_ex - t_start))
        time.sleep(10)
        replies = a.examine_replies[mark_replies:]
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        raw_1b = [c for c in a.census[mark_census:] if c["major"] == 0x1B]
        snd = tap_lines_since(mark0, lambda l: "SND_" in l)
        # Only the SND lines since this examine started (tap log is
        # append-only; filter by the examine time is approximate, so
        # keep the cumulative list and slice per run below).
        log("examine %d: replies=%d raw_1b_frames=%d kinds=%s"
            % (i + 1, len(replies), len(raw_1b), kinds))
        for ln in snd:
            log("  tap: " + ln)
        runs.append({"examine": i + 1, "replies": len(replies),
                     "raw_1b_frames": len(raw_1b), "kinds_delta": kinds,
                     "snd_lines_cumulative": snd})
    result["steps"].append({"runs": runs})

    snd_all = tap_lines_since(mark0, lambda l: "SND_" in l)
    enters = [l for l in snd_all if "SND_ENTER" in l]
    sends = [l for l in snd_all if "SND_SEND" in l]
    fails = [l for l in snd_all if "SND_FAIL" in l]
    ggo = [l for l in snd_all if "SND_GGO_OK" in l]
    ok68 = [l for l in snd_all if "SND_68_OK" in l]
    flags = [l for l in snd_all if "SND_FLAG" in l]
    total_replies = sum(r["replies"] for r in runs)
    log("SND totals: ENTER=%d GGO_OK=%d 68_OK=%d FLAG=%s SEND=%d FAIL=%d replies=%d"
        % (len(enters), len(ggo), len(ok68), flags, len(sends), len(fails), total_replies))
    if len(enters) >= 3 and len(sends) >= 3 and total_replies == 0:
        log("VERDICT: sender SENDS the (0x1B) reply %d/3 but the seat records 0 replies - recorder/client-side suspect" % len(sends))
        result["verdict"] = "send-no-reply-recorder-suspect"
    elif len(enters) >= 3 and len(ggo) < len(enters):
        log("VERDICT: death (A) - GetGameObject fails inside the sender (%d ENTER, %d GGO_OK)" % (len(enters), len(ggo)))
        result["verdict"] = "death-A-getgameobject"
    elif len(ggo) >= 3 and len(ok68) < len(ggo):
        log("VERDICT: death (B) - vtable+0x68 returns NULL (%d GGO_OK, %d 68_OK)" % (len(ggo), len(ok68)))
        result["verdict"] = "death-B-plus68-null"
    elif len(ok68) >= 3 and len(sends) < len(ok68):
        log("VERDICT: death (C) - GetWriteMessage fails (%d 68_OK, %d SEND)" % (len(ok68), len(sends)))
        result["verdict"] = "death-C-getwritemessage"
    elif total_replies > 0:
        log("VERDICT: non-self examine WORKS - %d (0x1B) replies received" % total_replies)
        result["verdict"] = "non-self-examine-works"
    else:
        log("VERDICT: inconclusive - ENTER=%d GGO_OK=%d 68_OK=%d SEND=%d FAIL=%d replies=%d"
            % (len(enters), len(ggo), len(ok68), len(sends), len(fails), total_replies))
        result["verdict"] = "inconclusive"

    # Disarm the tap trace, then cleanup.
    off = gdb_cmd("python sender_off()", "sender trace OFF")
    log("disarm: %s" % ("OK" if off else "TIMEOUT (check tap log)"))
    with open(OUT + "/examine_nonself.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
