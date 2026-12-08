#!/usr/bin/env python3
"""Pairing census for the pass-26 anomalies (INTERACT.md pass 27).

The pass-26 anomalies are rare in the lane2d capture (1x each), but
verify2f.json -- a second full-body capture of the same examine flow --
holds 9x (2,12) and 9x (18,3). This script counts, for each anomaly kind,
what frame precedes it in the same datagram, across both captures, so the
pairing is a census and not a single sighting.

Reads ~/tapwork/examine_lane2d.json and ~/tapwork/verify2f.json.
Run on xps-1: python3 rig/anomaly_pairing.py
"""
import json
import os
from collections import Counter

TAP = os.environ.get("TAPWORK", "/home/saskia/tapwork")
TARGETS = {(80, 2, 5), (80, 2, 12), (80, 18, 3)}


def split_frames(buf):
    """Mirror _buffer_frame_ids + payload slices from session.py."""
    frames = []
    pos, n = 0, len(buf)
    while pos + 12 <= n and buf[0] == 0x4D:
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0:
            plen = n - (pos + 12)
        else:
            plen = lenf
        if plen < 0 or pos + 12 + plen > n:
            break
        frames.append({
            "fid": int.from_bytes(buf[pos + 3:pos + 5], "big"),
            "ftype": ftype,
            "payload": buf[pos + 12:pos + 12 + plen],
        })
        pos += 12 + plen
    return frames


def kind(payload):
    if len(payload) < 3:
        return ("short", len(payload))
    return (payload[0], payload[1], payload[2])


def census(frames_list, label):
    totals = Counter()
    pairs = Counter()
    for fr in frames_list:
        for i, f in enumerate(fr):
            if f["ftype"] != 10:
                continue
            k = kind(f["payload"])
            totals[k] += 1
            if k in TARGETS:
                prev = kind(fr[i - 1]["payload"]) if i > 0 \
                    else ("datagram-start",)
                pairs[(k, prev)] += 1
    print(label, "totals:",
          {k: v for k, v in totals.items() if k in TARGETS})
    print(label, "pairings:", dict(pairs))


def main():
    d2 = json.load(open(os.path.join(TAP, "examine_lane2d.json")))
    bufs = [bytes.fromhex(b["hex"]) for b in d2["buffers"]]
    framed = [b for b in bufs if b and b[0] == 0x4D]
    census([split_frames(b) for b in framed], "lane2d")
    v = json.load(open(os.path.join(TAP, "verify2f.json")))
    census([split_frames(bytes.fromhex(r["in"])) for r in v["recs"]],
           "verify2f")


if __name__ == "__main__":
    main()
