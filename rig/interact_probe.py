#!/usr/bin/env python3
"""Interaction-verbs live probe (INTERACT.md, Probe plan).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220),
as taptest3 / legalplayer3 - a throwaway seat, never a
tester's RGX seat, the DM seat, or playbot2. The vault's
tediagine.bic must be parked before connecting (the
vault-list poison) and restored after; see the lane
report.

Phases (argv[1]):
  examine          sweep (6, 0x05) over every live oid in
                   the seat's (5, 1) stream; dump replies.
  use <stone_oid>  (6, 0x0B) bit sweep 0x00/0x40/0x80/0xC0
                   on the stone, 30 s observation window
                   per variant, census + location-record
                   witnesses per variant.
  door <oid> <bits>  Use on a door with the given bit
                   byte, then the ChangeDoorState (6, 3)
                   WORD sweep 0/1/2, re-examining the
                   door after each step.

Every phase writes its evidence JSON under
/home/saskia/tapwork/ and disconnects cleanly.
"""
import json
import sqlite3
import struct
import sys
import time

sys.path.insert(0, "/home/saskia/nwn-dm-mcp/src")

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, parse_examine_reply)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_turn_on_spot, build_message, parse_frame)
from nwn_dm_mcp.session import (  # noqa: E402
    AREA_LOADED, MODULE_LOADED, NWNSession, PlayerSession,
    _walk_messages, iter_message_kinds)

hydrogen.load()

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = "/home/saskia/tapwork"
CHARNAME = "Tharivol Ironhelm"


class CensusSession(PlayerSession):
    """PlayerSession + a full message census: every
    message kind counted, and every message body kept
    except the two high-volume decoded families - the
    (54, 2) housekeeping ticks and the (5, 1) object
    stream (the session's object table covers those)."""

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


def connect():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, "taptest3", "N6DCP6YA", "",
                   cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer3")
    print("connect:", st.get("phase"), st.get("state"), flush=True)
    return s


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
    print("stream objects:", last, flush=True)
    return last


def db_pos():
    try:
        con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
        rows = con.execute(
            "SELECT account, x, y, z, updated_at"
            " FROM arc1_player_location WHERE charname = ?",
            (CHARNAME,)).fetchall()
        con.close()
        return rows
    except Exception as e:  # witness only; never fail the probe
        return [("ERR", str(e))]


def kinds_delta(s, mark):
    return {"%d,%d" % k: v - mark.get(k, 0)
            for k, v in s.kind_counts.items()
            if v - mark.get(k, 0)}


def parse_reply(r):
    payload = b"P" + bytes([0x1B, r["minor"]]) + b"\x00" * 4 \
        + r["body"]
    p = parse_examine_reply(payload)
    if p is None:
        return {"minor": r["minor"], "raw": r["body"].hex()}
    return {"oid": p.get("target_oid"), "kind": p.get("kind"),
            "strings": p.get("strings"), "raw": p["raw"]}


def phase_examine():
    s = connect()
    wait_stream(s)
    snap = s.object_stream_snapshot()
    oids = sorted(e["wire_oid"] for e in snap)
    mark = len(s.examine_replies)
    for oid in oids:
        s.examine(oid)
        time.sleep(0.25)
    time.sleep(6)
    parsed = [parse_reply(r) for r in s.examine_replies[mark:]]
    out = {"phase": "examine", "stream": snap,
           "targets_sent": len(oids), "replies": parsed,
           "census_counts": {"%d,%d" % k: v
                             for k, v in s.kind_counts.items()},
           "db_pos": db_pos(),
           "own": s.perception_snapshot()["own"]}
    with open(OUT + "/interact_examine.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    for p in parsed:
        print("REPLY oid=%s kind=%s strings=%s"
              % (p.get("oid"), p.get("kind"), p.get("strings")),
              flush=True)
    print("replies: %d of %d sent"
          % (len(parsed), len(oids)), flush=True)
    s.disconnect()
    print("done", flush=True)


def phase_use(stone_oid):
    s = connect()
    wait_stream(s)
    # Confirm the target in this connection first.
    mark = len(s.examine_replies)
    s.examine(stone_oid)
    time.sleep(3)
    conf = [parse_reply(r) for r in s.examine_replies[mark:]]
    print("stone confirm:", conf, flush=True)
    print("db before:", db_pos(), flush=True)
    results = []
    for bits in (0x00, 0x40, 0x80, 0xC0):
        mark_kinds = dict(s.kind_counts)
        mark_census = len(s.census)
        s.use_object(stone_oid, bits)
        time.sleep(30)
        res = {"bits": bits,
               "kinds_delta": kinds_delta(s, mark_kinds),
               "new_events": s.census[mark_census:],
               "db_pos": db_pos(),
               "server_texts": s.perception_snapshot()
               ["server_texts"]}
        results.append(res)
        print("BITS 0x%02x delta=%s db=%s"
              % (bits, res["kinds_delta"], res["db_pos"]),
              flush=True)
        with open(OUT + "/interact_use.json", "w") as f:
            json.dump({"phase": "use", "stone_oid": stone_oid,
                       "confirm": conf, "results": results},
                      f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def door_reply(s, oid, mark):
    rs = [parse_reply(r) for r in s.examine_replies[mark:]
          if parse_reply(r).get("oid") == oid]
    return rs[-1] if rs else None


def phase_door(door_oid, bits):
    s = connect()
    wait_stream(s)
    steps = []
    mark = len(s.examine_replies)
    s.examine(door_oid)
    time.sleep(3)
    steps.append({"step": "baseline",
                  "reply": door_reply(s, door_oid, mark)})
    mark_kinds = dict(s.kind_counts)
    s.use_object(door_oid, bits)
    time.sleep(30)
    mark = len(s.examine_replies)
    s.examine(door_oid)
    time.sleep(3)
    steps.append({"step": "after_use_0x%02x" % bits,
                  "kinds_delta": kinds_delta(s, mark_kinds),
                  "reply": door_reply(s, door_oid, mark),
                  "db_pos": db_pos()})
    for word in (0, 1, 2):
        mark_kinds = dict(s.kind_counts)
        s.change_door_state(door_oid, word)
        time.sleep(8)
        mark = len(s.examine_replies)
        s.examine(door_oid)
        time.sleep(3)
        steps.append({"step": "doorstate_word_%d" % word,
                      "kinds_delta": kinds_delta(s, mark_kinds),
                      "reply": door_reply(s, door_oid, mark)})
        print("WORD %d -> %s"
              % (word, steps[-1]["reply"]), flush=True)
        with open(OUT + "/interact_door.json", "w") as f:
            json.dump({"phase": "door", "door_oid": door_oid,
                       "bits": bits, "steps": steps},
                      f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def phase_diag():
    """Dwell 120 s printing the entry-choreography flags
    and stream counters every 15 s; re-send the bare
    (4, 3) at ~30 s and the bare (3, 2) at ~60 s to see
    whether either wakes the (5, 1) entry sync."""
    s = connect()
    for i in range(8):
        time.sleep(15)
        st = s.status()
        print("t+%ds module_loaded=%s area_loaded=%s stream=%d"
              " msgs51=%d ticks=%d kinds=%s"
              % ((i + 1) * 15, st["module_loaded_sent"],
                 s.perception_snapshot()["stream"]
                 ["area_loaded_sent"],
                 len(s.object_stream_snapshot()),
                 s.object_stream_messages, s.stream_ticks,
                 {"%d,%d" % k: v for k, v in s.kind_counts.items()}),
              flush=True)
        if i == 1:
            s._raw_queue.put(AREA_LOADED)
            print("re-sent (4, 3)", flush=True)
        if i == 3:
            s._send_data(0x4A, MODULE_LOADED)
            print("re-sent (3, 2)", flush=True)
    out = {"phase": "diag",
           "census_counts": {"%d,%d" % k: v
                             for k, v in s.kind_counts.items()},
           "census": s.census,
           "stream": s.object_stream_snapshot(),
           "server_texts": s.perception_snapshot()
           ["server_texts"],
           "db_pos": db_pos()}
    with open(OUT + "/interact_diag.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def phase_hunt():
    """The (5, 1) stream never enumerated the Hall's static
    objects (see the lane report): on entry a seat gets
    only its own PlayerUpdate, and the entry sync an
    occupant receives when another creature loads in
    carried exactly two area-object ids, 0x7a6c0544 /
    0x7a6d0544 (tests/test_object_stream.py) - the Hall
    has exactly two doors. Hypothesis: object ids are
    (counter << 16) | 0x0544 in this area, the two known
    ids are the doors, and the whole authored set lives
    in the same column. Sweep the column with examine
    (read-only) and let the replies map it."""
    s = connect()
    wait_stream(s)
    # Controls first: my own creature in roster form (the
    # first examine run's target - it drew no reply) and in
    # wire form (high bit set, as the stream carries it).
    own = s.perception_snapshot()["own"]["object_id"]
    mark = len(s.examine_replies)
    s.examine(own)
    time.sleep(1.5)
    s.examine(own | 0x80000000)
    time.sleep(3)
    ctrl = [parse_reply(r) for r in s.examine_replies[mark:]]
    print("controls: roster 0x%08x / wire 0x%08x -> %s"
          % (own, own | 0x80000000, ctrl), flush=True)
    known = [0x7A6C0544, 0x7A6D0544]
    column = [(xx << 16) | 0x0544 for xx in range(0x7A00, 0x7B00)]
    oids = sorted(set(known) | set(column))
    mark = len(s.examine_replies)
    for oid in oids:
        s.examine(oid)
        time.sleep(0.2)
    time.sleep(8)
    parsed = [parse_reply(r) for r in s.examine_replies[mark:]]
    out = {"phase": "hunt", "sent": len(oids), "replies": parsed,
           "census_counts": {"%d,%d" % k: v
                             for k, v in s.kind_counts.items()},
           "db_pos": db_pos()}
    with open(OUT + "/interact_hunt.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    from collections import Counter
    print("kind histogram:", Counter(p.get("kind")
                                     for p in parsed), flush=True)
    for p in parsed:
        print("REPLY oid=0x%08x kind=%s strings=%s"
              % (p.get("oid") or 0, p.get("kind"),
                 p.get("strings")), flush=True)
    print("replies: %d of %d sent" % (len(parsed), len(oids)),
          flush=True)
    s.disconnect()
    print("done", flush=True)


FRAME_KINDS = {}


def install_frame_hook():
    """Count message kinds at the raw-frame level (the
    frame_probe pattern), so a reply that bypasses the
    data-payload path still shows up."""
    orig_recv = NWNSession.recv_plaintext

    def recv_logged(self, timeout=None):
        data = orig_recv(self, timeout)
        if data and data[0] == 0x4D:
            try:
                fr = parse_frame(data)
                payload = fr["payload"]
                kinds = set()
                if payload[:1] == b"P":
                    kinds = {(maj, mino) for d, maj, mino
                             in iter_message_kinds(payload)
                             if d == 0x50}
                key = (fr["type"], tuple(sorted(kinds)))
                FRAME_KINDS[key] = FRAME_KINDS.get(key, 0) + 1
                if any(maj == 0x1B for maj, _ in kinds):
                    print("FRAME-LEVEL (0x1B) SEEN type=0x%02x %s"
                          % (fr["type"], payload.hex()),
                          flush=True)
            except Exception:
                pass
        return data

    NWNSession.recv_plaintext = recv_logged


def phase_ctrl():
    """Construction discrimination for examine: three wire
    forms against certainly-valid targets (roster
    creatures), with a frame-level census running."""
    import struct as _struct
    install_frame_hook()
    s = connect()
    wait_stream(s)
    time.sleep(5)
    roster = s.roster_snapshot()
    print("roster:", [(e["name"], hex(e["object_id"]))
                       for e in roster], flush=True)
    own = s.perception_snapshot()["own"]["object_id"]
    others = [e["object_id"] for e in roster
              if e["object_id"] != own]
    target = (others[0] | 0x80000000) if others \
        else (own | 0x80000000)
    print("variant target: 0x%08x" % target, flush=True)
    forms = {
        "a_len_trailing": None,  # the shipped builder
        "b_len_notrail": b"p" + bytes([0x06, 0x05])
        + _struct.pack("<I", 2 + 4 + 4)
        + _struct.pack("<I", target),
        "c_bare": b"p" + bytes([0x06, 0x05])
        + _struct.pack("<I", target),
    }
    verdicts = {}
    for name, raw in forms.items():
        mark = len(s.examine_replies)
        if raw is None:
            s.examine(target)
        else:
            s._raw_queue.put(raw)
        time.sleep(4)
        got = [parse_reply(r) for r in s.examine_replies[mark:]]
        verdicts[name] = got
        print("form %s -> %s" % (name, got), flush=True)
    # The shipped form against every roster creature, both
    # oid spellings.
    extra = {}
    for e in roster:
        for form_oid in (e["object_id"],
                         e["object_id"] | 0x80000000):
            mark = len(s.examine_replies)
            s.examine(form_oid)
            time.sleep(2.5)
            extra["0x%08x" % form_oid] = [
                parse_reply(r) for r in s.examine_replies[mark:]]
    print("per-target:", extra, flush=True)
    out = {"phase": "ctrl", "roster": roster,
           "verdicts": verdicts, "extra": extra,
           "frame_kinds": {"0x%02x %s" % (t, ks): v
                           for (t, ks), v in FRAME_KINDS.items()},
           "census_counts": {"%d,%d" % k: v
                             for k, v in s.kind_counts.items()}}
    with open(OUT + "/interact_ctrl.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def phase_ctrl2():
    """Input-family controls + a certainly-valid target.

    The ctrl run's targets were compromised (self-examine
    may be client-local; the only other roster creature
    was in another area). Here: verify the send path with
    a shout, probe two target-free Input verbs (TurnOnSpot,
    Rest), then bridge-spawn a diag creature in the Hall
    while the seat watches - its oid arrives in the seat's
    own stream - and examine THAT."""
    install_frame_hook()
    s = connect()
    wait_stream(s)
    time.sleep(3)
    log = {}

    # 1. Send-path control: a shout and its echo.
    s.shout("INTERACT CTRL2 MARKER")
    time.sleep(4)
    log["shout_echo"] = [e for e in s.chat_snapshot(50)
                          if e.get("text")
                          == "INTERACT CTRL2 MARKER"]
    print("shout echo:", bool(log["shout_echo"]), flush=True)

    # 2. TurnOnSpot toward +y (current facing is 180).
    mark_kinds = dict(s.kind_counts)
    mark_stream = len(s.object_stream_snapshot())
    s._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
    time.sleep(10)
    log["turn"] = {"kinds_delta": kinds_delta(s, mark_kinds),
                   "stream": s.object_stream_snapshot()}
    print("turn delta:", log["turn"]["kinds_delta"], flush=True)

    # 3. Rest, both spellings.
    for name, raw in (
            ("len", build_message(0x06, 0x0D, b"\x00")),
            ("bare", b"p\x06\x0d")):
        mark_kinds = dict(s.kind_counts)
        s._raw_queue.put(raw)
        time.sleep(12)
        log["rest_" + name] = kinds_delta(s, mark_kinds)
        print("rest %s delta: %s"
              % (name, log["rest_" + name]), flush=True)

    # 4. Bridge-spawn a diag creature in the Hall and
    # watch the stream for its arrival.
    before = {e["wire_oid"] for e in s.object_stream_snapshot()}
    q = BridgeQueue(DB)
    row_id = q.enqueue("spawn", actor_tag="",
                       target_tag="spike_interact_diag",
                       location="dmfi_start_area:50:38:0",
                       param="commoner003")
    print("spawn row:", row_id, flush=True)
    row = None
    for _ in range(20):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["spawn_row"] = row
    print("spawn result:", row, flush=True)
    time.sleep(6)
    snap = s.object_stream_snapshot()
    new = [e for e in snap if e["wire_oid"] not in before]
    log["stream_new"] = new
    log["stream_all"] = snap
    print("stream new:", new, flush=True)

    # 5. Examine the spawned creature, wire form then
    # roster form.
    log["examine"] = {}
    for e in new:
        if e["kind"] != "creature":
            continue
        for label, oid in (("wire", e["wire_oid"]),
                           ("roster", e["object_id"])):
            mark = len(s.examine_replies)
            s.examine(oid)
            time.sleep(3.5)
            got = [parse_reply(r)
                   for r in s.examine_replies[mark:]]
            log["examine"]["%s_0x%08x" % (label, oid)] = got
            print("examine %s 0x%08x -> %s" % (label, oid, got),
                  flush=True)

    log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                          for (t, ks), v in FRAME_KINDS.items()}
    log["census_counts"] = {"%d,%d" % k: v
                            for k, v in s.kind_counts.items()}
    log["census"] = s.census
    with open(OUT + "/interact_ctrl2.json", "w") as f:
        json.dump(log, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def phase_hunt2():
    """Examine against CURRENT-instance Hall ids: the
    one area object this seat's stream actually delivered
    today (0x7A6D0545, arrived during ctrl2's rest), the
    two Dec 4 sync ids, and the consecutive windows
    around them - if allocation is consecutive, the
    windows hold dozens of real objects of every type,
    and any examinable type must answer if the verb
    works at all."""
    install_frame_hook()
    s = connect()
    wait_stream(s)
    time.sleep(2)
    named = [0x7A6D0545, 0x7A6D0544, 0x7A6C0544]
    for oid in named:
        mark = len(s.examine_replies)
        s.examine(oid)
        time.sleep(3)
        got = [parse_reply(r) for r in s.examine_replies[mark:]]
        print("named 0x%08x -> %s" % (oid, got), flush=True)
    window = [(hi << 16) | lo
              for hi in (0x7A6C, 0x7A6D)
              for lo in range(0x0530, 0x0571)]
    mark = len(s.examine_replies)
    for oid in sorted(set(window) - set(named)):
        s.examine(oid)
        time.sleep(0.2)
    time.sleep(8)
    parsed = [parse_reply(r) for r in s.examine_replies[mark:]]
    from collections import Counter
    print("window kind histogram:",
          Counter(p.get("kind") for p in parsed), flush=True)
    for p in parsed:
        print("REPLY oid=0x%08x kind=%s strings=%s"
              % (p.get("oid") or 0, p.get("kind"),
                 p.get("strings")), flush=True)
    out = {"phase": "hunt2", "replies": parsed,
           "census": s.census,
           "census_counts": {"%d,%d" % k: v
                             for k, v in s.kind_counts.items()},
           "frame_kinds": {"0x%02x %s" % (t, ks): v
                           for (t, ks), v in FRAME_KINDS.items()},
           "stream": s.object_stream_snapshot()}
    with open(OUT + "/interact_hunt2.json", "w") as f:
        json.dump(out, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def self_pos(s):
    for e in s.object_stream_snapshot():
        if e["kind"] == "creature" and e["position"]:
            return e["position"]
    return None


def phase_use():
    """Use sweep on the current-instance candidate ids.

    Examine is silent everywhere, but Use rides a
    different downstream (AddUseObjectAction queues a
    walk-to-and-fire action; no GUI-panel send). The
    candidates are the ids this module instance itself
    synced as Hall area objects: the Dec 4 pair plus
    0x7A6D0545, delivered to this seat during ctrl2.
    Witnesses: census deltas (dialog family, new kinds),
    server texts, and the seat's own position in the
    stream (a queued walk-to moves the creature)."""
    install_frame_hook()
    s = connect()
    wait_stream(s)
    time.sleep(2)
    def texts():
        return [e.get("text") for e in list(s.server_messages)]

    log = {"phase": "use", "start_pos": self_pos(s), "tries": []}
    print("start pos:", log["start_pos"], flush=True)
    candidates = [0x7A6D0544, 0x7A6C0544, 0x7A6D0545]
    for oid in candidates:
        for bits in (0x40, 0x00, 0x80, 0xC0):
            mark_kinds = dict(s.kind_counts)
            mark_texts = len(texts())
            mark_chats = len(s.chat_snapshot(200))
            s.use_object(oid, bit_byte=bits)
            time.sleep(6)
            entry = {"oid": "0x%08x" % oid, "bits": bits,
                     "kinds_delta": kinds_delta(s, mark_kinds),
                     "texts": texts()[mark_texts:],
                     "chats": s.chat_snapshot(200)[mark_chats:],
                     "pos": self_pos(s)}
            log["tries"].append(entry)
            print("use 0x%08x bits 0x%02x -> kinds %s texts %s "
                  "pos %s" % (oid, bits, entry["kinds_delta"],
                              entry["texts"], entry["pos"]),
                  flush=True)
            if entry["pos"] != log["start_pos"] and entry["pos"]:
                print("MOVED - stopping sweep", flush=True)
                log["moved"] = entry
                break
        if "moved" in log:
            break
    log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                          for (t, ks), v in FRAME_KINDS.items()}
    log["census"] = s.census
    with open(OUT + "/interact_use.json", "w") as f:
        json.dump(log, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


def bridge_move(s, location, wait_s=45):
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag="RGX_IRONHELM",
                       location=location)
    row = None
    for _ in range(wait_s // 2):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    return row


def phase_visit():
    """The decisive examine test: a server-pushed,
    same-area, non-self creature oid.

    playbot1's Eltharion sits in chiontharbank. Bridge-
    move the probe creature there (the bridge move verb
    is live in the current consumer), collect its
    creature entry from the seat's own (5,1) stream,
    and examine exactly that oid. Then move back to
    the Hall so the probe character's saved location
    is unchanged."""
    install_frame_hook()
    s = connect()
    wait_stream(s)
    time.sleep(2)
    log = {"phase": "visit"}
    own_ids = {e["object_id"]
               for e in s.object_stream_snapshot()}
    log["own_ids"] = sorted(own_ids)
    row = bridge_move(s, "chiontharbank:180:78:0")
    log["move_out"] = row
    print("move out:", row, flush=True)
    time.sleep(10)
    snap = s.object_stream_snapshot()
    log["stream_after_move"] = snap
    print("stream after move:", snap, flush=True)
    others = [e for e in snap
              if e["kind"] == "creature"
              and e["object_id"] not in own_ids]
    log["examine"] = {}
    for e in others:
        for label, oid in (("wire", e["wire_oid"]),
                           ("roster", e["object_id"])):
            mark = len(s.examine_replies)
            s.examine(oid)
            time.sleep(3.5)
            got = [parse_reply(r)
                   for r in s.examine_replies[mark:]]
            log["examine"]["%s_0x%08x" % (label, oid)] = got
            print("examine %s 0x%08x -> %s" % (label, oid, got),
                  flush=True)
    row = bridge_move(s, "dmfi_start_area:54:34:0")
    log["move_back"] = row
    print("move back:", row, flush=True)
    time.sleep(6)
    log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                          for (t, ks), v in FRAME_KINDS.items()}
    log["census_counts"] = {"%d,%d" % k: v
                            for k, v in s.kind_counts.items()}
    with open(OUT + "/interact_visit.json", "w") as f:
        json.dump(log, f, indent=1, default=str)
    s.disconnect()
    print("done", flush=True)


DM_REMOTE = ["python3", "/home/saskia/nwn-dm-mcp/tools/dm_remote.py"]
NPC_TAG = "dmfi_start_area_setting_npc"     # the Settings Adjuster
NPC_HOME = "dmfi_start_area:75.2:55.3:0"    # its authored spot
NPC_NEAR = "dmfi_start_area:57:37:0"        # ~3.6 m from the seat


def _dm_call(*argv):
    import subprocess
    p = subprocess.run(DM_REMOTE + list(argv),
                       capture_output=True, text=True, timeout=280)
    return ((p.stdout or "") + (p.stderr or "")).strip()


def _dm_in_world():
    try:
        return "phase: in-world" in _dm_call("status")
    except Exception:
        return False


def _stream_map(s):
    return {e["object_id"]: e for e in s.object_stream_snapshot()}


def stream_entry(s, oid):
    for e in s.object_stream_snapshot():
        if e["object_id"] == oid:
            return e
    return None


def entry_pos(s, oid):
    e = stream_entry(s, oid)
    return e["position"] if e else None


def probe_examine(s, oid, label, log):
    """Examine one oid - the stream (wire) form first, the
    roster (masked) form as fallback. Returns the parsed
    replies; every reply's raw body is kept for fixtures."""
    forms = []
    for form in (oid, oid & 0x7FFFFFFF, oid | 0x80000000):
        if form not in forms:
            forms.append(form)
    seen = []
    for form in forms:
        mark = len(s.examine_replies)
        s.examine(form)
        time.sleep(4)
        for r in s.examine_replies[mark:]:
            seen.append({"form": "0x%08x" % form,
                         **parse_reply(r)})
        if seen:
            break
    log.append({"step": label, "oid": "0x%08x" % oid,
                "replies": seen})
    print("examine %s 0x%08x -> %s"
          % (label, oid,
             [(r.get("kind"), r.get("strings")) for r in seen]),
          flush=True)
    return seen


def probe_use_sweep(s, oid, label, log, window=10.0,
                    bits_seq=(0x40, 0x00, 0x80, 0xC0)):
    """The Use bit sweep on one target, with the witness
    set recorded per variant: census deltas, new census
    events, server texts, the seat's own position (stream
    + location record) and the target's stream entry."""
    own = s.perception_snapshot()["own"]["object_id"]
    results = []
    for bits in bits_seq:
        mark_kinds = dict(s.kind_counts)
        mark_census = len(s.census)
        mark_texts = len(list(s.server_messages))
        before = {"stream": entry_pos(s, own), "db": db_pos()}
        s.use_object(oid, bit_byte=bits)
        time.sleep(window)
        entry = {
            "bits": bits,
            "kinds_delta": kinds_delta(s, mark_kinds),
            "new_events": s.census[mark_census:],
            "texts": [e.get("text") for e
                      in list(s.server_messages)][mark_texts:],
            "pos_before": before,
            "pos_after": {"stream": entry_pos(s, own),
                          "db": db_pos()},
            "target_entry": stream_entry(s, oid)}
        results.append(entry)
        print("use %s 0x%08x bits 0x%02x -> kinds %s texts %s "
              "pos %s -> %s"
              % (label, oid, bits, entry["kinds_delta"],
                 entry["texts"], before["stream"],
                 entry["pos_after"]["stream"]), flush=True)
    log.append({"step": label, "oid": "0x%08x" % oid,
                "sweep": results})
    return results


def phase_dmvisit():
    """Guaranteed-valid targets, at last (INTERACT.md,
    third pass). Two independent target sources, one run:

    A. The DM seat cycle: disconnect Saskia's DM seat and
       reconnect it through its own driver. The DM avatar
       re-loads at the module entry point; this seat is
       sitting at the entry cluster in the Hall, so the
       avatar's load-in should stream its creature oid
       here (occupants receive a loading creature's sync).
       The same load-in may re-sync the Hall's area
       objects (the Dec 4 door pair) to this seat.
    B. A bridge move of the Hall's Settings Adjuster
       (unique authored tag) to a spot beside the seat:
       the bridge consumer resolves any tag, the walk
       streams UpdateObject records, and the NPC's oid is
       then certainly valid and same-area. It is moved
       back to its authored spot at the end.

    Then: examine every obtained creature (expect
    (0x1B, 0x03)), the Use bit sweep on each, and for any
    door oid the examine/use/doorstate sequence with raw
    reply bodies kept for the state-field diff."""
    log = {"phase": "dmvisit", "steps": []}

    def save():
        with open(OUT + "/interact_dmvisit.json", "w") as f:
            json.dump(log, f, indent=1, default=str)

    s = connect()
    wait_stream(s)
    time.sleep(3)
    own = s.perception_snapshot()["own"]["object_id"]
    baseline = _stream_map(s)
    known = set(baseline)
    new_entries = []
    log["baseline"] = {"stream": s.object_stream_snapshot(),
                       "roster": s.roster_snapshot(),
                       "own": s.perception_snapshot()["own"]}
    log["dm_roster_before"] = _dm_call("call", "dm_roster")
    save()
    print("baseline stream:", sorted(hex(k) for k in known),
          flush=True)

    def watch(seconds, grace=45.0):
        t0 = time.time()
        creature_at = None
        while time.time() - t0 < seconds:
            for oid, e in _stream_map(s).items():
                if oid not in known:
                    known.add(oid)
                    rec = {"entry": e}
                    new_entries.append(rec)
                    log["steps"].append({"new_entry": e})
                    print("NEW ENTRY kind=%s oid=0x%08x pos=%s"
                          % (e["kind"], oid, e["position"]),
                          flush=True)
                    if e["kind"] == "creature" \
                            and creature_at is None:
                        creature_at = time.time() - t0
            if creature_at is not None and \
                    time.time() - t0 > creature_at + grace:
                break
            time.sleep(2)
        save()

    # ---- A. the DM cycle
    log["steps"].append(
        {"dm_disconnect": _dm_call("call", "dm_disconnect")[-300:]})
    save()
    print("DM disconnected; cycling reconnects", flush=True)
    deadline = time.time() + 420
    attempt = 0
    while time.time() < deadline:
        if not _dm_in_world():
            attempt += 1
            out = _dm_call("call", "dm_connect", "--args",
                           "{\"port\": 51220}")
            log["steps"].append({"dm_connect_attempt": attempt,
                                 "out": out[-300:]})
            save()
            print("dm_connect attempt", attempt, flush=True)
        watch(45)
        if any(e["entry"]["kind"] == "creature"
               for e in new_entries):
            break
    log["dm_in_world_after"] = _dm_in_world()
    log["dm_roster_after"] = _dm_call("call", "dm_roster")
    save()
    print("DM watch done; new entries:",
          [(e["entry"]["kind"], hex(e["entry"]["object_id"]))
           for e in new_entries], flush=True)

    # ---- B. the Adjuster walk
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_NEAR)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_move_row": row})
    save()
    print("npc move row:", row, flush=True)
    watch(120)

    creatures = [e["entry"] for e in new_entries
                 if e["entry"]["kind"] == "creature"]
    areas = [e["entry"] for e in new_entries
             if e["entry"]["kind"] == "area"]
    areas += [e for e in log["baseline"]["stream"]
              if e["kind"] == "area"]
    log["targets"] = {"creatures": creatures, "areas": areas}
    save()
    print("targets: creatures=%s areas=%s"
          % ([hex(e["object_id"]) for e in creatures],
             [hex(e["object_id"]) for e in areas]), flush=True)

    # ---- C. examine everything first (immediate replies)
    for e in creatures:
        probe_examine(s, e["wire_oid"], "examine_creature",
                      log["steps"])
        save()
    door = None
    door_base = None
    for e in areas[:4]:
        got = probe_examine(s, e["wire_oid"], "examine_area",
                            log["steps"])
        save()
        for r in got:
            if r.get("kind") == "door":
                door = e["wire_oid"]
                door_base = r["raw"]
                break
        if door is not None:
            break
    log["door"] = {"oid": ("0x%08x" % door) if door else None,
                   "baseline_raw": door_base}
    save()

    # ---- D. use sweeps on the creatures
    for e in creatures:
        probe_use_sweep(s, e["wire_oid"], "use_creature",
                        log["steps"])
        save()

    # ---- E. the door sequence
    if door is not None:
        dlog = {"oid": "0x%08x" % door, "baseline": door_base,
                "uses": [], "words": []}

        def reexamine():
            mark = len(s.examine_replies)
            s.examine(door)
            time.sleep(4)
            for r in s.examine_replies[mark:]:
                p = parse_reply(r)
                if p and p.get("kind") == "door":
                    return p["raw"]
            return None

        changed_by = None
        for bits in (0x40, 0x00, 0x80, 0xC0):
            mark_kinds = dict(s.kind_counts)
            s.use_object(door, bit_byte=bits)
            time.sleep(8)
            raw = reexamine()
            dlog["uses"].append(
                {"bits": bits,
                 "kinds_delta": kinds_delta(s, mark_kinds),
                 "raw_after": raw,
                 "changed": raw is not None
                 and raw != door_base})
            print("door use bits 0x%02x -> changed %s"
                  % (bits, dlog["uses"][-1]["changed"]),
                  flush=True)
            save()
            if dlog["uses"][-1]["changed"]:
                changed_by = bits
                break
        dlog["changed_by"] = changed_by
        cur = dlog["uses"][-1]["raw_after"] if dlog["uses"] \
            else door_base
        for word in (0, 1, 2):
            mark_kinds = dict(s.kind_counts)
            s.change_door_state(door, word)
            time.sleep(6)
            raw = reexamine()
            dlog["words"].append(
                {"word": word,
                 "kinds_delta": kinds_delta(s, mark_kinds),
                 "raw_after": raw,
                 "changed_vs_prev": raw is not None
                 and raw != cur})
            print("door word %d -> changed %s"
                  % (word, dlog["words"][-1]["changed_vs_prev"]),
                  flush=True)
            if raw is not None:
                cur = raw
            save()
        log["door_seq"] = dlog
        save()

    # ---- F. put the Adjuster back, then leave
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_HOME)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_home_row": row})
    log["final_stream"] = s.object_stream_snapshot()
    log["census_counts"] = {"%d,%d" % k: v
                            for k, v in s.kind_counts.items()}
    save()
    s.disconnect()
    print("done", flush=True)


def phase_dmvisit2():
    """Third pass, second run: Merrick is already back
    in-world (the dmvisit DM cycle landed him). His oid is
    in this seat's roster - examine it directly, and use a
    shout heard (or not) by the DM session as an
    independent same-area test. Then the Adjuster walk
    for a stream-delivered target, sweeps on whatever
    creature oids were obtained, and the door sequence
    for any area entry that answers as a door."""
    log = {"phase": "dmvisit2", "steps": []}

    def save():
        with open(OUT + "/interact_dmvisit2.json", "w") as f:
            json.dump(log, f, indent=1, default=str)

    s = connect()
    wait_stream(s)
    time.sleep(3)
    baseline = _stream_map(s)
    known = set(baseline)
    new_entries = []
    log["baseline"] = {"stream": s.object_stream_snapshot(),
                       "roster": s.roster_snapshot(),
                       "own": s.perception_snapshot()["own"]}
    save()

    def watch(seconds, grace=30.0):
        t0 = time.time()
        creature_at = None
        while time.time() - t0 < seconds:
            for oid, e in _stream_map(s).items():
                if oid not in known:
                    known.add(oid)
                    new_entries.append({"entry": e})
                    log["steps"].append({"new_entry": e})
                    print("NEW ENTRY kind=%s oid=0x%08x pos=%s"
                          % (e["kind"], oid, e["position"]),
                          flush=True)
                    if e["kind"] == "creature" \
                            and creature_at is None:
                        creature_at = time.time() - t0
            if creature_at is not None and \
                    time.time() - t0 > creature_at + grace:
                break
            time.sleep(2)
        save()

    # ---- A. Merrick via the roster
    merrick = None
    for e in s.roster_snapshot():
        if "merrick" in (e.get("name") or "").lower():
            merrick = e
    log["merrick_roster"] = merrick
    save()
    print("merrick roster:", merrick, flush=True)
    if merrick:
        probe_examine(s, merrick["object_id"],
                      "examine_merrick_roster", log["steps"])
        save()
    # Same-area test: the DM session hears area shouts.
    s.shout("DMVISIT2 AREA MARKER")
    time.sleep(6)
    dm_chat = _dm_call("call", "dm_chat", "--args",
                       "{\"limit\": 30}")
    log["dm_heard_marker"] = "DMVISIT2 AREA MARKER" in dm_chat
    log["steps"].append({"dm_chat_tail": dm_chat[-600:]})
    save()
    print("dm heard marker:", log["dm_heard_marker"], flush=True)

    # ---- B. the Adjuster walk
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_NEAR)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_move_row": row})
    save()
    print("npc move row:", row, flush=True)
    watch(150)

    creatures = [e["entry"] for e in new_entries
                 if e["entry"]["kind"] == "creature"]
    areas = [e["entry"] for e in new_entries
             if e["entry"]["kind"] == "area"]
    areas += [e for e in log["baseline"]["stream"]
              if e["kind"] == "area"]
    log["targets"] = {"creatures": creatures, "areas": areas}
    save()
    print("targets: creatures=%s areas=%s"
          % ([hex(e["object_id"]) for e in creatures],
             [hex(e["object_id"]) for e in areas]), flush=True)

    # ---- C. examine the stream creatures
    for e in creatures:
        probe_examine(s, e["wire_oid"], "examine_creature",
                      log["steps"])
        save()

    # ---- D. doors: first area entry that answers as one
    door = None
    door_base = None
    for e in areas[:4]:
        got = probe_examine(s, e["wire_oid"], "examine_area",
                            log["steps"])
        save()
        for r in got:
            if r.get("kind") == "door":
                door = e["wire_oid"]
                door_base = r["raw"]
                break
        if door is not None:
            break
    log["door"] = {"oid": ("0x%08x" % door) if door else None,
                   "baseline_raw": door_base}
    save()

    # ---- E. use sweeps: stream creatures, then Merrick
    for e in creatures:
        probe_use_sweep(s, e["wire_oid"], "use_creature",
                        log["steps"])
        save()
    if merrick:
        probe_use_sweep(s, merrick["object_id"],
                        "use_merrick", log["steps"],
                        window=8.0)
        save()

    # ---- F. the door sequence
    if door is not None:
        dlog = {"oid": "0x%08x" % door, "baseline": door_base,
                "uses": [], "words": []}

        def reexamine():
            mark = len(s.examine_replies)
            s.examine(door)
            time.sleep(4)
            for r in s.examine_replies[mark:]:
                p = parse_reply(r)
                if p and p.get("kind") == "door":
                    return p["raw"]
            return None

        changed_by = None
        for bits in (0x40, 0x00, 0x80, 0xC0):
            mark_kinds = dict(s.kind_counts)
            s.use_object(door, bit_byte=bits)
            time.sleep(8)
            raw = reexamine()
            dlog["uses"].append(
                {"bits": bits,
                 "kinds_delta": kinds_delta(s, mark_kinds),
                 "raw_after": raw,
                 "changed": raw is not None
                 and raw != door_base})
            print("door use bits 0x%02x -> changed %s"
                  % (bits, dlog["uses"][-1]["changed"]),
                  flush=True)
            save()
            if dlog["uses"][-1]["changed"]:
                changed_by = bits
                break
        dlog["changed_by"] = changed_by
        cur = dlog["uses"][-1]["raw_after"] if dlog["uses"] \
            else door_base
        for word in (0, 1, 2):
            mark_kinds = dict(s.kind_counts)
            s.change_door_state(door, word)
            time.sleep(6)
            raw = reexamine()
            dlog["words"].append(
                {"word": word,
                 "kinds_delta": kinds_delta(s, mark_kinds),
                 "raw_after": raw,
                 "changed_vs_prev": raw is not None
                 and raw != cur})
            print("door word %d -> changed %s"
                  % (word, dlog["words"][-1]["changed_vs_prev"]),
                  flush=True)
            if raw is not None:
                cur = raw
            save()
        log["door_seq"] = dlog
        save()

    # ---- G. put the Adjuster back, then leave
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_HOME)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_home_row": row})
    log["final_stream"] = s.object_stream_snapshot()
    log["census_counts"] = {"%d,%d" % k: v
                            for k, v in s.kind_counts.items()}
    save()
    s.disconnect()
    print("done", flush=True)


def connect_as(account, public_id, cdkey_ini, character):
    cdkey = load_cdkey_token(cdkey_ini)
    with open("/home/saskia/nwn-dm-mcp-runtime/flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip()) for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, account, public_id, "",
                   cdkey, flood, in_world_timeout=45.0,
                   character=character)
    print("connect %s: %s %s"
          % (account, st.get("phase"), st.get("state")), flush=True)
    return s


def phase_pair():
    """Third pass, third run: the two-seat load-in test.

    dmvisit2's negatives (Merrick via roster: silent;
    the Adjuster via bridge move: never streamed) share
    one untested branch - a plain player creature that
    LOADS IN while a protocol seat watches, the Dec 4
    perception configuration. Seat A (taptest3) holds
    the Hall; seat B (bot4 / Legal4, an unassigned rig
    fixture) connects second and lands at the entry
    cluster beside A. Every witness is captured raw:
    A's full census (bodies included) settles whether
    B's load-in and the Adjuster's walk produced (5, 1)
    records the parser dropped, or none at all. A then
    examines B by roster oid and by stream oid, before
    and after B turns and speaks (perception witnesses),
    and runs the Use sweep on B."""
    log = {"phase": "pair", "steps": []}

    def save():
        with open(OUT + "/interact_pair.json", "w") as f:
            json.dump(log, f, indent=1, default=str)

    a = connect()
    wait_stream(a)
    time.sleep(3)
    a_known = set(_stream_map(a))
    log["a_baseline"] = {"stream": a.object_stream_snapshot(),
                         "roster": a.roster_snapshot()}
    save()
    print("A baseline:", sorted(hex(k) for k in a_known),
          flush=True)

    def a_watch(seconds):
        t0 = time.time()
        seen = []
        while time.time() - t0 < seconds:
            for oid, e in _stream_map(a).items():
                if oid not in a_known:
                    a_known.add(oid)
                    seen.append(e)
                    print("A NEW ENTRY kind=%s oid=0x%08x "
                          "pos=%s" % (e["kind"], oid,
                                      e["position"]), flush=True)
            time.sleep(2)
        log["steps"].append({"a_watch_new": seen})
        save()
        return seen

    # ---- 1. the Adjuster walk, with A's census raw
    mark = len(a.census)
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_NEAR)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_move_row": row})
    save()
    a_watch(60)
    log["steps"].append(
        {"adjuster_window_census": a.census[mark:]})
    save()

    # ---- 2. seat B loads in
    b = None
    for account in ("bot4", "playbot4"):
        try:
            b = connect_as(
                account, "ADTMLW9U",
                "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4"
                "/cdkey.ini", "legalplayer4")
            log["b_account"] = account
            break
        except Exception as e:
            log["steps"].append(
                {"b_connect_fail": {"account": account,
                                    "error": str(e)}})
            save()
            print("B connect as %s failed: %s" % (account, e),
                  flush=True)
            time.sleep(20)
    if b is None:
        log["fatal"] = "seat B never connected"
        save()
        a.disconnect()
        print("done (no B)", flush=True)
        return
    wait_stream(b)
    time.sleep(2)
    log["b_stream"] = b.object_stream_snapshot()
    log["b_roster"] = b.roster_snapshot()
    save()
    new = a_watch(40)
    roster_b = None
    for e in a.roster_snapshot():
        if "legal4" in (e.get("name") or "").lower():
            roster_b = e
    log["a_roster_after_b"] = a.roster_snapshot()
    log["b_roster_entry"] = roster_b
    save()
    print("B roster entry (A view):", roster_b, flush=True)
    print("A new entries after B load-in:", new, flush=True)

    stream_b = None
    for e in new:
        if e["kind"] == "creature":
            stream_b = e
    targets = []
    if roster_b:
        targets.append(("roster", roster_b["object_id"]))
    if stream_b and (not roster_b
                     or stream_b["object_id"]
                     != roster_b["object_id"]):
        targets.append(("stream", stream_b["wire_oid"]))
    elif stream_b:
        targets.append(("stream", stream_b["wire_oid"]))

    # ---- 3. examine B, then B turns, then B speaks;
    # examine again after each perception witness
    for label, oid in targets:
        probe_examine(a, oid, "examine_b_" + label,
                      log["steps"])
        save()
    b._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
    print("B turned", flush=True)
    time.sleep(12)
    a_watch(5)
    for label, oid in targets:
        probe_examine(a, oid, "examine_b_after_turn_" + label,
                      log["steps"])
        save()
    b.shout("PAIR B MARKER")
    time.sleep(6)
    log["a_heard_b"] = [e for e in a.chat_snapshot(50)
                        if e.get("text") == "PAIR B MARKER"]
    save()
    print("A heard B:", bool(log["a_heard_b"]), flush=True)
    for label, oid in targets:
        probe_examine(a, oid, "examine_b_after_shout_" + label,
                      log["steps"])
        save()

    # ---- 4. use sweep on B (roster oid), B as witness
    if roster_b:
        own_b = b.perception_snapshot()["own"]["object_id"]
        results = []
        for bits in (0x40, 0x00, 0x80, 0xC0):
            mk_a = dict(a.kind_counts)
            mk_b = dict(b.kind_counts)
            pos_a0 = entry_pos(a, a.perception_snapshot()
                               ["own"]["object_id"])
            pos_b0 = entry_pos(b, own_b)
            a.use_object(roster_b["object_id"], bit_byte=bits)
            time.sleep(8)
            results.append({
                "bits": bits,
                "a_kinds": kinds_delta(a, mk_a),
                "b_kinds": kinds_delta(b, mk_b),
                "a_pos": [pos_a0, entry_pos(
                    a, a.perception_snapshot()
                    ["own"]["object_id"])],
                "b_pos": [pos_b0, entry_pos(b, own_b)],
                "a_db": db_pos()})
            print("pair use bits 0x%02x -> A %s B %s apos %s"
                  % (bits, results[-1]["a_kinds"],
                     results[-1]["b_kinds"],
                     results[-1]["a_pos"]), flush=True)
            save()
        log["steps"].append({"use_b_sweep": results})
        save()

    # ---- 5. the Adjuster, if it ever streamed
    adj = [e for e in a.object_stream_snapshot()
           if e["kind"] == "creature"
           and e["object_id"] not in
           {a.perception_snapshot()["own"]["object_id"]}
           and (not roster_b
                or e["object_id"] != roster_b["object_id"])]
    log["other_creatures"] = adj
    for e in adj:
        probe_examine(a, e["wire_oid"], "examine_other",
                      log["steps"])
        save()

    # ---- 6. cleanup + full census dump
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_HOME)
    row = None
    for _ in range(15):
        time.sleep(2)
        row = q.row(row_id)
        if row and row["status"] != "pending":
            break
    q.close()
    log["steps"].append({"npc_home_row": row})
    log["a_census"] = a.census
    log["b_census"] = b.census
    log["a_census_counts"] = {"%d,%d" % k: v
                              for k, v in a.kind_counts.items()}
    log["b_census_counts"] = {"%d,%d" % k: v
                              for k, v in b.kind_counts.items()}
    save()
    b.disconnect()
    a.disconnect()
    print("done", flush=True)


def phase_pair2():
    """Third pass, fourth run: the raw-wire examine test.

    pair proved the target (B: same area, perceived,
    stream-delivered) and the binary proves the case
    chain (reader mask, GetGameObject, unconditional
    sender call). What was never watched during an
    examine send is the raw wire itself: every earlier
    census hooked the payload path, which only sees
    submessages the walker dispatches. This run wraps
    recv_plaintext and logs EVERY frame (type, length,
    head hex) while A examines B, with a rest send as
    the same-session dispatcher control and a use send
    as the second control."""
    from nwn_dm_mcp.session import NWNSession
    frames = []
    orig_recv = NWNSession.recv_plaintext

    def recv_logged(self, timeout=None):
        data = orig_recv(self, timeout)
        if data:
            frames.append({"t": time.time(), "len": len(data),
                           "sess": id(self),
                           "head": data[:48].hex()})
        return data

    NWNSession.recv_plaintext = recv_logged
    log = {"phase": "pair2", "steps": []}

    def save():
        with open(OUT + "/interact_pair2.json", "w") as f:
            json.dump(log, f, indent=1, default=str)

    a = connect()
    time.sleep(3)
    b = connect_as("bot4", "ADTMLW9U",
                   "/home/saskia/nwn-dm-mcp-runtime/botwork/"
                   "bot4/cdkey.ini", "legalplayer4")
    time.sleep(3)
    roster_b = None
    for e in a.roster_snapshot():
        if "legal4" in (e.get("name") or "").lower():
            roster_b = e
    log["b_roster_entry"] = roster_b
    save()
    print("B roster entry:", roster_b, flush=True)
    if roster_b is None:
        log["fatal"] = "B not in A roster"
        save()
        b.disconnect()
        a.disconnect()
        print("done (no B)", flush=True)
        return
    oid = roster_b["object_id"]

    a_id = id(a)

    def window(label, fn, seconds=9):
        f0 = len(frames)
        c0 = len(a.examine_replies)
        fn()
        time.sleep(seconds)
        new_frames = [f for f in frames[f0:]
                      if f["sess"] == a_id]
        log["steps"].append({
            "window": label, "frames": new_frames,
            "frame_kinds": {"%d,%d" % k: v
                            for k, v in
                            a.kind_counts.items()},
            "examine_replies": a.examine_replies[c0:]})
        save()
        print("%s: %d frames, replies %s"
              % (label, len(new_frames),
                 a.examine_replies[c0:]), flush=True)
        return new_frames

    # control: rest (same dispatcher family; the xps-1
    # deployed tree has neither rest() nor its builder -
    # send the length-fielded form inline, exactly as
    # the pass-1 ctrl2 proof did)
    window("rest_control",
           lambda: a._raw_queue.put(
               build_message(0x06, 0x0D, b"\x00")))
    # examine, roster spelling then wire spelling
    window("examine_roster_form",
           lambda: a.examine(oid))
    window("examine_wire_form",
           lambda: a.examine(oid | 0x80000000))
    # B turns (perception witness), then examine again
    b._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
    time.sleep(6)
    log["a_stream_after_turn"] = a.object_stream_snapshot()
    save()
    window("examine_after_turn", lambda: a.examine(oid))
    # bare form against the valid target
    bare = b"p\x06\x05" + struct.pack("<I", oid) + b"\x00"
    window("examine_bare_form",
           lambda: a._raw_queue.put(bare))
    # control: use (queues the action; burst expected)
    window("use_control",
           lambda: a.use_object(oid, bit_byte=0x40))
    log["a_census"] = a.census
    save()
    b.disconnect()
    a.disconnect()
    print("done", flush=True)


if __name__ == "__main__":
    phase = sys.argv[1]
    if phase == "pair2":
        phase_pair2()
    elif phase == "pair":
        phase_pair()
    elif phase == "dmvisit2":
        phase_dmvisit2()
    elif phase == "dmvisit":
        phase_dmvisit()
    elif phase == "visit":
        phase_visit()
    elif phase == "use":
        phase_use()
    elif phase == "hunt2":
        phase_hunt2()
    elif phase == "ctrl2":
        phase_ctrl2()
    elif phase == "ctrl":
        phase_ctrl()
    elif phase == "hunt":
        phase_hunt()
    elif phase == "diag":
        phase_diag()
    elif phase == "examine":
        phase_examine()
    elif phase == "use":
        phase_use(int(sys.argv[2], 0))
    elif phase == "door":
        phase_door(int(sys.argv[2], 0), int(sys.argv[3], 0))
    else:
        raise SystemExit("unknown phase " + phase)
