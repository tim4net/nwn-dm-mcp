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

Reads $TAPWORK/examine_lane2d.json and $TAPWORK/lane2d_frames.json
(default ~/tapwork). Run: python3 rig/lane2d_batched_check.py

Integrity (#376): frame magic is checked at every frame offset,
not just the first; truncated frames, leftover bytes, the
consume-rest special case, walk-stop reasons, excluded
non-framed buffers, duplicate buffers, and any disagreement
between the two input files are reported as problems BEFORE the
verdict, and any problem makes the verdict NOT-CLEAN with a
nonzero exit -- a bare maximum is only printed for a capture the
walk fully consumed and both files agree on.
"""
import json
import os
import re
import sys

_HEX = re.compile(r"\A(?:[0-9a-fA-F]{2})*\Z")
MAX_PLAUSIBLE_MAJOR = 64


def split_frames(buf):
    """Mirror _buffer_frame_ids + payload slices from session.py.
    Returns (frames, leftover_bytes, problems)."""
    frames, problems = [], []
    pos, n = 0, len(buf)
    while pos < n:
        if pos + 12 > n:
            problems.append(
                "truncated frame header at %d: %d bytes left"
                % (pos, n - pos))
            break
        if buf[pos] != 0x4D:
            problems.append(
                "bad frame magic 0x%02x at %d (frame %d); "
                "refusing to mint frames on length fit alone"
                % (buf[pos], pos, len(frames)))
            break
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        consume_rest = (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0
        plen = n - (pos + 12) if consume_rest else lenf
        if pos + 12 + plen > n:
            problems.append(
                "truncated frame at %d: declared payload %d "
                "overruns buffer (%d bytes left)"
                % (pos, plen, n - pos - 12))
            break
        if consume_rest and plen:
            problems.append(
                "consume-rest frame at %d (ftype 0x%02x, lenfield "
                "0) swallows %d bytes; any frame batched after it "
                "is invisible by construction" % (pos, ftype, plen))
        frames.append({
            "fid": int.from_bytes(buf[pos + 3:pos + 5], "big"),
            "ftype": ftype,
            "total": int.from_bytes(buf[pos + 8:pos + 10], "big"),
            "lenfield": lenf,
            "payload": buf[pos + 12:pos + 12 + plen],
            "consume_rest": consume_rest,
        })
        pos += 12 + plen
    return frames, n - pos, problems


def walk_declared(payload):
    """Walk [dir][major][minor][u32 LE len] messages. Returns
    (messages, end_pos, stop_reason_or_None). A stop before the
    payload end is named, never silently an undercount maximum."""
    pos, n = 0, len(payload)
    out = []
    while pos < n:
        if pos + 7 > n:
            return out, pos, ("trailing %d bytes too short for a "
                              "message header at %d" % (n - pos, pos))
        major = payload[pos + 1]
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if major == 0 or major > MAX_PLAUSIBLE_MAJOR:
            return out, pos, ("implausible message major %d at %d; "
                              "walk desynced" % (major, pos))
        if mlen < 6:
            return out, pos, ("declared message length %d < 6 at %d"
                              % (mlen, pos))
        if pos + 1 + mlen > n:
            return out, pos, ("declared message length %d at %d "
                              "overruns payload (%d bytes left)"
                              % (mlen, pos, n - pos - 1))
        out.append((payload[pos], major, payload[pos + 2]))
        pos += 1 + mlen
    return out, pos, None


def load_inputs(tap):
    if not os.path.isdir(tap):
        raise ValueError("TAPWORK %r is not a directory" % tap)
    try:
        with open(os.path.join(tap, "examine_lane2d.json")) as f:
            d2 = json.load(f)
        with open(os.path.join(tap, "lane2d_frames.json")) as f:
            lf = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("cannot load lane2d inputs from %r: %s"
                         % (tap, e))
    if not isinstance(d2, dict) or not isinstance(
            d2.get("buffers"), list):
        raise ValueError("examine_lane2d.json: expected object "
                         "with a buffers list")
    bufs = []
    for i, b in enumerate(d2["buffers"]):
        if not isinstance(b, dict) or not isinstance(
                b.get("hex"), str) or not _HEX.match(b["hex"]):
            raise ValueError(
                "examine_lane2d.json buffer %d: hex must be an "
                "even-length hex string with no whitespace" % i)
        bufs.append(bytes.fromhex(b["hex"]))
    if not isinstance(lf, list):
        raise ValueError("lane2d_frames.json: expected a list")
    for i, e in enumerate(lf):
        if (not isinstance(e, (list, tuple)) or len(e) < 2
                or not isinstance(e[1], int)
                or isinstance(e[1], bool)):
            raise ValueError(
                "lane2d_frames.json entry %d: expected a list "
                "whose [1] is an integer ftype" % i)
    return bufs, lf


def analyze(bufs, lf):
    """Returns (lines, clean, worst_batched_messages)."""
    lines, problems = [], []
    framed = [b for b in bufs if b and b[0] == 0x4D]
    excluded = len(bufs) - len(framed)
    if bufs and not framed:
        problems.append("no framed buffers at all; capture may "
                        "use a different framing")
    seen = {}
    for i, b in enumerate(bufs):
        if b in seen:
            problems.append(
                "duplicate buffer %d identical to buffer %d; a "
                "duplicated capture segment double-counts frames"
                % (i, seen[b]))
        else:
            seen[b] = i
    multi, batched_ftype10 = [], []
    nframes = ftype10 = leftover_total = 0
    all_frames = []
    for bi, buf in enumerate(framed):
        fr, left, probs = split_frames(buf)
        leftover_total += left
        problems.extend("buffer %d: %s" % (bi, p) for p in probs)
        if left and not probs:
            problems.append("buffer %d: %d leftover bytes"
                            % (bi, left))
        nframes += len(fr)
        all_frames.extend(fr)
        if len(fr) > 1:
            multi.append((bi, [(f["fid"], f["ftype"],
                                 f["lenfield"], len(f["payload"]))
                                for f in fr]))
            batched_ftype10.extend(
                (bi, f) for f in fr if f["ftype"] == 10)
        ftype10 += sum(1 for f in fr if f["ftype"] == 10)
    # Cross-check the two input files against each other.
    lf_ftype10 = sum(1 for e in lf if e[1] == 10)
    if len(lf) != nframes:
        problems.append(
            "lane2d_frames.json has %d entries but the buffers "
            "walk to %d frames; files disagree (stale or "
            "mismatched capture)" % (len(lf), nframes))
    if lf_ftype10 != ftype10:
        problems.append(
            "lane2d_frames.json has %d ftype-10 entries but the "
            "buffers walk to %d" % (lf_ftype10, ftype10))
    lines.append(
        "buffers: %d framed: %d excluded non-framed: %d frames "
        "total: %d ftype-10 frames: %d leftover bytes total: %d"
        % (len(bufs), len(framed), excluded, nframes, ftype10,
           leftover_total))
    lines.append("multi-frame datagrams: %d" % len(multi))
    for bi, fr in multi:
        lines.append("  buffer %d %s" % (bi, fr))
    worst = 0
    for bi, f in batched_ftype10:
        msgs, end, reason = walk_declared(f["payload"])
        worst = max(worst, len(msgs))
        if reason:
            problems.append(
                "batched ftype-10 buffer %d fid %d: walk stopped "
                "at %d/%d: %s" % (bi, f["fid"], end,
                                   len(f["payload"]), reason))
        lines.append(
            "  batched ftype-10 buffer %d fid %d msgs: %s end %d "
            "len %d" % (bi, f["fid"], msgs, end, len(f["payload"])))
    # Anomalies across every ftype-10 payload, before the verdict.
    for bi, buf in enumerate(framed):
        fr, _left, _probs = split_frames(buf)
        for f in fr:
            if f["ftype"] != 10:
                continue
            msgs, end, reason = walk_declared(f["payload"])
            if reason or not msgs:
                problems.append(
                    "anomaly buffer %d fid %d len %d end %d msgs "
                    "%d: %s hex %s"
                    % (bi, f["fid"], len(f["payload"]), end,
                       len(msgs), reason or "no messages",
                       f["payload"].hex()))
    lines.append("lane2d_frames entries: %d ftype-10 entries: %d"
                 % (len(lf), lf_ftype10))
    if problems:
        lines.append("PROBLEMS (%d):" % len(problems))
        lines.extend("  " + p for p in problems)
        lines.append(
            "VERDICT NOT-CLEAN batched ftype-10 payloads max "
            "messages (lower bound only): %d" % worst)
        return lines, False, worst
    lines.append("VERDICT batched ftype-10 payloads max "
                 "messages: %d" % worst)
    return lines, True, worst


def main(argv=None, tap=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv:
        print("usage: lane2d_batched_check.py (no arguments; "
              "TAPWORK selects the capture dir)", file=sys.stderr)
        return 2
    if tap is None:
        tap = os.environ.get("TAPWORK",
                             os.path.expanduser("~/tapwork"))
    try:
        bufs, lf = load_inputs(tap)
    except ValueError as e:
        print("lane2d_batched_check: %s" % e, file=sys.stderr)
        return 2
    lines, clean, _worst = analyze(bufs, lf)
    for line in lines:
        print(line)
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
