#!/usr/bin/env python3
"""Lane 2b (2026-12-07): capture FULL payloads of the frame
type 0x0F replies a seat receives, for offline decompression
analysis. Single seat (taptest3/legalplayer3), four SELF
examines -- run 1 of probe_examine_lane2.py proved a self
examine draws the same 0x0F frame (352-byte panel). No gdb,
no restart, spike only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

hydrogen.load()

LOG = "/tmp/probe-examine-lane2b.log"
OUT = "/home/saskia/tapwork/examine_lane2b.json"


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def main():
    sink = []
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = PlayerSession()
    st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer3")
    log("connect A: %s %s" % (st.get("phase"), st.get("state")))
    t_in = time.time()

    raw = s._sess
    orig_plain = raw.recv_plaintext

    def logged_plain(timeout=None):
        plain = orig_plain(timeout=timeout)
        if len(plain) >= 12 and plain[0] == 0x4D and plain[7] == 0x0F:
            sink.append({"t": time.time(),
                         "fid": int.from_bytes(plain[3:5], "big"),
                         "payload_hex": plain[12:].hex()})
            log("0x0F frame captured: fid=%d payload=%d bytes"
                % (int.from_bytes(plain[3:5], "big"),
                   len(plain) - 12))
        return plain

    raw.recv_plaintext = logged_plain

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
    for i in range(4):
        t_ex = time.time()
        s.examine(own)
        sends.append(t_ex)
        log("self examine %d sent at epoch %.3f" % (i + 1, t_ex))
        time.sleep(8)
    log("examine_replies recorded: %d" % len(s.examine_replies))
    with open(OUT, "w") as f:
        json.dump({"sends": sends, "frames_0f": sink,
                   "replies": len(s.examine_replies)}, f, indent=1)
    s.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
