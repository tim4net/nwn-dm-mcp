#!/usr/bin/env python3
"""#452 prototype dm_client/kx_selftest residuals, audit-hardened (#691).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the verdict
survives python3 -O (the old file was a top-level script whose
58 bare asserts vanished under -O while it still printed PASS,
and importing it resolved localhost and bound real UDP
sockets). An AST self-check pins zero bare asserts, a negative
control proves check() can fail, and the final line pins the
exact check count, identical plain and -O. Test functions run
under a main guard; import is inert; paths are anchored to
this file, not the cwd. Session legs use injected resolver /
socket / kx / secretbox fakes: no DNS, no real sockets.

Exact pins: refusal type plus reason substring on every
refusal leg, with tracker/loader/session state identity after
stateful refusals; ack/chat witness relation matrices
(before/at/after/wrap, multi-id, duplicate, malformed shapes);
full parsed-frame dict pins, an isolated checksum leg,
truncation matrix, builder boundaries incl. chat builders;
AckTracker prune/wrap/duplicate/out-of-order with per-step
last_ack; fake-socket stray matrix (wrong port, wrong IP,
multiple strays), deadline, handshake partial-state identity
per failure cause, send/recv plaintext binding; captured
gate stdout/stderr (FAIL stamp, no traceback, no token leak);
validator and flood boundary/file-shape matrices incl. wrap;
rate-limiter exact boundary and clock legs; pair-verdict
ordering via AST (not substring index); kx_selftest and the
hydrogen shim executed in subprocesses.

Residuals pinned as-is, not endorsed: is_ack_witness mints
for an out-of-range ack that wraps onto a chat id (65541 vs
chat 5) and for a bool chat id, and raises TypeError (not
False) on str chat id / str highest_sent_id; is_chat_witness
mints for empty text and for the length-prefixed field at
any offset after the header, not only anchored; AckTracker
observe of an unknown non-data ftype is silently ignored,
and re-observing an already-acked id buffers it in seen
until the next advance prunes it; NWNSession._recv does not
restore the socket timeout it shrank to the deadline
(recv_plaintext does); run_gate prints only the exception
type name, never the refusal reason; flood_next_id refuses
an empty list with the duplicate-ids reason and does not
check contiguity; a flood file whose ids wrap 65535 -> 0 is
refused as non-contiguous; ControlRateLimiter accepts
zero/negative/bool min_interval, suppressed never resets,
and a None interval / str clock raises TypeError;
kx_selftest without a loadable libhydrogen exits 1 with the
FAIL stamp (shape pinned either way).

Run: python3 tests/test_prototype_dm_client_452.py
"""
import ast
import contextlib
import io
import os
import socket
import struct
import subprocess
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROTO = os.path.join(ROOT, "prototype")
sys.path.insert(0, PROTO)
import dm_client as D  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 389


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r, want %r" % (label, got, want))


def check_raises(fn, exc, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if needle is not None and needle not in str(e):
            raise AssertionError(
                "%s: %r lacks %r" % (label, str(e), needle))
        return e
    raise AssertionError("%s was not refused" % label)


def refusal(fn, label, needle):
    return check_raises(fn, D.ProtocolRefusal, label, needle)


def test_harness():
    # Negative control: check() itself can fail.
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError as e:
        check_eq(str(e), "negative control", "check failure label")
    else:
        raise AssertionError("check(False) did not raise")
    check_eq(CHECKS[0], before + 2, "negative control counted")
    # Zero bare asserts in this file (AST, not substring).
    with open(os.path.abspath(__file__), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts")
    # Import is inert: no PASS, no socket/DNS side effects.
    code = ("import importlib.util, sys;"
            "spec = importlib.util.spec_from_file_location("
            "'t452', sys.argv[1]);"
            "mod = importlib.util.module_from_spec(spec);"
            "spec.loader.exec_module(mod);"
            "print('IMPORT-INERT')")
    proc = subprocess.run(
        [sys.executable, "-c", code, os.path.abspath(__file__)],
        capture_output=True, text=True, cwd=ROOT)
    check_eq(proc.returncode, 0, "import subprocess rc")
    check_eq(proc.stdout, "IMPORT-INERT\n", "import inert stdout")
    check_eq(proc.stderr, "", "import inert stderr")


def ack(a, cids, hi, t=0x4A):
    return D.is_ack_witness({"type": t, "ack": a}, cids, hi)


def test_ack_witness():
    # Relation matrix around chat id 5, highest sent 9.
    for a, want in ((4, False), (5, True), (6, True), (9, True),
                    (10, False), (100, False), (0, False)):
        check_eq(ack(a, [5], 9), want, "ack relation %d" % a)
    check_eq(ack(5, [5], 5), True, "ack at highest equals chat")
    check_eq(ack(6, [5], 5), False, "ack one past highest")
    # Both data types mint; control and unknown types do not.
    check_eq(ack(5, [5], 9, t=0x0A), True, "login data ack")
    check_eq(ack(5, [5], 9, t=0x10), False, "control ack")
    check_eq(ack(5, [5], 9, t=0x77), False, "unknown type ack")
    check_eq(ack(5, [5], 9, t="74"), False, "str type ack")
    # Multi-id and duplicate chat ids.
    check_eq(ack(7, [5, 7], 9), True, "ack covers second chat")
    check_eq(ack(6, [5, 7], 9), True, "ack covers first only")
    check_eq(ack(4, [5, 7], 9), False, "ack before both chats")
    check_eq(ack(10, [5, 7], 9), False, "ack past highest multi")
    check_eq(ack(5, [5, 5], 9), True, "duplicate chat ids")
    # Empty / missing inputs never mint.
    check_eq(ack(5, [], 9), False, "empty chat ids")
    check_eq(ack(5, None, 9), False, "None chat ids")
    check_eq(ack(5, [5], None), False, "None highest")
    check_eq(D.is_ack_witness(None, [5], 9), False, "None frame")
    check_eq(D.is_ack_witness({"ack": 5}, [5], 9), False,
             "frame missing type")
    check_eq(D.is_ack_witness({"type": 0x4A}, [5], 9), False,
             "frame missing ack")
    check_eq(D.is_ack_witness([0x4A, 5], [5], 9), False,
             "list frame")
    # Malformed ack shapes.
    for bad in (True, False, 5.0, "5", None, -1):
        check_eq(ack(bad, [5], 9), False, "bad ack %r" % (bad,))
    # 16-bit wrap: chat 65534, highest 2.
    check_eq(ack(65534, [65534], 2), True, "wrap ack at chat")
    check_eq(ack(65535, [65534], 2), True, "wrap ack pre-roll")
    check_eq(ack(0, [65534], 2), True, "wrap ack rolled")
    check_eq(ack(2, [65534], 2), True, "wrap ack at highest")
    check_eq(ack(3, [65534], 2), False, "wrap ack past highest")
    check_eq(ack(65533, [65534], 2), False, "wrap ack before")
    # Half-window guard: a span >= 32768 never mints.
    check_eq(ack(40000, [5], 40000), False, "span over half")
    check_eq(ack(32772, [5], 32772), True, "span under half")
    # Residuals pinned as-is (see docstring).
    check_eq(ack(65541, [5], 9), True,
             "residual out-of-range ack wraps onto chat")
    check_eq(ack(5, [True], 9), True, "residual bool chat id")
    check_eq(ack(5, [5], True), False, "bool highest no mint")
    check_raises(lambda: ack(5, ["5"], 9), TypeError,
                 "residual str chat id TypeError")
    check_raises(lambda: ack(5, [5], "9"), TypeError,
                 "residual str highest TypeError")


def chat_payload(text, minor=14, prefix=b"", major=9,
                 declared=None):
    raw = text.encode() if isinstance(text, str) else text
    n = len(raw) if declared is None else declared
    return (b"P" + bytes([major, minor]) + prefix
            + struct.pack("<I", n) + raw)


def test_chat_witness():
    check_eq(D.is_chat_witness(chat_payload("hello"), "hello"),
             True, "dm echo")
    check_eq(D.is_chat_witness(chat_payload("hello", minor=1),
                               "hello"), True, "talk echo")
    check_eq(D.is_chat_witness(chat_payload("hello", minor=3),
                               "hello"), False, "wrong minor")
    check_eq(D.is_chat_witness(chat_payload("hello", major=0x31),
                               "hello"), False, "wrong major")
    check_eq(D.is_chat_witness(b"P\x09\x0ehello", "hello"),
             False, "substring only no field")
    check_eq(D.is_chat_witness(chat_payload("hello"), "hell"),
             False, "truncated text")
    check_eq(D.is_chat_witness(chat_payload("hello"), "helloo"),
             False, "extended text")
    check_eq(D.is_chat_witness(chat_payload("hello"), "Hello"),
             False, "case differs")
    check_eq(D.is_chat_witness(chat_payload("hello"), ""),
             False, "empty text vs hello field")
    check_eq(D.is_chat_witness(chat_payload(""), "hello"),
             False, "hello vs empty field")
    # Residual: empty text mints on a zero-length field.
    check_eq(D.is_chat_witness(chat_payload(""), ""), True,
             "residual empty text mints")
    # Declared length must match the text exactly.
    check_eq(D.is_chat_witness(
        chat_payload("hello", declared=9), "hello"), False,
        "declared length lies")
    check_eq(D.is_chat_witness(
        chat_payload("hello", declared=4), "hello"), False,
        "declared length short")
    # Trailing bytes after the field still mint (field search).
    check_eq(D.is_chat_witness(chat_payload("hello") + b"TAIL",
                               "hello"), True, "trailing bytes")
    # Residual: field at any offset after the header mints.
    check_eq(D.is_chat_witness(
        chat_payload("hello", prefix=b"ZZZZ"), "hello"), True,
        "residual offset field mints")
    # A different oid-shaped prefix does not block the field.
    check_eq(D.is_chat_witness(
        b"P\x09\x0e" + struct.pack("<I", 999)
        + struct.pack("<I", 5) + b"hello", "hello"), True,
        "field after oid word")
    # Non-ASCII: byte length is what the field carries.
    check_eq(D.is_chat_witness(chat_payload("éé"), "éé"), True,
             "non-ascii echo")
    check_eq(D.is_chat_witness(
        b"P\x09\x0e" + struct.pack("<I", 2) + "éé".encode(),
        "éé"), False, "char count declared, byte text")
    # Long text.
    long_text = "x" * 248
    check_eq(D.is_chat_witness(chat_payload(long_text),
                               long_text), True, "248 char echo")
    # Malformed shapes never mint and never raise.
    for payload, text, label in (
            (None, "hi", "None payload"),
            ("P hi", "hi", "str payload"),
            (b"", "hi", "empty payload"),
            (b"P\x09", "hi", "two byte payload"),
            (b"p\x09\x0e" + struct.pack("<I", 2) + b"hi", "hi",
             "lowercase dir"),
            (chat_payload("hi"), b"hi", "bytes text"),
            (chat_payload("hi"), None, "None text"),
            (chat_payload("hi"), 2, "int text")):
        check_eq(D.is_chat_witness(payload, text), False, label)
    check_eq(D.is_chat_witness(
        bytearray(chat_payload("hi")), "hi"), True,
        "bytearray payload")


def reframe(frame, mut):
    b = bytearray(frame)
    mut(b)
    c = D.frame_checksum(bytes(b))
    b[1] = c >> 8
    b[2] = c & 0xFF
    return bytes(b)


def test_parser_builders():
    fr = D.build_frame(1, 0xFFFF, 0x4A, b"p\x09\x0ehi")
    # Full parsed-dict pin: no field swap can pass.
    check_eq(D.parse_frame(fr),
             {"checksum_ok": True, "frame_id": 1, "ack": 0xFFFF,
              "type": 0x4A, "payload": b"p\x09\x0ehi"},
             "full parse dict")
    check_eq(D.parse_frame(bytearray(fr))["frame_id"], 1,
             "bytearray frame parses")
    check_eq(type(D.parse_frame(fr)["payload"]), bytes,
             "payload type bytes")
    # Wire shape pins.
    check_eq(fr[0], 0x4D, "magic byte")
    check_eq(fr[3:5], b"\x00\x01", "frame id BE")
    check_eq(fr[5:7], b"\xff\xff", "ack BE")
    check_eq(fr[7], 0x4A, "type byte")
    check_eq(fr[8:11], b"\x00\x01\x00", "data header bytes")
    check_eq(fr[11], 5, "declared length byte")
    check_eq(int.from_bytes(fr[1:3], "big"),
             D.frame_checksum(fr), "checksum stored BE")
    # Boundary ids/acks round-trip.
    for fid, ackv in ((0, 0), (65535, 65535), (0, 65535),
                      (65535, 0)):
        got = D.parse_frame(D.build_frame(fid, ackv, 0x0A, b"x"))
        check_eq((got["frame_id"], got["ack"]), (fid, ackv),
                 "id/ack roundtrip %d/%d" % (fid, ackv))
    # Payload size boundaries.
    check_eq(len(D.build_frame(0, 0, 0x4A, b"")), 12,
             "empty data payload frame")
    check_eq(D.parse_frame(
        D.build_frame(0, 0, 0x4A, b""))["payload"], b"",
        "empty payload parse")
    big = D.build_frame(0, 0, 0x4A, b"x" * 255)
    check_eq(len(big), 267, "255 payload frame length")
    check_eq(D.parse_frame(big)["payload"], b"x" * 255,
             "255 payload parse")
    refusal(lambda: D.build_frame(0, 0, 0x4A, b"x" * 256),
            "256 payload", "frame payload too large")
    # Control frame shape.
    ctl = D.build_frame(0, 0xFFFF, 0x10)
    check_eq(ctl[8:12], b"\x00\x00\x00\x00", "control tail")
    check_eq(D.parse_frame(ctl),
             {"checksum_ok": True, "frame_id": 0, "ack": 0xFFFF,
              "type": 0x10, "payload": b""}, "control parse dict")
    # Isolated checksum leg: valid structure, one payload bit
    # flipped, checksum NOT repaired.
    bad = bytearray(fr)
    bad[-1] ^= 1
    refusal(lambda: D.parse_frame(bytes(bad)),
            "pure checksum mismatch", "frame checksum invalid")
    bad2 = bytearray(fr)
    bad2[1] ^= 0xFF
    refusal(lambda: D.parse_frame(bytes(bad2)),
            "checksum field corrupted", "frame checksum invalid")
    # Structural refusals with checksum repaired, so each leg
    # isolates its own guard.
    refusal(lambda: D.parse_frame(
        reframe(fr, lambda b: b.__setitem__(11, 99))),
        "declared length", "declared first-message length")
    refusal(lambda: D.parse_frame(
        reframe(fr, lambda b: b.__setitem__(11, 4))),
        "declared length short", "declared first-message length")
    refusal(lambda: D.parse_frame(
        reframe(fr, lambda b: b.__setitem__(9, 2))),
        "header bytes", "data frame header bytes invalid")
    refusal(lambda: D.parse_frame(
        reframe(fr, lambda b: b.__setitem__(7, 0x77))),
        "unknown type", "frame type invalid")
    refusal(lambda: D.parse_frame(
        reframe(fr, lambda b: b.__setitem__(0, 0x4C))),
        "magic", "frame magic invalid")
    refusal(lambda: D.parse_frame(
        reframe(ctl, lambda b: b.__setitem__(8, 1))),
        "control tail nonzero", "control frame shape invalid")
    # Control payload: build refuses; parse of a checksummed
    # overlong control refuses on shape, not checksum.
    refusal(lambda: D.build_frame(0, 0, 0x10, b"payload"),
            "control payload build", "control frame payload")
    overlong = reframe(ctl + b"x", lambda b: None)
    refusal(lambda: D.parse_frame(overlong),
            "control overlong parse", "control frame shape")
    # Truncation matrix.
    for n in (0, 1, 3, 11):
        refusal(lambda n=n: D.parse_frame(fr[:n]),
                "truncated %d" % n, "frame too short")
    # Truncated into the payload: checksum guard fires first.
    refusal(lambda: D.parse_frame(fr[:14]),
            "truncated payload", "frame checksum invalid")
    # Malformed input types.
    refusal(lambda: D.parse_frame("not-bytes"),
            "str frame", "frame too short")
    refusal(lambda: D.parse_frame(None),
            "None frame", "frame too short")
    refusal(lambda: D.parse_frame(memoryview(fr)),
            "memoryview frame", "frame too short")
    # Builder validation, reason per leg.
    refusal(lambda: D.build_frame(65536, 0, 0x4A, b"x"),
            "frame id over", "frame_id out of range")
    refusal(lambda: D.build_frame(-1, 0, 0x4A, b"x"),
            "frame id negative", "frame_id out of range")
    refusal(lambda: D.build_frame(True, 0, 0x4A, b"x"),
            "frame id bool", "frame_id out of range")
    refusal(lambda: D.build_frame(0, 65536, 0x4A, b"x"),
            "ack over", "ack out of range")
    refusal(lambda: D.build_frame(0, True, 0x4A, b"x"),
            "ack bool", "ack out of range")
    refusal(lambda: D.build_frame(0, 0, 256, b""),
            "ftype over", "ftype out of range")
    refusal(lambda: D.build_frame(0, 0, 0x77, b""),
            "ftype unknown", "ftype not a known frame type")
    refusal(lambda: D.build_frame(0, 0, 0x4A, "x"),
            "payload str", "payload type invalid")
    refusal(lambda: D.build_frame(0, 0, 0x4A, None),
            "payload None", "payload type invalid")
    check_eq(D.parse_frame(
        D.build_frame(2, 3, 0x4A, bytearray(b"hi")))["payload"],
        b"hi", "bytearray payload build")
    # build_message exact bytes and boundaries.
    check_eq(D.build_message(1, 2, b""),
             b"p\x01\x02\x06\x00\x00\x00", "empty message bytes")
    check_eq(D.build_message(0x31, 3, b"ab"),
             b"p\x31\x03\x08\x00\x00\x00ab", "message bytes")
    check_eq(D.build_message(255, 255, b"")[:3], b"p\xff\xff",
             "message major/minor max")
    refusal(lambda: D.build_message(256, 2, b""),
            "major over", "message major out of range")
    refusal(lambda: D.build_message(1, -1, b""),
            "minor negative", "message minor out of range")
    refusal(lambda: D.build_message(True, 2, b""),
            "major bool", "message major out of range")
    refusal(lambda: D.build_message(1, 2, "not-bytes"),
            "body str", "message body type invalid")
    # Chat builders: the witness surface itself.
    check_eq(D.build_dm_chat("hi"),
             b"p\x09\x0e\x02\x00\x00\x00hi", "dm chat bytes")
    check_eq(D.build_chat(9, 1, "hi"),
             b"p\x09\x01\x02\x00\x00\x00hi", "talk chat bytes")
    check_eq(D.build_chat(9, 14, ""),
             b"p\x09\x0e\x00\x00\x00\x00", "empty chat bytes")
    check_eq(D.build_chat(9, 14, "hi", inner_len=False),
             b"p\x09\x0ehi", "raw chat bytes")
    check_eq(D.build_chat(9, 14, "é"),
             b"p\x09\x0e\x02\x00\x00\x00" + "é".encode(),
             "non-ascii chat byte length")
    # Direction binding: built chat is client-to-server
    # (lowercase p) and does not mint; the server echo form
    # (uppercase P, same body) does. Raw variant does not.
    built = D.build_dm_chat("hello")
    check_eq(D.is_chat_witness(built, "hello"), False,
             "built dm chat does not witness itself")
    check_eq(D.is_chat_witness(b"P" + built[1:], "hello"),
             True, "server echo form witnesses")
    check_eq(D.is_chat_witness(
        b"P" + D.build_chat(9, 14, "hello",
                            inner_len=False)[1:], "hello"),
        False, "raw chat echo does not witness")
    refusal(lambda: D.build_chat(256, 1, "hi"),
            "chat major over", "chat major out of range")
    refusal(lambda: D.build_chat(9, True, "hi"),
            "chat minor bool", "chat minor out of range")
    refusal(lambda: D.build_chat(9, 14, b"hi"),
            "chat text bytes", "chat text type invalid")
    refusal(lambda: D.build_dm_chat(None),
            "dm chat None", "chat text type invalid")


def tracker_state(t):
    return (t.last_ack, frozenset(t.seen), t.pruned,
            t.nonzero_start)


def test_ack_tracker():
    for bad, label in ((0, "window zero"), (-1, "window neg"),
                       (True, "window bool"),
                       (2.0, "window float"),
                       (32769, "window over")):
        refusal(lambda bad=bad: D.AckTracker(window=bad),
                label, "ack window out of range")
    check_eq(D.AckTracker(window=1).window, 1, "window min")
    check_eq(D.AckTracker(window=32768).window, 32768,
             "window max")
    check_eq(D.AckTracker().window, 4096, "window default")
    # Nonzero start: no ack minted for unseen ids.
    t = D.AckTracker(window=2)
    check_eq(t.observe(5, 0x4A), 0xFFFF, "nonzero start ack")
    check_eq(t.nonzero_start, 5, "nonzero start recorded")
    check_eq(t.observe(6, 0x4A), 0xFFFF, "buffered ack held")
    before = tracker_state(t)
    refusal(lambda: t.observe(7, 0x4A), "window exceeded",
            "ack window exceeded")
    check_eq(tracker_state(t), before,
             "state unchanged after window refusal")
    # Alias / malformed ids refuse, state unchanged.
    refusal(lambda: t.observe(65536, 0x4A), "alias id",
            "frame_id out of range")
    refusal(lambda: t.observe(True, 0x4A), "bool id",
            "frame_id out of range")
    refusal(lambda: t.observe(0, 256), "ftype over",
            "ftype out of range")
    check_eq(tracker_state(t), before,
             "state unchanged after malformed observes")
    # Control and unknown non-data types are ignored (the
    # unknown-type silence is a pinned residual), but their
    # ids are still range-checked first.
    check_eq(t.observe(9, 0x10), 0xFFFF, "control ignored")
    check_eq(t.observe(9, 0x77), 0xFFFF,
             "residual unknown type ignored")
    refusal(lambda: t.observe(65536, 0x10),
            "control alias id", "frame_id out of range")
    check_eq(tracker_state(t), before,
             "state unchanged after ignored observes")
    # Out-of-order fill advances per step, seen drains.
    t2 = D.AckTracker(window=3)
    check_eq(t2.observe(2, 0x4A), 0xFFFF, "ooo step 2 ack")
    check_eq(sorted(t2.seen), [2], "ooo step 2 seen")
    check_eq(t2.observe(1, 0x4A), 0xFFFF, "ooo step 1 ack")
    check_eq(sorted(t2.seen), [1, 2], "ooo step 1 seen")
    check_eq(t2.observe(3, 0x4A), 0xFFFF, "ooo step 3 ack")
    check_eq(sorted(t2.seen), [1, 2, 3], "ooo step 3 seen")
    check_eq(t2.observe(0, 0x4A), 3, "gap fill advances to 3")
    check_eq(sorted(t2.seen), [], "seen drained on advance")
    check_eq(t2.nonzero_start, 2, "ooo nonzero start kept")
    # Duplicate of a buffered id is a no-op.
    t3 = D.AckTracker()
    t3.observe(1, 0x4A)
    before3 = tracker_state(t3)
    check_eq(t3.observe(1, 0x4A), 0xFFFF, "duplicate buffered")
    check_eq(tracker_state(t3), before3,
             "duplicate buffered state identity")
    # Residual: re-observing an already-acked id buffers it;
    # the next advance prunes it and counts the prune.
    check_eq(t2.observe(0, 0x4A), 3, "re-observe acked ack")
    check_eq(sorted(t2.seen), [0], "residual acked id buffered")
    check_eq(t2.observe(4, 0x4A), 4, "advance after re-observe")
    check_eq(sorted(t2.seen), [], "prune drains acked id")
    check_eq(t2.pruned, 1, "prune counted")
    # In-order run: per-step last_ack.
    t4 = D.AckTracker()
    for i in range(4):
        check_eq(t4.observe(i, 0x0A), i, "in-order ack %d" % i)
    check_eq(t4.nonzero_start, None, "zero start not nonzero")
    check_eq(sorted(t4.seen), [], "in-order seen empty")
    # Small-window prune identity: buffered future ids are
    # never silently dropped to make room.
    t5 = D.AckTracker(window=2)
    t5.observe(1, 0x4A)
    t5.observe(2, 0x4A)
    refusal(lambda: t5.observe(3, 0x4A), "small window full",
            "ack window exceeded")
    check_eq(sorted(t5.seen), [1, 2], "buffered ids kept")
    check_eq(t5.observe(0, 0x4A), 2, "small window gap fill")
    # Wrap: last_ack rolls 65535 -> 0 with a buffered 0.
    t6 = D.AckTracker()
    t6.last_ack = 0xFFFE
    t6._started = True
    check_eq(t6.observe(0, 0x4A), 0xFFFE, "wrap buffered 0")
    check_eq(t6.observe(0xFFFF, 0x4A), 0, "wrap advance to 0")
    check_eq(sorted(t6.seen), [], "wrap seen drained")
    check_eq(t6.observe(1, 0x4A), 1, "wrap continues")
    check_eq(t6.observe(3, 0x4A), 1, "wrap gap held")
    check_eq(t6.observe(2, 0x4A), 3, "wrap gap filled")


class FakeSock:
    instances = []

    def __init__(self, family=None, kind=None):
        self.queue = []
        self.sent = []
        self.timeout = None
        self.timeout_sets = []
        self.bound = None
        self.closed = 0
        FakeSock.instances.append(self)

    def bind(self, addr):
        self.bound = addr

    def settimeout(self, v):
        self.timeout = v
        self.timeout_sets.append(v)

    def gettimeout(self):
        return self.timeout

    def getsockname(self):
        return ("127.0.0.1", 42424)

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, n):
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def close(self):
        self.closed += 1


@contextlib.contextmanager
def fake_net(resolved="127.0.0.1"):
    """Inject resolver + socket factory; restore after."""
    calls = []
    real_resolve = D.socket.gethostbyname
    real_socket = D.socket.socket
    FakeSock.instances = []

    def resolve(host):
        calls.append(host)
        if isinstance(resolved, Exception):
            raise resolved
        return resolved

    D.socket.gethostbyname = resolve
    D.socket.socket = FakeSock
    try:
        yield calls
    finally:
        D.socket.gethostbyname = real_resolve
        D.socket.socket = real_socket


def test_session():
    # Constructor validation happens before any resolve/bind.
    with fake_net() as calls:
        for kwargs, label, needle in (
                (dict(host=" 127.0.0.1", port=5122),
                 "host leading space", "host invalid"),
                (dict(host="", port=5122),
                 "host empty", "host invalid"),
                (dict(host=None, port=5122),
                 "host None", "host invalid"),
                (dict(host="127.0.0.1", port=0),
                 "port zero", "port out of range"),
                (dict(host="127.0.0.1", port=65536),
                 "port over", "port out of range"),
                (dict(host="127.0.0.1", port=True),
                 "port bool", "port out of range"),
                (dict(host="127.0.0.1", port=5122, timeout=0),
                 "timeout zero", "timeout invalid"),
                (dict(host="127.0.0.1", port=5122, timeout=121),
                 "timeout over", "timeout invalid"),
                (dict(host="127.0.0.1", port=5122,
                      timeout=float("nan")),
                 "timeout nan", "timeout invalid"),
                (dict(host="127.0.0.1", port=5122, timeout=True),
                 "timeout bool", "timeout invalid")):
            refusal(lambda kwargs=kwargs: D.NWNSession(**kwargs),
                    label, needle)
        check_eq(calls, [], "no resolve on invalid ctor")
        check_eq(FakeSock.instances, [], "no bind on invalid ctor")
    # Resolution failure is a named refusal, no socket made.
    with fake_net(resolved=OSError("dns down")):
        refusal(lambda: D.NWNSession("example.invalid", 5122),
                "resolve failure", "host resolution failed")
        check_eq(FakeSock.instances, [],
                 "no socket on resolve failure")
    with fake_net() as calls:
        sess = D.NWNSession("localhost", 5122, timeout=1.0)
        check_eq(calls, ["localhost"], "resolved exactly once")
        check_eq(sess.addr, ("127.0.0.1", 5122), "addr pinned")
        check_eq(sess.stray_datagrams, 0, "stray starts zero")
        check_eq(sess.wrong_session_datagrams, 0,
                 "wrong-session starts zero")
        check_eq(sess.kx, None, "kx starts None")
        check_eq(sess.session_id, None, "session id starts None")
        sock = sess.sock
        check_eq(sock.bound, ("0.0.0.0", 0), "bound ephemeral")
        check_eq(sock.timeout, 1.0, "timeout set at ctor")
        check_eq(sess.local_port, 42424, "local port readback")
        # Stray matrix: wrong port, wrong IP, then real.
        sock.queue = [(b"stray1", ("127.0.0.1", 9999)),
                      (b"stray2", ("10.0.0.9", 5122)),
                      (b"stray3", ("10.0.0.9", 9999)),
                      (b"real", ("127.0.0.1", 5122))]
        check_eq(sess._recv(), b"real", "real after strays")
        check_eq(sess.stray_datagrams, 3, "three strays counted")
        # Residual: _recv shrank the timeout to the deadline
        # and did not restore the ctor value.
        check(sock.timeout is not None and sock.timeout < 1.0,
              "residual _recv timeout not restored")
        # Deadline already exceeded: named socket.timeout,
        # queue untouched.
        sock.timeout = 0
        sock.queue = [(b"real", ("127.0.0.1", 5122))]
        check_raises(sess._recv, socket.timeout,
                     "deadline exceeded", "recv deadline")
        check_eq(len(sock.queue), 1, "deadline queue untouched")
        # Socket timeout from below propagates, stray count
        # identity.
        sock.timeout = 5.0
        sock.queue = [(b"stray", ("127.0.0.1", 9999)),
                      socket.timeout("dead")]
        check_raises(sess._recv, socket.timeout,
                     "underlying timeout", "dead")
        check_eq(sess.stray_datagrams, 4,
                 "stray before timeout counted")
        # close() is idempotent even if the socket raises.
        sess.close()
        check_eq(sock.closed, 1, "close once")

        class ExplodingSock(FakeSock):
            def close(self):
                raise OSError("already gone")
        sess.sock = ExplodingSock()
        sess.close()
        check(True, "close swallows socket error")
        sess.close()
        check(True, "close idempotent")


class FakeKX:
    def __init__(self, pk, sk, psk=None):
        self.pk = pk
        self.psk = psk
        self.session = (b"rx-key", b"tx-key")
        self.finished_with = None

    def packet1(self):
        return b"P1" * 16

    def finish(self, packet2):
        self.finished_with = packet2
        return b"P3" * 24


@contextlib.contextmanager
def fake_kx():
    real_keygen = D.hydrogen.keygen
    real_xx = D.XXClient
    D.hydrogen.keygen = lambda: (b"pk", b"sk")
    D.XXClient = FakeKX
    try:
        yield
    finally:
        D.hydrogen.keygen = real_keygen
        D.XXClient = real_xx


def test_handshake_and_plaintext():
    with fake_net(), fake_kx():
        # Success path: BNK1/BNK3 sent to addr, session set.
        sess = D.NWNSession("127.0.0.1", 5122, timeout=1.0)
        sess.sock.queue = [(b"BNK2" + b"x" * 80,
                            ("127.0.0.1", 5122)),
                           (b"BNK4" + b"SID!", ("127.0.0.1", 5122))]
        check_eq(sess.handshake(), (b"rx-key", b"tx-key"),
                 "handshake returns session keys")
        check_eq(sess.session_id, b"SID!", "session id pinned")
        check(sess.kx is not None, "kx set on success")
        check_eq(sess.kx.psk, None, "NULL psk")
        check_eq(sess.kx.finished_with, b"x" * 80,
                 "packet2 body handed to finish")
        sent = [d for d, _ in sess.sock.sent]
        check_eq(sent[0], b"BNK1" + b"P1" * 16, "BNK1 sent")
        check_eq(sent[1], b"BNK3" + b"P3" * 24, "BNK3 sent")
        check_eq([a for _, a in sess.sock.sent],
                 [("127.0.0.1", 5122)] * 2, "handshake addr")
        # Second handshake refuses, state identity.
        kx_before = sess.kx
        refusal(sess.handshake, "handshake twice",
                "handshake already done")
        check(sess.kx is kx_before, "kx identity after refusal")
        check_eq(sess.session_id, b"SID!",
                 "session id identity after refusal")
        # Plaintext binding with injected secretbox.
        real_enc = D.secretbox_encrypt
        real_dec = D.secretbox_decrypt
        enc_calls = []
        D.secretbox_encrypt = (
            lambda plain, mid, ctx, key:
            enc_calls.append((plain, mid, ctx, key))
            or b"CIPHER:" + plain)
        D.secretbox_decrypt = (
            lambda cipher, mid, ctx, key: cipher[7:])
        try:
            sess.send_plaintext(b"hello")
            check_eq(sess.sock.sent[-1][0],
                     b"\x49SID!CIPHER:hello",
                     "plaintext wire shape")
            check_eq(enc_calls,
                     [(b"hello", 0, D.PLAYER_CTX, b"tx-key")],
                     "encrypt bound to tx key ctx msg 0")
            # Wrong-session datagrams skipped and counted,
            # timeout restored afterwards.
            sess.sock.timeout = 7.0
            sess.sock.queue = [
                (b"\x49XXXXCIPHER:no", ("127.0.0.1", 5122)),
                (b"short", ("127.0.0.1", 5122)),
                (b"\x49SID!CIPHER:yes", ("127.0.0.1", 5122))]
            check_eq(sess.recv_plaintext(timeout=2.0), b"yes",
                     "recv plaintext after wrong-session")
            check_eq(sess.wrong_session_datagrams, 2,
                     "wrong-session counted")
            check_eq(sess.sock.timeout, 7.0,
                     "recv plaintext timeout restored")
        finally:
            D.secretbox_encrypt = real_enc
            D.secretbox_decrypt = real_dec
        # Failure causes: each leaves kx/session_id None and
        # is retryable; exception type/reason pinned.
        cases = (
            ("BNK2 wrong magic",
             [(b"XXXX" + b"x" * 80, ("127.0.0.1", 5122))],
             D.ProtocolRefusal, "BNK2 shape invalid"),
            ("BNK2 short",
             [(b"BNK2" + b"x" * 10, ("127.0.0.1", 5122))],
             D.ProtocolRefusal, "BNK2 shape invalid"),
            ("BNK4 wrong magic",
             [(b"BNK2" + b"x" * 80, ("127.0.0.1", 5122)),
              (b"XXXXSID!", ("127.0.0.1", 5122))],
             D.ProtocolRefusal, "BNK4 shape invalid"),
            ("BNK4 long",
             [(b"BNK2" + b"x" * 80, ("127.0.0.1", 5122)),
              (b"BNK4" + b"SID!extra", ("127.0.0.1", 5122))],
             D.ProtocolRefusal, "BNK4 shape invalid"),
            ("recv timeout",
             [socket.timeout("dead")],
             socket.timeout, "dead"))
        for label, queue, exc, needle in cases:
            s2 = D.NWNSession("127.0.0.1", 5122, timeout=1.0)
            s2.sock.queue = list(queue)
            check_raises(s2.handshake, exc, label, needle)
            check_eq(s2.kx, None, label + " kx None")
            check_eq(s2.session_id, None,
                     label + " session id None")
            # Retryable: a good queue now succeeds.
            s2.sock.queue = [(b"BNK2" + b"x" * 80,
                              ("127.0.0.1", 5122)),
                             (b"BNK4" + b"SID!",
                              ("127.0.0.1", 5122))]
            check_eq(s2.handshake(), (b"rx-key", b"tx-key"),
                     label + " retry succeeds")
        # Plaintext before handshake refuses both ways.
        s3 = D.NWNSession("127.0.0.1", 5122, timeout=1.0)
        refusal(lambda: s3.send_plaintext(b"x"),
                "send before handshake", "session not established")
        refusal(lambda: s3.recv_plaintext(),
                "recv before handshake", "session not established")
        check_eq(s3.sock.sent, [], "nothing sent pre-handshake")


def gate_args(**over):
    base = dict(gate=True, pair_test=False, replay_bncs=None,
                chat_sweep=False, chat_f=False, flood=None,
                hold=0, port=5122, host="127.0.0.1",
                account="dm", chat_text="hi", public_id="GOOD1",
                pass_file="/nonexistent/pass",
                cdkey_ini="/nonexistent/cdkey.ini")
    base.update(over)
    return types.SimpleNamespace(**base)


def run_gate_captured(args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = D.run_gate(args)
    return rc, out.getvalue(), err.getvalue()


def test_gate_and_validators():
    # FAIL stamp captured: rc, stdout, stderr exact; no
    # traceback, no reason, no secret material.
    rc, out, err = run_gate_captured(gate_args())
    check_eq(rc, 1, "gate missing pass rc")
    check_eq(out, "", "gate missing pass stdout")
    check_eq(err, "gate FAIL: FileNotFoundError\n",
             "gate FAIL stamp exact")
    check("Traceback" not in err, "gate no traceback")
    # Invalid modes: reason is swallowed, only type stamped
    # (pinned residual).
    rc, out, err = run_gate_captured(gate_args(pair_test=True))
    check_eq((rc, out, err),
             (1, "", "gate FAIL: ProtocolRefusal\n"),
             "gate invalid modes stamp")
    with tempfile.TemporaryDirectory() as td:
        pass_file = os.path.join(td, "pass")
        with open(pass_file, "w") as f:
            f.write("  fixture-pass-value\n")
        # Pass present, cdkey missing: still nothing printed.
        rc, out, err = run_gate_captured(
            gate_args(pass_file=pass_file))
        check_eq((rc, out, err),
                  (1, "", "gate FAIL: ProtocolRefusal\n"),
                  "gate missing cdkey stamp")
        # Valid cdkey fixture: length printed, token never.
        token = "-".join(["ABCDE"] * 7)
        ini = os.path.join(td, "cdkey.ini")
        with open(ini, "w") as f:
            f.write("[CDKEY]\nKey1=" + token + "\n")
        real_session = D.NWNSession

        def exploding_session(host, port):
            raise D.ProtocolRefusal("session refused fixture")
        D.NWNSession = exploding_session
        try:
            rc, out, err = run_gate_captured(gate_args(
                pass_file=pass_file, cdkey_ini=ini))
        finally:
            D.NWNSession = real_session
        check_eq(rc, 1, "gate session refusal rc")
        check_eq(err, "gate FAIL: ProtocolRefusal\n",
                 "gate session refusal stamp")
        check("cdkey token loaded (length 41" in out,
              "gate prints token length")
        check(token not in out and token not in err,
              "gate never prints token")
        check("fixture-pass-value" not in out + err,
              "gate never prints password")
        check("GOOD1" in out, "gate prints public id")
    # validate_hold matrix.
    check_eq(D.validate_hold(0), 0.0, "hold zero")
    check_eq(D.validate_hold(3600), 3600.0, "hold max")
    check_eq(D.validate_hold(1.5), 1.5, "hold float")
    for bad in (-1, 3600.1, True, "5", None,
                float("nan"), float("inf")):
        refusal(lambda bad=bad: D.validate_hold(bad),
                "hold %r" % (bad,), "hold invalid")
    # validate_account matrix.
    check_eq(D.validate_account("a" * 64), "a" * 64,
             "account 64")
    check_eq(D.validate_account("dm-1_!"), "dm-1_!",
             "account punctuation")
    for bad in ("", "a" * 65, "bad acct", "é", None, 7,
                "a\tb"):
        refusal(lambda bad=bad: D.validate_account(bad),
                "account %r" % (bad,), "account charset invalid")
    # validate_password: only emptiness/type pinned.
    check_eq(D.validate_password(" "), " ", "password space ok")
    check_eq(D.validate_password("x"), "x", "password ok")
    for bad in ("", None, 7, b"x"):
        refusal(lambda bad=bad: D.validate_password(bad),
                "password %r" % (bad,), "password empty")
    # validate_chat_text: byte-counted cap.
    check_eq(D.validate_chat_text("x" * 248), "x" * 248,
             "chat 248 ascii")
    check_eq(D.validate_chat_text("é" * 124), "é" * 124,
             "chat 248 bytes non-ascii")
    refusal(lambda: D.validate_chat_text("x" * 249),
            "chat 249 ascii", "chat text too long")
    refusal(lambda: D.validate_chat_text("é" * 125),
            "chat 250 bytes non-ascii", "chat text too long")
    for bad in ("", None, 7):
        refusal(lambda bad=bad: D.validate_chat_text(bad),
                "chat %r" % (bad,), "chat text empty")
    # validate_modes matrix.
    check_eq(D.validate_modes(gate_args()), None, "gate mode ok")
    check_eq(D.validate_modes(gate_args(
        gate=False, pair_test=True, flood="f.txt")), None,
        "pair+flood ok")
    check_eq(D.validate_modes(gate_args(
        gate=False, replay_bncs="r.txt")), None, "replay ok")
    check_eq(D.validate_modes(gate_args(
        gate=False, public_id="")), None,
        "no-mode skips public id")
    refusal(lambda: D.validate_modes(
        gate_args(pair_test=True)), "gate+pair",
        "mode flags are mutually exclusive")
    refusal(lambda: D.validate_modes(
        gate_args(replay_bncs="r.txt")), "gate+replay",
        "mode flags are mutually exclusive")
    refusal(lambda: D.validate_modes(gate_args(
        gate=False, pair_test=True, replay_bncs="r.txt")),
        "pair+replay", "mode flags are mutually exclusive")
    refusal(lambda: D.validate_modes(gate_args(
        chat_sweep=True, chat_f=True)), "sweep+f",
        "chat variant flags are mutually exclusive")
    refusal(lambda: D.validate_modes(gate_args(
        gate=False, chat_sweep=True)), "sweep without gate",
        "chat variants require --gate")
    refusal(lambda: D.validate_modes(gate_args(
        gate=False, flood="f.txt")), "flood without mode",
        "flood requires --gate or --pair-test")
    refusal(lambda: D.validate_modes(gate_args(hold=-1)),
            "modes hold", "hold invalid")
    refusal(lambda: D.validate_modes(gate_args(port=0)),
            "modes port", "port out of range")
    refusal(lambda: D.validate_modes(gate_args(host="  ")),
            "modes host", "host invalid")
    refusal(lambda: D.validate_modes(gate_args(account="")),
            "modes account", "account charset invalid")
    refusal(lambda: D.validate_modes(gate_args(chat_text="")),
            "modes chat", "chat text empty")
    refusal(lambda: D.validate_modes(gate_args(public_id="")),
            "modes public id", "public_id charset invalid")


def flood_frame(fid):
    return D.build_frame(fid, 0xFFFF, 0x4A, b"p\x01\x00")


def write_flood(td, text):
    path = os.path.join(td, "flood.txt")
    with open(path, "w", newline="") as f:
        f.write(text)
    return path


def test_flood():
    with tempfile.TemporaryDirectory() as td:
        f10, f11 = flood_frame(10), flood_frame(11)
        path = write_flood(td, f10.hex() + "\n" + f11.hex()
                           + "\n")
        frames = D.load_flood_frames(path)
        check_eq(frames, [f10, f11], "flood frames readback")
        check_eq(D.flood_next_id(frames), 12,
                 "next id from ids not len")
        # Single frame, blank lines, CRLF, uppercase hex.
        path = write_flood(td, "\n\n" + f10.hex() + "\n\n")
        check_eq(D.load_flood_frames(path), [f10],
                 "single frame blank lines")
        path = write_flood(td, f10.hex().upper() + "\r\n"
                           + f11.hex().upper() + "\r\n")
        check_eq(D.load_flood_frames(path), [f10, f11],
                 "uppercase CRLF flood")
        # No trailing newline.
        path = write_flood(td, f10.hex())
        check_eq(D.load_flood_frames(path), [f10],
                 "no trailing newline")
        # Empty and blank-only files.
        refusal(lambda: D.load_flood_frames(
            write_flood(td, "")), "empty flood",
            "flood file empty")
        refusal(lambda: D.load_flood_frames(
            write_flood(td, "\n \n\n")), "blank flood",
            "flood file empty")
        # Hex shape refusals, reason pinned.
        for text, label in (
                (f10.hex()[:8] + " " + f10.hex()[8:] + "\n",
                 "space hex"),
                (f10.hex() + "a\n", "odd hex"),
                ("zz" + f10.hex()[2:] + "\n", "non-hex"),
                ("ab" * 268 + "\n", "hex too long")):
            refusal(lambda text=text: D.load_flood_frames(
                write_flood(td, text)), label,
                "flood frame hex invalid")
        # Valid hex that is not a valid frame: structural
        # gate reason surfaces.
        flipped = bytearray(f10)
        flipped[-1] ^= 1
        refusal(lambda: D.load_flood_frames(
            write_flood(td, bytes(flipped).hex() + "\n")),
            "hex not a valid frame", "frame checksum invalid")
        # Duplicate / non-contiguous, state-free refusals.
        refusal(lambda: D.load_flood_frames(write_flood(
            td, f10.hex() + "\n" + f10.hex() + "\n")),
            "duplicate ids", "flood frame ids duplicate")
        f13 = flood_frame(13)
        refusal(lambda: D.load_flood_frames(write_flood(
            td, f10.hex() + "\n" + f13.hex() + "\n")),
            "non-contiguous", "flood frame ids not contiguous")
        # Out-of-order contiguous ids load (sorted check).
        path = write_flood(td, f11.hex() + "\n" + f10.hex()
                           + "\n")
        check_eq(D.load_flood_frames(path), [f11, f10],
                 "out-of-order contiguous loads")
        check_eq(D.flood_next_id([f11, f10]), 12,
                 "next id out-of-order")
        # Wrap: 65534,65535 loads, next rolls to 0.
        f34, f35 = flood_frame(65534), flood_frame(65535)
        path = write_flood(td, f34.hex() + "\n" + f35.hex()
                           + "\n")
        check_eq(D.load_flood_frames(path), [f34, f35],
                 "wrap-edge flood loads")
        check_eq(D.flood_next_id([f34, f35]), 0,
                 "next id wraps to 0")
        # Residual: ids wrapping 65535 -> 0 refused as
        # non-contiguous by the loader.
        f0 = flood_frame(0)
        refusal(lambda: D.load_flood_frames(write_flood(
            td, f35.hex() + "\n" + f0.hex() + "\n")),
            "residual wrap sequence refused",
            "flood frame ids not contiguous")
    # flood_next_id direct legs.
    refusal(lambda: D.flood_next_id([]), "next empty",
            "flood frame ids duplicate")
    refusal(lambda: D.flood_next_id([flood_frame(10)] * 2),
            "next duplicate", "flood frame ids duplicate")
    refusal(lambda: D.flood_next_id(
        [flood_frame(65535), flood_frame(0)]),
        "next collides", "flood next id collides")
    # Residual: contiguity not checked by flood_next_id.
    check_eq(D.flood_next_id(
        [flood_frame(10), flood_frame(13)]), 14,
        "residual next id ignores gap")


def test_limiter_and_source_shape():
    lim = D.ControlRateLimiter(min_interval=10)
    check_eq(lim.allow(now=100.0), True, "limiter first")
    check_eq(lim.allow(now=101.0), False, "limiter inside")
    check_eq(lim.suppressed, 1, "suppressed counted")
    check_eq(lim.allow(now=109.999), False,
             "limiter just inside boundary")
    check_eq(lim.allow(now=110.0), True,
             "limiter exact boundary allowed")
    # Residual: suppressed never resets after an allow.
    check_eq(lim.suppressed, 2, "residual suppressed cumulative")
    # Backwards clock is suppressed, last_reply unmoved.
    check_eq(lim.allow(now=105.0), False, "backwards clock")
    check_eq(lim.last_reply, 110.0, "last reply unmoved")
    check_eq(lim.allow(now=120.0), True, "boundary again")
    # Zero interval: same instant allowed, backwards not.
    lim0 = D.ControlRateLimiter(min_interval=0)
    check_eq(lim0.allow(now=5.0), True, "zero interval first")
    check_eq(lim0.allow(now=5.0), True, "zero interval same")
    check_eq(lim0.allow(now=4.0), False,
             "zero interval backwards")
    # Residuals: negative/bool intervals accepted, None
    # interval and str clock raise TypeError.
    check_eq(D.ControlRateLimiter(
        min_interval=-5).allow(now=0.0), True,
        "residual negative interval")
    limb = D.ControlRateLimiter(min_interval=True)
    check_eq(limb.allow(now=10.0), True, "bool interval first")
    check_eq(limb.allow(now=10.5), False,
             "bool interval acts as 1")
    check_raises(lambda: D.ControlRateLimiter(
        min_interval=None).allow(now=1.0), TypeError,
        "residual None interval TypeError")
    check_raises(lambda: D.ControlRateLimiter().allow(now="x"),
                 TypeError, "residual str clock TypeError")
    check_eq(D.ControlRateLimiter().min_interval, 0.25,
             "default interval")
    # Pair-verdict ordering via AST: the chat_seen verdict
    # If precedes the wt.is_alive If inside run_pair_test,
    # and the join budget is PAIR_HOLD_SECONDS + 30.
    with open(os.path.join(PROTO, "dm_client.py"),
              encoding="utf-8") as f:
        tree = ast.parse(f.read())
    pair = [n for n in tree.body
            if isinstance(n, ast.FunctionDef)
            and n.name == "run_pair_test"]
    check_eq(len(pair), 1, "run_pair_test defined once")
    ifs = [n for n in ast.walk(pair[0])
           if isinstance(n, ast.If)]
    chat_ifs = [n.lineno for n in ifs
                if "chat_seen" in ast.dump(n.test)]
    alive_ifs = [n.lineno for n in ifs
                 if "is_alive" in ast.dump(n.test)]
    check_eq(len(chat_ifs), 1, "one chat_seen verdict If")
    check_eq(len(alive_ifs), 1, "one is_alive verdict If")
    check(chat_ifs[0] < alive_ifs[0],
          "chat verdict before thread-alive verdict")
    joins = [n for n in ast.walk(pair[0])
             if isinstance(n, ast.Call)
             and isinstance(n.func, ast.Attribute)
             and n.func.attr == "join"
             and isinstance(n.func.value, ast.Name)
             and n.func.value.id == "wt"]
    check_eq(len(joins), 1, "one join call")
    timeout_dump = ast.dump(joins[0].keywords[0].value)
    check("PAIR_HOLD_SECONDS" in timeout_dump
          and "30" in timeout_dump, "join budget shape")
    check_eq(D.PAIR_HOLD_SECONDS, 55, "pair hold seconds")
    # Parse-error guard present in both hold loops (AST
    # string constants, not substring search).
    msgs = [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, str)
            and "too many parse errors" in n.value]
    check_eq(len(msgs), 2, "parse error guard both loops")


def test_kx_and_shim_subprocess():
    # kx_selftest executed, not substring-pinned. Without a
    # loadable libhydrogen it must FAIL-stamp rc 1; with one
    # it must PASS rc 0. Shape pinned either way, count fixed.
    proc = subprocess.run(
        [sys.executable, os.path.join(PROTO, "kx_selftest.py")],
        capture_output=True, text=True, cwd=ROOT)
    check(proc.returncode in (0, 1), "kx rc is 0 or 1")
    if proc.returncode == 0:
        check(proc.stdout.startswith("XX self-test PASS:"),
              "kx PASS line")
        check_eq(proc.stderr, "", "kx PASS stderr empty")
    else:
        check(proc.stderr.startswith("XX self-test FAIL: "),
              "kx FAIL stamp")
        check_eq(proc.stdout, "", "kx FAIL stdout empty")
    check("Traceback" not in proc.stdout + proc.stderr,
          "kx no traceback")
    # Shim identity: normal import re-exports the audited
    # implementation and leaves sys.path as it found it.
    code = ("import sys; sys.path.insert(0, sys.argv[1]);"
            "before = list(sys.path);"
            "import hydrogen;"
            "import os;"
            "impl = os.path.join(os.path.dirname(sys.argv[1]),"
            " 'src', 'nwn_dm_mcp', 'hydrogen.py');"
            "print('path-clean', sys.path == before);"
            "print('impl-match',"
            " os.path.realpath(hydrogen._impl.__file__)"
            " == os.path.realpath(impl));"
            "print('reexport', hydrogen.secretbox_encrypt"
            " is hydrogen._impl.secretbox_encrypt)")
    proc = subprocess.run(
        [sys.executable, "-c", code, PROTO],
        capture_output=True, text=True, cwd=ROOT)
    check_eq(proc.returncode, 0, "shim import rc")
    check_eq(proc.stdout,
             "path-clean True\nimpl-match True\n"
             "reexport True\n", "shim identity markers")
    check_eq(proc.stderr, "", "shim import stderr")
    # Shim refuses an already-loaded unaudited nwn_dm_mcp
    # before importing anything from it.
    code = ("import sys, types;"
            "fake = types.ModuleType('nwn_dm_mcp');"
            "fake.__file__ = '/tmp/elsewhere/nwn_dm_mcp"
            "/__init__.py';"
            "sys.modules['nwn_dm_mcp'] = fake;"
            "sys.path.insert(0, sys.argv[1]);"
            "import hydrogen")
    proc = subprocess.run(
        [sys.executable, "-c", code, PROTO],
        capture_output=True, text=True, cwd=ROOT)
    check_eq(proc.returncode, 1, "shim unaudited rc")
    check("already loaded from an unaudited tree"
          in proc.stderr, "shim unaudited reason")
    check_eq(proc.stdout, "", "shim unaudited stdout empty")


def main():
    test_harness()
    test_ack_witness()
    test_chat_witness()
    test_parser_builders()
    test_ack_tracker()
    test_session()
    test_handshake_and_plaintext()
    test_gate_and_validators()
    test_flood()
    test_limiter_and_source_shape()
    test_kx_and_shim_subprocess()
    check_eq(CHECKS[0], EXPECTED_CHECKS + 1,
             "exact check count plain and -O")
    print("test_prototype_dm_client_452: PASS (%d checks)"
          % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
