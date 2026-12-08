#!/usr/bin/env python3
"""Célie dialog REPLY-selection probe -- TAP-FREE (2026-12-08 03:05 open-loops run).

Run #94 Célie retest, talk legs R2-R7, second leg after the 02:05
dialog-open probe (rig/probe_celie_dialog.py, nwn-dm-mcp a237b00):
the conversation OPENED live via Dialog (6, 0x08) -- (20,1) entry
0.06 s after the send, (20,2) with all 5 replies.

This run proves REPLY SELECTION live. Desk read this run (spike
binary copy /home/saskia/binwork/nwserver, INTERACT.md pass 17):
CNWSMessage::HandlePlayerToServerDialogMessage @0x659690 handles
ONLY subtype 3 and reads, in order, ReadOBJECTIDServer (target
oid), ReadDWORD(32) (reply index -- HandleReply bounds-checks it
against the current entry's reply count), ReadBYTE(1, 8) (flag --
0 = normal reply, entry check enforced; nonzero only logs and
proceeds), ReadDWORD(32) (entry index -- must equal the dialog's
current entry when flag is 0). CNWSDialog::HandleReply @0x6547f0
then advances the dialog to the reply's next entry. The client
message is therefore (major 0x14, subtype 3): OBJECTID + DWORD
reply_index + BYTE flag(0) + DWORD entry_index, length-fielded
like every other client message.

Method: same seed as the dialog-open probe -- taptest3/legalplayer3
to Market Square 1 m east of Célie (33.0, 98.0), facing west
(180.0); connect; settle 20 s; bridge inspect RGX_MOUTHPIECE ->
oid; Dialog (6, 0x08) via PlayerSession.dialog_witnessed; parse
the (20,2) replies frame for the entry index + reply list;
select reply 0 ("Did you tie that new gris-gris bag on the
oak?") via the (20,3) shape above and watch 30 s for the next
(20,1) entry + (20,2) replies -- a new entry proves the reply
drove the dialog forward. Then, if the new node's replies hold
an obvious exit line, select it and watch 10 s for the close;
otherwise disconnect (dialog state is per-connection, the seat
is throwaway, no quest effect is expected -- the open probe
left arc1_quest_state at 34).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import re
import sqlite3
import struct
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import load_cdkey_token, build_message  # noqa: E402
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/celie_dialog_reply_0305.json"
LOG = "/tmp/probe-celie-dialog-reply-0305.log"
CELIE_TAG = "RGX_MOUTHPIECE"
SEED = {"area_tag": "RiverthrowVillageSquare",
        "area_resref": "riverthrowvillag",
        "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}

EXIT_WORDS = ("all for now", "goodbye", "farewell", "leave",
              "enough", "be on my way", "must go")


def build_dialog_reply(object_id, reply_index, entry_index, flag=0):
    """Dialog reply (major 0x14, subtype 3): OBJECTID + DWORD
    reply_index + BYTE flag + DWORD entry_index, plus the
    trailing zero byte every other client input message
    carries (the 03:05 first attempt sent 13 bytes with no
    trailing byte and drew no reply in 30 s -- the handler
    gates on MessageReadOverflow/Underflow after its reads,
    so the trailing byte is structural here too). Desk-pinned
    this run from HandlePlayerToServerDialogMessage @0x659690
    + CNWSDialog::HandleReply @0x6547f0."""
    return build_message(0x14, 0x03,
                         struct.pack("<I", object_id & 0xFFFFFFFF)
                         + struct.pack("<I", reply_index & 0xFFFFFFFF)
                         + bytes([flag & 0xFF])
                         + struct.pack("<I", entry_index & 0xFFFFFFFF)
                         + b"\x00")


def parse_replies_frame(body_hex):
    """(20,2) body: DWORD entry_index, OBJECTID player, DWORD
    count, then per reply: DWORD index, DWORD len, text bytes.
    Returns (entry_index, [(index, text)]) plus the raw tail
    bytes after the last reply (fixture, unparsed)."""
    b = bytes.fromhex(body_hex)
    entry_index = struct.unpack_from("<I", b, 0)[0]
    count = struct.unpack_from("<I", b, 8)[0]
    off = 12
    replies = []
    for _ in range(count):
        idx = struct.unpack_from("<I", b, off)[0]
        ln = struct.unpack_from("<I", b, off + 4)[0]
        txt = b[off + 8:off + 8 + ln].decode("utf-8", "replace")
        replies.append((idx, txt))
        off += 8 + ln
    return entry_index, replies, b[off:].hex()


def parse_entry_frame(body_hex):
    """(20,1) body: 3x OBJECTID, DWORD len, text bytes, 1 tail
    byte (locstring tail, fixture). Returns the entry text."""
    b = bytes.fromhex(body_hex)
    ln = struct.unpack_from("<I", b, 12)[0]
    raw = b[16:16 + ln]
    if raw and raw[-1] == 0x83:
        raw = raw[:-1]
    return raw.decode("utf-8", "replace")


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
    with open(LOG, "a") as f:
        f.write(line + "\n")
    try:
        print(line, flush=True)
    except (BrokenPipeError, OSError):
        pass


def read_row():
    con = sqlite3.connect(DB)
    row = con.execute(
        "SELECT area_tag, area_resref, x, y, z, facing"
        " FROM arc1_player_location WHERE account = 'taptest3'").fetchone()
    con.close()
    return {"area_tag": row[0], "area_resref": row[1], "x": row[2],
            "y": row[3], "z": row[4], "facing": row[5]}


def write_row(r):
    con = sqlite3.connect(DB)
    con.execute(
        "UPDATE arc1_player_location SET area_tag = ?, area_resref = ?,"
        " x = ?, y = ?, z = ?, facing = ? WHERE account = 'taptest3'",
        (r["area_tag"], r["area_resref"], r["x"], r["y"], r["z"],
         r["facing"]))
    con.commit()
    con.close()


def connect_a():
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
            log("connect A attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            time.sleep(25)
            continue
        log("connect A attempt %d: %s %s"
            % (attempt + 1, st.get("phase"), st.get("state")))
        if st.get("phase") == "in-world":
            return s
        try:
            s.disconnect()
        except Exception:
            pass
        time.sleep(25)
    raise RuntimeError("could not seat A after retries")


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


def dialog_frames_since(a, mark_census):
    return [ev for ev in a.census[mark_census:] if ev["major"] == 20]


def main():
    result = {"phase": "celie_dialog_reply_0305", "steps": []}
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["steps"].append({"original_row": orig})
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=CELIE_TAG)
    q.close()
    write_row(SEED)
    log("seeded taptest3 saved location -> Célie standoff %s" % (SEED,))
    a = connect_a()
    t_inworld = time.time()
    try:
        wait_stream(a)
        time.sleep(3)
        q = BridgeQueue(DB)
        row = q.row(insp_id)
        q.close()
        log("inspect row: %s" % row)
        mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
        if not mm:
            log("inspect did NOT resolve -- no Dialog, verdict is the inspect")
            result["steps"].append({"inspect": row, "celie_oid": None})
            with open(OUT, "w") as f:
                json.dump(result, f, indent=1, default=str)
            return
        celie_oid = int(mm.group(1), 16)
        log("Célie oid: 0x%08x" % celie_oid)
        result["steps"].append({"inspect": row, "celie_oid": celie_oid})

        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("A settled (age %.0f s), 1 m from Célie"
            % (time.time() - t_inworld))

        # --- leg 1: open the dialog (same shape as the 02:05 probe)
        mark_kinds = dict(a.kind_counts)
        mark_census = len(a.census)
        w = a.dialog_witnessed(celie_oid, timeout=60.0)
        log("dialog_witnessed on Célie (60 s window): opened=%s frames=%d"
            % (w["opened"], len(w["frames"])))
        result["steps"].append({"dialog_witness": w})
        if not w["opened"]:
            log("DIALOG DID NOT OPEN -- reply leg cannot run")
            result["steps"].append({"reply": {"ran": False,
                                              "reason": "no open"}})
            with open(OUT, "w") as f:
                json.dump(result, f, indent=1, default=str)
            return
        frames20 = [fr for fr in w["frames"] if fr["major"] == 20]
        entry_fr = next((fr for fr in frames20 if fr["minor"] == 1), None)
        replies_fr = next((fr for fr in frames20 if fr["minor"] == 2), None)
        entry_text = parse_entry_frame(entry_fr["body_hex"]) if entry_fr else None
        entry_index, replies, tail = parse_replies_frame(
            replies_fr["body_hex"]) if replies_fr else (None, [], "")
        log("entry text: %r" % entry_text)
        log("replies frame: entry_index=%s tail=%s" % (entry_index, tail))
        for pos, (idx, txt) in enumerate(replies):
            log("  reply pos %d (frame x=%d): %r" % (pos, idx, txt))
        result["steps"].append({"open_parsed": {
            "entry_text": entry_text, "entry_index": entry_index,
            "replies": replies, "replies_tail_hex": tail}})

        # --- leg 2: select reply 0, watch for the next node
        reply_index = 0
        mark_kinds2 = dict(a.kind_counts)
        mark_census2 = len(a.census)
        mark_texts2 = len(list(a.server_messages))
        t_send = time.time()
        msg = build_dialog_reply(celie_oid, reply_index,
                                 entry_index, flag=0)
        a._raw_queue.put(msg)
        log("reply sent: index %d entry %d flag 0 bytes %s"
            % (reply_index, entry_index, msg.hex()))
        deadline = time.time() + 30.0
        new20 = []
        while time.time() < deadline:
            new20 = dialog_frames_since(a, mark_census2)
            if len(new20) >= 2:
                break
            time.sleep(0.2)
        kinds2 = {"%d,%d" % k: v - mark_kinds2.get(k, 0)
                  for k, v in a.kind_counts.items()
                  if v - mark_kinds2.get(k, 0)}
        texts2 = [e.get("text") for e in list(a.server_messages)][mark_texts2:]
        log("kinds delta after reply: %s" % kinds2)
        log("server texts after reply: %s" % texts2)
        log("dialog-family frames after reply: %d" % len(new20))
        for ev in new20:
            log("  DIALOG kind (20,%d) at %.2f body %s"
                % (ev["minor"], ev["at"] - t_send, ev["body"][:300]))
        next_entry_text = None
        next_entry_index = None
        next_replies = []
        next_tail = ""
        entry2 = next((ev for ev in new20 if ev["minor"] == 1), None)
        replies2 = next((ev for ev in new20 if ev["minor"] == 2), None)
        if entry2:
            next_entry_text = parse_entry_frame(entry2["body"])
            log("NEXT entry text: %r" % next_entry_text)
        if replies2:
            next_entry_index, next_replies, next_tail = parse_replies_frame(
                replies2["body"])
            log("NEXT replies: entry_index=%s tail=%s"
                % (next_entry_index, next_tail))
            for pos, (idx, txt) in enumerate(next_replies):
                log("  reply pos %d (frame x=%d): %r" % (pos, idx, txt))
        advanced = bool(entry2 or replies2)
        log("VERDICT: reply %s the dialog (%s)"
            % ("ADVANCED" if advanced else "did NOT advance",
               "new (20,1)/(20,2) seen" if advanced else "no new dialog frames"))
        reply_step = {"ran": True, "reply_index": reply_index,
                      "entry_index": entry_index, "advanced": advanced,
                      "kinds_delta": kinds2, "texts": texts2,
                      "frames": new20,
                      "next_entry_text": next_entry_text,
                      "next_entry_index": next_entry_index,
                      "next_replies": next_replies,
                      "next_replies_tail_hex": next_tail}
        result["steps"].append({"reply": reply_step})

        # --- leg 3: close cleanly if the next node offers an exit
        if advanced and next_replies:
            exit_idx = next((idx for idx, txt in next_replies
                             if any(wd in txt.lower() for wd in EXIT_WORDS)),
                            None)
            if exit_idx is not None:
                mark_census3 = len(a.census)
                mark_kinds3 = dict(a.kind_counts)
                t_send3 = time.time()
                a._raw_queue.put(build_dialog_reply(
                    celie_oid, exit_idx, next_entry_index, flag=0))
                log("exit reply sent: index %d entry %d"
                    % (exit_idx, next_entry_index))
                time.sleep(10)
                close_frames = dialog_frames_since(a, mark_census3)
                kinds3 = {"%d,%d" % k: v - mark_kinds3.get(k, 0)
                          for k, v in a.kind_counts.items()
                          if v - mark_kinds3.get(k, 0)}
                log("kinds delta after exit reply: %s" % kinds3)
                for ev in close_frames:
                    log("  CLOSE? kind (20,%d) at %.2f body %s"
                        % (ev["minor"], ev["at"] - t_send3, ev["body"][:200]))
                result["steps"].append({"exit_reply": {
                    "exit_index": exit_idx, "kinds_delta": kinds3,
                    "frames": close_frames}})
            else:
                log("no exit line in next replies -- disconnecting mid-dialog")
        loc = read_row()
        log("DB location after probe: %s" % (loc,))
        result["steps"].append({"db_location": loc})
        with open(OUT, "w") as f:
            json.dump(result, f, indent=1, default=str)
    finally:
        try:
            a.disconnect()
        except Exception as e:
            log("disconnect failed: %s" % e)
        time.sleep(2)
        write_row(orig)
        log("taptest3 saved location restored -> %s" % (orig,))
    log("DONE")


if __name__ == "__main__":
    main()
