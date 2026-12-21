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

Integrity (#376, #415): frame magic (or the zeroed later-frame
header the session layer accepts) is checked at every frame
offset; unknown masked frame types, total-frames/length-field
inconsistencies, zero-length non-control frames, truncated
frames, leftover bytes, the consume-rest special case, walk-stop
reasons, excluded non-framed buffers (empty included), duplicate
buffers, fid reordering, and any disagreement between the two
input files are problems BEFORE the verdict, and any problem
makes the verdict NOT-CLEAN with a nonzero exit. An empty
capture is NOT-CLEAN, never a vacuous maximum. Buffer numbers
are original capture indices everywhere. The frames file is
compared as an ordered (fid, ftype, lenfield[, payload]) sequence
against the walked frames, not as counts. Data frames are the
masked type (ftype & 0x3F) == 0x0A, so the 0x4A in-world form
walks exactly like 0x0A. Inputs load with duplicate-key refusal
and size caps. A bare maximum is only printed for a capture the
walk fully consumed and both files agree on.
"""
import json
import os
import re
import sys

_HEX = re.compile(r"\A(?:[0-9a-fA-F]{2})*\Z")
MAX_PLAUSIBLE_MAJOR = 64
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_HEX_CHARS = 4 * 1024 * 1024
# Masked frame types the transport knows (session.py
# _KNOWN_FRAME_BASES): compressed fragments, data, standalone
# compressed, compressed start, control.
KNOWN_FRAME_BASES = frozenset((0x08, 0x0A, 0x0E, 0x0F, 0x10))
DATA_BASE = 0x0A


def _is_data(ftype):
    return (ftype & 0x3F) == DATA_BASE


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
        # First frame carries the 0x4D magic; later batched
        # headers may be seven zero bytes (session.py
        # _iter_buffer_frames). Anything else is corruption
        # wearing a header.
        magic = buf[pos] == 0x4D
        zeroed = pos > 0 and buf[pos:pos + 7] == b"\x00" * 7
        if not magic and not zeroed:
            problems.append(
                "bad frame magic 0x%02x at %d (frame %d); "
                "refusing to mint frames on length fit alone"
                % (buf[pos], pos, len(frames)))
            break
        ftype = buf[pos + 7]
        base = ftype & 0x3F
        total = int.from_bytes(buf[pos + 8:pos + 10], "big")
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if base not in KNOWN_FRAME_BASES:
            problems.append(
                "unknown masked frame type 0x%02x (base 0x%02x) "
                "at %d; payload zeros or corruption wearing a "
                "header" % (ftype, base, pos))
        if base == 0x10:
            if total != 0 or lenf != 0:
                problems.append(
                    "control frame at %d carries total %d "
                    "lenfield %d; the control form is 12 bytes "
                    "with an all-zero tail" % (pos, total, lenf))
        elif total == 0:
            problems.append(
                "frame at %d (ftype 0x%02x) carries total-frames "
                "0; a data/compressed frame belongs to a message "
                "of at least 1 frame" % (pos, ftype))
        consume_rest = base in (0x0F, 0x08) and lenf == 0
        plen = n - (pos + 12) if consume_rest else lenf
        if plen == 0 and not consume_rest and base != 0x10:
            problems.append(
                "zero-length frame at %d (ftype 0x%02x, lenfield "
                "0, not consume-rest); an empty payload must not "
                "count toward cross-file agreement" % (pos, ftype))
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
            "ack": int.from_bytes(buf[pos + 5:pos + 7], "big"),
            "ftype": ftype,
            "total": total,
            "lenfield": lenf,
            "payload": buf[pos + 12:pos + 12 + plen],
            "consume_rest": consume_rest,
            "zeroed_header": zeroed,
        })
        pos += 12 + plen
    return frames, n - pos, problems


def walk_declared(payload):
    """Walk [dir][major][minor][u32 LE len] messages. Returns
    (messages, end_pos, stop_reason_or_None). A stop before the
    payload end is named, never silently an undercount maximum.
    The direction byte is pinned to 0x50 (server-to-client, as
    every session/protocol parser pins it); minor is a subtype
    with no documented bound and stays unpinned."""
    pos, n = 0, len(payload)
    out = []
    while pos < n:
        if pos + 7 > n:
            return out, pos, ("trailing %d bytes too short for a "
                              "message header at %d" % (n - pos, pos))
        if payload[pos] != 0x50:
            return out, pos, ("direction byte 0x%02x at %d is not "
                              "0x50 (server-to-client); walk "
                              "desynced" % (payload[pos], pos))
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


def _no_dup_object(pairs):
    out = {}
    for k, v in pairs:
        if k in out:
            raise ValueError("duplicate JSON key %r; refusing "
                             "last-wins input" % k)
        out[k] = v
    return out


def _load_json(path):
    with open(path, "rb") as f:
        raw = f.read(MAX_INPUT_BYTES + 1)
    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("%s exceeds %d bytes; refusing oversize "
                         "input" % (path, MAX_INPUT_BYTES))
    return json.loads(raw.decode("utf-8"),
                      object_pairs_hook=_no_dup_object)


def _check_int(value, lo, hi, what):
    if isinstance(value, bool) or not isinstance(value, int) \
            or not lo <= value <= hi:
        raise ValueError("%s must be an int in %d..%d, got %r"
                         % (what, lo, hi, value))
    return value


def load_inputs(tap):
    if not os.path.isdir(tap):
        raise ValueError("TAPWORK %r is not a directory" % tap)
    try:
        d2 = _load_json(os.path.join(tap, "examine_lane2d.json"))
        lf = _load_json(os.path.join(tap, "lane2d_frames.json"))
    except (OSError, ValueError, RecursionError,
            UnicodeDecodeError) as e:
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
        extra = sorted(set(b) - {"hex", "t"})
        if extra:
            raise ValueError(
                "examine_lane2d.json buffer %d: unknown key(s) "
                "%s; refusing input the walk would ignore"
                % (i, ", ".join(extra)))
        if len(b["hex"]) > MAX_HEX_CHARS:
            raise ValueError(
                "examine_lane2d.json buffer %d: hex exceeds %d "
                "chars; refusing oversize buffer"
                % (i, MAX_HEX_CHARS))
        bufs.append(bytes.fromhex(b["hex"]))
    if not isinstance(lf, list):
        raise ValueError("lane2d_frames.json: expected a list")
    for i, e in enumerate(lf):
        # Entry shape: [fid, ftype, lenfield] or
        # [fid, ftype, lenfield, payload_hex].
        if not isinstance(e, list) or len(e) not in (3, 4):
            raise ValueError(
                "lane2d_frames.json entry %d: expected "
                "[fid, ftype, lenfield] or [fid, ftype, "
                "lenfield, payload_hex]" % i)
        _check_int(e[0], 0, 65535,
                   "lane2d_frames.json entry %d fid" % i)
        _check_int(e[1], 0, 255,
                   "lane2d_frames.json entry %d ftype" % i)
        _check_int(e[2], 0, 65535,
                   "lane2d_frames.json entry %d lenfield" % i)
        if len(e) == 4:
            if not isinstance(e[3], str) or not _HEX.match(e[3]) \
                    or len(e[3]) > MAX_HEX_CHARS:
                raise ValueError(
                    "lane2d_frames.json entry %d: payload must "
                    "be an even-length hex string within the "
                    "size cap" % i)
            if len(e[3]) // 2 != e[2] and not (
                    (e[1] & 0x3F) in (0x0F, 0x08) and e[2] == 0):
                raise ValueError(
                    "lane2d_frames.json entry %d: payload is %d "
                    "bytes but lenfield says %d"
                    % (i, len(e[3]) // 2, e[2]))
    return bufs, lf


def analyze(bufs, lf):
    """Returns (lines, clean, worst_batched_messages)."""
    lines, problems = [], []
    if not bufs:
        problems.append(
            "empty capture: zero buffers; a maximum over no "
            "capture is vacuous, not clean")
    framed = [(i, b) for i, b in enumerate(bufs)
              if b and b[0] == 0x4D]
    excluded = [(i, b) for i, b in enumerate(bufs)
                if not b or b[0] != 0x4D]
    for i, b in excluded:
        problems.append(
            "buffer %d excluded as non-framed (%s); batched "
            "frames inside an excluded buffer would be "
            "invisible to the verdict"
            % (i, "empty" if not b else
               "first byte 0x%02x" % b[0]))
    if bufs and not framed:
        problems.append("no framed buffers at all; capture may "
                        "use a different framing")
    seen = {}
    for i, b in enumerate(bufs):
        if b in seen:
            problems.append(
                "duplicate buffer %d identical to buffer %d; a "
                "duplicated capture segment double-counts "
                "frames (a genuine retransmit is "
                "indistinguishable from a duplicated segment "
                "here)" % (i, seen[b]))
        else:
            seen[b] = i
    multi, batched_data = [], []
    nframes = data_frames = leftover_total = 0
    all_frames = []
    per_buffer = []
    last_fid = None
    for bi, buf in framed:
        fr, left, probs = split_frames(buf)
        per_buffer.append((bi, fr))
        leftover_total += left
        problems.extend("buffer %d: %s" % (bi, p) for p in probs)
        if left and not probs:
            problems.append("buffer %d: %d leftover bytes"
                            % (bi, left))
        nframes += len(fr)
        all_frames.extend(fr)
        # Fid sequence over magic-header frames: retransmits
        # repeat a fid, batched zeroed headers carry fid 0;
        # a decrease is reordering or a spliced capture.
        for f in fr:
            if f["zeroed_header"] or f["fid"] == 0:
                continue
            if last_fid is not None and f["fid"] < last_fid:
                problems.append(
                    "buffer %d fid %d follows fid %d; frame ids "
                    "reordered or capture spliced"
                    % (bi, f["fid"], last_fid))
            last_fid = max(last_fid or 0, f["fid"])
        if len(fr) > 1:
            multi.append((bi, [(f["fid"], f["ftype"],
                                 f["lenfield"], len(f["payload"]))
                                for f in fr]))
            batched_data.extend(
                (bi, f) for f in fr if _is_data(f["ftype"]))
        data_frames += sum(1 for f in fr if _is_data(f["ftype"]))
    # Cross-check the two input files as an ordered sequence.
    walked = [(f["fid"], f["ftype"], f["lenfield"])
              for f in all_frames]
    recorded = []
    for i, e in enumerate(lf):
        if not isinstance(e, list) or len(e) not in (3, 4):
            problems.append(
                "lane2d_frames.json entry %d is not [fid, "
                "ftype, lenfield(, payload_hex)]; files cannot "
                "be bound" % i)
            recorded.append(None)
            continue
        recorded.append((e[0], e[1], e[2]))
        if len(e) == 4 and i < len(all_frames) \
                and isinstance(e[3], str) \
                and _HEX.match(e[3]) \
                and bytes.fromhex(e[3]) \
                != all_frames[i]["payload"]:
            problems.append(
                "lane2d_frames.json entry %d payload differs "
                "from walked frame %d payload; files disagree"
                % (i, i))
    if recorded != walked:
        detail = ""
        for i, (r, w) in enumerate(zip(recorded, walked)):
            if r != w:
                detail = ("; first divergence at entry %d: "
                          "recorded %r vs walked %r" % (i, r, w))
                break
        problems.append(
            "lane2d_frames.json sequence (%d entries) does not "
            "match the walked frame sequence (%d frames)%s; "
            "files disagree (stale, permuted, or mismatched "
            "capture)" % (len(lf), nframes, detail))
    lines.append(
        "buffers: %d framed: %d excluded non-framed: %d frames "
        "total: %d data frames (masked 0x0A): %d leftover "
        "bytes total: %d"
        % (len(bufs), len(framed), len(excluded), nframes,
           data_frames, leftover_total))
    lines.append("multi-frame datagrams: %d" % len(multi))
    for bi, fr in multi:
        lines.append("  buffer %d %s" % (bi, fr))
    worst = 0
    batched_ids = set()
    for bi, f in batched_data:
        batched_ids.add(id(f))
        msgs, end, reason = walk_declared(f["payload"])
        worst = max(worst, len(msgs))
        if reason:
            problems.append(
                "batched data buffer %d fid %d: walk stopped "
                "at %d/%d: %s" % (bi, f["fid"], end,
                                   len(f["payload"]), reason))
        lines.append(
            "  batched data buffer %d fid %d msgs: %s end %d "
            "len %d" % (bi, f["fid"], msgs, end, len(f["payload"])))
    # Anomalies across every data payload not already walked
    # above, so one walk stop is never reported twice.
    for bi, fr in per_buffer:
        for f in fr:
            if not _is_data(f["ftype"]) or id(f) in batched_ids:
                continue
            msgs, end, reason = walk_declared(f["payload"])
            if reason or not msgs:
                problems.append(
                    "anomaly buffer %d fid %d len %d end %d msgs "
                    "%d: %s hex %s"
                    % (bi, f["fid"], len(f["payload"]), end,
                       len(msgs), reason or "no messages",
                       f["payload"].hex()))
    lf_data = sum(1 for e in lf
                  if isinstance(e, list) and len(e) >= 2
                  and isinstance(e[1], int)
                  and not isinstance(e[1], bool)
                  and _is_data(e[1]))
    lines.append("lane2d_frames entries: %d data entries: %d"
                 % (len(lf), lf_data))
    if problems:
        lines.append("PROBLEMS (%d):" % len(problems))
        lines.extend("  " + p for p in problems)
        lines.append(
            "VERDICT NOT-CLEAN batched data payloads max "
            "messages (lower bound only): %d" % worst)
        return lines, False, worst
    lines.append("VERDICT batched data payloads max "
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
