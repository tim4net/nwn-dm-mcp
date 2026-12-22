#!/usr/bin/env python3
"""Message-walk test: the in-world character message must be
found even when it is not the first message in a frame payload
(server frames bundle messages; checking only the first one
missed real in-world transitions).

Hardened per #484: every verdict is an explicit check() that
raises, never a bare assert, so the verdict survives python3 -O
(an AST leg scans this file for Assert nodes). Golden header
hex pins the length convention independently of the builder.
Embedded-signature skip, length boundary and lie matrix,
trailing-fragment and bare-message cases, the clean-vs-desync
contract (iter_message_kinds yields identical kinds; only
_message_walk end_pos distinguishes), exact-order direction
and duplicate cases, and the input-type / generator contract
are all pinned. No connection is made.

Run: python3 tests/test_session_messages.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import struct
import sys

ROOT = os.path.realpath(os.path.join(
    os.path.dirname(os.path.realpath(__file__)), ".."))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp.session import (  # noqa: E402
    _message_walk, iter_message_kinds)

CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError("check failed: " + label)


def expect_raises(exc, fn, label):
    CHECKS[0] += 1
    try:
        fn()
    except exc:
        return
    except Exception as e:  # noqa: BLE001
        raise AssertionError(
            label + ": wrong exception " + repr(e))
    raise AssertionError(label + ": no exception raised")


def msg(dirb, major, minor, body):
    return (dirb + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def hdr(dirb, major, minor, mlen):
    return dirb + bytes([major, minor]) + struct.pack("<I", mlen)


def kinds(payload):
    return list(iter_message_kinds(payload))


def main():
    # AST leg: no bare assert verdicts anywhere in this file.
    with open(os.path.realpath(__file__), "rb") as f:
        tree = ast.parse(f.read())
    check(not any(isinstance(n, ast.Assert)
                  for n in ast.walk(tree)),
          "no Assert nodes")

    status = msg(b"P", 0x01, 0x03, b"x" * 118)
    char = msg(b"P", 0x31, 0x03, b"y" * 43)
    settings = msg(b"P", 0x36, 0x01, b"z" * 20)

    # Golden bytes: header hex written by hand. Length counts
    # everything after the dir byte: status body 118 -> mlen
    # 124 (0x7c), char body 43 -> mlen 49 (0x31), settings
    # body 20 -> mlen 26 (0x1a). Builder output must match
    # these literals exactly, and the walker must read them.
    golden_status = bytes.fromhex("5001037c000000") + b"x" * 118
    golden_char = bytes.fromhex("50310331000000") + b"y" * 43
    golden_settings = bytes.fromhex("5036011a000000") + b"z" * 20
    check(status == golden_status, "golden status bytes")
    check(char == golden_char, "golden char bytes")
    check(settings == golden_settings, "golden settings bytes")
    check(kinds(golden_status) == [(0x50, 0x01, 0x03)],
          "golden single")
    check(kinds(golden_status + golden_char)
          == [(0x50, 0x01, 0x03), (0x50, 0x31, 0x03)],
          "golden bundled exact order")
    check(kinds(golden_settings + golden_status + golden_char)
          == [(0x50, 0x36, 0x01), (0x50, 0x01, 0x03),
              (0x50, 0x31, 0x03)],
          "golden triple exact order")

    # Embedded signature: a plausible P 31 03 header inside a
    # well-framed outer body must be skipped by declared
    # length, never minted as phantom evidence. Also a
    # truncated embedded signature at the end of the body.
    inner = hdr(b"P", 0x31, 0x03, 6)
    outer = msg(b"P", 0x01, 0x03, b"chat " + inner + b" tail")
    check(kinds(outer) == [(0x50, 0x01, 0x03)],
          "embedded signature skipped")
    outer2 = msg(b"P", 0x01, 0x03, b"name P\x31")
    check(kinds(outer2 + char)
          == [(0x50, 0x01, 0x03), (0x50, 0x31, 0x03)],
          "truncated embedded signature skipped")

    # Length-field boundary matrix. mlen below the 6-byte
    # floor never frames; exactly 6 is an empty body; 7 is a
    # one-byte body; declared past the end never frames, and
    # the exact-fit boundary does.
    for mlen in (0, 1, 5):
        check(kinds(hdr(b"P", 0x31, 0x03, mlen) + b"abcdef")
              == [], "mlen below floor " + str(mlen))
    check(kinds(hdr(b"P", 0x31, 0x03, 6))
          == [(0x50, 0x31, 0x03)], "mlen exactly 6 empty body")
    check(kinds(hdr(b"P", 0x31, 0x03, 7) + b"q")
          == [(0x50, 0x31, 0x03)], "mlen 7 one body byte")
    check(kinds(hdr(b"P", 0x31, 0x03, 7)) == [],
          "mlen 7 truncated by one")
    check(kinds(hdr(b"P", 0x31, 0x03, 0xFFFFFFFF)) == [],
          "mlen huge past end")
    check(kinds(hdr(b"P", 0x31, 0x03, 20)) == [],
          "header only, body truncated")

    # Length lies. Short lie desyncing into body bytes that do
    # not frame: only the first kind yields. Short lie landing
    # exactly on crafted framing bytes: the walker trusts the
    # declared length and yields the landed kind (pinned, so
    # callers know kinds alone are not evidence). Long lie
    # swallowing the next real message: only the first yields.
    short = hdr(b"P", 0x01, 0x03, 6) + b"ABCDEFG" + char
    check(kinds(short) == [(0x50, 0x01, 0x03)],
          "short lie desync stops")
    landed = hdr(b"P", 0x01, 0x03, 6) + hdr(b"P", 0x31, 0x03, 6)
    check(kinds(landed)
          == [(0x50, 0x01, 0x03), (0x50, 0x31, 0x03)],
          "short lie landing on framing yields landed kind")
    long_lie = hdr(b"P", 0x01, 0x03, 6 + len(char)) + char
    check(kinds(long_lie) == [(0x50, 0x01, 0x03)],
          "long lie swallows next message")

    # Truncated and trailing fragments. Empty and 2-byte
    # prefix, trailing 1-6 bytes after a valid message, a
    # trailing 7 zero bytes (mlen 0), and a schema-less bare
    # 3-byte message in front of a valid one (the valid header
    # is read as a length field and the walk stops).
    check(kinds(b"") == [], "empty payload")
    check(kinds(b"P\x31") == [], "two byte prefix")
    for k in range(1, 7):
        check(kinds(char + b"\x00" * k) == [(0x50, 0x31, 0x03)],
              "trailing fragment " + str(k))
    check(kinds(char + b"\x00" * 7) == [(0x50, 0x31, 0x03)],
          "trailing zero header mlen 0")
    check(kinds(b"P\x31\x03" + char) == [],
          "bare 3-byte message hides valid behind it")
    check(kinds(char + hdr(b"P", 0x01, 0x03, 20))
          == [(0x50, 0x31, 0x03)],
          "valid then truncated header")

    # Clean end vs desync contract: iter_message_kinds yields
    # identical kinds for a clean payload and one desyncing
    # after the same message; only _message_walk end_pos
    # distinguishes them. Callers acting on evidence must
    # inspect the remainder (the #343 rule).
    clean_entries, clean_end = _message_walk(char)
    desync_entries, desync_end = _message_walk(char + b"junk!")
    check(kinds(char) == kinds(char + b"junk!"),
          "kinds identical clean vs desync")
    check(clean_end == len(char), "clean end_pos at len")
    check(desync_end == len(char), "desync end_pos at junk")
    check(clean_entries == desync_entries
          and clean_entries[0][0] == 0
          and clean_entries[0][4] == len(char),
          "walk entries offset and total_len pinned")
    entries, end = _message_walk(status + char)
    check([e[0] for e in entries] == [0, len(status)]
          and end == len(status) + len(char),
          "bundled offsets and clean end")

    # Direction and kind values: walker does not filter or
    # normalise. Client direction p, an invalid direction
    # byte, kind 00/00, and duplicate kinds all yield as-is,
    # in exact wire order.
    check(kinds(msg(b"p", 0x31, 0x03, b"y" * 4))
          == [(0x70, 0x31, 0x03)], "client direction p")
    check(kinds(msg(b"\x00", 0x00, 0x00, b""))
          == [(0x00, 0x00, 0x00)], "invalid dir and kind 00/00")
    check(kinds(char + char + status)
          == [(0x50, 0x31, 0x03), (0x50, 0x31, 0x03),
              (0x50, 0x01, 0x03)], "duplicate kinds exact order")

    # Input types and generator contract. bytearray frames
    # identically; None and str raise TypeError; the result
    # is a lazy generator, partial consumption works, and a
    # second pass over the same generator is empty (callers
    # materialise once).
    check(kinds(bytearray(status + char))
          == [(0x50, 0x01, 0x03), (0x50, 0x31, 0x03)],
          "bytearray parity")
    expect_raises(TypeError,
                  lambda: kinds(None), "None raises TypeError")
    check(kinds("P\x31\x03") == [],
          "short str silently yields nothing")
    expect_raises(TypeError,
                  lambda: kinds("P\x31\x03" + "x" * 20),
                  "long str raises TypeError")
    gen = iter_message_kinds(status + char)
    check(next(gen) == (0x50, 0x01, 0x03), "generator first")
    check(list(gen) == [(0x50, 0x31, 0x03)],
          "generator remainder")
    check(list(gen) == [], "generator second pass empty")

    print("test_session_messages: PASS (%d checks)" % CHECKS[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
