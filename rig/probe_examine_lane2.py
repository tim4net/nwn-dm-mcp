#!/usr/bin/env python3
"""Lane 2 (2026-12-07): where does the (0x1B) examine reply die
DOWNSTREAM of the sender? Packet-level dig, NO gdb, no restart.

Proven before this probe (INTERACT.md eighth pass): the
CreatureData sender builds the 342-byte (0x1B) reply and calls
SendServerToPlayerMessage 3/3 for a non-self examine; all three
sender early returns are exonerated; the seat records 0 replies
and 0 raw (0x1B) frames AT THE SESSION LAYER. But the session
layer only ever sees frames that (a) decrypt, (b) carry frame
type 0x0A/0x4A, and (c) start with 'P' -- and it never
reassembles multi-frame messages. "Zero raw frames" is
therefore a statement about the session layer, not the wire.

This probe watches BELOW the session layer, two ways at once:
1. Transport loggers on seat A: every raw UDP datagram the
   socket returns (size, first byte) and every decrypted frame
   (frame_id, type, [8:10] total-frames field, [10:12] length
   field, payload head), including frames the hold loop will
   discard and decrypt/assert failures it swallows.
2. A tcpdump pcap on xps-1 (started by the operator around
   this probe) over 'udp port 51220' on all interfaces:
   kernel-level truth about what leaves the server container
   and what is delivered to A's ephemeral port.

Setup mirrors rig/probe_examine_nonself.py: A =
taptest3/legalplayer3, B = bot4/legalplayer4, dmfi_start_area,
127.0.0.1:51220. Baseline first: B shouts, A must hear it
(proves the receive path is alive in the same session and
gives a known-good server->A datagram signature). Then three
non-self examines of B, 12 s apart, plus one self examine.
Examine send times are logged as epoch floats for pcap
correlation.

Runs on xps-1 against the SPIKE only.
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, _walk_messages)

hydrogen.load()

OUT = "/home/saskia/tapwork"
LOG = "/tmp/probe-examine-lane2.log"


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


def install_transport_loggers(sess, tag, sink):
    """Wrap the NWNSession's raw recv + plaintext recv so EVERY
    datagram/frame is recorded, including ones the hold loop
    discards (wrong type, non-'P' payload, fragment
    continuations) and decrypt/assert failures it swallows."""
    raw = sess._sess
    orig_recv = raw._recv
    orig_plain = raw.recv_plaintext

    def logged_recv():
        data = orig_recv()
        sink.append({"kind": "udp", "tag": tag, "t": time.time(),
                     "len": len(data),
                     "b0": data[0] if data else None})
        return data

    def logged_plain(timeout=None):
        try:
            plain = orig_plain(timeout=timeout)
        except Exception as e:
            if type(e).__name__ != "timeout":
                sink.append({"kind": "plain_err", "tag": tag,
                             "t": time.time(),
                             "err": type(e).__name__})
            raise
        rec = {"kind": "frame", "tag": tag, "t": time.time(),
               "len": len(plain)}
        if len(plain) >= 12 and plain[0] == 0x4D:
            rec.update({
                "fid": int.from_bytes(plain[3:5], "big"),
                "ftype": plain[7],
                "total_frames": int.from_bytes(plain[8:10], "big"),
                "lenfield": int.from_bytes(plain[10:12], "big"),
                "payload_len": len(plain) - 12,
                "head": plain[12:28].hex(),
                "payload_hex": plain[12:].hex()})
        else:
            rec["head"] = plain[:16].hex()
        sink.append(rec)
        return plain

    raw._recv = logged_recv
    raw.recv_plaintext = logged_plain


def connect(account, pubid, cdkey_path, character):
    cdkey = load_cdkey_token(cdkey_path)
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, account, pubid, "",
                   cdkey, flood, in_world_timeout=45.0,
                   character=character)
    log("connect %s: %s %s" % (account, st.get("phase"),
                               st.get("state")))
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


def window(sink, t0, t1):
    return [r for r in sink if t0 <= r["t"] <= t1]


def main():
    t_start = time.time()
    result = {"phase": "examine_lane2", "steps": []}
    sink = []

    b = connect("bot4", "ADTMLW9U",
                "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4/cdkey.ini",
                "legalplayer4")
    a = connect("taptest3", "N6DCP6YA",
                "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini",
                "legalplayer3")
    t_a_inworld = time.time()
    install_transport_loggers(a, "A", sink)
    log("A local_port: %s" % a._sess.local_port)
    result["a_local_port"] = a._sess.local_port
    wait_stream(a)
    time.sleep(3)

    roster_b = None
    for e in a.roster_snapshot():
        if "legal4" in (e.get("name") or "").lower():
            roster_b = e
    log("B roster entry in A: %s" % roster_b)
    if not roster_b:
        log("ABORT: B not in A roster")
        result["fatal"] = "B not in A roster"
        with open(OUT + "/examine_lane2.json", "w") as f:
            json.dump(result, f, indent=1, default=str)
        b.disconnect()
        a.disconnect()
        log("DONE-ABORTED")
        return
    oid_b = roster_b["object_id"]
    own_a = a.perception_snapshot()["own"]["object_id"]
    log("B oid: 0x%08x ; A own oid: 0x%08x" % (oid_b, own_a))

    # Baseline: B shouts; A must hear it in the same session.
    mark_chat = len(a.chat_snapshot(limit=50))
    t_shout = time.time()
    b.shout("lane2 baseline shout")
    time.sleep(4)
    chats = a.chat_snapshot(limit=50)[mark_chat:]
    heard = [c for c in chats
             if "lane2 baseline" in (c.get("text") or "")]
    log("baseline shout heard by A: %s (%d new chats)"
        % (bool(heard), len(chats)))
    result["steps"].append({
        "baseline_shout_t": t_shout, "heard": bool(heard),
        "frames_in_window": window(sink, t_shout, t_shout + 4)})

    # Settle hygiene: examine only once A is >20 s in-world.
    age = time.time() - t_a_inworld
    if age < 22:
        time.sleep(22 - age)
        log("A in-world age now %.1f s" % (time.time() - t_a_inworld))

    runs = []
    targets = [("nonself", oid_b)] * 3 + [("self", own_a)]
    for i, (kind, oid) in enumerate(targets):
        mark_kinds = dict(a.kind_counts)
        mark_replies = len(a.examine_replies)
        mark_census = len(a.census)
        t_ex = time.time()
        a.examine(oid)
        log("examine %d (%s 0x%08x) sent at epoch %.3f"
            % (i + 1, kind, oid, t_ex))
        time.sleep(12)
        replies = a.examine_replies[mark_replies:]
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        raw_1b = [c for c in a.census[mark_census:]
                  if c["major"] == 0x1B]
        win = window(sink, t_ex, t_ex + 12)
        udp_win = [r for r in win if r["kind"] == "udp"]
        frame_win = [r for r in win if r["kind"] == "frame"]
        big_frames = [r for r in frame_win
                      if r.get("payload_len", 0) > 200
                      or r.get("total_frames", 1) != 1]
        log("examine %d: replies=%d raw_1b=%d kinds=%s udp=%d "
            "frames=%d big_or_multiframe=%s"
            % (i + 1, len(replies), len(raw_1b), kinds,
               len(udp_win), len(frame_win), big_frames))
        runs.append({"examine": i + 1, "kind": kind,
                     "oid": "0x%08x" % oid, "t_send": t_ex,
                     "replies": len(replies),
                     "raw_1b_frames": len(raw_1b),
                     "kinds_delta": kinds,
                     "udp_in_window": udp_win,
                     "frames_in_window": frame_win})
    result["steps"].append({"runs": runs})
    result["transport_total"] = {
        "udp": sum(1 for r in sink if r["kind"] == "udp"),
        "frames": sum(1 for r in sink if r["kind"] == "frame"),
        "plain_errs": [r for r in sink if r["kind"] == "plain_err"]}

    with open(OUT + "/examine_lane2.json", "w") as f:
        json.dump(result, f, indent=1, default=str)
    b.disconnect()
    a.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
