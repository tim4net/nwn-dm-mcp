#!/usr/bin/env python3
"""Lane2d batched-datagram check (INTERACT.md pass 26 candidate):
does the full-body lane2d capture contain multi-frame datagrams,
and do their batched frames walk single-message?

The pass-25 census left one residual: examine_lane2c.json records
6 datagrams batching several frames (plen > first-frame lenfield)
but no payload bytes for them, so their message contents were
unknown. examine_lane2d.json IS a full-body capture of the same
examine flow (every recv buffer as hex), so if it contains batched
datagrams, their frames can be walked here -- no new live probe.

Reads ~/tapwork/examine_lane2d.json and ~/tapwork/lane2d_frames.json.
Run on xps-1: python3 rig/lane2d_batched_check.py
"""
import json
import os
import sys

TAP = os.environ.get("TAPWORK", "/home/saskia/tapwork")


def split_frames(buf):
    """Mirror _buffer_frame_ids + payload slices from session.py.
    Returns (frames, leftover_bytes_after_last_frame)."""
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
            "total": int.from_bytes(buf[pos + 8:pos + 10], "big"),
            "lenfield": lenf,
            "payload": buf[pos + 12:pos + 12 + plen],
        })
        pos += 12 + plen
    return frames, n - pos


def walk_declared(payload):
    pos, n = 0, len(payload)
    out = []
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        out.append((payload[pos], payload[pos + 1], payload[pos + 2]))
        pos += 1 + mlen
    return out, pos


def main():
    d2 = json.load(open(os.path.join(TAP, "examine_lane2d.json")))
    bufs = [bytes.fromhex(b["hex"]) for b in d2["buffers"]]
    framed = [b for b in bufs if b and b[0] == 0x4D]
    multi = []
    nframes = 0
    ftype10 = 0
    batched_ftype10 = []
    leftover_total = 0
    for bi, buf in enumerate(framed):
        fr, left = split_frames(buf)
        leftover_total += left
        if left:
            print("  LEFTOVER buffer", bi, "len", len(buf), "left", left)
        nframes += len(fr)
        if len(fr) > 1:
            multi.append((bi, [(f["fid"], f["ftype"], f["lenfield"],
                                len(f["payload"])) for f in fr]))
            for f in fr:
                if f["ftype"] == 10:
                    batched_ftype10.append((bi, f))
        for f in fr:
            if f["ftype"] == 10:
                ftype10 += 1
    print("buffers:", len(bufs), "framed:", len(framed),
          "frames total:", nframes, "ftype-10 frames:", ftype10,
          "leftover bytes total:", leftover_total)
    print("multi-frame datagrams:", len(multi))
    for bi, fr in multi:
        print("  buffer", bi, fr)
    worst = 0
    for bi, f in batched_ftype10:
        msgs, end = walk_declared(f["payload"])
        worst = max(worst, len(msgs))
        print("  batched ftype-10 buffer", bi, "fid", f["fid"],
              "msgs:", [(m[0], m[1], m[2]) for m in msgs],
              "end", end, "len", len(f["payload"]))
    lf = json.load(open(os.path.join(TAP, "lane2d_frames.json")))
    print("lane2d_frames entries:", len(lf),
          "ftype-10 entries:", sum(1 for e in lf if e[1] == 10))
    print("VERDICT batched ftype-10 payloads max messages:", worst)
    # Anomalies: payloads where the declared walk leaves bytes behind
    # or finds no message at all -- print raw hex for a desk read.
    print("ANOMALIES (declared walk end != payload len, or 0 messages):")
    for bi, buf in enumerate(framed):
        fr, _left = split_frames(buf)
        for f in fr:
            if f["ftype"] != 10:
                continue
            msgs, end = walk_declared(f["payload"])
            if end != len(f["payload"]) or not msgs:
                print("  buffer", bi, "fid", f["fid"], "len",
                      len(f["payload"]), "end", end, "msgs", len(msgs),
                      "hex", f["payload"].hex())
    return 0


if __name__ == "__main__":
    sys.exit(main())
