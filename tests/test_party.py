#!/usr/bin/env python3
"""Party test: the (14, minor) party-action builders against
the constructions read out of the client and server binaries
(2026-12-02, PLAYER.md party section), the party chat builder,
the incoming-party recorder on a bare session (no
connection), and the invite/accept/party_say tool layer.

Every check goes through check()/refuses()/tool_refuses(),
which raise AssertionError explicitly and count themselves,
so python3 -O evaluates the same witness as a plain run and
the printed count must match (#494). Expected wire bytes are
literal goldens, never rebuilt with the code under test.

Run: python3 tests/test_party.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.realpath(__file__))),
    "src"))

from nwn_dm_mcp import protocol  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_party_accept, build_party_action, build_party_chat,
    build_party_invite, build_party_list, build_party_remove,
    build_party_transfer)
from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp.session import PlayerSession  # noqa: E402

OID = 0x7FFFFFFB
CHECKS = 0


def check(cond, label):
    global CHECKS
    CHECKS += 1
    if not cond:
        raise AssertionError(label)


def golden(raw, hexstr, label):
    check(raw.hex() == hexstr,
          f"{label}: got {raw.hex()} want {hexstr}")


def refuses(fn, needle, *args):
    """fn must raise ValueError naming needle; any other
    exception type, or a refusal for the wrong reason, is
    a failure (#494 class 3)."""
    global CHECKS
    CHECKS += 1
    try:
        fn(*args)
    except ValueError as exc:
        if needle not in str(exc):
            raise AssertionError(
                f"{fn.__name__}{args!r} refused for wrong "
                f"reason: {exc}")
        return
    except Exception as exc:
        raise AssertionError(
            f"{fn.__name__}{args!r} raised "
            f"{type(exc).__name__}: {exc}, not ValueError")
    raise AssertionError(
        f"{fn.__name__}{args!r} did not refuse")


def msg(major, minor, body, dirb=b"P", mlen=None):
    """One framed incoming message: dir byte, major, minor,
    u32 length counting everything after the dir byte."""
    if mlen is None:
        mlen = 2 + 4 + len(body)
    return (dirb + bytes([major, minor])
            + struct.pack("<I", mlen) + body)


def recorded(payloads):
    sess = PlayerSession()
    for payload in payloads:
        sess._record_party(payload)
    return sess


def drain(sess):
    """Every queued frame as hex, bounded: get_nowait, so a
    verb that queues nothing fails by name instead of
    hanging the suite (#494 class 7)."""
    out = []
    while not sess._raw_queue.empty():
        out.append(sess._raw_queue.get_nowait().hex())
    return out


def tool_refuses(sess, fn, args, needle):
    """A tool refusal must be ToolError naming needle, and
    must queue nothing (#494 class 6). A bare ValueError
    leaking out of a builder is a failure here."""
    global CHECKS
    CHECKS += 1
    try:
        fn(args)
    except server.ToolError as exc:
        if needle not in str(exc):
            raise AssertionError(
                f"{fn.__name__}{args!r} refused for wrong "
                f"reason: {exc}")
    except Exception as exc:
        raise AssertionError(
            f"{fn.__name__}{args!r} raised "
            f"{type(exc).__name__}: {exc}, not ToolError")
    else:
        raise AssertionError(
            f"{fn.__name__}{args!r} did not refuse")
    check(drain(sess) == [],
          f"{fn.__name__}{args!r} queued on refusal")


def main():
    # Minor constants pinned numerically (#494 class 2):
    # goldens below are literals, so a renumbered constant
    # cannot move both sides at once. Accept is 11, decline
    # 12, ignore 10 (live-pinned 2026-12-02).
    check((protocol.PARTY_MINOR_LIST,
           protocol.PARTY_MINOR_REMOVE,
           protocol.PARTY_MINOR_TRANSFER,
           protocol.PARTY_MINOR_INVITE,
           protocol.PARTY_MINOR_IGNORE,
           protocol.PARTY_MINOR_ACCEPT,
           protocol.PARTY_MINOR_DECLINE)
          == (2, 7, 8, 9, 10, 11, 12),
          "party minor constants")

    # Send side goldens: 'p' + major 14 + minor + u32 total
    # length (everything after the dir byte) + one OBJECTID
    # (u32 LE) + one trailing zero byte inside the counted
    # body. Both the length field and the trailing byte are
    # required (protocol.py build_party_action). Every named
    # verb is pinned, at more than one oid.
    golden(build_party_invite(OID),
           "700e090b000000fbffff7f00", "invite OID")
    golden(build_party_invite(1),
           "700e090b0000000100000000", "invite oid 1")
    golden(build_party_accept(OID),
           "700e0b0b000000fbffff7f00", "accept OID")
    golden(build_party_accept(0x01020304),
           "700e0b0b0000000403020100", "accept oid LE order")
    golden(build_party_list(),
           "700e020b0000000000000000", "list oid 0")
    golden(build_party_action(2, 0),
           "700e020b0000000000000000", "action list")
    golden(build_party_remove(OID),
           "700e070b000000fbffff7f00", "remove OID")
    golden(build_party_transfer(OID),
           "700e080b000000fbffff7f00", "transfer OID")
    golden(build_party_action(7, 9),
           "700e070b0000000900000000", "action remove oid 9")
    # Decline (12), ignore (10) and remove-associate (13)
    # have no named builder and the generic builder refuses
    # them rather than firing a verb no named path owns
    # (#315); that refusal is the decline witness.
    for minor in (0, 1, 10, 12, 13, 255, -1):
        refuses(build_party_action, "named party verb",
                minor, OID)
    # Minor shape: bool/str refuse as unnamed, a float that
    # equals a named minor still refuses at the byte guard.
    refuses(build_party_action, "named party verb", True, OID)
    refuses(build_party_action, "named party verb", "9", OID)
    refuses(build_party_action, "byte", 9.0, OID)
    # List carries oid 0 only; accept must not name the
    # decline sentinel 0x7f000000 (#337).
    refuses(build_party_action, "party-list carries oid 0",
            2, OID)
    refuses(build_party_accept, "decline sentinel",
            0x7F000000)

    # Builder oid matrix (#494 class 3): bool, float, str,
    # None, OBJECT_INVALID (-1 / 0xffffffff), module 0 and
    # its high-bit alias, and over-range all refuse for
    # every targeted verb; nothing masks to another object.
    bad_oids = [
        (True, "object id -1..4294967295"),
        (1.9, "object id -1..4294967295"),
        ("5", "object id -1..4294967295"),
        (None, "object id -1..4294967295"),
        (0x100000000, "object id -1..4294967295"),
        (-1, "OBJECT_INVALID"),
        (0xFFFFFFFF, "OBJECT_INVALID"),
        (0, "module object 0"),
        (0x80000000, "module object 0"),
    ]
    for fn in (build_party_invite, build_party_accept,
               build_party_remove, build_party_transfer):
        for bad, needle in bad_oids:
            refuses(fn, needle, bad)

    # Party chat goldens: (9, 6), u32 byte length + UTF-8
    # text + trailing zero. The length is BYTES, not chars:
    # the unicode leg is 6 chars / 9 bytes.
    golden(build_party_chat("hi"),
           "7009060d00000002000000686900", "chat hi")
    golden(build_party_chat("héllo→"),
           "700906140000000900000068c3a96c6c6fe2869200",
           "chat unicode byte length")
    long_chat = build_party_chat("x" * 300)
    check(len(long_chat) == 312
          and long_chat[:11].hex()
          == "700906370100002c010000"
          and long_chat[11:-1] == b"x" * 300
          and long_chat[-1:] == b"\x00",
          "chat 300-byte length encoding")
    # Cap boundary: 16384 bytes builds, 16385 refuses, and
    # the cap counts encoded bytes (8192 two-byte chars fit,
    # 8193 do not).
    check(len(build_party_chat("x" * 16384)) == 16396,
          "chat at cap")
    check(len(build_party_chat("é" * 8192)) == 16396,
          "chat unicode at byte cap")
    refuses(build_party_chat, "exceeds 16384 bytes",
            "x" * 16385)
    refuses(build_party_chat, "exceeds 16384 bytes",
            "é" * 8193)
    for bad in ("", "  ", "\t\n", 123, None, b"hi"):
        refuses(build_party_chat, "non-empty string", bad)
    for bad in ("a\nb", "a\x00b", "a\tb"):
        refuses(build_party_chat, "NUL/control", bad)

    # Receive side (#494 class 4): the recorder picks every
    # server party message (14, *), party chat sent-form
    # (9, 6) and party chat received-form (18, 6) - server-
    # to-player chat rides major 18, live-proven 2026-12-02
    # - and ignores everything else. One golden bundled
    # payload, literal hex, exact snapshot records.
    golden_payload = bytes.fromhex(
        "5001031a000000"
        "7878787878787878787878787878787878787878"
        "500e030e00000002000000fbffff7f"
        "50090611000000fbffff7f7061796c6f6164"
        "50120612000000fbffff7f7265636569766564"
        "5009010a00000074616c6b")
    sess = recorded([golden_payload])
    check(sess.party_snapshot() == [
        {"seq": 1, "major": 0x0E, "minor": 0x03,
         "body": "02000000fbffff7f"},
        {"seq": 2, "major": 0x09, "minor": 0x06,
         "body": "fbffff7f7061796c6f6164"},
        {"seq": 3, "major": 0x12, "minor": 0x06,
         "body": "fbffff7f7265636569766564"},
    ], f"golden snapshot {sess.party_snapshot()}")
    check(sess.party_messages_total == 3, "party total")
    # Snapshot copy isolation: mutating the returned list
    # or dicts must not corrupt session state.
    snap = sess.party_snapshot()
    snap[0]["body"] = "ff"
    snap.append({"seq": 99})
    check(sess.party_snapshot()[0]["body"]
          == "02000000fbffff7f"
          and len(sess.party_snapshot()) == 3,
          "snapshot copy isolation")
    # Polling forms: limit takes the tail, since_seq is a
    # strict cursor.
    check([m["seq"] for m in sess.party_snapshot(limit=2)]
          == [2, 3], "snapshot limit")
    check([m["seq"] for m in
           sess.party_snapshot(since_seq=1)] == [2, 3],
          "snapshot since_seq")
    check(sess.party_snapshot(since_seq=3) == [],
          "snapshot since_seq at head")
    # Inclusion rule by variant: any (14, minor) records;
    # (9, other) and (18, other) do not.
    variants = recorded([
        msg(0x0E, 0, b"a") + msg(0x0E, 255, b"b")
        + msg(0x09, 5, b"c") + msg(0x09, 7, b"d")
        + msg(0x12, 1, b"e") + msg(0x12, 6, b"f")])
    check([(m["major"], m["minor"], m["body"])
           for m in variants.party_snapshot()]
          == [(0x0E, 0, "61"), (0x0E, 255, "62"),
              (0x12, 6, "66")],
          "recorder inclusion variants")
    # Duplicate delivery records twice with distinct seqs:
    # the recorder is a witness log, not a deduper.
    dup = recorded([msg(0x0E, 3, b"12345678"),
                    msg(0x0E, 3, b"12345678")])
    check([m["seq"] for m in dup.party_snapshot()] == [1, 2]
          and dup.party_messages_total == 2,
          "duplicate delivery recorded twice")
    # A body too short to hold an oid still records raw:
    # dropping it would hide the malformed delivery.
    short = recorded([msg(0x0E, 3, b"ab")])
    check(short.party_snapshot() == [
        {"seq": 1, "major": 0x0E, "minor": 3,
         "body": "6162"}], "short body recorded raw")
    empty_body = recorded([msg(0x0E, 3, b"", mlen=6)])
    check(empty_body.party_snapshot() == [
        {"seq": 1, "major": 0x0E, "minor": 3, "body": ""}],
        "empty body recorded")

    # Malformed bundles (#494 class 5): nothing is minted
    # from a payload that does not frame, and a bad length
    # stops the walk rather than resyncing into body bytes.
    malformed = {
        "empty": [b""],
        "truncated header": [b"P\x0e\x03\x0a"],
        "truncated body": [msg(0x0E, 3, b"12345678")[:-3]],
        "length under minimum": [msg(0x0E, 3, b"12345678",
                                      mlen=5)],
        "length over payload": [msg(0x0E, 3, b"1234",
                                     mlen=100)],
        "garbage prefix": [b"ZZ" + msg(0x0E, 3, b"12345678")],
        "client dir byte": [msg(0x0E, 3, b"12345678",
                                 dirb=b"p")],
        "split across payloads": [
            msg(0x0E, 3, b"12345678")[:8],
            msg(0x0E, 3, b"12345678")[8:]],
        "good after bad length": [
            msg(0x0E, 3, b"1234", mlen=100)
            + msg(0x09, 6, b"abcdhi")],
    }
    for label, payloads in malformed.items():
        bad_sess = recorded(payloads)
        check(bad_sess.party_snapshot() == []
              and bad_sess.party_messages_total == 0,
              f"malformed {label} minted a record")
    # Length undercount: the walk trusts the length field,
    # so a short length truncates the body it records and
    # the following bytes do not frame as a second message.
    under = recorded([msg(0x0E, 3, b"12345678", mlen=6)
                      + msg(0x09, 6, b"abcdhi")])
    check(under.party_snapshot() == [
        {"seq": 1, "major": 0x0E, "minor": 3, "body": ""}],
        "length undercount walk")
    # Trailing garbage after a good message keeps the good
    # record and mints nothing from the tail.
    tail = recorded([msg(0x0E, 3, b"12345678") + b"XYZ"])
    check(len(tail.party_snapshot()) == 1,
          "trailing garbage")

    # Tool layer (#494 class 6): exact schemas, handlers and
    # description text for the party verbs this file owns,
    # so a substring in the wrong context cannot pass.
    tools = {t["name"]: t for t in server.TOOLS}
    for name, handler, schema in (
            ("player_invite", server.tool_player_invite,
             {"type": "object",
              "properties": {"object_id": {"type": "integer"}},
              "required": ["object_id"]}),
            ("player_accept", server.tool_player_accept,
             {"type": "object",
              "properties": {"object_id": {"type": "integer"}},
              "required": ["object_id"]}),
            ("player_party_say", server.tool_player_party_say,
             {"type": "object",
              "properties": {"text": {"type": "string"}},
              "required": ["text"]})):
        check(name in tools, f"{name} missing from TOOLS")
        check(tools[name]["handler"] is handler,
              f"{name} handler")
        check(tools[name]["inputSchema"] == schema,
              f"{name} schema {tools[name]['inputSchema']}")
    # Accept-window warning (2026-12-11): offers older than
    # 30,000 ms are pruned; invite and accept text must say
    # so, in full, not by substring.
    check(tools["player_invite"]["description"] == (
        "Invite an in-world character to the player "
        "session's party (wire message 14/9 carrying the "
        "invitee's game object id; object ids come from "
        "the roster). The character joins when it accepts. "
        "The accept window is 30 seconds from the invite "
        "(server prunes offers older than 30,000 ms; "
        "pinned 2026-12-11) - pre-arm the accept before "
        "inviting. Requires the player session in-world."),
        "player_invite description")
    check(tools["player_accept"]["description"] == (
        "Accept a party invitation on the player session "
        "(wire message 14/11 carrying the inviter's game "
        "object id). Must land within 30 seconds of the "
        "invite or the server has pruned the offer and the "
        "accept silently does nothing (pinned 2026-12-11). "
        "Requires the player session in-world."),
        "player_accept description")
    # Short party_list is not a witness (2026-12-11).
    check(tools["player_party_list"]["description"] == (
        "Request the party list on the player session "
        "(wire message 14/2; the server answers with the "
        "party list, recorded in party_snapshot). Waits "
        "up to 'timeout' seconds (default 4) for the "
        "reply. WARNING: the short-form reply is NOT a "
        "party-state witness - its last byte varies "
        "poll-to-poll with no state change (61/63/73/7e/"
        "7a/7b in one 108 s loop, 2026-12-11), so never "
        "read it as formed/not-formed. Witnesses are the "
        "long form, player_party_say cross-delivery, and "
        "the partyinspect server read. Requires the "
        "player session in-world."),
        "player_party_list description")

    sess2 = PlayerSession()
    sess2.state = "in-world"
    saved = server.CTX.player
    server.CTX.player = sess2
    try:
        # Valid legs: exact result text, exactly one golden
        # frame queued, queue empty after the drain (a
        # duplicate send cannot hide).
        out = server.tool_player_invite({"object_id": OID})
        check(out == {"content": [{"type": "text", "text": (
            "Party invitation queued on the player session "
            "(wire message 14/9 to object 0x7ffffffb, sent "
            "on the next hold-loop tick). The character "
            "joins when it accepts (player_accept on its "
            "session) - the accept window is 30 seconds "
            "from the invite (server prunes "
            "InvitationsOffered older than 30,000 ms; "
            "pinned 2026-12-11), so pre-arm the accept and "
            "fire it within seconds.")}], "isError": False},
            f"invite result {out}")
        check(drain(sess2) == ["700e090b000000fbffff7f00"],
              "invite queued golden, exactly once")
        out = server.tool_player_accept({"object_id": OID})
        check(out["content"][0]["text"] == (
            "Party accept queued on the player session "
            "(wire message 14/11, inviter object "
            "0x7ffffffb, sent on the next hold-loop tick).")
            and out["isError"] is False,
            f"accept result {out}")
        check(drain(sess2) == ["700e0b0b000000fbffff7f00"],
              "accept queued golden, exactly once")
        out = server.tool_player_party_say(
            {"text": "party witness"})
        check(out["content"][0]["text"] == (
            "Party chat queued on the player session (wire "
            "message 9/6, sent on the next hold-loop tick). "
            "Only party members receive it, cross-area "
            "included - a member hearing it (player_chat, "
            "channel 6) witnesses the formed party. "
            "player_say is talk-only (9/1); this is the "
            "party-channel send verb (tool gap closed "
            "2026-12-11, Eltharion/Tharivol witness).")
            and out["isError"] is False,
            f"party_say result {out}")
        check(drain(sess2) == [
            "700906180000000d000000"
            "7061727479207769746e65737300"],
            "party_say queued golden, exactly once")
        # Surrounding whitespace is stripped before queueing.
        server.tool_player_party_say({"text": "  padded  "})
        check(drain(sess2) == [
            "700906110000000600000070616464656400"],
            "party_say strips padding")
        # Extra keys are ignored, as on the other tools.
        server.tool_player_party_say(
            {"text": "hi", "extra": 1})
        check(drain(sess2)
              == ["7009060d00000002000000686900"],
              "party_say extra key ignored")

        # Validator matrix: every refusal is ToolError with
        # the reason named and an empty queue - including
        # builder refusals (sentinel, OBJECT_INVALID, module
        # alias, control/oversize text), which must not leak
        # as bare ValueError.
        for fn, tool in ((server.tool_player_invite,
                          "player_invite"),
                         (server.tool_player_accept,
                          "player_accept")):
            tool_refuses(sess2, fn, {},
                         f"{tool} needs integer 'object_id'")
            tool_refuses(sess2, fn, {"object_id": True},
                         "bool/float oid")
            tool_refuses(sess2, fn, {"object_id": 1.9},
                         "bool/float oid")
            tool_refuses(sess2, fn, {"object_id": "abc"},
                         f"{tool} needs integer 'object_id'")
            tool_refuses(sess2, fn, {"object_id": 0},
                         "positive 32-bit")
            tool_refuses(sess2, fn, {"object_id": -1},
                         "positive 32-bit")
            tool_refuses(sess2, fn,
                         {"object_id": 0x100000000},
                         "positive 32-bit")
            tool_refuses(sess2, fn,
                         {"object_id": 0xFFFFFFFF},
                         "OBJECT_INVALID")
            tool_refuses(sess2, fn,
                         {"object_id": 0x80000000},
                         "module object 0")
        tool_refuses(sess2, server.tool_player_accept,
                     {"object_id": 0x7F000000},
                     "decline sentinel")
        tool_refuses(sess2, server.tool_player_party_kick,
                     {"object_id": 0xFFFFFFFF},
                     "OBJECT_INVALID")
        tool_refuses(sess2, server.tool_player_party_transfer,
                     {"object_id": 0x80000000},
                     "module object 0")
        say = server.tool_player_party_say
        tool_refuses(sess2, say, {}, "non-empty 'text'")
        tool_refuses(sess2, say, {"text": ""},
                     "non-empty 'text'")
        tool_refuses(sess2, say, {"text": "  "},
                     "non-empty 'text'")
        tool_refuses(sess2, say, {"text": "\t\n"},
                     "non-empty 'text'")
        tool_refuses(sess2, say, {"text": 123},
                     "must be a string")
        tool_refuses(sess2, say, {"text": "a\nb"},
                     "NUL/control")
        tool_refuses(sess2, say, {"text": "x" * 16385},
                     "exceeds 16384 bytes")

        # Disconnected: named refusal, nothing queued, for
        # all three verbs.
        sess2.state = "disconnected"
        tool_refuses(sess2, server.tool_player_invite,
                     {"object_id": OID},
                     "cannot invite to a party while session "
                     "is disconnected")
        tool_refuses(sess2, server.tool_player_accept,
                     {"object_id": OID},
                     "cannot accept a party invitation while "
                     "session is disconnected")
        tool_refuses(sess2, say, {"text": "hi"},
                     "cannot send party chat while session "
                     "is disconnected")
    finally:
        server.CTX.player = saved

    print(f"test_party: PASS ({CHECKS} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
