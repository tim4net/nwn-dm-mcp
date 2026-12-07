#!/usr/bin/env python3
"""Lane 2 verification final (2026-12-07): seat A
(playbot2) examines seat B (bot4, non-self) twice and
itself once, against the fully deployed rig tree
(compression expansion + cumulative ack). Success =
examine replies recorded for the non-self target.
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

hydrogen.load()

LOG = "/tmp/verify-lane2.log"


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
    own = None
    b_oid = None
    for _ in range(45):
        snap = a.perception_snapshot()
        own = snap["own"]["object_id"] or own
        for oid in a.roster:
            if oid != own:
                b_oid = oid
        if own and b_oid:
            break
        time.sleep(1.0)
    log("own=%s B=%s" % (hex(own) if own else None,
                         hex(b_oid) if b_oid else None))
    if not b_oid:
        log("ABORT: B not visible")
        a.disconnect(); b.disconnect()
        return
    time.sleep(20)
    a.examine(b_oid)
    log("non-self examine 1 sent; replies %d"
        % len(a.examine_replies))
    time.sleep(7)
    a.examine(b_oid)
    log("non-self examine 2 sent; replies %d"
        % len(a.examine_replies))
    time.sleep(7)
    log("FINAL examine_replies: %d last_ack=%s z=%d err=%d"
        % (len(a.examine_replies), a._last_ack,
           a._sess.z_messages, a._sess.z_errors))
    for r in a.examine_replies:
        log("reply minor=0x%02x body_len=%d" % (r["minor"],
                                                len(r["body"])))
    a.disconnect(); b.disconnect()
    log("DONE")


if __name__ == "__main__":
    main()
