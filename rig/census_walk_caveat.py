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

Verdict binding (#451): PRODUCING means a (20,2) with overhang > 0
(B > 8) sitting mid-frame, or a declared/physical walk divergence --
an ordinary multi-message frame is a candidate, not a producing
flow. An empty, skipped, malformed or truncated corpus is
INCONCLUSIVE, never proof of absence.

Run on xps-1: python3 rig/census_walk_caveat.py (cwd = repo root on
xps-1, or adjust TAPWORK). Exit 0 = no producing flow in a complete
corpus, 1 = producing flow found, 2 = inconclusive.
"""
import ast
import glob
import json
import os
import sys
from collections import Counter

TAP = os.environ.get("TAPWORK", "/home/saskia/tapwork")


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def is_20_2_row(m):
    """Message row is [offset, dir, major, minor, total]; match
    major/minor at their fixed indices with type checks (#451)."""
    return (isinstance(m, list) and len(m) >= 5
            and _is_int(m[2]) and _is_int(m[3])
            and m[2] == 20 and m[3] == 2)


def walk_declared(payload):
    """Returns (messages, end, truncated_reason_or_None)."""
    pos, n = 0, len(payload)
    out = []
    truncated = None
    while pos < n:
        if pos + 7 > n:
            truncated = "trailing %d byte(s) short of a header" % (n - pos)
            break
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6:
            truncated = "mlen %d < 6 at %d" % (mlen, pos)
            break
        if pos + 1 + mlen > n:
            truncated = "declared span overruns payload at %d" % pos
            break
        out.append((pos, payload[pos], payload[pos + 1], payload[pos + 2],
                    1 + mlen))
        pos += 1 + mlen
    return out, pos, truncated


def frag_bytes(major, minor, body):
    # (20,2): B = 5 + n_replies, n from the DWORD at body offset 12.
    if (major, minor) == (20, 2) and len(body) >= 16:
        n = int.from_bytes(body[12:16], "little")
        return (5 + n + 7) // 8
    return 1


def walk_physical(payload):
    """Returns (messages, end, truncated_reason_or_None). The
    physical span is bounds-checked: stepping past the payload end
    is a named truncation, not a silently appended message."""
    pos, n = 0, len(payload)
    out = []
    truncated = None
    while pos < n:
        if pos + 7 > n:
            truncated = "trailing %d byte(s) short of a header" % (n - pos)
            break
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6:
            truncated = "mlen %d < 6 at %d" % (mlen, pos)
            break
        if pos + 1 + mlen > n:
            truncated = "declared span overruns payload at %d" % pos
            break
        body = payload[pos + 7:pos + 1 + mlen]
        fb = frag_bytes(payload[pos + 1], payload[pos + 2], body)
        span = 1 + mlen + (fb - 1)
        if pos + span > n:
            truncated = ("physical span overruns payload at %d "
                         "(overhang %d)" % (pos, fb - 1))
            break
        out.append((pos, payload[pos], payload[pos + 1], payload[pos + 2],
                    span))
        pos += span
    return out, pos, truncated


def leg_a(tap=TAP):
    """Per-frame message lists in the walk-caveat witness. Frames
    recorded under several keys are counted once (dedupe by content);
    references is reported but never the denominator."""
    with open(os.path.join(tap, "celie_walk_caveat_0735.json")) as f:
        d = json.load(f)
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
    seen = {}
    for fr in refs:
        key = json.dumps([fr.get("messages"),
                          fr.get("physical_messages"),
                          fr.get("diverges")], sort_keys=True,
                         default=repr)
        seen.setdefault(key, fr)
    frames = list(seen.values())
    n_20_2 = n_mid = n_mid_overhang = n_div = n_phys = malformed = 0
    for fr in frames:
        msgs = fr["messages"]
        phys = fr.get("physical_messages")
        phys_ok = (isinstance(phys, list)
                   and all(isinstance(m, list) for m in phys))
        if phys is not None and not phys_ok:
            malformed += 1
        for i, m in enumerate(msgs):
            if is_20_2_row(m):
                n_20_2 += 1
                if i < len(msgs) - 1:
                    n_mid += 1
                    # Overhang is visible only where the physical
                    # re-walk recorded a longer span for this row.
                    if phys_ok and i < len(phys) \
                            and len(phys[i]) >= 5 and len(m) >= 5 \
                            and _is_int(phys[i][4]) and _is_int(m[4]) \
                            and phys[i][4] > m[4]:
                        n_mid_overhang += 1
        if fr.get("diverges") is True:
            n_div += 1
        if phys_ok and phys != msgs:
            n_phys += 1
    return {"unique_frames": len(unique),
            "references": len(refs),
            "counted_frames": len(frames),
            "multi_message_frames": sum(
                1 for fr in frames if len(fr["messages"]) > 1),
            "n_20_2": n_20_2, "n_20_2_mid": n_mid,
            "n_20_2_mid_overhang": n_mid_overhang,
            "diverges": n_div, "physical_differs": n_phys,
            "malformed": malformed,
            "producing": n_mid_overhang + n_div}


def leg_b(tap=TAP):
    """frame_kinds ordered kind-tuples with counts. Skips are
    counted and named; a mid-frame (20,2) here carries no B/overhang
    evidence, so it is a candidate, not a producing flow."""
    frames = multi = mid = 0
    unreadable = unparseable = bad_count = no_frame_kinds = 0
    files = sorted(glob.glob(os.path.join(tap, "*.json")))
    shapes = Counter()
    for f in files:
        try:
            with open(f) as fh:
                data = json.load(fh)
        except Exception:
            unreadable += 1
            continue
        fk = data.get("frame_kinds") if isinstance(data, dict) else None
        if not isinstance(fk, dict):
            no_frame_kinds += 1
            continue
        for shape, count in fk.items():
            if not _is_int(count) or count < 0:
                bad_count += 1
                continue
            try:
                tup = ast.literal_eval(shape.split(" ", 1)[1])
            except Exception:
                unparseable += 1
                continue
            if not isinstance(tup, tuple) or not all(
                    isinstance(k, tuple) and len(k) == 2
                    and _is_int(k[0]) and _is_int(k[1]) for k in tup):
                unparseable += 1
                continue
            frames += count
            shapes[tup] += count
            if len(tup) > 1:
                multi += count
            for i, k in enumerate(tup):
                if k == (20, 2) and i < len(tup) - 1:
                    mid += count
    return {"files": len(files), "frames": frames, "multi": multi,
            "mid_20_2_candidates": mid, "shapes": len(shapes),
            "unreadable_files": unreadable,
            "unparseable_shapes": unparseable,
            "bad_counts": bad_count,
            "files_without_frame_kinds": no_frame_kinds,
            "producing": 0}


def leg_c(tap=TAP):
    """Raw ftype-10 game payloads, walked declared vs physical."""
    with open(os.path.join(tap, "lane2d_frames.json")) as f:
        d = json.load(f)
    n = multi = n202 = mid = mid_overhang = div = unw = malformed = 0
    truncated = 0
    kinds = Counter()
    for e in d:
        if not isinstance(e, (list, tuple)) or len(e) < 4:
            malformed += 1
            continue
        if e[1] != 10 or not e[3]:
            continue
        try:
            payload = bytes.fromhex(e[3])
        except (ValueError, TypeError):
            malformed += 1
            continue
        n += 1
        msgs, end, trunc = walk_declared(payload)
        pmsgs, pend, ptrunc = walk_physical(payload)
        if trunc or ptrunc:
            truncated += 1
        ks = [(m[2], m[3]) for m in msgs]
        for k in ks:
            kinds[k] += 1
        if len(msgs) > 1:
            multi += 1
        for j, m in enumerate(msgs):
            if (m[2], m[3]) == (20, 2):
                n202 += 1
                if j < len(msgs) - 1:
                    mid += 1
                    body = payload[m[0] + 7:m[0] + m[4]]
                    if frag_bytes(20, 2, body) > 1:
                        mid_overhang += 1
        # Divergence over the full (offset, dir, major, minor, span)
        # tuples plus consumed end -- same kinds at shifted offsets
        # is divergence, not agreement.
        if msgs != pmsgs or end != pend:
            div += 1
        if end != len(payload):
            unw += 1
    return {"payloads": n, "multi": multi, "n_20_2": n202, "mid": mid,
            "mid_overhang": mid_overhang,
            "diverge": div, "unwalked": unw, "truncated": truncated,
            "malformed": malformed, "kinds": dict(kinds),
            "producing": mid_overhang + div}


def lane2c_note(tap=TAP):
    """Multi-frame datagrams in examine_lane2c.json (lengths only)."""
    with open(os.path.join(tap, "examine_lane2c.json")) as f:
        d = json.load(f)["frames"]
    batched = [(x["fid"], x["lenfield"], x["plen"]) for x in d
               if x.get("ftype") == 10 and x.get("plen") != x.get("lenfield")]
    return batched


def verdict(a, b, c, errors):
    """(exit_code, line). Producing requires overhang/divergence
    evidence; empty/skipped/malformed/truncated evidence is
    inconclusive, never absence."""
    producing = a["producing"] + b["producing"] + c["producing"]
    if producing:
        return 1, ("VERDICT: PRODUCING FLOW FOUND -- mid-frame (20,2) "
                   "with overhang > 0 or walk divergence; see counts "
                   "above")
    gaps = []
    if errors:
        gaps.append("leg errors: %s" % (errors,))
    if a["counted_frames"] == 0:
        gaps.append("leg A corpus empty")
    if b["frames"] == 0:
        gaps.append("leg B corpus empty")
    if c["payloads"] == 0:
        gaps.append("leg C corpus empty")
    if a["malformed"] or c["malformed"]:
        gaps.append("malformed records skipped (A=%d C=%d)"
                    % (a["malformed"], c["malformed"]))
    if b["unreadable_files"] or b["unparseable_shapes"] or b["bad_counts"]:
        gaps.append("leg B skipped evidence (unreadable=%d "
                    "unparseable=%d bad_counts=%d)"
                    % (b["unreadable_files"], b["unparseable_shapes"],
                       b["bad_counts"]))
    if c["unwalked"] or c["truncated"]:
        gaps.append("leg C walks incomplete (unwalked=%d truncated=%d)"
                    % (c["unwalked"], c["truncated"]))
    if gaps:
        return 2, ("VERDICT: INCONCLUSIVE -- " + "; ".join(gaps)
                   + "; absence is not proven")
    return 0, ("VERDICT: no producing flow in the corpus -- the "
               "physical-span fix stays parked; the lane2c datagrams "
               "batch FRAMES (walked separately), not messages "
               "mid-frame")


def main():
    print("TAPWORK inventory:", TAP,
          sorted(os.path.basename(p)
                 for p in glob.glob(os.path.join(TAP, "*.json"))))
    legs = {}
    errors = {}
    for name, fn in (("a", leg_a), ("b", leg_b), ("c", leg_c)):
        try:
            legs[name] = fn()
        except Exception as e:
            errors[name] = "%s: %s" % (type(e).__name__, e)
            legs[name] = {"counted_frames": 0, "frames": 0, "payloads": 0,
                          "malformed": 0, "unreadable_files": 0,
                          "unparseable_shapes": 0, "bad_counts": 0,
                          "unwalked": 0, "truncated": 0, "producing": 0}
    try:
        batched = lane2c_note()
    except Exception as e:
        errors["lane2c"] = "%s: %s" % (type(e).__name__, e)
        batched = []
    print("LEG A (walk-caveat message lists):", legs["a"])
    print("LEG B (frame_kinds tuples):", legs["b"])
    print("LEG C (raw ftype-10 payloads):", legs["c"])
    print("LANE2C multi-frame datagrams (fid, lenfield, plen):", batched)
    code, line = verdict(legs["a"], legs["b"], legs["c"], errors)
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
