#!/usr/bin/env python3
"""Dialog frame parses: the (20, 1) entry and (20, 2) replies
frames, pinned against the live Célie captures (INTERACT.md
passes 16-19, ~/tapwork/celie_dialog_reply_0305.json on xps-1,
taptest3 / legalplayer3 on the spike, 2026-12-08 03:05 CT).

What the captures proved, and what this pins:
- The (20, 2) per-reply DWORD is the reply's OWN index in
  the entry's FULL RepliesList -- the value the (20, 3)
  send takes (pass 18 proved the send live; pass 19 pinned
  the parse from the binary: SendDialogReplies builds
  array[k] = slot index of the k-th visible reply and the
  writer emits string-then-DWORD per reply). Pass 17's
  parse missed the gated-count DWORD in the header, which
  shifted every reply by one DWORD and made the index look
  like the PREVIOUS visible reply's slot -- the root frame
  below is the regression case for that shift (the old
  parse reads [0, 0, 2, 3, 4] with tail DWORD 6; the
  correct parse reads [0, 2, 3, 4, 6] with tail byte 0x40).
- The header is entry DWORD, player OBJECTID, visible
  count DWORD, gated-count DWORD (0 for Célie -- her two
  gated replies have +0x2c == 0, so none is stored).
- One trailing byte follows the last reply -- the CNWMessage
  FRAGMENT section (pass 22): top 3 bits = bitpos, the next
  bits are the sender's BOOLs in write order (2 header BOOLs
  + 1 locstring BOOL per reply), low bits of the last fragment
  byte are stale padding. Topic entries (2 replies) read
  bitpos 7 (0xe0 = header BOOLs 0, 0, locstring BOOLs 0, 0).
  Root/hub (5 replies) read 0x40 = frag[0] exactly (bitpos 2,
  all BOOLs 0); the predicted second fragment byte (0x00)
  is absent from the 283-byte witness bodies -- open
  question (pass 22), leading hypothesis is declared-length
  truncation by the tap.
- The (20, 1) entry is 3x OBJECTID, DWORD len, text, 1
  tail byte (pass 22 fragment section: bitpos 4, locstring
  BOOL 0, low 4 bits stale -- 0x80/0x81/0x83/0x84 seen);
  the len already excludes the tail byte.

Bodies below are verbatim from the capture (message body
only, without the 7-byte frame header). No connection
is made.

Run: python3 tests/test_dialog_replies_parse.py
"""
import os
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_dialog_entry_frame, parse_dialog_replies_frame)

# (20, 2) root entry 0, Célie, 5 visible replies.
ROOT_20_2 = (
    "00000000f5ffffff05000000000000002e00000044696420796f752074696520"
    "74686174206e657720677269732d6772697320626167206f6e20746865206f61"
    "6b3f00000000360000005768617420686176652070656f706c65206265656e"
    "20736179696e672061626f7574207468652064656164206c69766573746f63"
    "6b3f020000002d00000041726520666f6c6b7320627579696e6720636861726d"
    "7320616761696e73742074686520726f756761726f753f030000003e000000"
    "446f20796f75206b6e6f7720616e797468696e672061626f75742073696c7665"
    "72206672656967687420636f6d696e67207468726f75676820746f776e3f04"
    "0000001300000054686174277320616c6c20666f72206e6f772e0600000040")

# (20, 2) entry 1, Célie, 2 visible replies (topic entry).
ENTRY1_20_2 = (
    "01000000f5ffffff0200000000000000200000004c6574206d652061736b20"
    "61626f757420736f6d657468696e6720656c73652e00000000130000005468"
    "6174277320616c6c20666f72206e6f772e01000000e0")

# (20, 1) root entry 0, Célie.
ROOT_20_1 = (
    "d34d0080d34d0080f5ffffffa800000057656c6c2c206c6f6f6b2077686f2063"
    "7261776c6564206261636b20696e746f204d61726b6574205371756172652061"
    "6c6c206174206f6e63652e204275792061206c75636b7920726f6f74206265"
    "666f726520796f752074616c6b20746f206d652c2062656361757365207768"
    "617465766572277320747261696c696e6720796f7520697320616c72656164"
    "79207275696e696e67206d79206d6f726e696e672074726164652e81")


def main():
    # Root (20, 2): the regression case for the pass-17 shift.
    ei, replies, gated, tail = parse_dialog_replies_frame(ROOT_20_2)
    assert ei == 0, (ei, replies)
    assert gated == 0, gated
    assert tail == 0x40, tail
    # Pass 22 fragment decode: the tail byte IS frag[0] --
    # bitpos 2, header BOOLs 0, 0, locstring BOOLs 0, 0, 0.
    # (The predicted frag[1] = 0x00 is absent from the
    # 283-byte witness bodies -- open question, pass 22.)
    assert (tail >> 5) == 2, tail
    assert (tail >> 4) & 1 == 0, tail
    assert (tail >> 3) & 1 == 0, tail
    assert (tail >> 2) & 1 == 0, tail
    assert (tail >> 1) & 1 == 0, tail
    assert tail & 1 == 0, tail
    assert [i for i, _ in replies] == [0, 2, 3, 4, 6], replies
    assert replies[0][1].startswith("Did you tie that new gris-gris"), replies
    assert replies[4][1] == "That's all for now.", replies

    # Topic entry (20, 2): slots [0, 1], tail 0xe0.
    ei, replies, gated, tail = parse_dialog_replies_frame(ENTRY1_20_2)
    assert ei == 1, (ei, replies)
    assert gated == 0, gated
    assert tail == 0xe0, tail
    # Pass 22 fragment decode: bitpos 7, header BOOLs 0, 0,
    # locstring BOOLs 0, 0, stale bit 0.
    assert (tail >> 5) == 7, tail
    assert (tail >> 4) & 1 == 0, tail
    assert (tail >> 3) & 1 == 0, tail
    assert (tail >> 2) & 1 == 0, tail
    assert (tail >> 1) & 1 == 0, tail
    assert [i for i, _ in replies] == [0, 1], replies
    assert replies[0][1] == "Let me ask about something else.", replies
    assert replies[1][1] == "That's all for now.", replies

    # Bytes input works the same as hex.
    ei_b, replies_b, gated_b, tail_b = parse_dialog_replies_frame(
        bytes.fromhex(ROOT_20_2))
    assert ei_b == 0 and gated_b == 0 and tail_b == 0x40, (
        ei_b, gated_b, tail_b)
    assert [i for i, _ in replies_b] == [0, 2, 3, 4, 6], replies_b

    # (20, 1) entry: len excludes the tail byte.
    text = parse_dialog_entry_frame(ROOT_20_1)
    assert text.startswith("Well, look who crawled back into Market Square"), text
    assert text.endswith("ruining my morning trade."), text

    # Too-short bodies are rejected, not misparsed.
    for bad in (b"", b"\x00" * 16, bytes.fromhex(ROOT_20_2)[:20]):
        try:
            parse_dialog_replies_frame(bad)
        except ValueError:
            pass
        else:
            raise AssertionError("short (20, 2) body accepted: %r" % bad[:8])
    try:
        parse_dialog_entry_frame(b"\x00" * 16)
    except ValueError:
        pass
    else:
        raise AssertionError("short (20, 1) body accepted")

    print("test_dialog_replies_parse: PASS")


if __name__ == "__main__":
    main()
