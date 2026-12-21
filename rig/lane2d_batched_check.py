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

Integrity (#376, #415, #459): frame magic (or the zeroed
later-frame header the session layer accepts) and the header
checksum bytes are checked at every frame offset; only enumerated
full frame types (known base, optionally with the 0x40 bit) count;
unknown types, total-frames/length-field inconsistencies,
zero-length non-control frames, truncated frames, leftover bytes,
the consume-rest special case, walk-stop reasons, excluded
non-framed buffers (empty included), duplicate buffers, and any
disagreement between the two input files are problems BEFORE the
verdict, and any problem makes the verdict NOT-CLEAN with a
nonzero exit. Cross-file agreement binds payloads, not tuples:
a 3-entry [fid, ftype, lenfield] record can never mint CLEAN,
only the 4-entry payload form can. Buffer timestamps, when
present, must be present on every buffer, finite, and
non-decreasing; an optional capture_id must be present in both
files and match. Fid and ack sequences are wrap-aware 16-bit:
a forward wrap passes, a backward step is reordering/splice,
and an equal fid is only a bounded exact retransmit (same
ftype/total/payload, at most MAX_EQUAL_FID_REPEATS repeats).
Declared total-frames is reconciled with the observed frame
run: a multi-frame message must arrive complete and
uninterleaved before any message-count verdict. Compressed
frames (0x08/0x0E/0x0F family) are never message-walked here,
so their presence forces NOT-CLEAN/INCOMPLETE instead of a
clean maximum that says nothing about them. An empty capture
and a capture with no batched data frames are both NOT-CLEAN,
never a vacuous maximum; the single-frame maximum is reported
beside the batched one. Buffer numbers are original capture
indices everywhere. Inputs load with duplicate-key and
non-finite-constant refusal, regular-file checks, and size and
count caps. A bare maximum is only printed for a capture the
walk fully consumed and both files agree on, payload for
payload.
"""
import json
import math
import os
import re
import stat
import sys

_HEX = re.compile(r"\A(?:[0-9a-fA-F]{2})*\Z")
MAX_PLAUSIBLE_MAJOR = 64
MAX_INPUT_BYTES = 64 * 1024 * 1024
MAX_HEX_CHARS = 4 * 1024 * 1024
MAX_BUFFERS = 100000
MAX_FRAME_ENTRIES = 200000
MAX_EQUAL_FID_REPEATS = 3
ANOMALY_HEX_CHARS = 64
MAX_PROBLEMS_SHOWN = 200
# Masked frame types the transport knows (session.py
# _KNOWN_FRAME_BASES): compressed fragments, data, standalone
# compressed, compressed start, control. The only full forms
# are the base itself and base|0x40 (the in-world/retransmit
# bit: 0x4A data, 0x50 control, 0x48/0x4E/0x4F compressed);
# every other high-bit combination (0x8A, 0xCA, ...) is not a
# documented frame type and must not walk as data (#459).
KNOWN_FRAME_BASES = frozenset((0x08, 0x0A, 0x0E, 0x0F, 0x10))
ALLOWED_FTYPES = frozenset(
    base | flag for base in KNOWN_FRAME_BASES
    for flag in (0x00, 0x40))
COMPRESSED_BASES = frozenset((0x08, 0x0E, 0x0F))
DATA_BASE = 0x0A

# Frame checksum (protocol.py frame_checksum): reflected
# CRC-32 recurrence, init 0, no final XOR, low 16 bits stored
# big-endian in header bytes 1-2 over frame bytes [3:].
_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def _frame_checksum(frame):
    crc = 0
    for b in frame[3:]:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc & 0xFFFF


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
        if ftype not in ALLOWED_FTYPES:
            problems.append(
                "unknown masked frame type 0x%02x (base 0x%02x) "
                "at %d; only enumerated full types (known "
                "base, optional 0x40 bit) are frames, payload "
                "zeros or corruption wearing a header"
                % (ftype, base, pos))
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
        # Header bytes 1-2 are the frame checksum, not free
        # identity bytes: a spliced frame from another session
        # or flow with a matching fid sequence fails here
        # unless its checksum was recomputed over this exact
        # header+payload. Zeroed later headers carry no
        # checksum by construction and are exempt (their
        # presence is already bound by the walk offsets).
        if magic:
            stored = int.from_bytes(buf[pos + 1:pos + 3], "big")
            actual = _frame_checksum(buf[pos:pos + 12 + plen])
            if stored != actual:
                problems.append(
                    "frame at %d header checksum 0x%04x does "
                    "not match computed 0x%04x over header+"
                    "payload; foreign or corrupted frame"
                    % (pos, stored, actual))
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


def _bad_constant(name):
    raise ValueError("non-finite JSON constant %s; refusing "
                     "input a timestamp check cannot order"
                     % name)


def _load_json(path):
    # Regular files only, no symlink following, no FIFO that
    # blocks the read: O_NONBLOCK makes the open itself
    # non-blocking, fstat then refuses anything non-regular
    # before a byte is read (#459).
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) \
        | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags)
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise ValueError("%s is not a regular file; "
                             "refusing FIFO/device/directory "
                             "input" % path)
        if st.st_size > MAX_INPUT_BYTES:
            raise ValueError("%s exceeds %d bytes; refusing "
                             "oversize input"
                             % (path, MAX_INPUT_BYTES))
        chunks, got = [], 0
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            got += len(chunk)
            if got > MAX_INPUT_BYTES:
                raise ValueError("%s exceeds %d bytes; "
                                 "refusing oversize input"
                                 % (path, MAX_INPUT_BYTES))
            chunks.append(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    return json.loads(raw.decode("utf-8"),
                      object_pairs_hook=_no_dup_object,
                      parse_constant=_bad_constant)


def _check_int(value, lo, hi, what):
    if isinstance(value, bool) or not isinstance(value, int) \
            or not lo <= value <= hi:
        raise ValueError("%s must be an int in %d..%d, got %r"
                         % (what, lo, hi, value))
    return value


def _check_capture_id(value, what):
    if not isinstance(value, str) or not value \
            or len(value) > 128 \
            or any(ord(c) < 0x20 or ord(c) == 0x7F
                   for c in value):
        raise ValueError("%s capture_id must be a short "
                         "printable string, got %r"
                         % (what, value))
    return value


def load_inputs(tap):
    if not os.path.isdir(tap):
        raise ValueError("TAPWORK %r is not a directory" % tap)
    try:
        d2 = _load_json(os.path.join(tap, "examine_lane2d.json"))
        lf_raw = _load_json(os.path.join(tap, "lane2d_frames.json"))
    except (OSError, ValueError, RecursionError,
            UnicodeDecodeError) as e:
        raise ValueError("cannot load lane2d inputs from %r: %s"
                         % (tap, e))
    if not isinstance(d2, dict) or not isinstance(
            d2.get("buffers"), list):
        raise ValueError("examine_lane2d.json: expected object "
                         "with a buffers list")
    extra = sorted(set(d2) - {"buffers", "capture_id"})
    if extra:
        raise ValueError(
            "examine_lane2d.json: unknown key(s) %s; refusing "
            "input the walk would ignore" % ", ".join(extra))
    d2_capture = None
    if "capture_id" in d2:
        d2_capture = _check_capture_id(d2["capture_id"],
                                       "examine_lane2d.json")
    if len(d2["buffers"]) > MAX_BUFFERS:
        raise ValueError(
            "examine_lane2d.json: %d buffers exceeds cap %d; "
            "refusing unbounded capture"
            % (len(d2["buffers"]), MAX_BUFFERS))
    bufs = []
    times = []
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
        if "t" in b:
            t = b["t"]
            if isinstance(t, bool) \
                    or not isinstance(t, (int, float)) \
                    or not math.isfinite(t) or t < 0:
                raise ValueError(
                    "examine_lane2d.json buffer %d: t must be "
                    "a finite non-negative number, got %r"
                    % (i, t))
            times.append(t)
        bufs.append(bytes.fromhex(b["hex"]))
    if times and len(times) != len(bufs):
        raise ValueError(
            "examine_lane2d.json: t present on %d of %d "
            "buffers; a partially timestamped capture cannot "
            "be time-bound" % (len(times), len(bufs)))
    for i in range(1, len(times)):
        if times[i] < times[i - 1]:
            raise ValueError(
                "examine_lane2d.json buffer %d: t %r goes "
                "backwards from %r; buffers spliced or "
                "reordered in time" % (i, times[i], times[i - 1]))
    # Frames file: bare list (legacy) or
    # {"capture_id": ..., "frames": [...]}. A capture_id on
    # one side only binds nothing and refuses; both sides
    # must name the same capture (#459).
    lf_capture = None
    if isinstance(lf_raw, dict):
        extra = sorted(set(lf_raw) - {"frames", "capture_id"})
        if extra or not isinstance(lf_raw.get("frames"), list):
            raise ValueError(
                "lane2d_frames.json: expected a list or an "
                "object with frames list and capture_id")
        if "capture_id" in lf_raw:
            lf_capture = _check_capture_id(lf_raw["capture_id"],
                                           "lane2d_frames.json")
        lf = lf_raw["frames"]
    elif isinstance(lf_raw, list):
        lf = lf_raw
    else:
        raise ValueError("lane2d_frames.json: expected a list")
    if (d2_capture is None) != (lf_capture is None):
        raise ValueError(
            "capture_id present in only one input file; "
            "files cannot be bound to one capture")
    if d2_capture is not None and d2_capture != lf_capture:
        raise ValueError(
            "capture_id mismatch between input files (%r vs "
            "%r); files are from different captures"
            % (d2_capture, lf_capture))
    if len(lf) > MAX_FRAME_ENTRIES:
        raise ValueError(
            "lane2d_frames.json: %d entries exceeds cap %d; "
            "refusing unbounded record" % (len(lf),
                                           MAX_FRAME_ENTRIES))
    for i, e in enumerate(lf):
        # Entry shape: [fid, ftype, lenfield] or
        # [fid, ftype, lenfield, payload_hex]. The 3-entry
        # form loads but can never mint CLEAN (analyze).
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
    """Returns (lines, clean, worst_batched_messages).

    Type validation runs here as well as in load_inputs, so a
    direct caller cannot bypass it with bool/float ids or
    non-string payloads that compare equal by accident (#459).
    """
    lines, problems = [], []
    if not isinstance(bufs, list) or not isinstance(lf, list):
        problems.append(
            "analyze inputs must be (buffers list, frames "
            "list), got (%s, %s); refusing unbound input"
            % (type(bufs).__name__, type(lf).__name__))
        lines.append("PROBLEMS (1):")
        lines.append("  " + problems[0])
        lines.append("VERDICT NOT-CLEAN batched data payloads "
                     "max messages (lower bound only): 0")
        return lines, False, 0
    if len(bufs) > MAX_BUFFERS or len(lf) > MAX_FRAME_ENTRIES:
        problems.append(
            "input over cap: %d buffers (cap %d), %d frame "
            "entries (cap %d); refusing unbounded analysis"
            % (len(bufs), MAX_BUFFERS, len(lf),
               MAX_FRAME_ENTRIES))
        lines.append("PROBLEMS (1):")
        lines.append("  " + problems[0])
        lines.append("VERDICT NOT-CLEAN batched data payloads "
                     "max messages (lower bound only): 0")
        return lines, False, 0
    typed_bufs = []
    for i, b in enumerate(bufs):
        if isinstance(b, (bytes, bytearray)):
            typed_bufs.append(bytes(b))
        else:
            problems.append(
                "buffer %d is %s, not bytes; refusing input "
                "the walk cannot bind" % (i, type(b).__name__))
            typed_bufs.append(b"")
    bufs = typed_bufs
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
    compressed_frames = 0
    all_frames = []
    per_buffer = []
    last_fid = None
    last_ack = None
    last_signature = None
    equal_fid_repeats = 0
    for bi, buf in framed:
        fr, left, probs = split_frames(buf)
        per_buffer.append((bi, fr))
        leftover_total += left
        problems.extend("buffer %d: %s" % (bi, p) for p in probs)
        if left and not probs:
            problems.append("buffer %d: %d leftover bytes"
                            % (bi, left))
        nframes += len(fr)
        # Fid/ack sequence over magic-header frames, wrap-
        # aware: fids are 16-bit, so 65535 -> 0 -> small is a
        # forward wrap, not reordering; a backward step
        # (delta in the upper half) is reordering or a
        # spliced capture. Zeroed batched headers carry no
        # fid/ack and are exempt. An equal fid is only a
        # bounded exact retransmit: same ftype, total, and
        # payload, at most MAX_EQUAL_FID_REPEATS repeats; a
        # replayed segment with fresh payloads refuses.
        for f in fr:
            f["buffer"] = bi
            f["retransmit"] = False
            if (f["ftype"] & 0x3F) in COMPRESSED_BASES:
                compressed_frames += 1
            if f["zeroed_header"]:
                continue
            fid, ack = f["fid"], f["ack"]
            signature = (f["ftype"], f["total"], f["payload"])
            if last_fid is not None:
                delta = (fid - last_fid) & 0xFFFF
                if delta == 0:
                    equal_fid_repeats += 1
                    f["retransmit"] = True
                    if signature != last_signature:
                        problems.append(
                            "buffer %d fid %d repeats with "
                            "different ftype/total/payload; "
                            "replayed segment, not a "
                            "retransmit" % (bi, fid))
                    elif equal_fid_repeats > MAX_EQUAL_FID_REPEATS:
                        problems.append(
                            "buffer %d fid %d exact repeats "
                            "exceed the retransmit bound %d; "
                            "replayed segment"
                            % (bi, fid, MAX_EQUAL_FID_REPEATS))
                elif delta > 0x8000:
                    problems.append(
                        "buffer %d fid %d follows fid %d; "
                        "frame ids reordered or capture "
                        "spliced (wrap-aware)" % (bi, fid,
                                                  last_fid))
                    equal_fid_repeats = 0
                else:
                    equal_fid_repeats = 0
            if last_ack is not None:
                ack_delta = (ack - last_ack) & 0xFFFF
                if ack_delta > 0x8000:
                    problems.append(
                        "buffer %d ack %d follows ack %d; "
                        "ack regressed, frames spliced or "
                        "reordered (wrap-aware)"
                        % (bi, ack, last_ack))
            last_fid, last_ack = fid, ack
            last_signature = signature
        all_frames.extend(fr)
        if len(fr) > 1:
            multi.append((bi, [(f["fid"], f["ftype"],
                                 f["lenfield"], len(f["payload"]))
                                for f in fr]))
            batched_data.extend(
                (bi, f) for f in fr if _is_data(f["ftype"]))
        data_frames += sum(1 for f in fr if _is_data(f["ftype"]))
    # Total-frames reconciliation: frames of one multi-frame
    # message arrive as an unbroken run (control frames and
    # exact retransmits aside) whose declared totals agree
    # and whose observed count equals the declared total. A
    # truncated or interleaved message must not mint a
    # single-message verdict on its first fragment alone.
    pending = None
    for f in all_frames:
        base = f["ftype"] & 0x3F
        if base == 0x10 or f.get("retransmit"):
            continue
        if pending is None:
            if f["total"] > 1:
                pending = {"total": f["total"], "seen": 1,
                           "base": base, "buffer": f["buffer"],
                           "fid": f["fid"]}
        elif f["total"] == pending["total"] \
                and base == pending["base"]:
            pending["seen"] += 1
            if pending["seen"] >= pending["total"]:
                pending = None
        else:
            problems.append(
                "multi-frame message from buffer %d fid %d "
                "declares total %d but only %d frame(s) "
                "arrived before buffer %d fid %d (total %d); "
                "truncated, interleaved, or totals disagree"
                % (pending["buffer"], pending["fid"],
                   pending["total"], pending["seen"],
                   f["buffer"], f["fid"], f["total"]))
            pending = None
            if f["total"] > 1:
                pending = {"total": f["total"], "seen": 1,
                           "base": base, "buffer": f["buffer"],
                           "fid": f["fid"]}
    if pending is not None:
        problems.append(
            "multi-frame message from buffer %d fid %d "
            "declares total %d but capture ends after %d "
            "frame(s); truncated message"
            % (pending["buffer"], pending["fid"],
               pending["total"], pending["seen"]))
    if compressed_frames:
        problems.append(
            "%d compressed frame(s) present; compressed "
            "payloads are not decompressed or message-walked "
            "here, so the batched verdict is INCOMPLETE for "
            "those payloads" % compressed_frames)
    # Cross-check the two input files as an ordered,
    # payload-bound sequence. Tuple-only entries bind
    # nothing about payload or session and refuse CLEAN.
    walked = [(f["fid"], f["ftype"], f["lenfield"])
              for f in all_frames]
    recorded = []
    tuple_only = []
    for i, e in enumerate(lf):
        if not isinstance(e, list) or len(e) not in (3, 4):
            problems.append(
                "lane2d_frames.json entry %d is not [fid, "
                "ftype, lenfield(, payload_hex)]; files cannot "
                "be bound" % i)
            recorded.append(None)
            continue
        try:
            fid = _check_int(e[0], 0, 65535, "entry fid")
            ftype = _check_int(e[1], 0, 255, "entry ftype")
            lenf = _check_int(e[2], 0, 65535, "entry lenfield")
        except ValueError as exc:
            problems.append(
                "lane2d_frames.json entry %d: %s; files "
                "cannot be bound" % (i, exc))
            recorded.append(None)
            continue
        recorded.append((fid, ftype, lenf))
        if len(e) == 3:
            tuple_only.append(i)
            continue
        if not isinstance(e[3], str) or not _HEX.match(e[3]) \
                or len(e[3]) > MAX_HEX_CHARS:
            problems.append(
                "lane2d_frames.json entry %d payload is not "
                "an even-length hex string within the size "
                "cap; files cannot be bound" % i)
            continue
        payload = bytes.fromhex(e[3])
        if len(payload) != lenf and not (
                (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0):
            problems.append(
                "lane2d_frames.json entry %d payload is %d "
                "bytes but lenfield says %d"
                % (i, len(payload), lenf))
        if i >= len(all_frames):
            problems.append(
                "lane2d_frames.json entry %d payload has no "
                "walked frame to bind to; files disagree" % i)
        elif payload != all_frames[i]["payload"]:
            problems.append(
                "lane2d_frames.json entry %d payload differs "
                "from walked frame %d payload; files disagree"
                % (i, i))
    if tuple_only:
        problems.append(
            "lane2d_frames.json has %d tuple-only entr%s "
            "(first at entry %d); [fid, ftype, lenfield] "
            "binds no payload or session, so agreement "
            "cannot mint CLEAN"
            % (len(tuple_only),
               "y" if len(tuple_only) == 1 else "ies",
               tuple_only[0]))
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
    if not batched_data:
        problems.append(
            "no batched data frames in capture; a batched "
            "maximum over nothing batched is vacuous, "
            "verdict INCOMPLETE for the batched question")
    # Anomalies and the single-frame maximum across every
    # data payload not already walked above, so one walk
    # stop is never reported twice and single-frame
    # multi-message payloads are counted, not just flagged.
    single_worst = 0
    for bi, fr in per_buffer:
        for f in fr:
            if not _is_data(f["ftype"]) or id(f) in batched_ids:
                continue
            msgs, end, reason = walk_declared(f["payload"])
            single_worst = max(single_worst, len(msgs))
            if reason or not msgs:
                hextext = f["payload"].hex()
                if len(hextext) > ANOMALY_HEX_CHARS:
                    hextext = hextext[:ANOMALY_HEX_CHARS] \
                        + "...(%d bytes total)" \
                        % len(f["payload"])
                problems.append(
                    "anomaly buffer %d fid %d len %d end %d msgs "
                    "%d: %s hex %s"
                    % (bi, f["fid"], len(f["payload"]), end,
                       len(msgs), reason or "no messages",
                       hextext))
    lines.append("single-frame data payloads max messages: %d"
                 % single_worst)
    lf_data = sum(1 for e in lf
                  if isinstance(e, list) and len(e) >= 2
                  and isinstance(e[1], int)
                  and not isinstance(e[1], bool)
                  and _is_data(e[1]))
    lines.append("lane2d_frames entries: %d data entries: %d"
                 % (len(lf), lf_data))
    if problems:
        lines.append("PROBLEMS (%d):" % len(problems))
        lines.extend("  " + p
                     for p in problems[:MAX_PROBLEMS_SHOWN])
        if len(problems) > MAX_PROBLEMS_SHOWN:
            lines.append("  ... %d more problems suppressed"
                         % (len(problems) - MAX_PROBLEMS_SHOWN))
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
    try:
        for line in lines:
            print(line)
        sys.stdout.flush()
    except BrokenPipeError:
        # Closed pipe is an output failure, not a verdict:
        # silence the interpreter shutdown flush and exit
        # nonzero without a traceback (#459).
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except OSError:
            pass
        return 1
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
