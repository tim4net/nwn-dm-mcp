#!/usr/bin/env python3
"""Pairing census for the pass-26 anomalies (INTERACT.md pass 27).

The pass-26 anomalies are rare in the lane2d capture (1x each), but
verify2f.json -- a second full-body capture of the same examine flow --
holds 9x (2,12) and 9x (18,3). This script counts, for each anomaly kind,
what frame precedes it in the same datagram, across both captures, so the
pairing is a census and not a single sighting.

Reads examine_lane2d.json and verify2f.json under TAPWORK
(default ~/tapwork). Both captures go through the same loader and
the same frame walk, and every census prints its denominators
(datagrams / frames / ftype-10 frames / dropped bytes) so a
truncated or empty capture cannot read as a smaller clean census
(#370). Exit is nonzero when nothing parsed at all, and 2 on a
named input refusal.

Run on xps-1: python3 rig/anomaly_pairing.py
"""
import json
import os
import sys
from collections import Counter

TARGETS = {(80, 2, 5), (80, 2, 12), (80, 18, 3)}
# Mirrors session.py: a zero-length compressed/control frame runs
# to the end of the buffer, capped at the fragment payload so a
# full fragment batched ahead of another frame does not swallow it.
REST_CAP = 948


def validate_tapwork(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            "TAPWORK must be a non-empty directory path, "
            "got %r" % (value,))
    return value


def split_frames(buf):
    """Mirror the session.py frame walk, with accounting (#370).

    Returns (frames, report). The magic byte is validated at every
    frame boundary (buf[pos], not buf[0]); a desynced walk stops
    there instead of minting frames from payload bytes. Every
    un-walked remainder is counted in report["dropped_bytes"] with
    a named reason (bad_magic / truncated / dropped_tail), and
    rest-consuming zero-length frames are counted separately.
    """
    if not isinstance(buf, (bytes, bytearray)):
        raise ValueError(
            "datagram must be bytes, got %s" % type(buf).__name__)
    buf = bytes(buf)
    frames = []
    report = {"dropped_bytes": 0, "reasons": Counter(),
              "rest_consuming_frames": 0, "empty": len(buf) == 0}
    pos, n = 0, len(buf)
    while pos < n:
        if pos + 12 > n:
            report["reasons"]["dropped_tail"] += 1
            report["dropped_bytes"] += n - pos
            break
        if buf[pos] != 0x4D and buf[pos:pos + 7] != b"\x00" * 7:
            report["reasons"]["bad_magic"] += 1
            report["dropped_bytes"] += n - pos
            break
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0:
            plen = min(REST_CAP, n - (pos + 12))
            report["rest_consuming_frames"] += 1
        else:
            plen = lenf
        if pos + 12 + plen > n:
            report["reasons"]["truncated"] += 1
            report["dropped_bytes"] += n - pos
            break
        frames.append({
            "fid": int.from_bytes(buf[pos + 3:pos + 5], "big"),
            "ftype": ftype,
            "payload": buf[pos + 12:pos + 12 + plen],
        })
        pos += 12 + plen
    report["reasons"] = dict(report["reasons"])
    return frames, report


def kind(payload):
    if len(payload) < 3:
        return ("short", len(payload))
    return (payload[0], payload[1], payload[2])


def census_datagrams(datagrams, label):
    """One filter rule for every capture (#370): no pre-filtering,
    denominators and dropped bytes printed with the census."""
    totals = Counter()
    pairs = Counter()
    stats = {"datagrams": len(datagrams), "frames": 0,
             "ftype10_frames": 0, "empty_datagrams": 0,
             "dropped_bytes": 0, "dropped_reasons": Counter(),
             "rest_consuming_frames": 0}
    for buf in datagrams:
        frames, report = split_frames(buf)
        stats["frames"] += len(frames)
        stats["empty_datagrams"] += 1 if report["empty"] else 0
        stats["dropped_bytes"] += report["dropped_bytes"]
        stats["dropped_reasons"].update(report["reasons"])
        stats["rest_consuming_frames"] += \
            report["rest_consuming_frames"]
        for i, f in enumerate(frames):
            if f["ftype"] != 10:
                continue
            stats["ftype10_frames"] += 1
            k = kind(f["payload"])
            totals[k] += 1
            if k in TARGETS:
                if i == 0:
                    prev = ("datagram-start",)
                elif frames[i - 1]["ftype"] == 10:
                    prev = ("ftype10", kind(frames[i - 1]["payload"]))
                else:
                    prev = ("non-game", frames[i - 1]["ftype"],
                            kind(frames[i - 1]["payload"]))
                pairs[(k, prev)] += 1
    stats["totals"] = {k: v for k, v in totals.items()
                       if k in TARGETS}
    stats["pairings"] = dict(pairs)
    stats["dropped_reasons"] = dict(stats["dropped_reasons"])
    print(label, "datagrams:", stats["datagrams"],
          "frames:", stats["frames"],
          "ftype10 frames:", stats["ftype10_frames"],
          "empty datagrams:", stats["empty_datagrams"],
          "dropped bytes:", stats["dropped_bytes"],
          "dropped reasons:", stats["dropped_reasons"],
          "rest-consuming frames:",
          stats["rest_consuming_frames"])
    print(label, "totals:", stats["totals"])
    print(label, "pairings:", stats["pairings"])
    return stats


def load_datagrams(path, list_key, hex_key):
    """Schema-validated capture load with named refusals (#370)."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except OSError as e:
        raise ValueError("cannot read %s: %s" % (path, e)) from e
    except (ValueError, UnicodeDecodeError) as e:
        raise ValueError(
            "invalid JSON in %s: %s" % (path, e)) from e
    if not isinstance(data, dict):
        raise ValueError(
            "%s top level must be an object, got %s"
            % (path, type(data).__name__))
    records = data.get(list_key)
    if not isinstance(records, list):
        raise ValueError(
            "%s %s must be a list, got %s"
            % (path, list_key, type(records).__name__))
    datagrams = []
    for i, rec in enumerate(records):
        if not isinstance(rec, dict):
            raise ValueError(
                "%s %s[%d] must be an object, got %s"
                % (path, list_key, i, type(rec).__name__))
        value = rec.get(hex_key)
        if not isinstance(value, str):
            raise ValueError(
                "%s %s[%d].%s must be a hex string, got %s"
                % (path, list_key, i, hex_key,
                   type(value).__name__))
        try:
            datagrams.append(bytes.fromhex(value))
        except ValueError as e:
            raise ValueError(
                "%s %s[%d].%s is not valid hex: %s"
                % (path, list_key, i, hex_key, e)) from e
    return datagrams


def main(tapwork=None):
    if tapwork is None:
        tapwork = os.environ.get(
            "TAPWORK", os.path.join(os.path.expanduser("~"),
                                    "tapwork"))
    try:
        tapwork = validate_tapwork(tapwork)
        lane2d = load_datagrams(
            os.path.join(tapwork, "examine_lane2d.json"),
            "buffers", "hex")
        verify2f = load_datagrams(
            os.path.join(tapwork, "verify2f.json"), "recs", "in")
    except ValueError as e:
        print("REFUSED:", e, file=sys.stderr)
        return 2
    stats = [census_datagrams(lane2d, "lane2d"),
             census_datagrams(verify2f, "verify2f")]
    if sum(s["frames"] for s in stats) == 0:
        print("NO FRAMES PARSED in either capture",
              file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
