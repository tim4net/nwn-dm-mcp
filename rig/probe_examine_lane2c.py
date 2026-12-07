#!/usr/bin/env python3
"""Lane 2c (2026-12-07): capture EVERY frame of a connection
from the first framed packet (class-level patch of
NWNSession.recv_plaintext installed BEFORE connect), so the
net-layer compression stream is captured from its true head.
For each frame records fid / type / [8:10] total-frames /
[10:12] length field; full payload hex for type 0x0F only.
Single seat (taptest3/legalplayer3), three self examines
after entry. No gdb, no restart, spike only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import NWNSession, PlayerSession  # noqa: E402

hydrogen.load()

LOG = "/tmp/probe-examine-lane2c.log"
OUT = "/home/saskia/tapwork/examine_lane2c.json"
RECORDS = []

_orig_recv = NWNSession.recv_plaintext


def _patched_recv(self, timeout=None):
    plain = _orig_recv(self, timeout=timeout)
    if len(plain) >= 12 and plain[0] == 0x4D:
        rec = {"t": time.time(),
               "fid": int.from_bytes(plain[3:5], "big"),
               "ftype": plain[7],
               "total_frames": int.from_bytes(plain[8:10], "big"),
               "lenfield": int.from_bytes(plain[10:12], "big"),
               "plen": len(plain) - 12}
        if plain[7] == 0x0F:
            rec["payload_hex"] = plain[12:].hex()
        RECORDS.append(rec)
    return plain


NWNSession.recv_plaintext = _patched_recv


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def main():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot1/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = PlayerSession()
    st = s.connect("127.0.0.1", 51220, "playbot1", "33G34LGF", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer1")
    log("connect A: %s %s" % (st.get("phase"), st.get("state")))
    t_in = time.time()
    own = None
    for _ in range(40):
        own = s.perception_snapshot()["own"]["object_id"]
        if own:
            break
        time.sleep(1.0)
    log("own oid: %s" % ("0x%08x" % own if own else None))
    if not own:
        log("ABORT: own oid never landed")
        s.disconnect()
        return
    age = time.time() - t_in
    if age < 22:
        time.sleep(22 - age)
    sends = []
    for i in range(3):
        t_ex = time.time()
        s.examine(own)
        sends.append(t_ex)
        log("self examine %d sent at epoch %.3f" % (i + 1, t_ex))
        time.sleep(8)
    log("examine_replies recorded: %d" % len(s.examine_replies))
    with open(OUT, "w") as f:
        json.dump({"sends": sends, "frames": RECORDS,
                   "replies": len(s.examine_replies)}, f, indent=1)
    s.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
