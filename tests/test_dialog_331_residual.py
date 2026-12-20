#!/usr/bin/env python3
"""#331 dialog parser residual: gated pairs, entry/echo
constants, trailing-byte rule, slot aliasing, identity
binding, strict text, shared body coercion."""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import (  # noqa: E402
    parse_dialog_entry_frame, parse_dialog_replies_frame,
    parse_dialog_replies_fragment,
    parse_dialog_reply_echo_frame)

PLAYER = 0xFFFFFFF5
TARGET = 0x80004DD3


def replies_body(visible=((0, "Hi."), (2, "Bye.")),
                 gated=((1, "Secret."),), player=PLAYER,
                 tail=None, extra=b""):
    total = len(visible) + len(gated)
    if tail is None:
        bitpos = (3 + 2 + total) % 8
        tail = bytes([bitpos << 5])
    out = struct.pack("<IIII", 0, player, len(visible),
                      len(gated))
    for slot, text in list(visible) + list(gated):
        raw = text if isinstance(text, bytes) else text.encode()
        out += struct.pack("<I", len(raw)) + raw
        out += struct.pack("<I", slot)
    return out + tail + extra


def entry_body(text=b"Hello.", target=TARGET, target2=None,
               player=PLAYER, tail=b"\x81", ln=None, extra=b""):
    if target2 is None:
        target2 = target
    if ln is None:
        ln = len(text)
    return (struct.pack("<III", target, target2, player)
            + struct.pack("<I", ln) + text + tail + extra)


def echo_body(text=b"Hi.", speaker=PLAYER, resref=b"\x00" * 16,
              target=TARGET, tail=b"\xa0"):
    return (struct.pack("<II", speaker, speaker)
            + struct.pack("<I", len(text)) + text + resref
            + struct.pack("<I", target) + tail)


def refuses(fn, body, **kw):
    try:
        fn(body, **kw)
    except ValueError:
        return
    raise AssertionError("accepted %r" % (body,))


def main():
    # 1. Gated pairs are walked and returned, not decoded
    # as fragment bytes; fragment accounting covers them
    # (3 visible+gated -> bitpos 0, one frag byte).
    ei, replies, gated, tail = parse_dialog_replies_frame(
        replies_body())
    assert ei == 0 and replies == [(0, "Hi."), (2, "Bye.")], replies
    assert gated == [(1, "Secret.")], gated
    bitpos, header, locs = parse_dialog_replies_fragment(
        replies_body())
    assert bitpos == 0 and header == (0, 0), (bitpos, header)
    assert locs == [0, 0], locs
    # Gated text is strict-decoded and slot-checked too.
    refuses(parse_dialog_replies_frame,
            replies_body(gated=((1, b"\xff"),)))
    refuses(parse_dialog_replies_frame,
            replies_body(gated=((2, "Alias."),)))
    refuses(parse_dialog_replies_frame,
            replies_body(gated=((1, ""),)))

    # 3. One trailing rule: declared (1 frag byte) or
    # extended (need bytes); anything longer, or an
    # intermediate length, refused by both parsers.
    many = tuple((i, "R%d." % i) for i in range(5))
    body = replies_body(visible=many, gated=())
    assert parse_dialog_replies_frame(body)[3] == 0x40
    assert parse_dialog_replies_frame(body + b"\x00")[3] == 0x40
    refuses(parse_dialog_replies_frame, body + b"\x00\x00")
    refuses(parse_dialog_replies_fragment, body + b"\x00\x00")
    refuses(parse_dialog_replies_frame,
            replies_body() + b"\x00")
    # Intermediate fragment length (need 3, given 2) is a
    # short body, not declared-only truncation.
    lots = tuple((i, "R%d." % i) for i in range(14))
    body14 = replies_body(visible=lots, gated=(),
                          tail=b"\x40\x00")
    refuses(parse_dialog_replies_frame, body14)
    refuses(parse_dialog_replies_fragment, body14)

    # 4/5. Duplicate / non-increasing slots, empty text,
    # zero or unexpected player OID refused.
    refuses(parse_dialog_replies_frame,
            replies_body(visible=((0, "A."), (0, "B.")),
                         gated=()))
    refuses(parse_dialog_replies_frame,
            replies_body(visible=((2, "A."), (1, "B.")),
                         gated=()))
    refuses(parse_dialog_replies_frame,
            replies_body(visible=((0, ""),), gated=()))
    refuses(parse_dialog_replies_frame,
            replies_body(player=0))
    refuses(parse_dialog_replies_frame, replies_body(),
            expected_player_oid=0x1234)
    assert parse_dialog_replies_frame(
        replies_body(), expected_player_oid=PLAYER)[0] == 0

    # 2. Entry: exact length, tail bitpos/BOOL, header
    # identity (duplicated high-bit target, nonzero
    # player, optional expected binding).
    assert parse_dialog_entry_frame(entry_body()) == "Hello."
    assert parse_dialog_entry_frame(
        entry_body(), expected_target_oid=TARGET,
        expected_player_oid=PLAYER) == "Hello."
    refuses(parse_dialog_entry_frame,
            entry_body(ln=99))
    refuses(parse_dialog_entry_frame,
            entry_body(extra=b"\x00"))
    refuses(parse_dialog_entry_frame,
            entry_body(tail=b"\xa0"))  # bitpos 5, not 4
    refuses(parse_dialog_entry_frame,
            entry_body(tail=b"\x90"))  # locstring BOOL 1
    refuses(parse_dialog_entry_frame,
            entry_body(target2=TARGET ^ 1))
    refuses(parse_dialog_entry_frame,
            entry_body(target=0x4DD3, target2=0x4DD3))
    refuses(parse_dialog_entry_frame, entry_body(player=0))
    refuses(parse_dialog_entry_frame, entry_body(),
            expected_target_oid=0x80001234)
    refuses(parse_dialog_entry_frame, entry_body(),
            expected_player_oid=0x1234)

    # 6. Echo constants: nonzero speaker, high-bit
    # target, nonempty text, screened resref, tail
    # bitpos 5 with both BOOLs 0.
    assert parse_dialog_reply_echo_frame(
        echo_body())[1] == "Hi."
    assert parse_dialog_reply_echo_frame(echo_body(
        resref=b"celie_reply\x00\x00\x00\x00\x00"))[1] == "Hi."
    refuses(parse_dialog_reply_echo_frame,
            echo_body(speaker=0))
    refuses(parse_dialog_reply_echo_frame,
            echo_body(target=0x4DD3))
    refuses(parse_dialog_reply_echo_frame, echo_body(text=b""))
    refuses(parse_dialog_reply_echo_frame, echo_body(
        resref=b"ab\x00junk\x00\x00\x00\x00\x00\x00\x00\x00"))
    refuses(parse_dialog_reply_echo_frame, echo_body(
        resref=b"bad resref!\x00\x00\x00\x00\x00"))
    refuses(parse_dialog_reply_echo_frame,
            echo_body(tail=b"\x80"))  # bitpos 4
    refuses(parse_dialog_reply_echo_frame,
            echo_body(tail=b"\xb0"))  # locstring BOOL 1
    refuses(parse_dialog_reply_echo_frame,
            echo_body(tail=b"\xa8"))  # Helper BOOL 1

    # 7. Strict UTF-8 everywhere.
    refuses(parse_dialog_replies_frame,
            replies_body(visible=((0, b"\xff"),), gated=()))
    refuses(parse_dialog_entry_frame,
            entry_body(text=b"\xff"))
    refuses(parse_dialog_reply_echo_frame,
            echo_body(text=b"\xff"))

    # 8. Shared coercion: strict hex, bytes-like ok,
    # everything else a named ValueError.
    good = replies_body()
    assert parse_dialog_replies_frame(good.hex())[1]
    assert parse_dialog_replies_frame(bytearray(good))[1]
    assert parse_dialog_replies_frame(memoryview(good))[1]
    for bad in (good.hex()[:8] + " " + good.hex()[8:],
                good.hex() + "0", "zz", [1, 2], 7, None):
        refuses(parse_dialog_replies_frame, bad)
        refuses(parse_dialog_replies_fragment, bad)
        refuses(parse_dialog_entry_frame, bad)
        refuses(parse_dialog_reply_echo_frame, bad)

    print("test_dialog_331_residual: PASS")


if __name__ == "__main__":
    main()
