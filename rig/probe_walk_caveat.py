#!/usr/bin/env python3
"""Walk-caveat verification probe -- TAP-FREE (2026-12-08 07:35
campaign session, pass 24).

Pass 23 (open-loops 07:05 CT) proved declared-length truncation end
to end: a (20,2) root frame carries 284 physical body bytes while
the header declares 283; frag[1] rides one byte past the declared
body. Consequence left open: _walk_messages advances by the
DECLARED span (1 + mlen), so a B > 8 message mid-frame desyncs
the walk by the overhang (frag_bytes - 1). In every witness the
(20,2) root is the LAST message in its frame payload, so no live
impact has been seen; the robust fix (advance by the physical span
when the fragment bit count is known) is recorded, NOT implemented
-- it needs a live multi-message frame with a B > 8 message
mid-frame to verify against.

This probe hunts that frame in the Célie dialog flow: open + eight
reply selections (root/hub/topic entries, all flavor, no quest
effects), recording PER-FRAME message lists (not just aggregate
kind counts) plus a physical-span re-walk of every frame. Two
verdicts are possible:
  (a) a frame contains a (20,2) mid-frame and the declared walk
      misses the trailing message(s) while the physical walk finds
      them -- the caveat is LIVE, the frame is the verification
      frame, and the fix lands.
  (b) every (20,2) in the flow is last-in-frame (the (9,12) echo
      always arrives in its own frame) -- the caveat has no live
      impact in the dialog flow; the fix still waits for a
      producing flow, and Glimmer's "waits for a free spike
      window" is corrected: it waits for a producing flow, not a
      free spike -- this probe ran while Tharivol held in-world.

The physical span for a (20,2) needs only the visible-reply
count: B = 3 leading + 2 header BOOLs + 1 locstring BOOL per
visible reply; frag_bytes = ceil(B / 8); overhang = frag_bytes
- 1. Root/hub (5 visible) -> B = 10 -> overhang 1. Topic
entries (2 visible) -> B = 7 -> overhang 0.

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

sys.path.insert(0, os.environ.get(
    "NWN_DM_MCP_SRC",
    os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src")))

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, build_message, parse_dialog_replies_frame,
    parse_dialog_entry_frame)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError, _walk_messages)

hydrogen.load()

DB = os.environ.get(
    "NWN_PROBE_DB",
    "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee")
OUT = os.environ.get(
    "NWN_PROBE_OUT", "/home/saskia/tapwork/celie_walk_caveat_0735.json")
LOG = os.environ.get("NWN_PROBE_LOG", "/tmp/probe-walk-caveat-0735.log")
CELIE_TAG = "RGX_MOUTHPIECE"
SEED = {"area_tag": "RiverthrowVillageSquare",
        "area_resref": "riverthrowvillag",
        "x": 33.0, "y": 98.0, "z": 0.0, "facing": 180.0}

EXPECTED = {
    1: "If I'd tied it, I'd have charged you two silver a knot",
    2: "A calf got ripped clean open near the Cypress Edge last night",
    3: "Half the parish has been at my table since Lent started",
    4: "Only that Captain Thibodeaux's got his ledger tucked under",
    7: "What else? My stall's open and my patience ain't endless",
}
ROOT_REPLIES = [
    "Did you tie that new gris-gris bag on the oak?",
    "What have people been saying about the dead livestock?",
    "Are folks buying charms against the rougarou?",
    "Do you know anything about silver freight coming through town?",
    "That's all for now.",
]
TOPIC_REPLIES = ["Let me ask about something else.", "That's all for now."]


def build_dialog_reply(object_id, reply_index, entry_index, flag=0):
    """(20,3): OBJECTID + DWORD reply_index + BYTE flag + DWORD
    entry_index + trailing zero byte (pass 17: the trailing byte
    is structural; the 13-byte form is silently dropped)."""
    for name, value, hi in (("object_id", object_id, 0xFFFFFFFF),
                            ("reply_index", reply_index, 0xFFFFFFFF),
                            ("entry_index", entry_index, 0xFFFFFFFF),
                            ("flag", flag, 0xFF)):
        if isinstance(value, bool) or not isinstance(value, int) \
                or not 0 <= value <= hi:
            raise ValueError("%s out of range: %r" % (name, value))
    return build_message(0x14, 0x03,
                         struct.pack("<I", object_id)
                         + struct.pack("<I", reply_index)
                         + bytes([flag])
                         + struct.pack("<I", entry_index)
                         + b"\x00")


def dialog_20_2_overhang(body):
    """Overhang bytes of a (20,2) message past its declared span:
    B = 3 leading + 2 header BOOLs + 1 locstring BOOL per visible
    reply; frag_bytes = ceil(B / 8); overhang = frag_bytes - 1.
    Returns None when the body does not parse: a malformed (20,2)
    is inconclusive, never zero overhang (#451)."""
    try:
        _ei, replies, _gated, _tail = parse_dialog_replies_frame(body)
    except Exception:
        return None
    b = 5 + len(replies)
    return (b + 7) // 8 - 1


def physical_walk(payload):
    """Re-walk a frame payload stepping (20,2) messages by their
    physical span (declared + overhang) instead of the declared
    span. Returns (message list, end position, inconclusive count):
    an unparseable (20,2) or a span stepping past the payload end
    counts as inconclusive instead of silently agreeing (#451)."""
    out = []
    pos, n = 0, len(payload)
    inconclusive = 0
    while pos < n:
        if pos + 7 > n:
            inconclusive += 1
            break
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            inconclusive += 1
            break
        maj, mino = payload[pos + 1], payload[pos + 2]
        total = 1 + mlen
        if (maj, mino) == (20, 2):
            overhang = dialog_20_2_overhang(
                payload[pos + 7:pos + total])
            if overhang is None:
                inconclusive += 1
            else:
                total += overhang
        if pos + total > n:
            inconclusive += 1
            break
        out.append((pos, payload[pos], maj, mino, total))
        pos += total
    return out, pos, inconclusive


class FrameSession(PlayerSession):
    """Census session that also records PER-FRAME message lists
    and a physical-span re-walk of every frame, so a mid-frame
    B > 8 message (and any declared-walk desync it causes) is
    visible instead of being averaged away by kind counts."""

    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}
        self.frames = []

    def _handle_data_payload(self, payload):
        now = time.time()
        msgs = list(_walk_messages(payload))
        consumed = sum(t for _o, _d, _m, _n, t in msgs)
        phys, phys_end, phys_inconclusive = physical_walk(payload)
        # Divergence over full (offset, dir, major, minor, span)
        # tuples and consumed end, not kinds alone (#451).
        diverges = (list(msgs) != phys or consumed != phys_end)
        frame = {
            "at": now, "payload_len": len(payload),
            "messages": [[o, d, m, n, t] for o, d, m, n, t in msgs],
            "consumed": consumed, "trailing": len(payload) - consumed,
            "physical_messages": [[o, d, m, n, t]
                                  for o, d, m, n, t in phys],
            "physical_consumed": phys_end,
            "physical_inconclusive": phys_inconclusive,
            "diverges": diverges,
        }
        # Keep full payload bytes for divergent frames and for every
        # (20,2) frame: a false-negative divergence must not discard
        # the verification bytes (#451).
        if diverges or any((m, n) == (20, 2)
                           for _o, _d, m, n, _t in msgs):
            frame["payload_hex"] = payload.hex()
        self.frames.append(frame)
        for off, d, maj, mino, total in msgs:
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


def _connect_db():
    if not os.path.exists(DB):
        raise RuntimeError("probe DB does not exist: %s" % DB)
    return sqlite3.connect(DB)


def read_row():
    con = _connect_db()
    try:
        row = con.execute(
            "SELECT area_tag, area_resref, x, y, z, facing"
            " FROM arc1_player_location"
            " WHERE account = 'taptest3'").fetchone()
    finally:
        con.close()
    if row is None:
        raise RuntimeError("no arc1_player_location row for taptest3")
    return {"area_tag": row[0], "area_resref": row[1], "x": row[2],
            "y": row[3], "z": row[4], "facing": row[5]}


def write_row(r):
    con = _connect_db()
    try:
        cur = con.execute(
            "UPDATE arc1_player_location SET area_tag = ?,"
            " area_resref = ?, x = ?, y = ?, z = ?, facing = ?"
            " WHERE account = 'taptest3'",
            (r["area_tag"], r["area_resref"], r["x"], r["y"], r["z"],
             r["facing"]))
        if cur.rowcount != 1:
            raise RuntimeError(
                "seed/restore updated %d rows, expected 1"
                % cur.rowcount)
        con.commit()
    finally:
        con.close()


def quest_counts():
    """Per-row snapshot, not counts: net-zero quest mutations must
    not read as unchanged (#451)."""
    con = _connect_db()
    try:
        total = con.execute(
            "SELECT COUNT(*) FROM arc1_quest_state").fetchone()[0]
        mine = con.execute(
            "SELECT * FROM arc1_quest_state"
            " WHERE account = 'taptest3' ORDER BY 1, 2, 3").fetchall()
    finally:
        con.close()
    return total, tuple(mine)


def connect_a():
    password = os.environ.get("NWN_PROBE_PASSWORD")
    if not password:
        raise RuntimeError(
            "NWN_PROBE_PASSWORD not set; refusing to connect with a "
            "hardcoded credential")
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    for attempt in range(6):
        s = FrameSession()
        try:
            st = s.connect("127.0.0.1", 51220, "taptest3", password,
                           "", cdkey, flood, in_world_timeout=45.0,
                           character="legalplayer3")
        except SessionError as e:
            log("connect A attempt %d refused: %s"
                % (attempt + 1, str(e)[:80]))
            if "auth" in str(e).lower() or "password" in str(e).lower():
                raise RuntimeError("connect A auth refused; not "
                                   "retrying: %s" % str(e)[:80])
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


def parse_dialog_pair(frames20):
    entries = [fr for fr in frames20 if fr["minor"] == 1]
    replies_list = [fr for fr in frames20 if fr["minor"] == 2]
    if len(entries) > 1 or len(replies_list) > 1:
        # Entry/replies from different nodes must not pair (#451).
        return None
    entry_fr = entries[0] if entries else None
    replies_fr = replies_list[0] if replies_list else None
    if not entry_fr and not replies_fr:
        return None
    out = {}
    if entry_fr:
        out["entry_text"] = parse_dialog_entry_frame(
            entry_fr.get("body") or entry_fr.get("body_hex"))
    if replies_fr:
        ei, replies, gated, tail_byte = parse_dialog_replies_frame(
            replies_fr.get("body") or replies_fr.get("body_hex"))
        out["entry_index"] = ei
        out["replies"] = replies
        out["replies_gated"] = gated
        out["replies_tail_byte"] = "0x%02x" % tail_byte
    return out


def select_reply(a, celie_oid, position, entry_index, watch=10.0):
    """Send one (20,3) reply (FULL RepliesList index) and watch
    for the next dialog node. Returns a step dict."""
    mark_census = len(a.census)
    mark_kinds = dict(a.kind_counts)
    mark_texts = len(list(a.server_messages))
    mark_frames = len(a.frames)
    msg = build_dialog_reply(celie_oid, position, entry_index, flag=0)
    a._raw_queue.put(msg)
    log("reply sent: position %d entry %d bytes %s"
        % (position, entry_index, msg.hex()))
    deadline = time.time() + watch
    frames20 = []
    while time.time() < deadline:
        frames20 = dialog_frames_since(a, mark_census)
        if any(fr["minor"] == 1 for fr in frames20) and \
                any(fr["minor"] == 2 for fr in frames20):
            break
        time.sleep(0.2)
    kinds = {"%d,%d" % k: v - mark_kinds.get(k, 0)
             for k, v in a.kind_counts.items()
             if v - mark_kinds.get(k, 0)}
    texts = [e.get("text") for e in list(a.server_messages)][mark_texts:]
    node = parse_dialog_pair(frames20)
    step = {"reply_position": position, "entry_index_sent": entry_index,
            "kinds_delta": kinds, "texts": texts, "frames": frames20,
            "node": node, "advanced": bool(node),
            "nine_twelve": kinds.get("9,12", 0),
            "frames_in_window": a.frames[mark_frames:]}
    if node and node.get("entry_text"):
        log("  -> entry %s: %r"
            % (node.get("entry_index"), node["entry_text"][:120]))
    if node and node.get("replies") is not None:
        for pos, (idx, txt) in enumerate(node["replies"]):
            log("     reply pos %d (slot=%d): %r" % (pos, idx, txt))
    log("  kinds delta: %s texts: %s" % (kinds, texts))
    return step


def dump(result):
    """Atomic, unique witness file; unserializable evidence fails
    loudly instead of being masked by default=str (#451)."""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    base, ext = os.path.splitext(OUT)
    path = "%s-%s%s" % (base, stamp, ext or ".json")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(result, f, indent=1)
    os.replace(tmp, path)
    return path


def analyze_frames(frames):
    """Verdict on the walk caveat from the recorded per-frame
    lists. A (20,2) is mid-frame when another message follows
    it in the same frame's declared walk; a divergence between
    the declared and physical walks is the desync itself."""
    total_20_2 = 0
    last_in_frame = 0
    mid_frame = []
    divergent = []
    trailing_after_20_2 = []
    for i, fr in enumerate(frames):
        msgs = fr["messages"]
        for j, (_o, _d, m, n, _t) in enumerate(msgs):
            if (m, n) != (20, 2):
                continue
            total_20_2 += 1
            if j == len(msgs) - 1:
                last_in_frame += 1
                trailing_after_20_2.append(fr["trailing"])
            else:
                mid_frame.append({"frame": i, "index": j,
                                  "messages": msgs})
        if fr["diverges"]:
            divergent.append(i)
    return {"frames_recorded": len(frames),
            "frames_with_20_2": total_20_2,
            "20_2_last_in_frame": last_in_frame,
            "20_2_mid_frame": mid_frame,
            "divergent_frames": divergent,
            "trailing_after_last_20_2": trailing_after_20_2}


def main():
    """Exit codes (#451): 0 = verdict (b), every (20,2) last-in-frame
    in a complete drive; 1 = verdict (a), mid-frame (20,2) or walk
    divergence found; 2 = inconclusive/failure on any leg, including
    an unverified seed restore. No path exits 0 by falling through."""
    result = {"phase": "celie_walk_caveat_0735", "legs": {}}
    orig = read_row()
    log("original taptest3 row: %s" % orig)
    result["original_row"] = orig
    q_before = quest_counts()
    log("arc1_quest_state before: total=%d taptest3_rows=%d"
        % (q_before[0], len(q_before[1])))
    result["quest_before"] = [q_before[0], [list(r) for r in q_before[1]]]
    q = BridgeQueue(DB)
    insp_id = q.enqueue("inspect", target_tag=CELIE_TAG)
    q.close()
    code = 2
    a = None
    seeded = False
    try:
        write_row(SEED)
        seeded = True
        log("seeded taptest3 saved location -> Celie standoff %s"
            % (SEED,))
        a = connect_a()
        t_inworld = time.time()
        if wait_stream(a) <= 0:
            log("object stream never populated -- inconclusive")
            result["verdict"] = "inconclusive: empty object stream"
            dump(result)
            return 2
        time.sleep(3)
        q = BridgeQueue(DB)
        row = q.row(insp_id)
        q.close()
        log("inspect row: %s" % row)
        # Identity-bound oid: status done, the done: inspect shape,
        # and tag=CELIE_TAG in the same result; range-checked.
        mm = None
        if row and row.get("status") == "done":
            mm = re.search(
                r"done: inspect type=\S+ oid:([0-9a-fA-F]{1,8})"
                r" tag=" + re.escape(CELIE_TAG) + r"(?=\s|$)",
                row.get("result") or "")
        if not mm:
            log("inspect did NOT resolve identity-bound -- no Dialog")
            result["legs"]["inspect"] = {"row": row, "celie_oid": None}
            result["verdict"] = "inconclusive: inspect unresolved"
            dump(result)
            return 2
        celie_oid = int(mm.group(1), 16)
        if not 0 < celie_oid <= 0xFFFFFFFF:
            log("inspect oid out of range: %r" % mm.group(1))
            result["verdict"] = "inconclusive: oid out of range"
            dump(result)
            return 2
        log("Celie oid: 0x%08x" % celie_oid)
        result["celie_oid"] = celie_oid

        age = time.time() - t_inworld
        if age < 20:
            time.sleep(20 - age)
        log("A settled (age %.0f s); seed area %s (position not "
            "independently verified)" % (time.time() - t_inworld,
                                         SEED["area_tag"]))

        mark_frames = len(a.frames)
        w = a.dialog_witnessed(celie_oid, timeout=60.0)
        log("dialog_witnessed on Celie (60 s window): opened=%s "
            "frames=%d" % (w["opened"], len(w["frames"])))
        result["legs"]["open"] = w
        result["legs"]["open_frames"] = a.frames[mark_frames:]
        dump(result)
        if not w["opened"]:
            log("DIALOG DID NOT OPEN -- talk legs cannot run")
            result["verdict"] = "inconclusive: dialog did not open"
            dump(result)
            return 2
        root = parse_dialog_pair(
            [fr for fr in w["frames"] if fr["major"] == 20])
        if root is None or root.get("entry_index") is None:
            log("no (20,2) at open -- cannot drive replies")
            result["verdict"] = "inconclusive: no (20,2) at open"
            dump(result)
            return 2
        cur_entry = root["entry_index"]
        root_match = ([t for _, t in (root.get("replies") or [])]
                      == ROOT_REPLIES)
        log("root replies match .dlg order: %s" % root_match)
        result["legs"]["open_parsed"] = root
        dump(result)
        if not root_match:
            result["verdict"] = "inconclusive: root replies mismatch"
            dump(result)
            return 2

        drive = [(0, 1, "bag"), (0, 7, "bag-hub"),
                 (2, 2, "livestock"), (0, 7, "livestock-hub"),
                 (3, 3, "charms"), (0, 7, "charms-hub"),
                 (4, 4, "silver"), (0, 7, "silver-hub")]
        for pos, expect_entry, leg in drive:
            step = select_reply(a, celie_oid, pos, cur_entry, watch=10.0)
            node = step.get("node") or {}
            step["leg"] = leg
            step["expected_entry"] = expect_entry
            step["expected_text_head"] = EXPECTED[expect_entry]
            step["text_match"] = (node.get("entry_text") or "").startswith(
                EXPECTED[expect_entry])
            step["entry_match"] = (node.get("entry_index") == expect_entry)
            if "hub" in leg:
                step["replies_match"] = (
                    [t for _, t in (node.get("replies") or [])]
                    == ROOT_REPLIES)
            else:
                step["replies_match"] = (
                    [t for _, t in (node.get("replies") or [])]
                    == TOPIC_REPLIES)
            log("%s: entry_match=%s text_match=%s replies_match=%s"
                % (leg, step["entry_match"], step["text_match"],
                   step["replies_match"]))
            result["legs"][leg] = step
            dump(result)
            # Mismatch gates the drive, not just the log (#451).
            if not step["advanced"] or not step["entry_match"] \
                    or not step["text_match"] \
                    or not step["replies_match"] \
                    or node.get("entry_index") is None:
                log("%s mismatch/non-advance -- stopping the drive" % leg)
                result["verdict"] = ("inconclusive: %s mismatch" % leg)
                dump(result)
                return 2
            cur_entry = node["entry_index"]

        exit_step = select_reply(a, celie_oid, 6, cur_entry, watch=10.0)
        exit_step["leg"] = "exit"
        exit_step["exit_accepted"] = (
            exit_step.get("nine_twelve", 0) >= 1
            and not exit_step.get("advanced")
            and not exit_step.get("frames"))
        log("exit: (9,12) frames=%d closed=%s dialog frames=%d"
            % (exit_step.get("nine_twelve", 0),
               exit_step["exit_accepted"], len(exit_step["frames"])))
        result["legs"]["exit"] = exit_step
        dump(result)
        if not exit_step["exit_accepted"]:
            result["verdict"] = "inconclusive: exit not accepted"
            dump(result)
            return 2

        q_after = quest_counts()
        log("arc1_quest_state after: total=%d taptest3_rows=%d"
            % (q_after[0], len(q_after[1])))
        result["quest_after"] = [q_after[0],
                                 [list(r) for r in q_after[1]]]
        result["quest_unchanged"] = (q_after == q_before)
        loc = read_row()
        log("DB location after probe: %s" % (loc,))
        result["db_location"] = loc

        analysis = analyze_frames(a.frames)
        log("FRAME ANALYSIS: %d frames, %d (20,2)s, %d last-in-frame, "
            "%d mid-frame, divergent frames %s"
            % (analysis["frames_recorded"], analysis["frames_with_20_2"],
               analysis["20_2_last_in_frame"],
               len(analysis["20_2_mid_frame"]),
               analysis["divergent_frames"]))
        log("trailing bytes after last-in-frame (20,2)s: %s"
            % (analysis["trailing_after_last_20_2"],))
        result["frame_analysis"] = analysis
        result["all_frames"] = a.frames
        inconclusive_frames = sum(
            fr.get("physical_inconclusive", 0) for fr in a.frames)
        result["physical_inconclusive_frames"] = inconclusive_frames
        if analysis["20_2_mid_frame"] or analysis["divergent_frames"]:
            result["verdict"] = "a: producing flow / divergence found"
            code = 1
        elif not analysis["frames_with_20_2"] or inconclusive_frames \
                or not result["quest_unchanged"]:
            result["verdict"] = ("inconclusive: no (20,2) witnessed, "
                                 "unparseable frames, or quest state "
                                 "changed")
            code = 2
        else:
            result["verdict"] = "b: every (20,2) last-in-frame"
            code = 0
        dump(result)
        return code
    finally:
        if a is not None:
            try:
                a.disconnect()
            except Exception as e:
                log("disconnect failed: %s" % e)
            time.sleep(2)
        if seeded:
            # Restore covers connect failure too: this finally starts
            # at seeding, not after connect_a returns (#451).
            write_row(orig)
            time.sleep(8)
            now = read_row()
            if now != orig:
                log("restore raced by exit-save (%s) -- re-applying"
                    % (now,))
                write_row(orig)
                time.sleep(2)
                now = read_row()
            log("taptest3 saved location restored -> %s (verified %s)"
                % (orig, now == orig))
            if now != orig:
                raise RuntimeError(
                    "seed restore unverified: %r != %r" % (now, orig))
        log("DONE")


if __name__ == "__main__":
    sys.exit(main())
