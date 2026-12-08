#!/usr/bin/env python3
"""Walk-caveat census (INTERACT.md pass 25): hunt for a PRODUCING FLOW
for the pass-23 walk caveat -- a B > 8 message mid-frame-payload --
anywhere in the tapwork witness corpus on xps-1.

Leg A: per-frame message lists (celie_walk_caveat_0735.json).
Leg B: frame_kinds ordered kind-tuples with counts (interact_*.json).
Leg C: raw game payloads, ftype == 10 only (lane2d_frames.json),
    walked by the declared rule (_walk_messages) and by the physical
    rule ((20,2) root/hub: physical span = declared + 1; every other
    known sender: physical == declared).
Lane2c note: examine_lane2c.json records per-datagram (plen) vs
    first-frame (lenfield) lengths; plen > lenfield means the datagram
    batched several FRAMES (see _buffer_frame_ids in session.py --
    frames are walked separately, so this is NOT a mid-frame message).

Run on xps-1: python3 rig/census_walk_caveat.py (cwd = repo root on
xps-1, or adjust TAP). Exit 0 with a verdict line; the verdict is
also printed for the record.
"""
import ast
import glob
import json
import os
import sys
from collections import Counter

TAP = os.environ.get("TAPWORK", "/home/saskia/tapwork")


def contains_pair(tup, a, b):
    return any(tup[i] == a and tup[i + 1] == b for i in range(len(tup) - 1))


def walk_declared(payload):
    pos, n = 0, len(payload)
    out = []
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        out.append((pos, payload[pos], payload[pos + 1], payload[pos + 2],
                    1 + mlen))
        pos += 1 + mlen
    return out, pos


def frag_bytes(major, minor, body):
    # (20,2): B = 5 + n_replies, n from the DWORD at body offset 12.
    if (major, minor) == (20, 2) and len(body) >= 16:
        n = int.from_bytes(body[12:16], "little")
        return (5 + n + 7) // 8
    return 1


def walk_physical(payload):
    pos, n = 0, len(payload)
    out = []
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        body = payload[pos + 7:pos + 1 + mlen]
        fb = frag_bytes(payload[pos + 1], payload[pos + 2], body)
        span = 1 + mlen + (fb - 1)
        out.append((pos, payload[pos], payload[pos + 1], payload[pos + 2],
                    span))
        pos += span
    return out, pos


def leg_a():
    """Per-frame message lists in the walk-caveat witness."""
    d = json.load(open(os.path.join(TAP, "celie_walk_caveat_0735.json")))
    unique = d["all_frames"]
    refs = []

    def collect(node):
        if isinstance(node, dict):
            if isinstance(node.get("messages"), list) and node["messages"] \
                    and all(isinstance(m, list) for m in node["messages"]):
                refs.append(node)
            for v in node.values():
                collect(v)
        elif isinstance(node, list):
            for v in node:
                collect(v)

    collect(d)
    n_20_2 = n_mid = n_div = n_phys = 0
    for fr in refs:
        msgs = fr["messages"]
        for i, m in enumerate(msgs):
            if contains_pair(m, 20, 2):
                n_20_2 += 1
                if i < len(msgs) - 1:
                    n_mid += 1
        if fr.get("diverges") is True:
            n_div += 1
        if fr.get("physical_messages") != msgs:
            n_phys += 1
    return {"unique_frames": len(unique),
            "references": len(refs),
            "multi_message_frames": sum(
                1 for fr in refs if len(fr["messages"]) > 1),
            "n_20_2_refs": n_20_2, "n_20_2_mid": n_mid,
            "diverges": n_div, "physical_differs": n_phys}


def leg_b():
    """frame_kinds ordered kind-tuples with counts."""
    frames = multi = mid = 0
    shapes = Counter()
    for f in sorted(glob.glob(os.path.join(TAP, "*.json"))):
        try:
            data = json.load(open(f))
        except Exception:
            continue
        fk = data.get("frame_kinds") if isinstance(data, dict) else None
        if not isinstance(fk, dict):
            continue
        for shape, count in fk.items():
            try:
                tup = ast.literal_eval(shape.split(" ", 1)[1])
            except Exception:
                continue
            frames += count
            shapes[tup] += count
            if len(tup) > 1:
                multi += count
            for i, k in enumerate(tup):
                if k == (20, 2) and i < len(tup) - 1:
                    mid += count
    return {"frames": frames, "multi": multi, "mid_20_2": mid,
            "shapes": len(shapes)}


def leg_c():
    """Raw ftype-10 game payloads, walked declared vs physical."""
    d = json.load(open(os.path.join(TAP, "lane2d_frames.json")))
    n = multi = n202 = mid = div = unw = 0
    kinds = Counter()
    for i, e in enumerate(d):
        if e[1] != 10 or not e[3]:
            continue
        payload = bytes.fromhex(e[3])
        n += 1
        msgs, end = walk_declared(payload)
        pmsgs, pend = walk_physical(payload)
        ks = [(m[2], m[3]) for m in msgs]
        for k in ks:
            kinds[k] += 1
        if len(msgs) > 1:
            multi += 1
        for j, k in enumerate(ks):
            if k == (20, 2):
                n202 += 1
                if j < len(ks) - 1:
                    mid += 1
        if [m[:4] for m in msgs] != [m[:4] for m in pmsgs] or end != pend:
            div += 1
        if end != len(payload):
            unw += 1
    return {"payloads": n, "multi": multi, "n_20_2": n202, "mid": mid,
            "diverge": div, "unwalked": unw, "kinds": dict(kinds)}


def lane2c_note():
    """Multi-frame datagrams in examine_lane2c.json (lengths only)."""
    d = json.load(open(os.path.join(TAP, "examine_lane2c.json")))["frames"]
    batched = [(x["fid"], x["lenfield"], x["plen"]) for x in d
               if x.get("ftype") == 10 and x.get("plen") != x.get("lenfield")]
    return batched


def main():
    a = leg_a()
    b = leg_b()
    c = leg_c()
    batched = lane2c_note()
    print("LEG A (walk-caveat message lists):", a)
    print("LEG B (frame_kinds tuples):", b)
    print("LEG C (raw ftype-10 payloads):", c)
    print("LANE2C multi-frame datagrams (fid, lenfield, plen):", batched)
    producing = (a["multi_message_frames"] or a["n_20_2_mid"]
                 or b["multi"] or b["mid_20_2"] or c["multi"] or c["mid"])
    if producing:
        print("VERDICT: PRODUCING FLOW FOUND -- see counts above")
        return 1
    print("VERDICT: no producing flow in the corpus -- the physical-span "
          "fix stays parked; the lane2c datagrams batch FRAMES (walked "
          "separately), not messages mid-frame")
    return 0


if __name__ == "__main__":
    sys.exit(main())
