#!/usr/bin/env python3
"""Capture (9,12) reply-echo frame BODIES -- TAP-FREE (2026-12-08
05:35 campaign session).

The twentieth pass (open-loops 05:05 CT) PINNED the (9,12)
corollary from the binary: CNWSDialog::HandleReply calls
SendServerToPlayerChatMultiLangMessage (channel 8) once per
accepted reply, and the Helper writes major 9, minor = 11 +
heard. Body, desk-derived, in order: OBJECTID speaker
(dialog+0x7c) TWICE, WriteCExoLocStringServer (the chosen
reply text), WriteCResRef (17 bytes, reply+0x4c),
WriteBOOL (0), OBJECTID (dialog+0x9c -- identity unpinned,
likely the dialog target oid).

No parser landed in that commit because no witness stores a
(9,12) BODY -- the CensusSession holds bodies in memory but
the witness JSONs only carry (20,x) frames. This probe opens
Célie, selects two replies (root 0 -> entry 1 bag topic, then
entry 1 index 0 -> hub entry 7), and dumps the (9,12) census
events WITH bodies to the witness JSON, then parses each body
against the desk layout and records the verdict per field.

Leg expectations:
  - exactly one (9,12) per accepted reply, zero at the open
  - body parses exactly to the desk layout (no trailing bytes)
  - speaker oid twice, equal; text == the selected reply text
  - BOOL == 0; final oid == Célie oid (0x4dd3, to confirm)
  - quest state unchanged (flavor topics, no action scripts)

Runs on xps-1 against the SPIKE only (127.0.0.1:51220).
Needs HYDROGEN_LIB=/home/saskia/nwn-dm-mcp-runtime/libhydrogen-old.so
"""
import json
import os
import sqlite3
import struct
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, build_message, parse_dialog_replies_frame,
    parse_dialog_entry_frame)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork/celie_nine_twelve_body_0535.json"
LOG = "/tmp/probe-nine-twelve-0535.log"
CELIE_TAG = "RGX_MOUTHPIECE"
SEED = {"area_tag": "RiverthrowVillageSquare",
        "area_resref": "riverthrowvillag",
        "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}

EXPECTED_TEXTS = {
    0: "Did you tie that new gris-gris bag on the oak?",
    1: "Let me ask about something else.",
}


def build_dialog_reply(object_id, reply_index, entry_index, flag=0):
    """(20,3): OBJECTID + DWORD reply_index + BYTE flag + DWORD
    entry_index + trailing zero byte (pass 17)."""
    return build_message(0x14, 0x03,
                         struct.pack("<I", object_id & 0xFFFFFFFF)
                         + struct.pack("<I", reply_index & 0xFFFFFFFF)
                         + bytes([flag & 0xFF])
                         + struct.pack("<I", entry_index & 0xFFFFFFFF)
                         + b"\x00")


def _read_locstring(body, pos):
    """Local copy of protocol._read_loc_string (kept independent
    of the not-yet-landed parser so this probe is the evidence,
    not the implementation)."""
    if pos + 4 > len(body):
        raise ValueError("short loc string header")
    (total,) = struct.unpack_from("<I", body, pos)
    end = pos + 4 + total
    if total < 8 or end > len(body):
        raise ValueError("loc string size does not fit")
    p = pos + 4
    _ref, count = struct.unpack_from("<II", body, p)
    p += 8
    if count > 16:
        raise ValueError("loc string substring count")
    text = None
    for _ in range(count):
        if p + 8 > end:
            raise ValueError("loc substring header overruns")
        _lang, n = struct.unpack_from("<II", body, p)
        p += 8
        if p + n > end:
            raise ValueError("loc substring overruns")
        if text is None:
            text = body[p:p + n].decode("utf-8", errors="replace")
        p += n
    if p != end:
        raise ValueError("loc string has trailing bytes")
    return text, end


def parse_nine_twelve(body_hex):
    """Parse one (9,12) body against the desk-derived layout.
    Returns a dict; 'ok' False + 'error' when it does not fit."""
    body = bytes.fromhex(body_hex)
    out = {"len": len(body), "raw_hex": body_hex}
    try:
        if len(body) < 8 + 4 + 17 + 1 + 4:
            raise ValueError("body too short for the desk layout")
        oid1, oid2 = struct.unpack_from("<II", body, 0)
        out["speaker_oid_1"] = "0x%08x" % oid1
        out["speaker_oid_2"] = "0x%08x" % oid2
        out["speaker_oids_equal"] = (oid1 == oid2)
        text, p = _read_locstring(body, 8)
        out["text"] = text
        out["resref_hex"] = body[p:p + 17].hex()
        out["resref_ascii"] = body[p:p + 17].split(b"\x00")[0].decode(
            "ascii", errors="replace")
        p += 17
        out["bool_byte"] = body[p]
        p += 1
        (oid3,) = struct.unpack_from("<I", body, p)
        out["final_oid"] = "0x%08x" % oid3
        p += 4
        out["consumed"] = p
        out["exact_fit"] = (p == len(body))
        out["trailing_hex"] = body[p:].hex() if p != len(body) else ""
        out["ok"] = (oid1 == oid2 and out["exact_fit"]
                     and out["bool_byte"] == 0)
    except ValueError as e:
        out["ok"] = False
        out["error"] = str(e)
    return out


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


def quest_counts():
    con = sqlite3.connect(DB)
    total = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state").fetchone()[0]
    mine = con.execute(
        "SELECT COUNT(*) FROM arc1_quest_state"
        " WHERE account = 'taptest3'").fetchone()[0]
    con.close()
    return total, mine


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


def nine_twelve_since(a, mark):
    return [ev for ev in a.census[mark:]
            if (ev["major"], ev["minor"]) in ((9, 12), (9, 11))]


def dialog_frames_since(a, mark_census):
    return [ev for ev in a.census[mark_census:] if ev["major"] == 20]


def parse_dialog_pair(frames20):
    entry_fr = next((fr for fr in frames20 if fr["minor"] == 1), None)
    replies_fr = next((fr for fr in frames20 if fr["minor"] == 2), None)
    if not entry_fr and not replies_fr:
        return None
    out = {}
    if entry_fr:
        out["entry_text"] = parse_dialog_entry_frame(
            entry_fr.get("body") or entry_fr.get("body_hex"))
        out["entry_header_oids"] = [
            "0x%08x" % struct.unpack_from(
                "<I", bytes.fromhex(
                    entry_fr.get("body") or entry_fr.get("body_hex")),
                4 * i)[0]
            for i in range(3)]
    if replies_fr:
        ei, replies, gated, tail_byte = parse_dialog_replies_frame(
            replies_fr.get("body") or replies_fr.get("body_hex"))
        out["entry_index"] = ei
        out["replies"] = replies
        out["replies_gated"] = gated
        out["replies_tail_byte"] = "0x%02x" % tail_byte
    return out


def select_reply(a, celie_oid, position, entry_index, watch=10.0):
    mark_census = len(a.census)
    mark_kinds = dict(a.kind_counts)
    msg = build_dialog_reply(celie_oid, position, entry_index, flag=0)
    a._raw_queue.put(msg)
    log("reply sent: position %d entry %d bytes %s"
        % (position, entry_index, msg.hex()))
    deadline = time.time() + watch
    frames20 = []
    while time.time() < deadline:
        frames20 = dialog_frames_since(a, mark_census)
        if len(frames20) >= 2:
            break
        time.sleep(0.2)
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    node = parse_dialog_pair(frames20)
    echoes = nine_twelve_since(a, mark_census)
    parsed = [parse_nine_twelve(ev["body"]) for ev in echoes]
    step = {"reply_position": position, "entry_index_sent": entry_index,
            "kinds_delta": kinds, "frames20": frames20, "node": node,
            "advanced": bool(node),
            "echo_events": echoes, "echo_parsed": parsed,
            "nine_twelve": kinds.get("9,12", 0),
            "nine_eleven": kinds.get("9,11", 0)}
    if node and node.get("entry_text"):
        log("  -> entry %s: %r"
            % (node.get("entry_index"), node["entry_text"][:100]))
    log("  kinds delta: %s" % (kinds,))
    for ev, pr in zip(echoes, parsed):
        log("  (9,%d) body %d bytes: %s"
            % (ev["minor"], len(bytes.fromhex(ev["body"])),
               ev["body"][:120]))
        log("    parsed: %s" % (pr,))
    return step


def dump(result):
    with open(OUT, "w") as f:
        json.dump(result, f, indent=1, default=str)


def main():
    result = {"phase": "celie_nine_twelve_body_0535", "legs": {}}
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["original_row"] = orig
    q_before = quest_counts()
    log("arc1_quest_state before: total=%d taptest3=%d" % q_before)
    result["quest_before"] = q_before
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
        import re
        mm = re.search(r"oid:([0-9a-fA-F]+)", (row or {}).get("result") or "")
        if not mm:
            log("inspect did NOT resolve -- no Dialog, verdict is the inspect")
            result["legs"]["inspect"] = {"row": row, "celie_oid": None}
            dump(result)
            return
        celie_oid = int(mm.group(1), 16)
        log("Célie oid: 0x%08x" % celie_oid)
        result["celie_oid"] = celie_oid

        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("A settled (age %.0f s), 1 m from Célie"
            % (time.time() - t_inworld))

        mark_open = len(a.census)
        w = a.dialog_witnessed(celie_oid, timeout=60.0)
        log("dialog_witnessed on Célie (60 s window): opened=%s frames=%d"
            % (w["opened"], len(w["frames"])))
        open_echoes = nine_twelve_since(a, mark_open)
        log("echoes at open: %d (expect 0)" % len(open_echoes))
        result["legs"]["open"] = w
        result["legs"]["open_echoes"] = open_echoes
        dump(result)
        if not w["opened"]:
            log("DIALOG DID NOT OPEN -- cannot capture echo bodies")
            return
        root = parse_dialog_pair(
            [fr for fr in w["frames"] if fr["major"] == 20])
        log("root entry: %r" % (root.get("entry_text") if root else None))
        result["legs"]["open_parsed"] = root
        dump(result)
        if root is None or root.get("entry_index") is None:
            log("no (20,2) at open -- cannot drive replies")
            return
        cur_entry = root["entry_index"]

        # --- reply 1: root full index 0 (bag topic) -> entry 1
        step1 = select_reply(a, celie_oid, 0, cur_entry, watch=10.0)
        step1["leg"] = "R2-bag"
        step1["expected_text"] = EXPECTED_TEXTS[0]
        for pr in step1["echo_parsed"]:
            pr["text_matches_expected"] = (
                pr.get("text") == EXPECTED_TEXTS[0])
        node1 = step1.get("node") or {}
        log("R2-bag: advanced=%s echoes=%d parses-ok=%s"
            % (step1["advanced"], step1["nine_twelve"],
               [pr.get("ok") for pr in step1["echo_parsed"]]))
        result["legs"]["R2-bag"] = step1
        dump(result)
        if not step1["advanced"]:
            log("R2-bag did NOT advance -- stopping")
            return
        cur_entry = node1.get("entry_index")

        # --- reply 2: entry 1 full index 0 ("ask about something
        # else") -> hub entry 7; second body, different text.
        step2 = select_reply(a, celie_oid, 0, cur_entry, watch=10.0)
        step2["leg"] = "hub-return"
        step2["expected_text"] = EXPECTED_TEXTS[1]
        for pr in step2["echo_parsed"]:
            pr["text_matches_expected"] = (
                pr.get("text") == EXPECTED_TEXTS[1])
        node2 = step2.get("node") or {}
        log("hub-return: advanced=%s echoes=%d parses-ok=%s"
            % (step2["advanced"], step2["nine_twelve"],
               [pr.get("ok") for pr in step2["echo_parsed"]]))
        result["legs"]["hub-return"] = step2
        dump(result)

        q_after = quest_counts()
        log("arc1_quest_state after: total=%d taptest3=%d" % q_after)
        result["quest_after"] = q_after
        result["quest_unchanged"] = (q_after == q_before)
        loc = read_row()
        log("DB location after probe: %s" % (loc,))
        result["db_location"] = loc
        dump(result)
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
