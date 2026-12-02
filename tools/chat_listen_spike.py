#!/usr/bin/env python3
"""Read-only chat-witness listen on the NWN spike (5122 only).

Joins as the player bot, holds in-world for HOLD_S seconds
while recording every DATA payload (hex) and the parsed chat
tail, then disconnects. Sends no chat. Purpose: capture real
major-9 frames to verify the chat parser against wire truth.
"""
import collections
import json
import os
import sys
import time

HOST = "100.70.128.95"
PORT = 5122
ACCOUNT = "glimmer"
PUBLIC_ID = "EG4JTAPD"
REPO = os.path.expanduser("~/nwn-player-bot/nwn-dm-mcp")
CDKEY_INI = os.path.expanduser("~/nwn-player-bot/cdkey.ini")
FLOOD = os.path.expanduser("~/flood_frames.txt")
CHARACTER = "legalplayer1"
HOLD_S = 60

assert PORT == 5122, "spike only"
os.environ["HYDROGEN_LIB"] = os.path.expanduser(
    "~/nwn-player-bot/libhydrogen-old.so")
sys.path.insert(0, os.path.join(REPO, "src"))

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import PlayerSession, iter_message_kinds  # noqa: E402


class RecordingPlayer(PlayerSession):
    def __init__(self):
        super().__init__()
        self.payloads = []
        self.kinds = collections.Counter()

    def _handle_data_payload(self, payload):
        self.payloads.append(payload)
        for d, maj, mino in iter_message_kinds(payload):
            self.kinds[(d, maj, mino)] += 1
        super()._handle_data_payload(payload)


def main():
    hydrogen.load()
    cdkey = load_cdkey_token(CDKEY_INI)
    with open(FLOOD) as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    sess = RecordingPlayer()
    print(f"connecting {HOST}:{PORT} as {ACCOUNT} ...", flush=True)
    st = sess.connect(HOST, PORT, ACCOUNT, PUBLIC_ID, "", cdkey,
                      flood, in_world_timeout=30.0,
                      character=CHARACTER)
    print("status:", json.dumps({k: st[k] for k in
          ("state", "phase", "server_name", "module",
           "selected_character")}), flush=True)
    deadline = time.time() + HOLD_S
    seen_seq = 0
    while time.time() < deadline:
        time.sleep(2)
        tail = sess.chat_snapshot(limit=200,
                                  since_seq=seen_seq)
        for e in tail:
            print("CHAT:", json.dumps(
                {k: (v.hex() if isinstance(v, bytes) else v)
                 for k, v in e.items()}, default=str), flush=True)
            seen_seq = max(seen_seq, e.get("seq", 0))
        if sess.state != "in-world":
            print("state left in-world:", sess.state, flush=True)
            break
    print("final status:", json.dumps(sess.status(), default=str),
          flush=True)
    print("message kinds seen:",
          {f"{d:02x} {maj} {mino}": c
           for (d, maj, mino), c in sorted(sess.kinds.items())},
          flush=True)
    dump = os.path.expanduser(
        "~/nwn-player-bot/chat_listen_payloads.txt")
    with open(dump, "w") as f:
        for p in sess.payloads:
            f.write(p.hex() + "\n")
    print(f"payloads recorded: {len(sess.payloads)} -> {dump}",
          flush=True)
    sess.disconnect()
    print("disconnected", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
