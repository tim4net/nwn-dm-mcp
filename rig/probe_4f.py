#!/usr/bin/env python3
"""Lane 2 probe (2026-12-07): dump full buffers whose first
frame type is 0x4F, from a two-seat spike session (no
examines). Runs against the UNPATCHED deployed tree.
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import NWNSession, PlayerSession  # noqa: E402

hydrogen.load()

LOG = "/tmp/probe-4f.log"
DUMP = "/home/saskia/tapwork/frames_4f.txt"

_orig_recv = NWNSession.recv_plaintext


def _patched_recv(self, timeout=None):
    plain = _orig_recv(self, timeout=timeout)
    if len(plain) >= 12 and plain[0] == 0x4D and plain[7] == 0x4F:
        with open(DUMP, "a") as f:
            f.write(plain.hex() + "\n")
        log("0x4F buffer: len %d fid %d ack %d tf %d lenf %d "
            "idx_501b %d" % (
                len(plain),
                int.from_bytes(plain[3:5], "big"),
                int.from_bytes(plain[5:7], "big"),
                int.from_bytes(plain[8:10], "big"),
                int.from_bytes(plain[10:12], "big"),
                plain.find(b"\x50\x1b")))
    return plain


NWNSession.recv_plaintext = _patched_recv


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def connect(account, pubid, cdkey_path, character):
    cdkey = load_cdkey_token(cdkey_path)
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = PlayerSession()
    st = s.connect("127.0.0.1", 51220, account, pubid, "",
                   cdkey, flood, in_world_timeout=45.0,
                   character=character)
    log("connect %s: %s %s" % (account, st.get("phase"),
                               st.get("state")))
    return s


def main():
    b = connect("bot4", "ADTMLW9U",
                "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4/cdkey.ini",
                "legalplayer4")
    a = connect("playbot2", "67MX9UHJ",
                "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot2/cdkey.ini",
                "legalplayer2")
    log("holding 40 s")
    time.sleep(40)
    a.disconnect(); b.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
