#!/usr/bin/env python3
"""Targeted heal-kit live probe (#42), Dec 15 2026 Lane B.

Runs on xps-1 against the SPIKE only (127.0.0.1:51220) as
bot4 / legalplayer4 - the unassigned rig fixture, never a
tester seat, the DM seat, or playbot2.

Desk finding this probe tests: the (6,9) handler does NOT
discard target_id. At 0x667001 has-target==1 jumps to
0x6675c5, which ReadOBJECTIDServer-s the target and rejoins
at 0x667013 where eax is stored to the target slot
-0xa8(%rbp); has-target==0 stores INVALIDOBJID into the
same slot. UseItem then dispatches on the active property
type: 0x50 (healer kit) -> UseSkill(4=Heal, 0, target,
Vector, area, item, property_index) -> AddHealActions.
So a targeted fire should heal if property_index names the
type-0x50 property and the target oid is the real own oid.

Phases (argv[1]):
  survey - connect, inspect HP via bridge, gui_open
           inventory read, bridge-give 3 healer kits if
           none present, re-read inventory. No fire.
  fire   - connect, inspect HP, find kit in inventory,
           use_item property 0 target=own oid position=
           own feet, wait, inspect HP, re-read inventory
           (kit consumed?), feedback/server texts.
  fire-notargetpos - same but target only, no position
           field on the wire (raw builder).
Evidence JSON under /home/saskia/tapwork/; disconnects
cleanly.
"""
import json
import os
import re
import sqlite3
import struct
import sys
import time

sys.path.insert(0, os.environ.get(
    "NWN_LANEB_SRC", "/home/saskia/nwn-dm-mcp/src"))

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_message, fragment_byte, load_cdkey_token,
    parse_feedback_message)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, _walk_messages)

hydrogen.load()
OUT = "/home/saskia/tapwork"
DB = ("/home/saskia/nwn-spike/database/"
      "rougaroux_spike.sqlite3nwnxee")


class CensusSession(PlayerSession):
    def __init__(self):
        super().__init__()
        self.census = []
        self.kind_counts = {}

    def _handle_data_payload(self, payload):
        now = time.time()
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = \
                self.kind_counts.get(key, 0) + 1
            if key == (0x36, 0x02):
                continue
            self.census.append({
                "at": now, "dir": d, "major": maj,
                "minor": mino,
                "body": payload[off + 7:off + total].hex()})
        super()._handle_data_payload(payload)


def connect():
    cdkey = load_cdkey_token(
        "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4/cdkey.ini")
    with open("/home/saskia/nwn-dm-mcp-runtime/"
              "flood_frames.txt") as f:
        flood = [bytes.fromhex(ln.strip())
                 for ln in f if ln.strip()]
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, "bot4", "ADTMLW9U",
                   "", cdkey, flood, in_world_timeout=45.0,
                   character="legalplayer4")
    print("connect:", st.get("phase"), st.get("state"),
          flush=True)
    return s


def bridge(action, target_tag, param=None, message=None,
           wait=90.0, location=None, actor=""):
    c = sqlite3.connect(DB)
    c.text_factory = lambda b: b.decode("utf-8", "replace")
    cur = c.execute(
        "insert into bridge_action_queue"
        "(actor_tag, action, target_tag, location, message,"
        " param, status) values (?, ?, ?, ?, ?, ?,"
        " 'pending')", (actor, action, target_tag, location,
                        message, param))
    rid = cur.lastrowid
    c.commit()
    t0 = time.time()
    row = None
    while time.time() - t0 < wait:
        row = c.execute(
            "select id, status, result from"
            " bridge_action_queue where id=?",
            (rid,)).fetchone()
        if row and row[1] != "pending":
            break
        time.sleep(2)
    c.close()
    out = {"row": rid, "status": row[1] if row else None,
           "result": row[2] if row else None,
           "waited_s": round(time.time() - t0, 1)}
    print("bridge", action, target_tag, out, flush=True)
    return out


def inventory(s, label):
    s.gui_inventory(open_=False)
    time.sleep(2)
    s.gui_inventory(open_=True)
    time.sleep(6)
    items = []
    snap = s.object_stream_snapshot()
    repo = getattr(s, "repository_items", None)
    by_tag = getattr(s, "repository_items_by_tag", {})
    out = {"label": label, "repository_items": repo,
           "by_tag_keys": list(by_tag.keys())}
    # Flatten every item record we can see.
    seen = []
    if repo:
        seen += repo.get("items") or []
    for tag, rec in by_tag.items():
        items = rec.get("items") or {}
        if isinstance(items, dict):
            items = list(items.values())
        for it in items:
            seen.append(dict(it, repo_tag=tag))
    out["items"] = seen
    print(label, "items", json.dumps(seen, default=str)[:3000],
          flush=True)
    return out


BIC = ("/home/saskia/nwn-spike/servervault/ADTMLW9U/"
       "legalplayer4.bic")


def bic_state():
    try:
        sys.path.insert(0, "/home/saskia/nwn-dm-mcp/tools")
        from gff_dump import GFF
        g = GFF(open(BIC, "rb").read())

        def fields(sidx):
            out = {}
            for fi in g.struct_field_indices(sidx):
                ftype, label_idx, doff = g.fields[fi]
                out[g.labels[label_idx]] = (ftype, doff)
            return out

        def scal(f, name):
            ftype, doff = f[name]
            return g.scalar_value(ftype, doff)

        root = fields(0)
        state = {
            "hp": scal(root, "CurrentHitPoints"),
            "max_hp": scal(root, "MaxHitPoints"),
            "items": []}
        for sidx in g.list_struct_indices(
                root["ItemList"][1]):
            f = fields(sidx)
            item = {
                "base_item": scal(f, "BaseItem"),
                "resref": g.resref_value(
                    f["TemplateResRef"][1]),
                "tag": g.string_value(f["Tag"][1]),
                "stack": scal(f, "StackSize"),
                "props": []}
            if "PropertiesList" in f:
                for pidx in g.list_struct_indices(
                        f["PropertiesList"][1]):
                    pf = fields(pidx)
                    prop = {}
                    for k in ("PropertyName", "Subtype",
                              "CostTable", "CostValue",
                              "Param1", "Param1Value",
                              "ChanceAppear"):
                        if k in pf:
                            prop[k] = scal(pf, k)
                    item["props"].append(prop)
            state["items"].append(item)
        return state
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


def feedback_since(s, t0):
    out = []
    for e in s.census:
        if e["at"] < t0:
            continue
        if (e["major"], e["minor"]) == (18, 0x0B):
            try:
                fb = parse_feedback_message(
                    bytes.fromhex(e["body"]))
            except Exception:
                fb = None
            out.append({"at": round(e["at"] - t0, 2),
                        "feedback": fb,
                        "body": e["body"][:80]})
    return out


def main():
    phase = sys.argv[1] if len(sys.argv) > 1 else "survey"
    log = {"probe": "healkit_targeted", "phase": phase,
           "steps": []}
    s = connect()
    try:
        time.sleep(20)
        own = s._own_object_id()
        pos = s._own_perceived_position()
        name = None
        for nm, resref in s.characters:
            if resref.lower() == "legalplayer4":
                name = nm
        log["own_oid"] = own
        log["own_pos"] = pos
        log["name"] = name
        log["roster"] = s.roster_snapshot()
        print("own", hex(own) if own else None, pos, name,
              flush=True)
        log["bic_before"] = bic_state()
        print("bic_before", log["bic_before"], flush=True)
        log["inspect_before"] = bridge("inspect", "RGX_LANEB_RIG")
        inv = inventory(s, "inv_before")
        log["inv_before"] = inv
        kits = [it for it in inv["items"]
                if it.get("base_item") == 39 or
                (it.get("name") and
                 "healer" in str(it["name"]).lower())]
        log["kits_before"] = kits
        if phase == "survey" and not kits:
            log["give"] = bridge(
                "give", name, param="nw_it_medkit001",
                message="3")
            time.sleep(3)
            inv2 = inventory(s, "inv_after_give")
            log["inv_after_give"] = inv2
            log["kits_after_give"] = [
                it for it in inv2["items"]
                if it.get("base_item") == 39 or
                (it.get("name") and
                 "healer" in str(it["name"]).lower())]
        if phase in ("fire", "fire-notargetpos",
                     "fire-bigkit"):
            if phase == "fire-bigkit":
                before_oids = {it.get("object_id")
                               for it in inv["items"]}
                log["give_bigkit"] = bridge(
                    "give", name, param="nw_it_medkit004",
                    message="3")
                time.sleep(3)
                inv = inventory(s, "inv_after_bigkit")
                log["inv_after_bigkit"] = inv
                kits = [it for it in inv["items"]
                        if it.get("base_item") == 39 and
                        it.get("object_id") not in before_oids]
                log["kits_before"] = kits
            if not kits:
                log["give"] = bridge(
                    "give", name, param="nw_it_medkit001",
                    message="3")
                time.sleep(3)
                inv = inventory(s, "inv_after_give")
                log["inv_after_give"] = inv
                kits = [it for it in inv["items"]
                        if it.get("name") and
                        "healer" in str(it["name"]).lower()]
                log["kits_before"] = kits
            if not kits:
                log["error"] = "no kit in inventory read"
            else:
                kit = kits[0]
                kit_oid = kit.get("wire_oid") or \
                    kit.get("object_id")
                xyz = tuple(pos[0]) if pos else (0.0, 0.0, 0.0)
                t0 = time.time()
                if phase == "fire":
                    sent = s.use_item(
                        kit_oid, 0, None, own, xyz)
                else:
                    body = struct.pack("<I", kit_oid) + \
                        bytes([0]) + struct.pack("<I", own)
                    s._raw_queue.put(build_message(
                        0x06, 0x09,
                        body + bytes([fragment_byte(
                            [False, True, False])])))
                    sent = {"raw": "target-only, no position"}
                log["fire"] = {"kit": kit, "kit_oid": kit_oid,
                               "target_oid": own,
                               "position": xyz, "sent": sent}
                print("FIRED", log["fire"], flush=True)
                time.sleep(15)
                log["feedback"] = feedback_since(s, t0)
                log["server_texts"] = [
                    {"text": e["text"],
                     "age_s": round(time.time()
                                    - e["received_at"], 1)}
                    for e in list(s.server_messages)
                    if e["received_at"] >= t0]
                log["inspect_after"] = bridge("inspect", "RGX_LANEB_RIG")
                inv3 = inventory(s, "inv_after_fire")
                log["inv_after_fire"] = inv3
                log["kits_after"] = [
                    it for it in inv3["items"]
                    if it.get("base_item") == 39 or
                    (it.get("name") and
                     "healer" in str(it["name"]).lower())]

        if phase == "examine-heal":
            log["examine_before"] = s.examine_witnessed(own)
            print("EXAMINE BEFORE", log["examine_before"],
                  flush=True)
            if kits:
                kit_oid = kits[0].get("wire_oid") or                     kits[0].get("object_id")
                xyz = tuple(pos[0]) if pos else (0.0, 0.0, 0.0)
                t0 = time.time()
                sent = s.use_item(kit_oid, 0, None, own, xyz)
                log["fire"] = {"kit_oid": kit_oid,
                               "target_oid": own,
                               "position": xyz, "sent": sent}
                print("FIRED", log["fire"], flush=True)
                time.sleep(8)
                log["feedback"] = feedback_since(s, t0)
                print("feedback", log["feedback"], flush=True)
            log["examine_after"] = s.examine_witnessed(own)
            print("EXAMINE AFTER", log["examine_after"],
                  flush=True)

        if phase == "lockflip":
            log["door_before"] = bridge("inspect",
                                        "EvilStoneDoor")
            log["jump"] = bridge(
                "jump", name,
                location="LilBlynDaurOrbb:17.0:50.0:0.0")
            print("JUMP", log["jump"], flush=True)
            time.sleep(8)
            log["stream_after_jump"] =                 s.object_stream_snapshot()
            print("stream", json.dumps(
                log["stream_after_jump"], default=str)[:2000],
                flush=True)
            door = 0x714A
            t0 = time.time()
            s.unlock_object(door)
            print("UNLOCK sent", hex(door), flush=True)
            time.sleep(10)
            log["unlock_feedback"] = feedback_since(s, t0)
            print("unlock feedback",
                  log["unlock_feedback"], flush=True)
            log["door_after_unlock"] = bridge(
                "inspect", "EvilStoneDoor")
            print("door after unlock",
                  log["door_after_unlock"], flush=True)
        if phase == "heal-other":
            # Damaged frozen wolf staged Dec 15 Lane B:
            # RGX_LANEB_WOLF2 hp 14/15 at (57,35)
            # dmfi_start_area. Healer = rig bot4/Legal4.
            log["area"] = s.current_area
            log["wolf_before"] = bridge(
                "inspect", "RGX_LANEB_WOLF2")
            print("WOLF BEFORE", log["wolf_before"],
                  flush=True)
            # Bring the wolf to the rig instead of driving
            # the rig across the hall (drive stuck at
            # (42,17) on the 13:13 leg): unfreeze, bridge
            # jump with the wolf as actor (no DM avatar
            # needed - ResolveDmActor by tag), refreeze.
            log["stream_pre"] = s.object_stream_snapshot()
            pre_oids = {e["object_id"]
                        for e in log["stream_pre"]}
            rig_xy = tuple(pos[0][:2]) if pos else (38.0, 13.0)
            dest = "dmfi_start_area:%.1f:%.1f:0.0" % (
                rig_xy[0] + 1.5, rig_xy[1])
            log["wolf_dest"] = dest
            log["unfreeze"] = bridge(
                "freeze", "RGX_LANEB_WOLF2", param="0")
            log["wolf_jump"] = bridge(
                "jump", None, location=dest,
                actor="RGX_LANEB_WOLF2")
            print("WOLF JUMP", log["wolf_jump"], flush=True)
            time.sleep(8)
            log["refreeze"] = bridge(
                "freeze", "RGX_LANEB_WOLF2")
            log["wolf_staged"] = bridge(
                "inspect", "RGX_LANEB_WOLF2")
            print("WOLF STAGED", log["wolf_staged"],
                  flush=True)
            time.sleep(3)
            stream = s.object_stream_snapshot()
            log["stream"] = stream
            cands = [e for e in stream
                     if e.get("kind") == "creature"
                     and e.get("object_id") not in (own, None)
                     and e.get("object_id", 0) < 0x7F000000]
            log["candidates"] = cands
            print("CANDS", json.dumps(cands, default=str)
                  [:3000], flush=True)
            wolf = None
            for e in cands:
                ex = s.examine_witnessed(e["object_id"])
                panel = ((ex.get("reply") or {})
                         .get("panel") or {})
                log.setdefault("candidate_examines", []).append(
                    {"oid": e["object_id"],
                     "name": panel.get("name"),
                     "tail": panel.get("tail_fields")})
                print("CAND EXAMINE", e["object_id"],
                      panel.get("name"),
                      panel.get("tail_fields"), flush=True)
                if (panel.get("name") or "").lower() == "wolf":
                    wolf = e["object_id"]
                    log["wolf_examine_before"] = ex
                    break
            if wolf is None:
                fresh = [e for e in cands
                         if e["object_id"] not in pre_oids]
                log["fresh_candidates"] = fresh
                if len(fresh) == 1:
                    wolf = fresh[0]["object_id"]
                    log["wolf_oid_source"] = "stream-diff"
            log["wolf_oid"] = wolf
            if wolf is None:
                log["error"] = "wolf oid not resolved"
            elif not kits:
                log["error"] = "no kit in inventory read"
            else:
                kit = kits[0]
                kit_oid = kit.get("wire_oid") or \
                    kit.get("object_id")
                wpos = None
                for e in cands:
                    if e["object_id"] == wolf:
                        wpos = e.get("position")
                xyz = tuple(wpos) if wpos else (57.0, 35.0, 0.0)
                if len(xyz) == 2:
                    xyz = (xyz[0], xyz[1], 0.0)
                t0 = time.time()
                sent = s.use_item(kit_oid, 0, None, wolf, xyz)
                log["fire"] = {"kit": kit, "kit_oid": kit_oid,
                               "target_oid": wolf,
                               "position": xyz, "sent": sent}
                print("HEAL-OTHER FIRED", log["fire"],
                      flush=True)
                time.sleep(15)
                log["feedback"] = feedback_since(s, t0)
                log["server_texts"] = [
                    {"text": e["text"],
                     "age_s": round(time.time()
                                    - e["received_at"], 1)}
                    for e in list(s.server_messages)
                    if e["received_at"] >= t0]
                print("feedback", log["feedback"], flush=True)
                print("texts", log["server_texts"], flush=True)
                log["wolf_after"] = bridge(
                    "inspect", "RGX_LANEB_WOLF2")
                print("WOLF AFTER", log["wolf_after"],
                      flush=True)
                log["wolf_examine_after"] = \
                    s.examine_witnessed(wolf)
                inv3 = inventory(s, "inv_after_fire")
                log["inv_after_fire"] = inv3
                log["kits_after"] = [
                    it for it in inv3["items"]
                    if it.get("base_item") == 39]

        if phase == "lockflip2":
            log["door_before"] = bridge("inspect",
                                        "EvilStoneDoor")
            log["jump"] = bridge(
                "jump", name,
                location="LilBlynDaurOrbb:17.0:50.0:0.0")
            print("JUMP", log["jump"], flush=True)
            time.sleep(10)
            log["area_after_jump"] = s.current_area
            log["pos_after_jump"] = s._own_perceived_position()
            log["stream_after_jump"] = \
                s.object_stream_snapshot()
            door = 0x714A
            log["door_examine_before"] = \
                s.examine_witnessed(door)
            print("DOOR EXAMINE",
                  log["door_examine_before"], flush=True)
            t0 = time.time()
            log["unlock_witnessed"] = \
                s.unlock_object_witnessed(door, timeout=10.0)
            print("UNLOCK", log["unlock_witnessed"],
                  flush=True)
            time.sleep(12)
            log["unlock_feedback"] = feedback_since(s, t0)
            log["unlock_texts"] = [
                {"text": e["text"],
                 "age_s": round(time.time()
                                - e["received_at"], 1)}
                for e in list(s.server_messages)
                if e["received_at"] >= t0]
            print("unlock feedback",
                  log["unlock_feedback"], flush=True)
            print("unlock texts", log["unlock_texts"],
                  flush=True)
            log["door_after_unlock"] = bridge(
                "inspect", "EvilStoneDoor")
            print("door after unlock",
                  log["door_after_unlock"], flush=True)
            if "locked=0" in str(
                    log["door_after_unlock"].get("result")):
                # Flip back: lock, witness, leave as found.
                t1 = time.time()
                log["lock_witnessed"] = \
                    s.lock_object_witnessed(door, timeout=10.0)
                print("LOCK", log["lock_witnessed"],
                      flush=True)
                time.sleep(12)
                log["lock_feedback"] = feedback_since(s, t1)
                log["lock_texts"] = [
                    {"text": e["text"],
                     "age_s": round(time.time()
                                    - e["received_at"], 1)}
                    for e in list(s.server_messages)
                    if e["received_at"] >= t1]
                print("lock feedback", log["lock_feedback"],
                      flush=True)
                log["door_after_lock"] = bridge(
                    "inspect", "EvilStoneDoor")
                print("door after lock",
                      log["door_after_lock"], flush=True)

        if phase == "lockflip-hall":
            # Hall EvilStoneDoor nth=3 at (75,80),
            # locked=0 open=1 (bridge row 841). Rig drives
            # there, closes, locks, unlocks, reopens -
            # inspect witness at each flip, feedback pinned.
            log["door_before"] = bridge(
                "inspect", "EvilStoneDoor", param="3")
            print("DOOR BEFORE", log["door_before"],
                  flush=True)
            # Rig enters dead/dying (hp -7/-3, respawn
            # lands in thegatesofhades): chat-keyword back
            # to the hall, then hold a window for an
            # external DM heal (dm_heal on seat 8795),
            # then self-heal with a kit.
            log["examine_self_before"] = \
                s.examine_witnessed(own)
            try:
                log["respawn"] = s.respawn()
            except Exception as e:
                log["respawn_error"] = "%s: %s" % (
                    type(e).__name__, e)
            print("RESPAWN", log.get("respawn"),
                  log.get("respawn_error"), flush=True)
            time.sleep(15)
            s.say("!saskiahall")
            print("SAID hall keyword", flush=True)
            time.sleep(20)
            log["area_after_keyword"] = s.current_area
            log["pos_after_keyword"] = \
                s._own_perceived_position()
            print("READY_FOR_DM_HEAL own=%s area=%s pos=%s"
                  % (hex(own) if own else None,
                     log["area_after_keyword"],
                     log["pos_after_keyword"]), flush=True)
            if (log["area_after_keyword"] or {}).get(
                    "resref") != "dmfi_start_area":
                time.sleep(90)
                s.say("!saskiahall")
                print("SAID hall keyword again", flush=True)
                time.sleep(20)
                log["area_after_keyword2"] = s.current_area
                log["pos_after_keyword2"] = \
                    s._own_perceived_position()
                print("AREA2", log["area_after_keyword2"],
                      log["pos_after_keyword2"], flush=True)
            log["pos_after_respawn"] = \
                s._own_perceived_position()
            log["area_after_respawn"] = s.current_area
            print("POS AFTER RESPAWN",
                  log["pos_after_respawn"],
                  log["area_after_respawn"], flush=True)
            if kits:
                kit_oid = kits[0].get("wire_oid") or \
                    kits[0].get("object_id")
                p = s._own_perceived_position()
                xyz = tuple(p[0]) if p else (0.0, 0.0, 0.0)
                t0 = time.time()
                log["self_heal"] = s.use_item(
                    kit_oid, 0, None, own, xyz)
                time.sleep(10)
                log["self_heal_feedback"] = \
                    feedback_since(s, t0)
                print("SELF HEAL", log["self_heal"],
                      log["self_heal_feedback"], flush=True)
            log["examine_self_after"] = \
                s.examine_witnessed(own)
            area_resref = (s.current_area or {}).get(
                "resref")
            if area_resref == "thegatesofhades":
                door_tag, door_nth = "FenceDoor", "0"
                dests = ((74.0, 60.0), (74.0, 40.0),
                         (74.0, 20.0), (74.0, 13.5))
            else:
                door_tag, door_nth = "EvilStoneDoor", "3"
                dests = ((54.0, 34.0), (65.0, 55.0),
                         (72.0, 72.0), (73.5, 78.0))
            log["flip_target"] = {"tag": door_tag,
                                  "nth": door_nth,
                                  "area": area_resref}
            log["flip_door_before"] = bridge(
                "inspect", door_tag, param=door_nth)
            print("FLIP TARGET", log["flip_target"],
                  log["flip_door_before"], flush=True)
            for dest in dests:
                try:
                    res = s.drive_to(dest[0], dest[1],
                                     timeout=60.0)
                except Exception as e:
                    res = {"error": "%s: %s" % (
                        type(e).__name__, e)}
                log.setdefault("drives", []).append(
                    {"dest": dest, "result": res})
                print("DRIVE", dest, res, flush=True)
                time.sleep(2)
            log["pos_at_door"] = s._own_perceived_position()
            stream = s.object_stream_snapshot()
            log["stream_at_door"] = stream
            print("STREAM", json.dumps(stream, default=str)
                  [:3000], flush=True)
            cands = [e for e in stream
                     if e.get("kind") == "door"
                     and e.get("object_id", 0) < 0x7F000000]
            log["door_candidates"] = cands
            door = None
            for e in cands:
                ex = s.examine_witnessed(e["object_id"])
                panel = ((ex.get("reply") or {})
                         .get("panel") or {})
                strings = ((ex.get("reply") or {})
                           .get("strings") or [])
                log.setdefault("candidate_examines",
                               []).append(
                    {"oid": e["object_id"],
                     "kind": e.get("kind"),
                     "name": panel.get("name"),
                     "strings": strings[:3]})
                print("CAND", e["object_id"], e.get("kind"),
                      panel.get("name"), strings[:2],
                      flush=True)
                if door is None:
                    door = e["object_id"]
            log["door_oid"] = door
            if door is not None:
                def flip(label, fn):
                    t0 = time.time()
                    try:
                        res = fn()
                    except Exception as e:
                        res = {"error": "%s: %s" % (
                            type(e).__name__, e)}
                    time.sleep(12)
                    out = {"witnessed": res,
                           "feedback": feedback_since(s, t0),
                           "texts": [
                               {"text": e["text"],
                                "age_s": round(
                                    time.time()
                                    - e["received_at"], 1)}
                               for e in list(
                                   s.server_messages)
                               if e["received_at"] >= t0],
                           "inspect": bridge(
                               "inspect", door_tag,
                               param=door_nth)}
                    log[label] = out
                    print(label.upper(), out, flush=True)
                    return out

                if door_tag == "FenceDoor":
                    # Locked+closed as found: unlock, then
                    # lock back - leave as found.
                    flip("unlock", lambda:
                         s.unlock_object_witnessed(
                             door, timeout=10.0))
                    flip("lock", lambda:
                         s.lock_object_witnessed(
                             door, timeout=10.0))
                else:
                    # Close, lock, unlock, reopen: leave
                    # the hall door as found (open,
                    # unlocked).
                    flip("close", lambda:
                         s.use_object_witnessed(
                             door, timeout=10.0))
                    flip("lock", lambda:
                         s.lock_object_witnessed(
                             door, timeout=10.0))
                    flip("unlock", lambda:
                         s.unlock_object_witnessed(
                             door, timeout=10.0))
                    flip("reopen", lambda:
                         s.use_object_witnessed(
                             door, timeout=10.0))

        if phase == "door-oid-sweep":
            # FenceDoor oid hunt: examine sweep around the
            # Gates authored id range (area 21738,
            # creatures 21841-21850). Door examine replies
            # carry kind door / name Door.
            lo = int(sys.argv[2]) if len(sys.argv) > 2 else 21600
            hi = int(sys.argv[3]) if len(sys.argv) > 3 else 22000
            hits = []
            for oid in range(lo, hi):
                ex = s.examine_witnessed(oid, timeout=0.35)
                if ex.get("replied"):
                    reply = ex.get("reply") or {}
                    panel = reply.get("panel") or {}
                    hit = {"oid": oid,
                           "kind": reply.get("kind"),
                           "name": panel.get("name"),
                           "strings": (reply.get("strings")
                                       or [])[:2]}
                    hits.append(hit)
                    print("HIT", hit, flush=True)
            log["sweep"] = {"lo": lo, "hi": hi, "hits": hits}
            print("SWEEP DONE", len(hits), flush=True)
            doors = [h for h in hits
                     if h.get("kind") == "door"]
            log["door_hits"] = doors
            if doors:
                door = doors[0]["oid"]
                log["door_before"] = bridge(
                    "inspect", "FenceDoor", param="0")
                for dest in ((74.0, 60.0), (74.0, 40.0),
                             (74.0, 20.0), (74.0, 13.5)):
                    try:
                        res = s.drive_to(dest[0], dest[1],
                                         timeout=60.0)
                    except Exception as e:
                        res = {"error": "%s: %s" % (
                            type(e).__name__, e)}
                    log.setdefault("drives", []).append(
                        {"dest": dest, "result": res})
                    print("DRIVE", dest, res, flush=True)
                    time.sleep(2)

                def flip(label, fn):
                    t0 = time.time()
                    try:
                        res = fn()
                    except Exception as e:
                        res = {"error": "%s: %s" % (
                            type(e).__name__, e)}
                    time.sleep(12)
                    out = {"witnessed": res,
                           "feedback": feedback_since(s, t0),
                           "texts": [
                               {"text": e["text"],
                                "age_s": round(
                                    time.time()
                                    - e["received_at"], 1)}
                               for e in list(
                                   s.server_messages)
                               if e["received_at"] >= t0],
                           "inspect": bridge(
                               "inspect", "FenceDoor",
                               param="0")}
                    log[label] = out
                    print(label.upper(), out, flush=True)

                flip("unlock", lambda:
                     s.unlock_object_witnessed(door,
                                               timeout=10.0))
                flip("lock", lambda:
                     s.lock_object_witnessed(door,
                                             timeout=10.0))

        if phase == "door-flip-raw":
            # Deployed driver has no lock/unlock methods
            # or builders: raw (6,0x0C)/(6,0x0E) frames,
            # OBJECTID + trailing zero (repo protocol
            # build_input_unlock_object shape). Try each
            # door oid from the sweep until FenceDoor
            # inspect flips, then lock it back.
            def raw_lockverb(minor, oid):
                s._raw_queue.put(build_message(
                    0x06, minor,
                    struct.pack("<I", oid & 0xFFFFFFFF)
                    + b"\x00"))
                return {"minor": minor, "oid": oid}

            log["door_before"] = bridge(
                "inspect", "FenceDoor", param="0")
            print("DOOR BEFORE", log["door_before"],
                  flush=True)
            flipped = None
            for oid in (21739, 21740, 21870, 21693,
                        21695, 21697, 21698):
                t0 = time.time()
                sent = raw_lockverb(0x0C, oid)
                time.sleep(10)
                out = {"sent": sent,
                       "feedback": feedback_since(s, t0),
                       "texts": [
                           {"text": e["text"],
                            "age_s": round(
                                time.time()
                                - e["received_at"], 1)}
                           for e in list(s.server_messages)
                           if e["received_at"] >= t0],
                       "inspect": bridge(
                           "inspect", "FenceDoor",
                           param="0")}
                log.setdefault("unlock_attempts",
                               []).append(out)
                print("UNLOCK TRY", oid, out, flush=True)
                if "locked=0" in str(
                        out["inspect"].get("result")):
                    flipped = oid
                    break
            log["flipped_oid"] = flipped
            if flipped is not None:
                t0 = time.time()
                sent = raw_lockverb(0x0E, flipped)
                time.sleep(10)
                log["lock_back"] = {
                    "sent": sent,
                    "feedback": feedback_since(s, t0),
                    "texts": [
                        {"text": e["text"],
                         "age_s": round(
                             time.time() - e["received_at"],
                             1)}
                        for e in list(s.server_messages)
                        if e["received_at"] >= t0],
                    "inspect": bridge(
                        "inspect", "FenceDoor", param="0")}
                print("LOCK BACK", log["lock_back"],
                      flush=True)

        if phase == "door-flip-retry":
            # FenceDoor oid 21740 pinned by feedback 15
            # on the raw unlock (door-flip-raw leg);
            # Legal4 Open Lock +1 vs unknown DC - retry
            # until the check passes, then lock back.
            def raw_lockverb(minor, oid):
                s._raw_queue.put(build_message(
                    0x06, minor,
                    struct.pack("<I", oid & 0xFFFFFFFF)
                    + b"\x00"))
                return {"minor": minor, "oid": oid}

            door = 21740
            log["door_before"] = bridge(
                "inspect", "FenceDoor", param="0")
            print("DOOR BEFORE", log["door_before"],
                  flush=True)
            flipped = False
            for attempt in range(1, 31):
                t0 = time.time()
                raw_lockverb(0x0C, door)
                time.sleep(7)
                fb = feedback_since(s, t0)
                out = {"attempt": attempt, "feedback": fb}
                if attempt % 5 == 0 or attempt == 1:
                    out["inspect"] = bridge(
                        "inspect", "FenceDoor", param="0")
                    if "locked=0" in str(
                            out["inspect"].get("result")):
                        flipped = True
                log.setdefault("attempts", []).append(out)
                print("TRY", attempt, fb,
                      out.get("inspect"), flush=True)
                if flipped:
                    break
            if not flipped:
                log["door_after_tries"] = bridge(
                    "inspect", "FenceDoor", param="0")
                flipped = "locked=0" in str(
                    log["door_after_tries"].get("result"))
            log["flipped"] = flipped
            if flipped:
                t0 = time.time()
                raw_lockverb(0x0E, door)
                time.sleep(10)
                log["lock_back"] = {
                    "feedback": feedback_since(s, t0),
                    "inspect": bridge(
                        "inspect", "FenceDoor", param="0")}
                print("LOCK BACK", log["lock_back"],
                      flush=True)

        if phase == "damage-heal":
            log["stream_before"] = s.object_stream_snapshot()
            log["spawn"] = bridge(
                "spawn", "RGX_LANEB_WOLF6", param="nw_wolf",
                location="dmfi_start_area:36.8:21.9:0.0")
            time.sleep(5)
            log["inspect_wolf"] = bridge(
                "inspect", "RGX_LANEB_WOLF6")
            stream = s.object_stream_snapshot()
            log["stream_after_spawn"] = stream
            print("stream", json.dumps(stream,
                                       default=str)[:3000],
                  flush=True)
            # Wolf oid: newest creature entry that is not us.
            cands = [e for e in stream
                     if e.get("kind") == "creature"
                     and e.get("object_id") not in (own, None)
                     and e.get("object_id", 0) < 0x7F000000]
            cands.sort(key=lambda e: e.get("age_s", 999))
            log["wolf_candidates"] = cands
            if cands:
                wolf = cands[0]["object_id"]
                t0 = time.time()
                s.attack(wolf)
                print("ATTACK wolf", hex(wolf), flush=True)
                log["combat_poll_texts"] = []
                for _ in range(20):
                    time.sleep(3)
                    texts = [e["text"] for e in
                             list(s.server_messages)]
                    log["combat_poll_texts"].append(texts)
                    if any("damage" in x.lower()
                           or "hits legal4" in x.lower()
                           for x in texts):
                        break
                log["combat_feedback"] = feedback_since(s, t0)
                log["combat_texts"] = [
                    {"text": e["text"],
                     "age_s": round(time.time()
                                    - e["received_at"], 1)}
                    for e in list(s.server_messages)
                    if e["received_at"] >= t0]
                log["inspect_wolf_after"] = bridge(
                    "inspect", "RGX_LANEB_WOLF6")
                print("combat feedback",
                      log["combat_feedback"], flush=True)
                print("combat texts", log["combat_texts"],
                      flush=True)
                # Now the targeted heal-kit fire.
                inv = inventory(s, "inv_before_heal")
                kits = [it for it in inv["items"]
                        if it.get("base_item") == 39]
                log["kits_before_heal"] = kits
                if kits:
                    kit_oid = kits[0].get("wire_oid") or \
                        kits[0].get("object_id")
                    xyz = tuple(pos[0]) if pos else \
                        (0.0, 0.0, 0.0)
                    t1 = time.time()
                    sent = s.use_item(kit_oid, 0, None, own,
                                      xyz)
                    log["heal_fire"] = {
                        "kit_oid": kit_oid, "target_oid": own,
                        "position": xyz, "sent": sent}
                    print("HEAL FIRED", log["heal_fire"],
                          flush=True)
                    time.sleep(6)
                    log["heal_feedback"] = feedback_since(
                        s, t1)
                    log["heal_texts"] = [
                        {"text": e["text"],
                         "age_s": round(
                             time.time() - e["received_at"], 1)}
                        for e in list(s.server_messages)
                        if e["received_at"] >= t1]
                    print("heal feedback",
                          log["heal_feedback"], flush=True)
                    print("heal texts", log["heal_texts"],
                          flush=True)
        log["kind_counts"] = {
            "%d,%d" % k: v for k, v in s.kind_counts.items()}
    finally:
        try:
            s.disconnect()
        except Exception as e:
            log["disconnect_error"] = str(e)
        time.sleep(45)
        log["bic_after"] = bic_state()
        print("bic_after", log["bic_after"], flush=True)
        os.makedirs(OUT, exist_ok=True)
        path = os.path.join(
            OUT, "healkit_%s_%d.json" % (phase, int(time.time())))
        with open(path, "w") as f:
            json.dump(log, f, indent=1, default=str)
        print("evidence", path, flush=True)


if __name__ == "__main__":
    main()
