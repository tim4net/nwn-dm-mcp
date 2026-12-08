#!/usr/bin/env python3
"""DM-talk (9,14) live confirmation -- TAP-FREE (2026-12-07 18:05 open-loops run).

Open item (PLAYER.md, Chat; COMMANDS.md top-10 #1): DM talk (9, 14)
carries the patched full length-fielded form, but its live
confirmation is still owed -- the DM phases never ran. The Dec 2/3
re-tests proved talk/shout/party/whisper delivery to a listening
protocol seat; (9, 14) is the one send form never confirmed live.

Probe: DM seat Merrick (connected via the DM feed, 8795) sends one
(9, 14) DM chat; taptest3/listener (direct PlayerSession, seeded
at the entry cluster, settled 20 s) records delivery. Verdict is
the listener's chat ring + major-9 frame census, corroborated by
the spike server log CHAT line (checked separately, read-only).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import sqlite3
import sys
import time
import urllib.request

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/dmtalk_1805.json"
LOG = "/tmp/probe-dmtalk-1805.log"
ENTRY = (40.7, 17.0)
DM_FEED = "http://127.0.0.1:8795/call"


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


def seed_location(x, y):
    con = sqlite3.connect(DB)
    con.execute("UPDATE arc1_player_location SET x = %s, y = %s,"
                " z = 0.0 WHERE account = 'taptest3'" % (x, y))
    con.commit()
    con.close()


def feed_call(tool, args, timeout=25):
    req = urllib.request.Request(
        DM_FEED,
        data=json.dumps({"tool": tool, "args": args}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode())


def connect_listener():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = CensusSession()
        try:
            st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA",
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer3")
        except SessionError as e:
            log("connect listener attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect listener attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat listener after retries")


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
    result = {"phase": "dmtalk_1805", "steps": []}
    seed_location(*ENTRY)
    log("seeded taptest3 saved location -> entry cluster %s" % (ENTRY,))
    a = connect_listener()
    t_inworld = time.time()
    wait_stream(a)
    time.sleep(3)
    log("listener own oid: 0x%08x"
        % a.perception_snapshot()["own"]["object_id"])

    # DM seat state before the send (feed). NOTE: use dm_status,
    # not player_status -- the DM driver's player_status reads
    # CTX.player, the never-connected player session object on
    # that driver (stale residue: disconnected, target 5122,
    # TimeoutError), while the DM seat is CTX.session. See
    # PLAYER.md Chat, 2026-12-07 19:05 CT diagnosis.
    try:
        st = feed_call("dm_status", {})
        log("DM feed dm_status: %s" % (st.get("text") or "")[:200])
        result["steps"].append({"dm_status_before": st})
    except Exception as e:
        log("DM status read failed: %s" % e)

    age = time.time() - t_inworld
    if age < 20:
        time.sleep(20 - age)
    log("listener settled (age %.0f s)" % (time.time() - t_inworld))

    mark_kinds = dict(a.kind_counts)
    mark_census = len(a.census)
    mark_chat = a.chat_snapshot(limit=20)
    mark_chat_n = len(mark_chat)
    log("chat ring before send: %d entries" % mark_chat_n)

    stamp = time.strftime("%H:%M:%S")
    text = ("DM-talk probe %s CT -- Saskia testing the DM channel, "
            "please ignore." % time.strftime("%H:%M"))
    log("DM sending dm_say: %r" % text)
    try:
        r = feed_call("dm_say", {"text": text}, timeout=25)
        log("dm_say feed reply ok=%s is_error=%s text=%s"
            % (r.get("ok"), r.get("is_error"), (r.get("text") or "")[:300]))
        result["steps"].append({"dm_say": r, "text": text, "sent_at": stamp})
    except Exception as e:
        log("dm_say FAILED: %s" % e)
        result["steps"].append({"dm_say_error": str(e), "text": text})

    log("watching 30 s for the DM chat delivery ...")
    try:
        time.sleep(30)
        kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
                 for k, v in a.kind_counts.items()
                 if v - mark_kinds.get(k, 0)}
        new_events = a.census[mark_census:]
        chats = a.chat_snapshot(limit=20)
        new_chats = chats[mark_chat_n:]
        log("kinds delta: %s" % kinds)
        log("new chat entries: %d" % len(new_chats))
        for c in new_chats:
            log("  CHAT seq=%s channel=%s speaker=%s text=%r"
                % (c.get("seq"), c.get("channel"), c.get("speaker"),
                   c.get("text")))
        for ev in new_events:
            if (ev["major"], ev["minor"]) not in ((5, 1), (54, 2), (3, 3)):
                log("  NON-BASELINE kind (%d,%d) body %s"
                    % (ev["major"], ev["minor"], ev["body"][:200]))
        log("new census events: %d" % len(new_events))
        result["steps"].append({"kinds_delta": kinds,
                                "new_chats": new_chats,
                                "new_events": new_events})
        with open(OUT, "w") as f:
            json.dump(result, f, indent=1, default=str)
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect failed: %s" % e)
        time.sleep(2)
        seed_location(*ENTRY)
        log("taptest3 saved location restored -> entry cluster %s"
            % (ENTRY,))
    log("DONE")


if __name__ == "__main__":
    main()
