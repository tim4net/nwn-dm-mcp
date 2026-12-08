#!/usr/bin/env python3
"""Examine Step 3 -- client-side raw-frame dump (2026-12-07 open-loops session, 23:05 CT).

Plan doc docs/examine-send-wrapper-dig-plan.md Step 3: dump RAW inbound
frames on the protocol seat during an examine window. Still undone from
pass 4 -- "do not infer from the census alone". This splits "sent but
not received" from "never sent" independently of the tap, and it can run
any time a seat is in-world -- it does not wait for the window.

Shape mirrors rig/probe_examine_nonself.py (14:11 CT): A (taptest3 /
legalplayer3) examines B (bot4 / legalplayer4) three times, non-self,
10 s apart. New here: NWNSession._recv is monkeypatched to log every
UDP datagram A receives (timestamp, local port, length, head bytes) --
the true raw level, below decrypt + inflate. The census level
(_walk_messages on inflated payloads) is kept alongside, so the two
levels are comparable in one run.

Readings:
- A compressed message expands in the window (z_messages +1) but the
  census shows no 0x1B -> the frame arrived and inflated; the death is
  in the client parser/recorder, not the server at all.
- No datagram beyond baseline and no z_messages delta -> nothing
  arrived -> server-side drop (PacketizeSmall no-match, corroborated
  from the client side).
- z_errors increments -> the inflate path itself drops the segment.

Note the pass-9 compression subtlety: a repeated 342-byte ExamineGui
panel arrives as an ~11-byte persistent-stream fragment (back-reference
to the first send), so the FIRST examine is the cleanest byte-count
read; later ones shrink. Judge the first window on bytes, all three on
z_messages deltas.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
No tap attach, no spike change, no driver taken -- pure client-side.
"""
import json
import os
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    NWNSession, PlayerSession, _walk_messages)

hydrogen.load()

OUT = "/home/saskia/tapwork"
LOG = "/tmp/probe-examine-rawdump.log"
RAWLOG = "/tmp/probe-examine-rawdump-raw.log"

# --- raw datagram tap: monkeypatch NWNSession._recv -------------
_raw_fh = open(RAWLOG, "a", buffering=1)
_orig_recv = NWNSession._recv


def _logged_recv(self):
    data = _orig_recv(self)
    _raw_fh.write("%.3f %d %d %s\n" % (
        time.time(), self.sock.getsockname()[1], len(data),
        data[:8].hex()))
    return data


NWNSession._recv = _logged_recv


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


def raw_window(port, t0, t1):
    """Datagrams on A's local port in [t0, t1): count, bytes, sizes."""
    n, total, sizes = 0, 0, []
    try:
        with open(RAWLOG) as f:
            for ln in f:
                parts = ln.split()
                if len(parts) < 4:
                    continue
                ts, p, ln_bytes = float(parts[0]), int(parts[1]), int(parts[2])
                if p == port and t0 <= ts < t1:
                    n += 1
                    total += ln_bytes
                    sizes.append(ln_bytes)
    except FileNotFoundError:
        pass
    return {"n": n, "bytes": total, "sizes": sizes}


def main():
    t_start = time.time()
    result = {"phase": "examine_rawdump", "steps": []}
    a = connect_a()
    t_a_inworld = time.time()
    a_port = a._sess.sock.getsockname()[1]
    log("A local port: %d" % a_port)
    wait_stream(a)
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
        with open(OUT + "/examine_rawdump.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        b.disconnect()
        a.disconnect()
        log("DONE-ABORTED")
        return
    oid_b = roster_b["object_id"]
    log("B oid: 0x%08x" % oid_b)

    # Settle: first examine at in-world age >= 20 s (GetGameObject
    # TGTNULL window, 11:05 CT finding).
    age = time.time() - t_a_inworld
    if age < 20:
        time.sleep(20 - age)
        log("waited; A in-world age now %.1f s" % (time.time() - t_a_inworld))

    # Baseline: 10 s quiet window (no examine) -- datagram rate/bytes.
    t_base0 = time.time()
    z_base = (a._sess.z_messages, a._sess.z_errors)
    kinds_base = dict(a.kind_counts)
    time.sleep(10)
    t_base1 = time.time()
    base = raw_window(a_port, t_base0, t_base1)
    log("BASELINE 10 s: datagrams=%d bytes=%d z_messages=%d->%d z_errors=%d->%d kinds=%s"
        % (base["n"], base["bytes"], z_base[0], a._sess.z_messages,
           z_base[1], a._sess.z_errors,
           {("%d,%d" % k): v - kinds_base.get(k, 0)
            for k, v in a.kind_counts.items()
            if v - kinds_base.get(k, 0)}))
    result["steps"].append({"baseline_10s": base,
                            "z_messages_delta": a._sess.z_messages - z_base[0],
                            "z_errors_delta": a._sess.z_errors - z_base[1]})

    # Three non-self examines, 10 s apart, raw + census per window.
    runs = []
    for i in range(3):
        mark_kinds = dict(a.kind_counts)
        mark_replies = len(a.examine_replies)
        mark_census = len(a.census)
        z0 = (a._sess.z_messages, a._sess.z_errors)
        t_ex = time.time()
        a.examine(oid_b)
        log("examine %d sent on B 0x%08x at %.1f s" % (i + 1, oid_b, t_ex - t_start))
        time.sleep(10)
        t_end = time.time()
        win = raw_window(a_port, t_ex, t_end)
        replies = a.examine_replies[mark_replies:]
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        raw_1b = [c for c in a.census[mark_census:] if c["major"] == 0x1B]
        log("examine %d: replies=%d raw_1b=%d datagrams=%d bytes=%d "
            "z_msg+%d z_err+%d kinds=%s sizes=%s"
            % (i + 1, len(replies), len(raw_1b), win["n"], win["bytes"],
               a._sess.z_messages - z0[0], a._sess.z_errors - z0[1],
               kinds, win["sizes"]))
        runs.append({"examine": i + 1, "replies": len(replies),
                     "raw_1b_frames": len(raw_1b), "raw": win,
                     "z_messages_delta": a._sess.z_messages - z0[0],
                     "z_errors_delta": a._sess.z_errors - z0[1],
                     "kinds_delta": kinds})
    result["steps"].append({"runs": runs})

    total_replies = sum(r["replies"] for r in runs)
    total_zmsg = sum(r["z_messages_delta"] for r in runs)
    total_zerr = sum(r["z_errors_delta"] for r in runs)
    base_rate = result["steps"][0]["baseline_10s"]
    log("TOTALS: replies=%d z_messages_delta=%d z_errors_delta=%d "
        "baseline datagrams/10s=%d bytes/10s=%d"
        % (total_replies, total_zmsg, total_zerr,
           base_rate["n"], base_rate["bytes"]))
    if total_zmsg > 0 and total_replies == 0:
        log("VERDICT: compressed frames ARRIVED and inflated in the examine windows but the seat records 0 replies - CLIENT-SIDE parser/recorder suspect")
        result["verdict"] = "arrived-inflated-recorder-suspect"
    elif total_zmsg == 0 and total_zerr == 0 and total_replies == 0:
        win_bytes = [r["raw"]["bytes"] for r in runs]
        if all(w <= base_rate["bytes"] + 200 for w in win_bytes):
            log("VERDICT: nothing beyond baseline arrived in any examine window - SERVER-SIDE drop (PacketizeSmall no-match corroborated from the client side)")
            result["verdict"] = "nothing-arrived-server-side"
        else:
            log("VERDICT: bytes arrived above baseline but no compressed message expanded and no reply - INCONCLUSIVE (uncompressed arrival or retransmit?)")
            result["verdict"] = "inconclusive-bytes-no-expand"
    elif total_zerr > 0:
        log("VERDICT: inflate errors in the examine windows (%d) - CLIENT-SIDE decompression suspect" % total_zerr)
        result["verdict"] = "inflate-errors-client-side"
    elif total_replies > 0:
        log("VERDICT: non-self examine WORKS - %d (0x1B) replies received" % total_replies)
        result["verdict"] = "non-self-examine-works"
    else:
        log("VERDICT: inconclusive - replies=%d z_msg=%d z_err=%d"
            % (total_replies, total_zmsg, total_zerr))
        result["verdict"] = "inconclusive"

    with open(OUT + "/examine_rawdump.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
