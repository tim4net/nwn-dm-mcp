#!/usr/bin/env python3
"""Dialog reply-echo parse: the (9, 12) frame, pinned against
the live Célie captures (INTERACT.md pass 21,
~/tapwork/celie_nine_twelve_body_0535.json on xps-1,
taptest3 / legalplayer3 on the spike, 2026-12-08 05:35 CT).

What the captures proved, and what this pins:
- One (9, 12) per accepted reply selection, zero at the
  open (3/3 opens draw zero; reply selections 10+/10 draw
  exactly one -- pass 20 empirical split, re-confirmed by
  this probe's kinds deltas).
- Layout (pass 20 desk read, CORRECTED against the wire):
  OBJECTID speaker twice (0xfffffff5 -- the dialog
  player's wire oid, identical to the (20, 1) header's
  third DWORD), plain length-prefixed CExoString (u32 len
  + the reply text verbatim -- NOT the total-prefixed
  locstring form the desk read named), 16-byte CResRef
  (empty/zero for Célie's replies), OBJECTID target
  (0x80004dd3 -- Célie's oid, high bit set, identical to
  the (20, 1) header's first two DWORDs), 1 trailing byte
  (0xa4/0xa0; pass 22 fragment decode: top 3 bits = bitpos
  5, bit 4 = the locstring BOOL (0), bit 3 = the Helper
  BOOL (0 in both captures), bit 2 = stale padding and
  the only bit that differs between the two captures).
  No separate BOOL byte is visible -- the pass-20
  WriteBOOL(0) is the fragment bit at tail bit 4, not a
  byte. Total length is 33 + len(text).
- The two bodies below are the probe's two selections:
  root reply 0 (bag topic, entry 1) and entry-1 reply 0
  (hub return, entry 7). Both texts match rgx_celie.dlg
  verbatim; quest state stayed 34 / taptest3 0.

Bodies below are verbatim from the capture (message body
only, without the 7-byte frame header). No connection
is made.

Run: python3 tests/test_dialog_reply_echo_parse.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_dialog_reply_echo_frame)

# (9, 12) after selecting root reply 0 ("Did you tie that new
# gris-gris bag on the oak?") -- 79 bytes, text len 46.
ECHO_BAG = (
    "f5fffffff5ffffff2e00000044696420796f7520746965207468617420"
    "6e657720677269732d6772697320626167206f6e20746865206f616b3f"
    "00000000000000000000000000000000d34d0080a4")

# (9, 12) after selecting entry-1 reply 0 ("Let me ask about
# something else.") -- 65 bytes, text len 32.
ECHO_HUB = (
    "f5fffffff5ffffff200000004c6574206d652061736b2061626f757420"
    "736f6d657468696e6720656c73652e000000000000000000000000"
    "00000000d34d0080a0")


def main():
    oid, text, resref, target, tail = parse_dialog_reply_echo_frame(
        ECHO_BAG)
    assert oid == 0xfffffff5, oid
    assert text == "Did you tie that new gris-gris bag on the oak?", text
    assert resref == b"\x00" * 16, resref
    assert target == 0x80004dd3, target
    assert tail == 0xa4, tail
    # Pass 22 fragment decode: top 3 bits = bitpos 5, bit 4 =
    # the locstring BOOL (0), bit 3 = the Helper BOOL (0 --
    # no per-reply variation is visible in the tail; the
    # bag/hub difference is stale padding at bit 2, which
    # is 1 here).
    assert (tail >> 5) == 5, tail
    assert (tail >> 4) & 1 == 0, tail
    assert (tail >> 3) & 1 == 0, tail
    assert (tail >> 2) & 1 == 1, tail

    oid, text, resref, target, tail = parse_dialog_reply_echo_frame(
        ECHO_HUB)
    assert oid == 0xfffffff5, oid
    assert text == "Let me ask about something else.", text
    assert resref == b"\x00" * 16, resref
    assert target == 0x80004dd3, target
    assert tail == 0xa0, tail
    # Pass 22 fragment decode: bitpos 5, locstring BOOL 0,
    # Helper BOOL 0, stale bit 2 = 0 (hub reply).
    assert (tail >> 5) == 5, tail
    assert (tail >> 4) & 1 == 0, tail
    assert (tail >> 3) & 1 == 0, tail
    assert (tail >> 2) & 1 == 0, tail

    # Bytes input works the same as hex.
    oid_b, text_b, resref_b, target_b, tail_b = (
        parse_dialog_reply_echo_frame(bytes.fromhex(ECHO_BAG)))
    assert oid_b == 0xfffffff5 and target_b == 0x80004dd3 \
        and tail_b == 0xa4, (oid_b, target_b, tail_b)
    assert text_b == "Did you tie that new gris-gris bag on the oak?", text_b
    assert resref_b == b"\x00" * 16, resref_b

    # Too-short bodies and length mismatches are rejected,
    # not misparsed.
    for bad in (b"", b"\x00" * 32,
                bytes.fromhex(ECHO_BAG)[:40],
                bytes.fromhex(ECHO_BAG)[:-1],
                bytes.fromhex(ECHO_BAG) + b"\x00"):
        try:
            parse_dialog_reply_echo_frame(bad)
        except ValueError:
            pass
        else:
            raise AssertionError(
                "bad (9, 12) body accepted: len %d" % len(bad))

    # Speaker oids that differ are rejected.
    diff = bytearray(bytes.fromhex(ECHO_BAG))
    diff[4] ^= 0x01
    try:
        parse_dialog_reply_echo_frame(bytes(diff))
    except ValueError:
        pass
    else:
        raise AssertionError("differing speaker oids accepted")

    print("test_dialog_reply_echo_parse: PASS")


if __name__ == "__main__":
    main()
