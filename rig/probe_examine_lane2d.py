#!/usr/bin/env python3
"""Lane 2d (2026-12-07): full-bytes capture of EVERY frame of
a connection from the first framed packet (class-level patch
of NWNSession.recv_plaintext installed BEFORE connect).
Stores the complete plaintext of each returned buffer so the
net-layer reassembly (0x0F start frames + 0x08 continuation
fragments) and the persistent zlib stream can be replayed
offline byte-exactly. Single seat (playbot1/legalplayer1),
three self examines after entry. No gdb, no restart, spike
only (127.0.0.1:51220).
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

LOG = "/tmp/probe-examine-lane2d.log"
OUT = "/home/saskia/tapwork/examine_lane2d.json"
RECORDS = []

_orig_recv = NWNSession.recv_plaintext


def _patched_recv(self, timeout=None):
    plain = _orig_recv(self, timeout=timeout)
    if plain:
        RECORDS.append({"t": time.time(), "hex": plain.hex()})
    return plain


NWNSession.recv_plaintext = _patched_recv


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def main():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot2/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = PlayerSession()
    st = s.connect("127.0.0.1", 51220, "playbot2", "67MX9UHJ", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer2")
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
        json.dump({"sends": sends, "buffers": RECORDS,
                   "replies": len(s.examine_replies)}, f, indent=1)
    s.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
