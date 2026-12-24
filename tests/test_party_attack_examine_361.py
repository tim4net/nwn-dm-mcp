#!/usr/bin/env python3
"""#361 party/chat + attack/examine witness hardening,
audit-hardened (#688).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the
verdict survives python3 -O (the old file had 41 bare
asserts and an unconditional PASS); an AST self-check
pins zero bare asserts and the final line pins the
exact check count, identical plain and -O.

Witness arrivals are injected deterministically: the
verb method the witness calls after taking its seq
baseline is wrapped to append the arrival records
synchronously before queueing, so no Timer/thread
wall-clock coupling remains. The only timed legs are
three 0.2 s no-reply windows pinning elapsed bounds.

Exact pins: wire frames for every verb (legal and
high-bit forms), receipt dicts, attack witness/weak
dicts with exact evidence strings, examine reply and
previous-reply surfaces, strings diffs, recorder
filtering and the WITNESS_RING_CAP value (1000, not
self-referential), party snapshot dicts, and the
party-list tool text byte for byte.

Src fixes found by the new legs (#688): malformed
attack-witness events (non-int mask, non-sequence
census oids, non-numeric received_at, bool/str decoded
target) crashed the witness with TypeError after the
verb had queued; malformed examine records (minor out
of byte range, non-bytes body) crashed
examine_witnessed from history before the send and
from fresh arrivals after it; a malformed explicit
previous_reply baseline (strings missing/non-list/
non-pair/non-str members) crashed the diff after the
frame queued. All now read as non-matching records /
weak evidence, or refuse before any send.

Residuals pinned as-is, not endorsed: a strong or
timed-out attack result carries no "reset" key (only
the reset result does); examine "seen" counts dict
records only (a non-dict arrival is filtered before
counting); previous_age_s is a rounded wall-clock
age, pinned to tight bounds rather than an exact
value; the creature fixture tail is opaque borrowed
bytes -- which bytes drive the string scan vs the
refused creature panel is pinned only through the
exact parsed strings/panel_refused surface.

Run: python3 tests/test_party_attack_examine_361.py
"""
import ast
import os
import queue
import struct
import sys
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402
from nwn_dm_mcp import session as session_mod  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_death_respawn, build_input_attack,
    build_input_examine, build_input_follow,
    build_party_accept, build_party_chat,
    build_party_invite, build_party_list,
    build_party_remove, build_party_transfer)
from nwn_dm_mcp.session import (  # noqa: E402
    PlayerSession, SessionError)

OID = 0x1234
OWN = 0x2222
NAN = float("nan")
INF = float("inf")
CHECKS = [0]
EXPECTED_CHECKS = 693
UNSET = object()


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            f"{label}: got {got!r} want {want!r}")


def check_raises(exc, fn, label, needle=None):
    CHECKS[0] += 1
    try:
        fn()
    except exc as e:
        if needle is not None and needle not in str(e):
            raise AssertionError(
                f"{label}: {e!r} lacks {needle!r}")
        return e
    raise AssertionError(f"{label}: call accepted")


def fresh():
    s = PlayerSession()
    s.state = "in-world"
    s._pinned_own_oid = OWN
    return s


def queued(s):
    out = []
    while True:
        try:
            out.append(s._raw_queue.get_nowait())
        except queue.Empty:
            return out


def queued_hex(s):
    return [q.hex() for q in queued(s)]


def check_receipt(receipt, label, generation=0, seq=0):
    check_eq(sorted(receipt),
             ["generation", "queued", "queued_at",
              "server_text_seq", "state"],
             label + " receipt keys")
    check_eq(receipt["queued"], True, label + " queued")
    check_eq(receipt["state"], "in-world",
             label + " receipt state")
    check_eq(receipt["generation"], generation,
             label + " receipt generation")
    check_eq(receipt["server_text_seq"], seq,
             label + " receipt server_text_seq")
    check(isinstance(receipt["queued_at"], float)
          and abs(receipt["queued_at"] - time.time()) < 5,
          label + " receipt queued_at fresh")


def creature_body(oid, strings):
    def exo(text):
        raw = text.encode()
        return struct.pack("<I", len(raw)) + raw
    desc, first, last = strings
    return (struct.pack("<I", oid) + exo(desc) + exo(first)
            + exo(last) + struct.pack("<H", 0xFFFE)
            + b"po_test\x00"
            + bytes.fromhex("01010000803f02002c002b00")
            + b"\x86")


NEW = creature_body(OID | 0x80000000,
                    ("Same", "Same", "Same"))
OLD = creature_body(OID | 0x80000000,
                    ("Same", "Same", "Tail"))


def attack_leg(events, own=OWN, timeout=0, mutate=None,
               pre=()):
    """Deterministic attack_witnessed: arrivals append
    synchronously inside the wrapped attack() call,
    after the seq baseline is taken."""
    s = fresh()
    s._pinned_own_oid = own
    for e in pre:
        s.object_update_events.append(e)
    orig = s.attack

    def fake(oid):
        if mutate is not None:
            mutate(s)
        for e in events:
            s.object_update_events.append(e)
        return orig(oid)
    s.attack = fake
    res = s.attack_witnessed(OID, timeout=timeout)
    return s, res


def examine_leg(history=(), arrivals=(), timeout=0,
                previous=UNSET, mutate=None, hist_seq=None):
    s = fresh()
    for h in history:
        s.examine_replies.append(h)
    if hist_seq is not None:
        s._examine_seq = hist_seq
    orig = s.examine

    def fake(oid):
        if mutate is not None:
            mutate(s)
        for a in arrivals:
            s.examine_replies.append(a)
        return orig(oid)
    s.examine = fake
    kw = {} if previous is UNSET else {
        "previous_reply": previous}
    res = s.examine_witnessed(OID, timeout=timeout, **kw)
    return s, res


def ev(**kw):
    base = {"received_at": time.time(), "object_id": OWN,
            "mask": 0x42, "action_target_id": OID,
            "oids": [OID], "header_hex": "aa",
            "raw_hex": "bb"}
    base.update(kw)
    return base


def check_elapsed(res, lo, hi, label):
    check(lo <= res["elapsed_s"] < hi,
          f"{label} elapsed {res['elapsed_s']}")


def timeout_and_oid_matrix():
    # Witness timeouts validated before any send, both
    # witnessed forms, refusal reason pinned.
    for bad in (NAN, INF, -INF, "soon", None, True, -1,
                61, 60.0001, 10 ** 30):
        for verb in ("attack_witnessed",
                     "examine_witnessed"):
            s = fresh()
            check_raises(
                SessionError,
                lambda s=s, verb=verb, bad=bad:
                getattr(s, verb)(OID, timeout=bad),
                f"{verb} timeout {bad!r}",
                "timeout must be a finite number of "
                "seconds >= 0 and <= 60")
            check_eq(queued(s), [],
                     f"{verb} timeout {bad!r} queued none")
    # Legal boundaries: 0 and -0.0 check once; 60 is
    # legal and returns on the injected witness/reply.
    s, res = attack_leg([], timeout=-0.0)
    check_eq(res["witnessed"], False, "timeout -0.0 legal")
    s, res = attack_leg([ev()], timeout=60)
    check_eq(res["witnessed"], True, "timeout 60 legal")
    s, res = examine_leg(
        arrivals=[{"minor": 3, "body": NEW,
                   "at": time.time()}], timeout=60)
    check_eq(res["replied"], True, "examine timeout 60")

    # Target oid matrix: module/invalid vs range/type
    # refusals are distinct reasons, builders and
    # session verbs alike, nothing queued.
    bad_oids = [
        (0, "module"), (0x80000000, "module"),
        (-1, "invalid"), (0xFFFFFFFF, "invalid"),
        (-2, "range"), (0x100000000, "range"),
        (True, "range"), (False, "range"),
        (1.5, "range"), ("7", "range"), (None, "range"),
    ]
    builder_needle = {
        "module": "must name a target object, not the "
                  "module object 0",
        "invalid": "must not be OBJECT_INVALID",
        "range": "must be an object id -1..4294967295",
    }
    session_needle = {
        "module": "must name a target object, not the "
                  "module object or OBJECT_INVALID",
        "invalid": "must name a target object, not the "
                   "module object or OBJECT_INVALID",
        "range": "must be a target object id",
    }
    builders = (build_input_attack, build_input_examine,
                build_input_follow, build_party_invite,
                build_party_accept, build_party_remove,
                build_party_transfer)
    for bad, kind in bad_oids:
        for fn in builders:
            check_raises(
                ValueError, lambda fn=fn, bad=bad: fn(bad),
                f"{fn.__name__} oid {bad!r}",
                builder_needle[kind])
        s = fresh()
        for verb in ("attack", "examine", "follow"):
            check_raises(
                SessionError,
                lambda s=s, verb=verb, bad=bad:
                getattr(s, verb)(bad),
                f"{verb} oid {bad!r}", session_needle[kind])
        for verb in ("attack_witnessed",
                     "examine_witnessed"):
            check_raises(
                SessionError,
                lambda s=s, verb=verb, bad=bad:
                getattr(s, verb)(bad, timeout=0),
                f"{verb} oid {bad!r}", session_needle[kind])
        for verb in ("party_invite", "party_accept",
                     "party_remove", "party_transfer"):
            check_raises(
                ValueError,
                lambda s=s, verb=verb, bad=bad:
                getattr(s, verb)(bad),
                f"{verb} oid {bad!r}", builder_needle[kind])
        check_eq(queued(s), [], f"oid {bad!r} queued none")
    # Decline sentinel: accept refuses by name, every
    # other targeted verb packs it.
    check_raises(ValueError,
                 lambda: build_party_accept(0x7F000000),
                 "accept decline sentinel",
                 "party accept must name the inviter, not "
                 "the decline sentinel 0x7f000000")
    s = fresh()
    check_raises(ValueError,
                 lambda: s.party_accept(0x7F000000),
                 "session accept decline sentinel",
                 "decline sentinel")
    check_eq(queued(s), [], "sentinel queued none")


def exact_frames_and_receipts():
    frames = [
        ("attack", build_input_attack,
         "7006020b0000003412000000",
         "7006020b0000003412008000"),
        ("examine", build_input_examine,
         "7006050b0000003412000000",
         "7006050b0000003412008000"),
        ("follow", build_input_follow,
         "70061b0f00000034120000fbffffff00",
         "70061b0f00000034120080fbffffff00"),
        ("invite", build_party_invite,
         "700e090b0000003412000000",
         "700e090b0000003412008000"),
        ("accept", build_party_accept,
         "700e0b0b0000003412000000",
         "700e0b0b0000003412008000"),
        ("remove", build_party_remove,
         "700e070b0000003412000000",
         "700e070b0000003412008000"),
        ("transfer", build_party_transfer,
         "700e080b0000003412000000",
         "700e080b0000003412008000"),
    ]
    for name, fn, plain, high in frames:
        check_eq(fn(OID).hex(), plain, name + " frame")
        check_eq(fn(OID | 0x80000000).hex(), high,
                 name + " high-bit frame")
        # Legal oid edges pack exactly.
        check_eq(fn(1).hex()[14:22], "01000000",
                 name + " oid 1 field")
        check_eq(fn(0x7FFFFFFF).hex()[14:22], "ffffff7f",
                 name + " oid max field")
        check_eq(fn(0xFFFFFFFE).hex()[14:22], "feffffff",
                 name + " oid high field")
    check_eq(build_party_list().hex(),
             "700e020b0000000000000000", "party list frame")
    check_eq(build_death_respawn().hex(),
             "7025010700000000", "respawn frame")
    check_eq(build_party_chat("hi").hex(),
             "7009060d00000002000000686900", "party chat")

    verbs = [
        ("attack", lambda s: s.attack(OID),
         "7006020b0000003412000000"),
        ("examine", lambda s: s.examine(OID),
         "7006050b0000003412000000"),
        ("follow", lambda s: s.follow(OID),
         "70061b0f00000034120000fbffffff00"),
        ("party_invite", lambda s: s.party_invite(OID),
         "700e090b0000003412000000"),
        ("party_accept", lambda s: s.party_accept(OID),
         "700e0b0b0000003412000000"),
        ("party_remove", lambda s: s.party_remove(OID),
         "700e070b0000003412000000"),
        ("party_transfer",
         lambda s: s.party_transfer(OID),
         "700e080b0000003412000000"),
        ("party_list", lambda s: s.party_list(),
         "700e020b0000000000000000"),
        ("respawn", lambda s: s.respawn(),
         "7025010700000000"),
        ("party_say", lambda s: s.party_say("hi"),
         "7009060d00000002000000686900"),
    ]
    for name, call, frame in verbs:
        s = fresh()
        receipt = call(s)
        check_receipt(receipt, name)
        check_eq(queued_hex(s), [frame],
                 name + " queued frame")
    # Generation and server-text seq ride the receipt.
    s = fresh()
    s._witness_generation = 3
    s.server_messages_total = 17
    receipt = s.party_invite(OID)
    check_receipt(receipt, "stamped invite",
                  generation=3, seq=17)


ATTACK_KEYS = ["elapsed_s", "evidence_strength",
               "receipt", "weak_witnesses", "witness",
               "witnessed"]


def attack_witness_branches():
    # Pre-queue event naming the target never witnesses
    # (seq baseline, not wall clock; future-dated so a
    # received_at test would take it).
    s, res = attack_leg(
        [], pre=[ev(received_at=time.time() + 60)])
    check_eq(sorted(res), ATTACK_KEYS, "none result keys")
    check_eq(res["witnessed"], False, "pre-queue no wit")
    check_eq(res["witness"], None, "pre-queue witness")
    check_eq(res["evidence_strength"], "none",
             "pre-queue strength")
    check_eq(res["weak_witnesses"], [], "pre-queue weak")
    check_receipt(res["receipt"], "pre-queue")
    check_eq(queued_hex(s),
             ["7006020b0000003412000000"],
             "pre-queue frame queued")
    check_elapsed(res, 0, 0.5, "pre-queue")

    # Strong: decoded target + mask 0x40 + known own.
    s, res = attack_leg(
        [ev(received_at=time.time() - 2.2)])
    check_eq(sorted(res), ATTACK_KEYS, "strong keys")
    check_eq(res["witnessed"], True, "strong witnessed")
    check_eq(res["evidence_strength"], "decoded",
             "strong strength")
    check_eq(res["witness"],
             {"actor_oid": OWN, "mask": 0x42,
              "evidence": "decoded_action_target",
              "age_s": 2.2, "header_hex": "aa",
              "raw_hex": "bb"}, "strong witness exact")
    check_eq(res["weak_witnesses"], [], "strong weak")
    check_elapsed(res, 0, 0.5, "strong")

    # Weak variants: exact evidence strings, so census
    # and unknown-mask legs cannot swap undetected.
    weak_cases = [
        ("decoded no 0x40", [ev(mask=0x02)], OWN,
         "decoded target without mask 0x40 action group"),
        ("census under 0x40",
         [ev(action_target_id=None)], OWN,
         "census fallback under mask 0x40, action "
         "group undecoded"),
        ("unknown mask census",
         [ev(mask=0x80, action_target_id=None)], OWN,
         "unknown mask bit, census only, no 0x40 "
         "action group"),
        ("decoded own unknown", [ev()], None,
         "decoded target but own oid unknown, actor "
         "unbound"),
        ("census own unknown",
         [ev(action_target_id=None)], None,
         "census fallback under mask 0x40, action "
         "group undecoded; own oid unknown"),
        ("unknown mask own unknown",
         [ev(mask=0x80, action_target_id=None)], None,
         "unknown mask bit, census only, no 0x40 "
         "action group; own oid unknown"),
    ]
    for label, events, own, evidence in weak_cases:
        s, res = attack_leg(events, own=own)
        check_eq(res["witnessed"], False, label)
        check_eq(res["evidence_strength"], "weak",
                 label + " strength")
        check_eq(len(res["weak_witnesses"]), 1,
                 label + " weak count")
        check_eq(res["weak_witnesses"][0]["evidence"],
                 evidence, label + " evidence exact")
        check_eq(res["weak_witnesses"][0]["actor_oid"],
                 OWN, label + " actor")
        check_eq(res["weak_witnesses"][0]["mask"],
                 events[0]["mask"], label + " mask")
        check_eq(res["weak_witnesses"][0]["header_hex"],
                 "aa", label + " header")
        check_eq(res["weak_witnesses"][0]["raw_hex"],
                 "bb", label + " raw")

    # No-evidence branches.
    none_cases = [
        ("different known actor", [ev(object_id=0x3333)],
         OWN),
        ("actor missing own known", [ev(object_id=None)],
         OWN),
        ("decoded mismatch",
         [ev(action_target_id=0x9999)], OWN),
        ("census other oid",
         [ev(action_target_id=None, oids=[0x9999])], OWN),
        ("census empty",
         [ev(action_target_id=None, oids=[])], OWN),
        ("non-dict event", ["junk"], OWN),
    ]
    for label, events, own in none_cases:
        s, res = attack_leg(events, own=own)
        check_eq(res["witnessed"], False, label)
        check_eq(res["evidence_strength"], "none",
                 label + " strength")
        check_eq(res["weak_witnesses"], [], label + " weak")

    # Duplicate weak seq dedupes; two weak events keep
    # arrival order; weak-then-strong keeps the weak.
    dup = ev(mask=0x80, action_target_id=None, seq=999)
    s, res = attack_leg([dup, dict(dup)])
    check_eq(len(res["weak_witnesses"]), 1,
             "duplicate weak seq deduped")
    s, res = attack_leg([
        ev(mask=0x80, action_target_id=None, seq=1001),
        ev(action_target_id=None, seq=1002)])
    check_eq([w["mask"] for w in res["weak_witnesses"]],
             [0x80, 0x42], "weak ordering")
    # Residual: unsequenced weak events dedupe on the
    # shared None seq (recorder-stamped events always
    # carry a seq, so this is a rig-only shape).
    s, res = attack_leg([
        ev(mask=0x80, action_target_id=None),
        ev(action_target_id=None)])
    check_eq(len(res["weak_witnesses"]), 1,
             "unsequenced weak dedupe residual")
    s, res = attack_leg([
        ev(mask=0x80, action_target_id=None), ev()])
    check_eq(res["witnessed"], True, "weak then strong")
    check_eq(len(res["weak_witnesses"]), 1,
             "weak retained beside strong")

    # Malformed event fields (#688 src fix): no crash
    # after the verb queued, no false witness.
    s, res = attack_leg([ev(mask="x")])
    check_eq(res["evidence_strength"], "weak",
             "str mask weak not strong")
    check_eq(res["weak_witnesses"][0]["mask"], 0,
             "str mask reads 0")
    s, res = attack_leg([ev(mask=True)])
    check_eq(res["weak_witnesses"][0]["mask"], 0,
             "bool mask reads 0")
    for bad_oids in ("4660", 5, None, {OID: 1}):
        s, res = attack_leg(
            [ev(action_target_id=None, oids=bad_oids)])
        check_eq(res["evidence_strength"], "none",
                 f"census oids {bad_oids!r} none")
    s, res = attack_leg(
        [ev(action_target_id=None, oids=(OID,))])
    check_eq(res["evidence_strength"], "weak",
             "tuple census weak")
    s, res = attack_leg(
        [ev(action_target_id=None, oids={OID})])
    check_eq(res["evidence_strength"], "weak",
             "set census weak")
    # Bool/str decoded target is not a decoded match;
    # the census leg still applies.
    for bad_decoded in (True, str(OID)):
        s, res = attack_leg(
            [ev(action_target_id=bad_decoded)])
        check_eq(res["witnessed"], False,
                 f"decoded {bad_decoded!r} not strong")
        check_eq(
            res["weak_witnesses"][0]["evidence"],
            "census fallback under mask 0x40, action "
            "group undecoded",
            f"decoded {bad_decoded!r} census evidence")
    # Non-numeric received_at: strong witness, age None.
    for bad_at in ("x", None, True):
        s, res = attack_leg([ev(received_at=bad_at)])
        check_eq(res["witnessed"], True,
                 f"received_at {bad_at!r} strong")
        check_eq(res["witness"]["age_s"], None,
                 f"received_at {bad_at!r} age None")
    # Actor None with own unknown is weak, actor unbound.
    s, res = attack_leg([ev(object_id=None)], own=None)
    check_eq(res["evidence_strength"], "weak",
             "actor None own unknown weak")
    check_eq(res["weak_witnesses"][0]["actor_oid"], None,
             "actor None pinned")

    # Reset mid-wait: generation-only, replacement-only,
    # and both all read reset, never a silent none, and
    # a strong arrival in the same beat does not win.
    def gen_only(s):
        s._witness_generation += 1

    def repl_only(s):
        s.object_update_events = []

    def both(s):
        s.object_update_events = []
        s._witness_generation += 1
    for label, mutate, gen in (("gen only", gen_only, 1),
                               ("repl only", repl_only, 0),
                               ("both", both, 1)):
        s, res = attack_leg([ev()], mutate=mutate)
        check_eq(sorted(res),
                 sorted(ATTACK_KEYS + ["reset"]),
                 label + " reset keys")
        check_eq(res["reset"], True, label + " reset")
        check_eq(res["witnessed"], False,
                 label + " not witnessed")
        check_eq(res["evidence_strength"], "none",
                 label + " strength")
        check_receipt(res["receipt"], label + " reset",
                      generation=gen)

    # Own oid via roster fallback (pin unset): lowest
    # same-name roster oid is own and witnesses strong.
    s = fresh()
    s._pinned_own_oid = None
    s._selected_name = "Hero"
    s.roster = {
        1: {"object_id": 0x5555, "name": "Hero"},
        2: {"object_id": OWN, "name": "Hero"},
        3: {"object_id": 0x1111, "name": "Other"}}
    orig = s.attack
    s.attack = lambda oid: (
        s.object_update_events.append(ev()), orig(oid))[1]
    res = s.attack_witnessed(OID, timeout=0)
    check_eq(res["witnessed"], True, "roster fallback own")
    check_eq(s._pinned_own_oid, OWN, "roster pin landed")

    # Timed no-reply window: elapsed bounded both sides.
    s = fresh()
    res = s.attack_witnessed(OID, timeout=0.2)
    check_eq(res["evidence_strength"], "none",
             "timed none")
    check_elapsed(res, 0.2, 1.0, "timed none")


EXAMINE_KEYS = ["elapsed_s", "generation", "previous_age_s",
                "previous_generation", "previous_reply",
                "previous_seq", "receipt", "replied",
                "reply", "reset", "seen",
                "strings_added", "strings_changed",
                "strings_removed", "strings_reordered"]


def examine_branches():
    now = time.time()
    # Main diff: duplicate-string multiset change,
    # previous age/seq/generation exact, reply exact.
    s, res = examine_leg(
        history=[{"minor": 3, "body": OLD,
                  "at": now - 30, "seq": 41,
                  "generation": 7}],
        arrivals=[{"minor": 3, "body": NEW, "at": now},
                  {"minor": 3,
                   "body": creature_body(
                       0x9999 | 0x80000000,
                       ("X", "Y", "Z")),
                   "at": now}],
        hist_seq=41)
    check_eq(sorted(res), EXAMINE_KEYS, "examine keys")
    check_eq(res["replied"], True, "examine replied")
    check_eq(res["reset"], False, "examine reset false")
    check_eq(res["seen"], 1, "seen counts to match")
    check_eq(res["strings_changed"], True, "diff changed")
    check_eq(res["strings_added"], ["Same"],
             "added exact")
    check_eq(res["strings_removed"], ["Tail"],
             "removed exact")
    check_eq(res["strings_reordered"], False,
             "not reordered")
    check(29.9 <= res["previous_age_s"] <= 30.1,
          "previous age tight bounds")
    check_eq(res["previous_seq"], 41, "previous seq")
    check_eq(res["previous_generation"], 7,
             "previous generation prior incarnation")
    check_eq(res["generation"], 0, "generation")
    check_eq(res["reply"]["minor"], 3, "reply minor")
    check_eq(res["reply"]["kind"], "creature",
             "reply kind")
    check_eq(res["reply"]["target_oid"],
             OID | 0x80000000, "reply target")
    check_eq(res["reply"]["strings"],
             [(4, "Same"), (12, "Same"), (20, "Same")],
             "reply strings exact offsets")
    check_eq(res["reply"]["strings_heuristic"], True,
             "reply heuristic flag")
    check_eq(res["reply"]["panel"], None, "panel refused")
    check_eq(res["reply"]["panel_refused"],
             "creature panel body refused",
             "panel refused reason")
    check_eq(res["previous_reply"]["strings"],
             [(4, "Same"), (12, "Same"), (20, "Tail")],
             "previous strings exact")
    check_receipt(res["receipt"], "examine")
    check_eq(queued_hex(s),
             ["7006050b0000003412000000"],
             "examine frame queued")
    check_elapsed(res, 0, 0.5, "examine")

    # No reply in window: replied False, reset False.
    s, res = examine_leg(arrivals=[], timeout=0.2)
    check_eq(res["replied"], False, "no reply")
    check_eq(res["reply"], None, "no reply body")
    check_eq(res["seen"], 0, "no reply seen")
    check_eq(res["reset"], False, "no reply reset")
    check_eq(res["strings_changed"], None,
             "no reply changed None")
    check_eq(res["strings_added"], [], "no reply added")
    check_eq(res["strings_removed"], [],
             "no reply removed")
    check_elapsed(res, 0.2, 1.0, "no reply")

    # Other-target reply before the match: seen counts
    # it; no baseline means changed is None.
    s, res = examine_leg(arrivals=[
        {"minor": 3,
         "body": creature_body(0x9999 | 0x80000000,
                               ("X", "Y", "Z")),
         "at": now},
        {"minor": 3, "body": NEW, "at": now}])
    check_eq(res["seen"], 2, "other first seen 2")
    check_eq(res["strings_changed"], None,
             "no baseline changed None")
    check_eq(res["previous_reply"], None,
             "no baseline previous None")
    check_eq(res["previous_age_s"], None, "prev age None")
    check_eq(res["previous_seq"], None, "prev seq None")
    check_eq(res["previous_generation"], None,
             "prev generation None")

    # Malformed arrivals are skipped, seen counts dict
    # records only (non-dict filtered before counting).
    s, res = examine_leg(arrivals=[
        "junk", {"minor": 3}, {"body": NEW},
        {"minor": 300, "body": NEW, "at": now},
        {"minor": True, "body": NEW, "at": now},
        {"minor": 3, "body": "str", "at": now},
        {"minor": 1, "body": NEW, "at": now},
        {"minor": 3, "body": b"\x01\x02", "at": now},
        {"minor": 3, "body": bytearray(NEW), "at": now}])
    check_eq(res["replied"], True, "malformed then match")
    check_eq(res["seen"], 8, "seen dict records only")

    # Malformed history is skipped to the older valid
    # baseline; bad at stamps read age None.
    s, res = examine_leg(
        history=[
            {"minor": 3, "body": OLD, "at": now - 5,
             "seq": 40, "generation": 0},
            {"minor": 300, "body": NEW, "at": now},
            {"minor": 3, "body": "str", "at": now}],
        arrivals=[{"minor": 3, "body": NEW, "at": now}],
        hist_seq=42)
    check_eq(res["previous_seq"], 40,
             "malformed history skipped")
    check_eq(res["strings_removed"], ["Tail"],
             "older baseline diff")
    for bad_at in (True, "x", None):
        s, res = examine_leg(
            history=[{"minor": 3, "body": OLD,
                      "at": bad_at, "seq": 9}],
            arrivals=[{"minor": 3, "body": NEW,
                       "at": now}],
            hist_seq=9)
        check_eq(res["previous_age_s"], None,
                 f"history at {bad_at!r} age None")
        check_eq(res["previous_seq"], 9,
                 f"history at {bad_at!r} seq")

    # Explicit baseline: identical reads unchanged,
    # None means no baseline even with history present.
    baseline = {"strings": [(0, "Same"), (1, "Same"),
                            (2, "Same")]}
    s, res = examine_leg(
        arrivals=[{"minor": 3, "body": NEW, "at": now}],
        previous=baseline)
    check_eq(res["strings_changed"], False,
             "explicit identical unchanged")
    check_eq(res["previous_reply"], baseline,
             "explicit baseline bound exact")
    check_eq(res["previous_seq"], None,
             "explicit baseline no seq")
    s, res = examine_leg(
        history=[{"minor": 3, "body": OLD, "at": now}],
        arrivals=[{"minor": 3, "body": NEW, "at": now}],
        previous=None)
    check_eq(res["strings_changed"], None,
             "explicit None no baseline")
    # Malformed explicit baselines refuse pre-send.
    for bad in ("x", 5, [], {}, {"strings": "abc"},
                {"strings": None},
                {"strings": [(0, "Same"), "x"]},
                {"strings": [(0, 123)]},
                {"strings": [(0, "Same", "extra")]},
                {"strings": [(-1, "Same")]},
                {"strings": [(True, "Same")]}):
        s = fresh()
        check_raises(
            SessionError,
            lambda s=s, bad=bad: s.examine_witnessed(
                OID, timeout=0, previous_reply=bad),
            f"baseline {bad!r}",
            "previous_reply must be a parsed reply dict")
        check_eq(queued(s), [],
                 f"baseline {bad!r} queued none")
    # Empty-string panel: scan finds no strings, diff
    # against three empties is a removal of all three.
    s, res = examine_leg(
        arrivals=[{"minor": 3,
                   "body": creature_body(
                       OID | 0x80000000, ("", "", "")),
                   "at": now}],
        previous={"strings": [(0, ""), (1, ""),
                              (2, "")]})
    check_eq(res["reply"]["strings"], [],
             "empty panel strings")
    check_eq(res["strings_removed"], ["", "", ""],
             "empty strings removed")
    check_eq(res["strings_changed"], True,
             "empty panel changed")
    # Duplicate counts and add-plus-reorder.
    s, res = examine_leg(
        arrivals=[{"minor": 3, "body": NEW, "at": now}],
        previous={"strings": [(0, "Same")]})
    check_eq(res["strings_added"], ["Same", "Same"],
             "duplicate added exact")
    s, res = examine_leg(
        history=[{"minor": 3,
                  "body": creature_body(
                      OID | 0x80000000, ("A", "B", "C")),
                  "at": now}],
        arrivals=[{"minor": 3,
                   "body": creature_body(
                       OID | 0x80000000, ("B", "A", "D")),
                   "at": now}])
    check_eq(res["strings_added"], ["D"], "add reorder add")
    check_eq(res["strings_removed"], ["C"],
             "add reorder removed")
    check_eq(res["strings_reordered"], False,
             "add plus reorder not pure reorder")
    # Pure reorder alone is a panel change.
    s, res = examine_leg(
        history=[{"minor": 3,
                  "body": creature_body(
                      OID | 0x80000000, ("A", "B", "C")),
                  "at": now}],
        arrivals=[{"minor": 3,
                   "body": creature_body(
                       OID | 0x80000000, ("B", "A", "C")),
                   "at": now}])
    check_eq(res["strings_changed"], True, "reorder")
    check_eq(res["strings_reordered"], True,
             "reorder flag")
    check_eq(res["strings_added"], [], "reorder added")
    check_eq(res["strings_removed"], [],
             "reorder removed")

    # Reset variants: generation-only, replacement-only,
    # both; a matching arrival does not beat the reset.
    def gen_only(s):
        s._witness_generation += 1

    def repl_only(s):
        s.examine_replies = []

    def both(s):
        s.examine_replies = []
        s._witness_generation += 1
    for label, mutate in (("gen only", gen_only),
                          ("repl only", repl_only),
                          ("both", both)):
        s, res = examine_leg(
            arrivals=[{"minor": 3, "body": NEW,
                       "at": now}],
            mutate=mutate)
        check_eq(res["replied"], False, label + " reset")
        check_eq(res["reset"], True, label + " reset flag")
        check_eq(res["seen"], 0, label + " reset seen")
        check_eq(res["reply"], None, label + " reset reply")
        check_eq(res["strings_changed"], None,
                 label + " reset changed")


def payload(maj, minor, body, dirb=0x50):
    return (bytes([dirb, maj, minor])
            + struct.pack("<I", 6 + len(body)) + body)


def recorder_legs():
    check_eq(PlayerSession.WITNESS_RING_CAP, 1000,
             "ring cap value pinned")
    s = fresh()
    for minor in (1, 2, 3, 4, 5, 6, 7):
        s._record_examine_replies(payload(0x1B, minor, NEW))
    check_eq([r["minor"] for r in s.examine_replies],
             [2, 3, 4, 5, 6], "recorder minor filter")
    check_eq([r["seq"] for r in s.examine_replies],
             [1, 2, 3, 4, 5], "recorder seq start")
    check_eq([r["generation"] for r in s.examine_replies],
             [0, 0, 0, 0, 0], "recorder generation")
    check_eq(s.examine_replies[0]["body"], NEW,
             "recorder body exact")
    check(abs(s.examine_replies[0]["at"]
              - time.time()) < 5, "recorder at stamp")
    # Non-P direction, wrong major, truncated payload
    # all drop; multi-message payload records both.
    s._record_examine_replies(
        payload(0x1B, 3, NEW, dirb=0x70))
    s._record_examine_replies(payload(0x0E, 3, NEW))
    s._record_examine_replies(b"P\x1b\x03\xff\xff")
    check_eq(len(s.examine_replies), 5,
             "recorder drops non-P/wrong/truncated")
    s._record_examine_replies(
        payload(0x1B, 3, NEW) + payload(0x1B, 4, OLD))
    check_eq([r["minor"] for r in s.examine_replies],
             [2, 3, 4, 5, 6, 3, 4], "multi-message record")
    # Ring bound: cap + 5 in, exactly cap kept, newest
    # seqs, span cap - 1.
    s = fresh()
    for _ in range(1005):
        s._record_examine_replies(payload(0x1B, 3, NEW))
    check_eq(len(s.examine_replies), 1000, "ring bounded")
    seqs = [r["seq"] for r in s.examine_replies]
    check_eq(seqs[0], 6, "ring oldest kept")
    check_eq(seqs[-1], 1005, "ring newest kept")
    check_eq(seqs, list(range(6, 1006)), "ring seq exact")


def state_and_party_say_legs():
    # Respawn and every party verb refuse outside
    # in-world, unknown/None/empty states included,
    # with the state named and nothing queued.
    for state in ("disconnected", "connecting",
                  "connected", "character-select",
                  "unknown", None, ""):
        s = fresh()
        s.state = state
        check_raises(
            SessionError, s.respawn,
            f"respawn state {state!r}",
            f"cannot respawn while session is {state}")
        check_eq(queued(s), [],
                 f"respawn state {state!r} queued none")
    s = fresh()
    s.state = "connected"
    for verb, call, what in (
            ("party_invite", lambda: s.party_invite(OID),
             "invite to a party"),
            ("party_accept", lambda: s.party_accept(OID),
             "accept a party invitation"),
            ("party_list", lambda: s.party_list(),
             "request the party list"),
            ("party_remove", lambda: s.party_remove(OID),
             "remove a party member"),
            ("party_transfer",
             lambda: s.party_transfer(OID),
             "transfer party leadership"),
            ("party_say", lambda: s.party_say("hi"),
             "send party chat"),
            ("attack", lambda: s.attack(OID),
             "attack an object"),
            ("examine", lambda: s.examine(OID),
             "examine an object"),
            ("follow", lambda: s.follow(OID),
             "follow a character")):
        check_raises(
            SessionError, call, verb + " state refusal",
            f"cannot {what} while session is connected")
    check_eq(queued(s), [], "state refusals queued none")

    # State flip between check and queue cannot queue:
    # direct _queue_in_world after a flip, and a verb
    # whose builder flips state mid-call.
    s = fresh()
    s.state = "connected"
    check_raises(
        SessionError,
        lambda: s._queue_in_world(
            "attack an object", build_input_attack(OID)),
        "queue after flip",
        "cannot attack an object while session is "
        "connected")
    check_eq(queued(s), [], "queue after flip none")
    s = fresh()
    real_builder = session_mod.build_party_invite

    def flipping_builder(oid):
        s.state = "connected"
        return real_builder(oid)
    session_mod.build_party_invite = flipping_builder
    try:
        check_raises(
            SessionError, lambda: s.party_invite(OID),
            "flip during invite build",
            "cannot invite to a party while session is "
            "connected")
    finally:
        session_mod.build_party_invite = real_builder
    check_eq(queued(s), [], "flip during build none")
    check_eq(session_mod.build_party_invite, real_builder,
             "builder restored")

    # party_say text matrix, exact reasons, cap edge.
    say_bad = [
        ("", "text must be a non-empty string"),
        ("  ", "text must be a non-empty string"),
        ("a\x00b", "must not contain NUL/control"),
        ("x" * 16385, "text exceeds 16384 bytes"),
        (None, "party chat text must be valid Unicode"),
        (5, "party chat text must be valid Unicode"),
        ("\ud800", "party chat text must be valid "
                    "Unicode"),
    ]
    for text, needle in say_bad:
        s = fresh()
        check_raises(
            (SessionError, ValueError),
            lambda s=s, text=text: s.party_say(text),
            f"party_say {text!r:.30}", needle)
        check_eq(queued(s), [],
                 f"party_say {text!r:.30} queued none")
    s = fresh()
    receipt = s.party_say("x" * 16384)
    check_receipt(receipt, "party_say cap")
    frames = queued(s)
    check_eq(len(frames), 1, "party_say cap one frame")
    check_eq(len(frames[0]), 16396, "party_say cap frame")


def party_recorder_and_list_legs():
    # Recorder: major 14 any minor, party chat sent
    # (9,6) and received (18,6) both recorded, other
    # chat dropped; snapshot dicts exact.
    s = fresh()
    s._record_party(payload(
        14, 3, struct.pack("<II", 1, OID)))
    s._record_party(payload(
        9, 6, struct.pack("<I", OID) + b"hi\x00"))
    s._record_party(payload(
        18, 6, struct.pack("<I", OID) + b"hi\x00"))
    s._record_party(payload(
        14, 9, struct.pack("<I", OID) + b"\x00"))
    s._record_party(payload(9, 2, b"shout"))
    check_eq(s.party_messages_total, 4, "party total")
    check_eq(s.party_snapshot(), [
        {"seq": 1, "major": 14, "minor": 3,
         "body": "0100000034120000"},
        {"seq": 2, "major": 9, "minor": 6,
         "body": "34120000686900"},
        {"seq": 3, "major": 18, "minor": 6,
         "body": "34120000686900"},
        {"seq": 4, "major": 14, "minor": 9,
         "body": "3412000000"}], "party snapshot exact")
    check_eq(s.party_snapshot(since_seq=2),
             s.party_snapshot()[2:], "snapshot cursor")

    def list_leg(arrivals, timeout=0, state="in-world",
                 pre=()):
        s = fresh()
        s.state = state
        for a in pre:
            s._record_party(a)
        orig = s.party_list

        def fake():
            for a in arrivals:
                s._record_party(a)
            return orig()
        s.party_list = fake
        saved = server.CTX.player
        server.CTX.player = s
        try:
            out = server.tool_player_party_list(
                {"timeout": timeout})
            return s, out["content"][0]["text"]
        finally:
            server.CTX.player = saved
            check_eq(server.CTX.player, saved,
                     "CTX player restored")

    head = ("Party-list request queued (wire message "
            "14/2, sent on the next hold-loop tick).")
    s, text = list_leg([payload(
        14, 3, struct.pack("<II", 1, OID))])
    check_eq(text, head + "\nParty-list reply: major 14 "
             "minor 3 body 0100000034120000",
             "list reply text exact")
    check_eq(queued_hex(s), ["700e020b0000000000000000"],
             "list request frame")
    # Party chat in the window does not witness; only
    # (14,3) does. Unrelated line exact.
    s, text = list_leg([payload(
        18, 6, struct.pack("<I", OID) + b"hi\x00")])
    check_eq(text, head + "\nNo party-list reply "
             "recorded within 0 s - the request is "
             "queued regardless; check party_snapshot "
             "via perception later.\nUnrelated party "
             "traffic in the window (not the list "
             "reply): major 18 minor 6 body "
             "34120000686900", "list unrelated exact")
    # Multiple replies plus unrelated, order exact.
    s, text = list_leg([
        payload(14, 3, struct.pack("<II", 1, OID)),
        payload(14, 3, struct.pack("<II", 2, 0x9999)),
        payload(14, 9, b"\x01\x02")])
    check_eq(text, head + "\nParty-list reply: major 14 "
             "minor 3 body 0100000034120000\nParty-list "
             "reply: major 14 minor 3 body "
             "0200000099990000\nUnrelated party traffic "
             "in the window (not the list reply): "
             "major 14 minor 9 body 0102",
             "list multiple exact")
    # Pre-existing (14,3) before the seq cursor does
    # not witness.
    s, text = list_leg([], pre=[payload(
        14, 3, struct.pack("<II", 1, OID))])
    check_eq(text, head + "\nNo party-list reply "
             "recorded within 0 s - the request is "
             "queued regardless; check party_snapshot "
             "via perception later.",
             "list cursor exact")
    # State refusal maps SessionError to ToolError.
    s = fresh()
    s.state = "connected"
    saved = server.CTX.player
    server.CTX.player = s
    try:
        check_raises(
            server.ToolError,
            lambda: server.tool_player_party_list(
                {"timeout": 0}),
            "list state ToolError",
            "cannot request the party list while "
            "session is connected")
    finally:
        server.CTX.player = saved
    check_eq(queued(s), [], "list state queued none")
    # Timeout validation matrix at the tool layer.
    for bad in ("x", True, -1, 61, NAN, INF):
        s = fresh()
        saved = server.CTX.player
        server.CTX.player = s
        try:
            check_raises(
                server.ToolError,
                lambda bad=bad:
                server.tool_player_party_list(
                    {"timeout": bad}),
                f"list timeout {bad!r}",
                "player_party_list timeout must be a "
                "finite number")
        finally:
            server.CTX.player = saved
        check_eq(queued(s), [],
                 f"list timeout {bad!r} queued none")
    # Legal timeout edges return on the injected reply;
    # missing timeout uses the default.
    for good in (0, 60, None):
        s, text = list_leg(
            [payload(14, 3, struct.pack("<II", 1, OID))],
            timeout=good)
        check("Party-list reply" in text,
              f"list timeout {good!r} legal")


def main():
    timeout_and_oid_matrix()
    exact_frames_and_receipts()
    attack_witness_branches()
    examine_branches()
    recorder_legs()
    state_and_party_say_legs()
    party_recorder_and_list_legs()
    # Negative control: check() really raises, and the
    # counter is restored so the denominator is exact.
    snapshot = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) accepted")
    CHECKS[0] = snapshot
    check(True, "negative control raised")
    # AST self-check: zero bare asserts in this file.
    with open(os.path.abspath(__file__)) as f:
        tree = ast.parse(f.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts")
    if EXPECTED_CHECKS:
        check_eq(CHECKS[0], EXPECTED_CHECKS,
                 "exact check count")
    print(f"test_party_attack_examine_361: PASS "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
