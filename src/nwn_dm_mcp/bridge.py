"""SQLite bridge queue writer.

DM actions that are impractical to reverse at the wire level are
routed server-side instead (SPIKE.md SS11): the MCP server writes
one row per action into the `bridge_action_queue` table of the
world database, and a server-side consumer (an NWNX/NWScript
poller on a ~6 s heartbeat) executes or refuses each row.

Row contract (mirrors the in-module queue exactly):

    id          INTEGER PRIMARY KEY AUTOINCREMENT
    created_at  TEXT  'YYYY-MM-DD HH:MM:SS' (UTC, SQLite
                      CURRENT_TIMESTAMP format)
    actor_tag   TEXT  creature tag to drive; empty = the
                      consumer's default actor (the stand-in for
                      inhabitant verbs; DM verbs default to the
                      DM avatar)
    action      TEXT NOT NULL  the verb ('jump', 'spawn', ...)
    target_tag  TEXT  target creature/placeable/waypoint tag
    location    TEXT  point as "area_tag:x:y:z"
    message     TEXT  free text (e.g. a speak line)
    param       TEXT  verb-specific parameter
    status      TEXT NOT NULL  'pending' on insert; the consumer
                      claims it ('processing') then moves it to
                      'done' or 'refused'
    result      TEXT  outcome / refusal reason (consumer-written)
    sent_at     TEXT  completion time (consumer-written)
"""
import math
import os
import re
import sqlite3
from datetime import datetime, timezone

QUEUE_TABLE = "bridge_action_queue"

CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS bridge_action_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT,
    actor_tag TEXT,
    action TEXT NOT NULL,
    target_tag TEXT,
    location TEXT,
    message TEXT,
    param TEXT,
    status TEXT NOT NULL,
    result TEXT,
    sent_at TEXT
)
"""


class BridgeError(Exception):
    """Bridge write failed; message is safe to show."""


# Every token carries the (?=\s|$) field-boundary anchor
# the done/area forms got in the scan-bound fix; this form
# missed it, so a malformed token truncated silently and
# the row still parsed as a live witness (oid:7ffffffeXYZ
# presented oid 0x7ffffffe, nth:0junk presented nth 0).
# The (?!\s+label:) alternative on each optional field is
# the other half: anchoring alone would let a present-but-
# malformed field (type:1junk, loc ...:3junk) fall out of
# its optional group and silently drop, presenting the
# rest of the row as fact. With the guard, a label that is
# present must parse whole or the row is refused; a label
# that is absent (older consumers) still yields None.
_INSPECT_RESULT_RE = re.compile(
    r"(?:RESULT:)?oid:(?P<oid>[0-9a-fA-F]+)(?=\s|$)"
    r"(?:\s+type:(?P<type>-?\d+)(?=\s|$)|(?!\s+type:))"
    r"(?:\s+loc:(?P<area>[^:\s]*):"
    r"(?P<x>-?\d+(?:\.\d+)?):(?P<y>-?\d+(?:\.\d+)?):"
    r"(?P<z>-?\d+(?:\.\d+)?)(?=\s|$)|(?!\s+loc:))"
    r"(?:\s+nth:(?P<nth>\d+)(?=\s|$)|(?!\s+nth:))")

# The (?=\s|$) anchors on the token groups below are load-
# bearing, not cosmetic: an unanchored \S+ / hex token in
# front of a .*? field hunt backtracks one char at a time,
# rescanning the tail at every step (quadratic). A 16k
# type= token took ~1.9 s to refuse and a 5M token
# extrapolates to hours wedging the tool thread. Anchored,
# each backtrack step fails the lookahead in O(1) and the
# refusal is linear. Fields are space-separated in every
# documented consumer form, so the anchor costs nothing.
# The (?!\s+oid:) guard on the optional oid field is
# the done-form half of the RESULT-form fix above:
# without it a present-but-malformed oid (oid:1aXYZ)
# fell out of its optional group, the area hunt skipped
# over it, and the row parsed with oid silently None.
# With the guard, an oid label that is present must
# parse whole or the done form does not match (and the
# done-marker refusal in _parse_inspect_result_str
# keeps the RESULT pattern from presenting the oid
# alone); an absent oid (older consumers) still yields
# None. The (?=\s|$) after pos=(...) likewise refuses
# a pos token with junk glued to its closing paren.
# The nth hunt is the same guard one field later: the
# optional (?:.*?\bnth=...)? group dropped a present-
# but-malformed nth (nth=5junk, nth=abc, nth=-1) to
# None - the absent-nth shape - and skipped a malformed
# first nth= to present a later one (nth=0junk nth=3
# presented nth 3). nth is the duplicate-tag index, so
# that drop misattributes which object the row witnessed.
# The tempered hunt ((?!\bnth=).)*? cannot cross an nth=
# label, so the first label must parse whole; the
# negative-lookahead alternative succeeds only when no
# nth= label exists in the tail at all (older consumers
# still yield None, trailing fields included).
# The area hunt is tempered the same way: a plain .*?
# skipped a first area= label that did not lead
# straight to pos= and presented a later area= instead
# (area=First area=Second pos=(1,2,3) presented
# area_tag Second), witnessing a location the first
# area field never named. The tempered hunt cannot
# cross an area= label, so the first label must parse
# whole (area then pos) or the done form does not
# match and the done-marker refusal applies.
# The hunts are tempered against oid: for the same
# reason: they crossed a second oid: label in the hunt
# region and dropped it (oid:1a oid:2b area= presented
# oid 0x1a, first-wins), and the nth hunt crossed an
# oid: label after pos=/tag= - outside its documented
# slot right after type= - dropping it to None, the
# absent-oid shape. The area hunt is tempered against
# nth= for the mirror reason: nth= before area= was
# crossed and dropped to None, the absent-nth shape,
# though the row carries an index outside its slot
# after pos=. oid is the identity the row
# witnesses, so a present oid label the slot did not
# consume refuses the row. The no-nth alternative
# likewise succeeds only when the tail carries neither
# nth= nor oid:, or a misplaced oid with no nth after
# it would still drop to None.
_INSPECT_DONE_RE = re.compile(
    r"done: inspect type=(?P<type>\S+)(?=\s|$)"
    r"(?:\s+oid:(?P<oid>[0-9a-fA-F]+)(?=\s|$)"
    r"|(?!\s+oid:))"
    r"(?:(?!\barea=|\boid:|\bnth=).)*?\barea=(?P<area>\S*)"
    r"\s+pos=\((?P<x>-?\d+(?:\.\d+)?),"
    r"(?P<y>-?\d+(?:\.\d+)?),(?P<z>-?\d+(?:\.\d+)?)\)"
    r"(?=\s|$)"
    r"(?:(?:(?!\bnth=|\boid:).)*?\bnth=(?P<nth>\d+)(?=\s|$)"
    r"|(?!(?:(?!\bnth=|\boid:).)*(?:\bnth=|\boid:)))")

_INSPECT_AREA_RE = re.compile(
    r"done: inspect type=area"
    r"(?:\s+oid:(?P<oid>[0-9a-fA-F]+)(?=\s|$)"
    r"|(?!\s+oid:))"
    r"\s+tag=(?P<tag>\S+)(?=\s|$)"
    r"(?:(?:(?!\bnth=|\boid:).)*?\bnth=(?P<nth>\d+)(?=\s|$)"
    r"|(?!(?:(?!\bnth=|\boid:).)*(?:\bnth=|\boid:)))")

# A legal inspect row is a few hundred chars (name=
# included). The result column is consumer-written free
# text, so refuse past this cap instead of scanning an
# unbounded string; leading-zero fields stay free inside
# it. Past-cap rows are malformed, not live witnesses.
MAX_INSPECT_RESULT_CHARS = 8192

# An NWN area tag is a short toolset identifier (the
# longest live example is 22 chars); a tag approaching
# the 8192 result cap is consumer garbage, not a live
# witness, and must not ride into area_tag unbounded.
MAX_AREA_TAG_CHARS = 64

# The done-form type token is a short consumer vocabulary
# word (creature / placeable / waypoint / item / door /
# area; the longest documented is 9 chars). Like the area
# tag, it was unbounded within the 8192 result cap, so an
# 8000-char type token parsed as a live witness type.
MAX_INSPECT_TYPE_CHARS = 32

_INT32_MIN = -2**31
_INT32_MAX = 2**31 - 1


def _bounded_int(text, base, max_significant,
                 lo=None, hi=None):
    """int(text, base) with a significant-digit cap.

    The result column is consumer-written free text: an
    unbounded digit run past Python's 4300-digit conversion
    limit raised a bare ValueError out of the parse (and a
    merely huge run built a giant int no NWN field can
    hold). Leading zeros are free; more than
    max_significant significant digits is malformed. When
    lo/hi are given the value must also fit that range:
    nth (an object index) and type (an OBJECT_TYPE) are
    NWScript int32, so a well-formed 9999999999 is still
    not a live witness."""
    digits = text.lstrip("-+").lstrip("0") or "0"
    if len(digits) > max_significant:
        raise ValueError(
            f"integer field over {max_significant} "
            f"significant digits: {text[:24]!r}...")
    # Convert the stripped digits, not text: the 4300-digit
    # limit counts leading zeros too.
    value = int(digits, base)
    if text.startswith("-"):
        value = -value
    if (lo is not None and value < lo) or \
            (hi is not None and value > hi):
        raise ValueError(
            f"integer field outside [{lo}, {hi}]: "
            f"{text[:24]!r}")
    return value


# An in-area NWN position is a few hundred units at
# most (the largest area is 32 tiles of 10 units), so
# this cap is over a thousand times any real witness.
# The 32-char text cap alone still let a finite
# 32-digit coordinate (1e32) parse as a live position.
MAX_COORD_MAGNITUDE = 1_000_000


def _bounded_coord(text):
    """float(text) for a loc/pos coordinate, refusing
    overlong text, non-finite results, and absurd
    magnitudes: a 400-digit coordinate parsed to inf
    and a 32-digit one to 1e32, both reported as a
    live position."""
    if len(text) > 32:
        raise ValueError(
            f"coordinate over 32 chars: {text[:24]!r}...")
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"non-finite coordinate: {text!r}")
    if abs(value) > MAX_COORD_MAGNITUDE:
        raise ValueError(
            f"coordinate magnitude over "
            f"{MAX_COORD_MAGNITUDE}: {text[:24]!r}")
    return value


def _bounded_area_tag(text):
    """Area tag from an inspect payload, refusing an
    overlong tag: the tag/area/loc token was unbounded
    within the 8192 result cap, so an 8000-char tag
    parsed as a live area_tag. Empty stays None (the
    older-consumer omission shape)."""
    if not text:
        return None
    if len(text) > MAX_AREA_TAG_CHARS:
        raise ValueError(
            f"area tag over {MAX_AREA_TAG_CHARS} chars: "
            f"{text[:24]!r}...")
    return text


def _bounded_inspect_type(text):
    """Type word from a done-form inspect payload,
    refusing an overlong token: type=\\S+ was unbounded
    within the 8192 result cap, so an 8000-char token
    parsed as a live witness type. The consumer
    vocabulary is short words (longest documented:
    placeable, 9 chars); past the cap the row is
    malformed, not a live witness."""
    if len(text) > MAX_INSPECT_TYPE_CHARS:
        raise ValueError(
            f"inspect type over {MAX_INSPECT_TYPE_CHARS} "
            f"chars: {text[:24]!r}...")
    return text


# The RESULT-form type is a GetObjectType value: a
# single OBJECT_TYPE_* bit (creature 1, item 2,
# trigger 4, door 8, area_of_effect 16, waypoint 32,
# placeable 64, store 128, encounter 256, sound 512;
# live rows: type:1 PC, type:64 placeable). The int32
# bound alone let type:0, type:3 (a bitmask no single
# object carries), type:32767 (OBJECT_TYPE_ALL, a
# mask), and type:2147483647 parse as a complete
# witness of a type no consumer writes. Refuse values
# outside the closed set; absent type (older
# consumers) still yields None.
_RESULT_OBJECT_TYPES = (1, 2, 4, 8, 16, 32, 64, 128,
                        256, 512)


def _bounded_result_type(text):
    value = _bounded_int(text, 10, 10,
                         _INT32_MIN, _INT32_MAX)
    if value not in _RESULT_OBJECT_TYPES:
        raise ValueError(
            f"inspect type outside OBJECT_TYPE set: "
            f"{text[:24]!r}")
    return value


# oid is the identity handed to attack/use/cast
# verbs, so a sentinel must not present as a live
# object: oid:0 and oid:7f000000 (OBJECT_INVALID)
# parsed in every form, and oid:ffffffff - the -1
# OBJECT_INVALID form (protocol.py) - still did.
# The consumer writes ObjectToString of a valid
# object or area only, so none is legal output; an
# absent oid (older consumers) still yields None.
_OID_SENTINELS = (0, 0x7F000000, 0xFFFFFFFF)


def _bounded_oid(text):
    value = _bounded_int(text, 16, 8)
    if value in _OID_SENTINELS:
        raise ValueError(
            f"inspect oid is a sentinel: {text[:24]!r}")
    return value


def parse_inspect_result(result):
    """Parse a bridge inspect/spawn RESULT payload.

    Consumer form (rgx_bridge_poll): "RESULT:oid:<hex>
    type:<int> loc:<area_tag>:<x>:<y>:<z> nth:<n>" - the
    deployed consumer omits the RESULT: prefix (live
    row 2026-12-15: "oid:7ffffffe type:1
    loc:TheReachingWoodsSouth:28.72:117.74:0.00 nth:0"),
    so the prefix is optional here. ObjectToString
    renders the oid as bare hex, type/nth may be absent
    on older consumers, and loc coordinates may be
    negative. The reconciled consumer answers
    "done: inspect type=creature oid:<hex> tag=<tag>
    name=... area=<area> pos=(x,y,z) hp=<cur>/<max>
    pc=<0/1> nth=<n>" (area targets: "type=area
    oid:<hex> tag=<tag> ... nth=0", no position). The
    first reconciled build omitted the oid field
    (2026-12-15 tag->oid regression); rows from it still
    parse, with oid None.
    Returns {"oid": int or None, "type": int/str or
    None, "area_tag": str or None, "position": (x, y, z)
    or None, "nth": int or None}, or None when the
    payload is neither form (a refusal reason, an
    empty result, garbage)."""
    # The result column is consumer-written and SQLite
    # typing is flexible: a non-str value (int/blob row)
    # crashed the regex search with a bare TypeError.
    if not isinstance(result, str) or not result:
        return None
    if len(result) > MAX_INSPECT_RESULT_CHARS:
        return None
    try:
        return _parse_inspect_result_str(result)
    except ValueError:
        # Overlong/non-finite field: malformed payload,
        # not a live witness.
        return None


# No "sound": NWScript has no OBJECT_TYPE_SOUND constant, so
# the consumer cannot filter or name that type; a sound object
# enumerates under the "object" fallback (rgx_bridge_dm.nss
# AreaObjectTypeName). Do not invent a numeric value for it.
AREA_OBJECT_TYPES = (
    "creature", "item", "trigger", "door", "aoe", "waypoint",
    "placeable", "store", "encounter", "object")

# One area_objects verdict row: header + up to 40 entries.
# A legal row is a few KB; refuse past this cap instead of
# scanning an unbounded consumer-written string.
MAX_AREA_OBJECTS_RESULT_CHARS = 16384

_AREA_OBJECTS_RE = re.compile(
    r"^done: area_objects area=(?P<area>\S+)"
    r" oid:(?P<area_oid>[0-9a-fA-F]+)"
    r" filter=(?P<filter>all|" + "|".join(AREA_OBJECT_TYPES[:-1]) + r")"
    r" total=(?P<total>\d+) offset=(?P<offset>\d+)"
    r" shown=(?P<shown>\d+) next=(?P<next>-?\d+)"
    r" scan_truncated=(?P<scan_truncated>[01])"
    r" entries=\[(?P<entries>.*)\]$")

_AREA_OBJECT_ENTRY_RE = re.compile(
    r"^oid:(?P<oid>[0-9a-fA-F]+)"
    r" type=(?P<type>" + "|".join(AREA_OBJECT_TYPES) + r")"
    r" tag=(?P<tag>\S+) resref=(?P<resref>\S+)"
    r" pos=\((?P<x>-?\d+(?:\.\d+)?),(?P<y>-?\d+(?:\.\d+)?),"
    r"(?P<z>-?\d+(?:\.\d+)?)\)"
    r"(?: trap=(?P<trap>-?\d+))?$")


def parse_area_objects_result(result):
    """Parse a bridge area_objects verdict row.

    Consumer form (rgx_bridge_dm DoDmAreaObjects):
    "done: area_objects area=<tag> oid:<hex> filter=<name>
    total=<n> offset=<n> shown=<k> next=<offset|-1>
    scan_truncated=<0|1> entries=[oid:<hex> type=<name>
    tag=<tag|-> resref=<resref|-> pos=(x,y,z)
    [trap=<base type>]; ...]". Returns the header fields
    plus "entries": [{oid, type, tag, resref, position,
    trap}] with "-" tag/resref as None and trap None when
    absent, or None when the payload is not exactly that
    form (a refusal reason, garbage, a shown count that
    disagrees with the entry list, a next offset that
    disagrees with offset+shown<total)."""
    if not isinstance(result, str) or not result:
        return None
    if len(result) > MAX_AREA_OBJECTS_RESULT_CHARS:
        return None
    m = _AREA_OBJECTS_RE.match(result)
    if m is None:
        return None
    try:
        total = _bounded_int(m.group("total"), 10, 10, 0, _INT32_MAX)
        offset = _bounded_int(m.group("offset"), 10, 10, 0, _INT32_MAX)
        shown = _bounded_int(m.group("shown"), 10, 10, 0, 40)
        nxt = _bounded_int(m.group("next"), 10, 11, -1, _INT32_MAX)
        area_oid = _bounded_oid(m.group("area_oid"))
    except ValueError:
        return None
    raw = m.group("entries")
    parts = [] if raw == "" else raw.split("; ")
    if len(parts) != shown:
        return None
    if shown > max(0, total - offset):
        return None
    expected_next = offset + shown if offset + shown < total else -1
    if nxt != expected_next:
        return None
    entries = []
    for part in parts:
        em = _AREA_OBJECT_ENTRY_RE.match(part)
        if em is None:
            return None
        try:
            entries.append({
                "oid": _bounded_oid(em.group("oid")),
                "type": em.group("type"),
                "tag": (None if em.group("tag") == "-"
                        else em.group("tag")),
                "resref": (None if em.group("resref") == "-"
                           else em.group("resref")),
                "position": (_bounded_coord(em.group("x")),
                             _bounded_coord(em.group("y")),
                             _bounded_coord(em.group("z"))),
                "trap": (_bounded_int(em.group("trap"), 10, 11,
                                      -_INT32_MAX - 1, _INT32_MAX)
                         if em.group("trap") is not None else None),
            })
        except ValueError:
            return None
    return {
        "area_tag": m.group("area"),
        "area_oid": area_oid,
        "filter": m.group("filter"),
        "total": total,
        "offset": offset,
        "shown": shown,
        "next": nxt,
        "scan_truncated": m.group("scan_truncated") == "1",
        "entries": entries,
    }


# Duplicate identity/position/index labels in a done/
# area row parsed first-wins: tag=First tag=Second
# presented First, a second pos= was crossed by the
# nth hunt and dropped, and a trailing second nth=
# was ignored past the match. Each label names which
# object or place the row witnessed, so two values
# for one field make the row ambiguous - refuse it
# rather than present the first. Single labels in
# any documented order, and absent labels (older
# consumers), are unaffected. type= belongs here
# too: a second type= after the oid slot was crossed
# by the area hunt and dropped, presenting the first
# type (type=creature ... type=door -> creature).
# The auxiliary labels (hp=/pc=/name=/resref=/
# creatures=/placeables=) are the same: neither
# form consumes them into the result, so a second
# one dropped silently wherever it sat, presenting
# the consumed fields though the row carries two
# values for one field. Single auxiliary labels
# stay legal on the form that writes them. The
# type-conditional labels (dm=/frozen= on
# creatures, locked=/open= on doors, locked= on
# placeables) are the same: a second one dropped
# silently (dm=0 dm=1 presented the consumed
# fields though the row carries two values).
_DONE_FIELD_LABELS = ("type=", "tag=", "area=", "pos=",
                      "nth=", "hp=", "pc=", "name=",
                      "resref=", "creatures=",
                      "placeables=", "dm=", "frozen=",
                      "locked=", "open=")


def _has_duplicate_done_field(result):
    for label in _DONE_FIELD_LABELS:
        seen = 0
        for _ in re.finditer(r"\b" + label, result):
            seen += 1
            if seen > 1:
                return True
    return False


# The hunt tempering guards oid: labels inside the
# match span, but a label after nth= (past the end of
# the match) or before the done marker fell outside
# the span and dropped silently: first-wins over a
# second identity when the slot was filled, and the
# absent-oid None shape when it was not. The row must
# carry exactly the oid: labels the slot consumed
# (one in its slot, or none for older consumers).
# nth= has the same hole one field later: the
# duplicate-field check refuses a second nth=, but a
# single nth= before the done marker fell outside
# the span and dropped to the absent-nth None shape
# though the row carries an index outside its slot
# after pos=/tag=. Same rule: exactly the nth=
# labels the slot consumed.
def _has_unconsumed_label(result, match, label, group):
    consumed = 1 if match.group(group) is not None else 0
    seen = len(re.findall(r"\b" + re.escape(label), result))
    return seen != consumed


def _has_unconsumed_slot_label(result, match):
    # nth:/type:/loc: are the RESULT-form spellings;
    # the done/area forms never consume them, so a
    # cross-form nth:5 label dropped silently to the
    # absent-nth None shape (or first-wins over a
    # slot nth=0), though the row carries an index,
    # and a cross-form type:2 / loc:B:9:9:9 label was
    # crossed by a hunt (or sat before the done
    # marker / past nth=) and dropped, presenting the
    # done-form type/area/position though the row
    # carries a second, conflicting type/place. Any
    # RESULT-spelling witness label refuses. The
    # remaining witness labels in the opposite
    # punctuation had the same hole: oid= (the slot
    # consumes oid:) and tag:/area:/pos: (the forms
    # consume tag=/area=/pos=) dropped silently
    # wherever they sat, presenting the consumed
    # identity/object/place though the row carries a
    # second one in that spelling. Neither spelling
    # is ever consumed here, so any refuses. The
    # auxiliary labels in colon spelling (hp:/pc:/
    # name:/resref:/creatures:/placeables:) are the
    # same: the done form writes them with =, so a
    # colon one dropped silently wherever it sat,
    # presenting the consumed fields though the row
    # carries a second hp/name/etc. Never consumed,
    # any refuses. The type-conditional labels in
    # colon spelling (dm:/frozen:/locked:/open:)
    # dropped the same way, so they refuse too.
    return (_has_unconsumed_label(result, match, "oid:", "oid")
            or _has_unconsumed_label(result, match, "nth=", "nth")
            or re.search(r"\b(?:nth|type|loc|tag|area|pos"
                         r"|hp|pc|name|resref|creatures"
                         r"|placeables|dm|frozen|locked"
                         r"|open):"
                         r"|\boid=",
                         result) is not None)


# The area form consumes neither area= nor pos=:
# area_tag comes from tag= and position is None. An
# area=/pos= label on an area row was crossed by the
# nth hunt (or sat before the done marker / past
# nth=) and dropped silently, presenting position
# None though the row carries a place. A tag= plus a
# full area=/pos= tail is worse: it matches the
# creature done form first, presenting the tail area
# and dropping tag=, witnessing a different area
# than the row named. Refuse any area-form row
# carrying either label, wherever it sits. hp=/pc=
# are creature vitals the area form never writes:
# on an area row they were crossed by the nth hunt
# (or sat before the done marker / past nth=) and
# dropped the same way, so they refuse too.
# resref= is the same: an object field the area
# form never writes (area rows carry name=/
# creatures=/placeables=; name= stays legal). The
# type-conditional labels (dm=/frozen=/locked=/
# open=) are object fields the area form never
# writes either, and dropped the same way.
def _has_area_form_position_label(result):
    return re.search(r"\b(?:area|pos|hp|pc|resref|dm"
                     r"|frozen|locked|open)=",
                     result) is not None


# creatures=/placeables= are area counts the
# non-area done form never writes: a single one
# on a creature/door/etc. row was crossed by a
# hunt (or sat before the done marker / past
# nth=) and dropped silently, presenting the
# consumed fields as a complete witness. Refuse
# any non-area done row carrying either label,
# wherever it sits.
def _has_done_form_area_count_label(result):
    return re.search(r"\b(?:creatures|placeables)=",
                     result) is not None


# dm=/frozen=/locked=/open= are type-conditional:
# the consumer writes dm=/frozen= only on
# creatures, locked=/open= only on doors, and
# locked= only on placeables (waypoint/item/
# object rows carry none). On any other type one
# was crossed by a hunt (or sat before the done
# marker / past nth=) and dropped silently,
# presenting the consumed fields as a complete
# witness though the row carries a field its type
# never writes. Refuse the wrong-type labels,
# wherever they sit; the right-type singles stay
# legal. hp=/pc= are the same: creature vitals
# written only in the consumer's creature branch
# (with dm=/frozen=), so on a door/placeable/
# waypoint/item/object row one dropped the same
# way; the area form already refused them.
_TYPE_CONDITIONAL_LABELS = {
    "creature": ("locked", "open"),
    "door": ("dm", "frozen", "hp", "pc"),
    "placeable": ("dm", "frozen", "open", "hp", "pc"),
}


def _has_done_form_wrong_type_label(result, type_word):
    refused = _TYPE_CONDITIONAL_LABELS.get(
        type_word, ("dm", "frozen", "locked", "open",
                    "hp", "pc"))
    return re.search(
        r"\b(?:" + "|".join(refused) + r")=",
        result) is not None


# The consumer's type vocabulary is a closed set
# (rgx_bridge_dm.nss InspectObject: creature / door /
# placeable / waypoint / item, defaulting to object;
# area is the separate area form). Any other word -
# type=banana, a capitalized spelling - parsed as a
# complete witness of a type no consumer writes.
# Refuse words outside the set; the six stay legal.
_DONE_INSPECT_TYPES = ("creature", "door", "placeable",
                       "waypoint", "item", "object")

# Auxiliary values were never validated: none is
# consumed into the result, so hp=banana pc=7,
# locked=7, or creatures=banana was crossed by a
# hunt (or sat before the done marker / past nth=)
# and dropped silently, presenting the consumed
# fields as a complete witness though the row
# carries a value its consumer never writes. The
# consumer emits hp=<cur>/<max> as NWScript ints
# (cur may be negative on a dead creature),
# pc=/dm=/frozen=/locked=/open= as 0/1 (bPc/bDm
# flags, RGX_FROZEN set only to 0/1, GetLocked/
# GetIsOpen TRUE/FALSE), and creatures=/placeables=
# as non-negative counts. A present label whose
# value is not that shape refuses the row, wherever
# it sits; absent labels (older consumers) and
# well-formed singles stay legal. Two value pairs
# were still impossible shapes: hp=<cur>/0 (a
# creature GetMaxHitPoints is at least 1; cur may be
# negative or, with temporary hitpoints, over max,
# so only the zero denominator refuses) and
# dm=1 pc=0 (GetIsPC is true for a DM avatar - the
# PC functions target any player, DM included, and
# rgx_bridge_inc.nss finds the DM as the first PC
# with GetIsDM - so a DM row always carries pc=1;
# absent pc= stays the older-consumer shape). The
# area counts were likewise unbounded past int32:
# the DoDmInspect count loop stops at nSeen < 1000
# and counts every object in the area toward nSeen
# (creatures and placeables are subsets), so each
# count and their sum are at most 1000 - yet
# creatures=1001, placeables=1001, and
# creatures=600 placeables=401 parsed as complete
# witnesses. A count, or a present pair summing,
# past 1000 refuses; the boundary 1000 (either
# count alone, or a pair summing to it), absent
# counts (older consumers), and the same words
# inside a quoted name (masked before the scans)
# stay legal.
_AUX_VALUE_PATTERNS = (
    ("hp", r"(-?\d{1,10})/(\d{1,10})"),
    ("pc", r"[01]"),
    ("dm", r"[01]"),
    ("frozen", r"[01]"),
    ("locked", r"[01]"),
    ("open", r"[01]"),
    ("creatures", r"(\d{1,10})"),
    ("placeables", r"(\d{1,10})"),
)


def _has_malformed_aux_value(result):
    for label, pattern in _AUX_VALUE_PATTERNS:
        seen = len(re.findall(r"\b" + label + "=", result))
        if not seen:
            continue
        valid = 0
        for m in re.finditer(
                r"\b" + label + "=" + pattern + r"(?=\s|$)",
                result):
            # The 10-digit cap alone let a value past
            # int32 parse (hp=9999999999/5,
            # creatures=9999999999): NWScript ints are
            # int32, the bound nth/type already enforce.
            try:
                for group in m.groups():
                    _bounded_int(group, 10, 10,
                                 _INT32_MIN, _INT32_MAX)
            except ValueError:
                continue
            if label == "hp" and \
                    int(m.group(2).lstrip("0") or "0") == 0:
                continue
            valid += 1
        if valid != seen:
            return True
    if re.search(r"\bdm=1(?=\s|$)", result) and \
            re.search(r"\bpc=0(?=\s|$)", result):
        return True
    counts = []
    for label in ("creatures", "placeables"):
        m = re.search(r"\b" + label + r"=(\d{1,10})"
                      r"(?=\s|$)", result)
        if m is not None:
            counts.append(int(m.group(1)))
    if counts and sum(counts) > 1000:
        return True
    return False


# tag=/resref= values were never validated: neither
# is consumed into the result, so tag= or resref=
# with an empty value was crossed by a hunt and
# dropped silently, presenting the consumed fields
# as a complete witness. The consumer resolves the
# object by the requested non-empty tag
# (rgx_bridge_dm.nss DoDmInspect), so an empty tag=
# is never legal output. resref= is GetResRef: a
# PC/DM avatar (creature pc=1) legitimately has
# none, so empty stays legal there, and the
# type=object fallback (trigger/store/sound/etc.)
# is left alone; on creature pc=0 / door /
# placeable / waypoint / item - blueprint objects
# that always carry a resref - empty refuses,
# wherever it sits. Absent labels stay legal. An
# overlong resref refuses on every type: a blueprint
# resref is at most 16 chars (the consumer
# hard-refuses a longer one on spawn/give, and the
# wire resref fields are 16 bytes), so a 17+-char
# value is never GetResRef output - a PC/object
# resref is empty or a real resref, never overlong.
# The converse of the pc=1 carve-out was missing:
# a PC/DM avatar has no blueprint, so pc=1 with a
# nonempty resref= is likewise never GetResRef
# output, yet it parsed as a complete witness.
# pc=1 keeps resref= empty (or absent); pc=0 keeps
# its real resref. dm=1 is the same avatar by the
# other label (GetIsDM): dm=1 with pc= absent and
# a nonempty resref= still parsed, while dm=1
# with pc= absent and resref= empty refused -
# absent resref= was the only legal DM shape.
# dm=1 keeps resref= empty (or absent) too,
# wherever the labels sit; dm=1 pc=0 stays refused
# by the contradiction check above.
def _has_empty_tag_or_resref(result, type_word):
    if re.search(r"\btag=(?=\s|$)", result):
        return True
    if re.search(r"\bresref=\S{17,}(?=\s|$)", result):
        return True
    avatar = re.search(r"\b(?:pc|dm)=1(?=\s|$)",
                       result)
    if type_word == "creature" and avatar and \
            re.search(r"\bresref=\S", result):
        return True
    if type_word in ("door", "placeable", "waypoint",
                     "item"):
        return re.search(r"\bresref=(?=\s|$)",
                         result) is not None
    if type_word == "creature" and \
            re.search(r"\bresref=(?=\s|$)", result) and \
            not avatar:
        return True
    return False


# tag=/resref=/area= are GetTag/GetResRef output:
# NWN tags and resrefs are toolset identifiers -
# alphanumeric + underscore, object tags at most 32
# chars, resrefs at most 16 (above). Resrefs are
# the lowercase-only half of that pair: a blueprint
# resref is [a-z0-9_] (the toolset and the wire
# resref fields carry no uppercase), while tags
# keep mixed case (live area tag
# TheReachingWoodsSouth). The shared charset let
# resref=Commoner003 parse as a complete witness
# though GetResRef never writes an uppercase
# letter, so resref= refuses outside [a-z0-9_]
# wherever it sits; empty (pc=1/dm=1/object),
# absent (older consumers), lowercase resrefs, and
# mixed-case tag=/area= stay legal. Only the empty
# value (and, later, "=" / overlong resref) was
# refused, so tag=a=b, tag=a:b, tag=a/b, tag=a,b
# and a 33/100-char tag parsed as a complete
# witness (tag=locked=1 refused only incidentally
# via the wrong-type locked= scan), and on the area
# form / done area= the value rode into area_tag
# verbatim. A present tag/resref/area value outside
# the identifier charset, or past its length cap,
# refuses the row, wherever it sits; the RESULT
# loc: area segment is the same identifier and is
# checked at its parse site. Area tags keep the
# established 64-char cap (MAX_AREA_TAG_CHARS), so
# the area form passes that as its tag cap; empty
# resref=/area= keep their type-conditional shapes
# above. Absent labels and legit identifiers stay
# legal, and a label-shaped quoted name is masked
# before this scan runs.
_MAX_OBJECT_TAG_CHARS = 32
_TAG_LIKE_LIMITS = (("resref", 16),
                    ("area", MAX_AREA_TAG_CHARS))


def _has_malformed_tag_like_value(result,
                                  max_tag_chars):
    limits = (("tag", max_tag_chars,
               r"[A-Za-z0-9_]*"),) + \
        tuple((label, limit,
               r"[a-z0-9_]*" if label == "resref"
               else r"[A-Za-z0-9_]*")
              for label, limit in _TAG_LIKE_LIMITS)
    for label, limit, charset in limits:
        for m in re.finditer(r"\b" + label + r"=(\S*)",
                             result):
            value = m.group(1)
            if len(value) > limit or not re.fullmatch(
                    charset, value):
                return True
    return False


# name= is QuoteName(GetName(...)) output
# (rgx_bridge_dm.nss, both forms): always
# double-quoted, embedded quotes stripped, capped
# at 64 chars inside the quotes. It is not consumed
# into the result, so an empty name=, an unquoted
# name=Bob, an unterminated quote, quote-junk, or
# an over-cap quoted name was crossed by a hunt and
# dropped silently, presenting the consumed fields
# as a complete witness though no consumer writes
# that shape. A present name= must be exactly the
# QuoteName shape (name="" stays legal: an unnamed
# object); absent name= (older consumers) stays
# legal. Label-shaped words inside the quotes are
# name text, not fields - _mask_quoted_name blanks
# them before the label scans, so a creature named
# hp=9/9 parses while real fields outside the
# quotes keep every refusal.
def _has_malformed_name(result):
    seen = len(re.findall(r"\bname=", result))
    if not seen:
        return False
    valid = len(re.findall(
        r"\bname=\"[^\"]{0,64}\"(?=\s|$)", result))
    return valid != seen


# area= is GetTag(GetArea(oObj)): an in-world
# creature/door/placeable/waypoint always sits in
# a tagged area, so an empty area= presented a
# position with area_tag None - a place the row
# never named. item/object rows keep the empty
# shape (an inventory/store object may have no
# area), mirroring the resref carve-out above.
# The RESULT-form loc:: is the same: refuse the
# empty area segment for every admitted in-world
# type bit (creature 1, trigger 4, door 8,
# area_of_effect 16, waypoint 32, placeable 64,
# store 128, encounter 256, sound 512 - #257: the
# four-bit enumeration let the other five present a
# position with area_tag None); item (2) and absent
# type keep the omission shape.
def _has_empty_area(result, type_word):
    if type_word not in ("creature", "door",
                         "placeable", "waypoint"):
        return False
    return re.search(r"\barea=(?=\s|$)",
                     result) is not None


# QuoteName output is free text (GetName with embedded
# quotes stripped): a creature named hp=9/9, Bob tag=Eve,
# or nth=3 is legal consumer output, but every label
# scan - duplicate, unconsumed, wrong-type, aux-value,
# and the tempered area/nth hunts - ran over the quoted
# content too, so a label-shaped word inside a
# well-formed quoted name false-refused the whole row.
# Blank the content of each exactly-QuoteName-shaped
# name="..." (same length, positions preserved) before
# parsing: the name= label itself stays, so duplicate
# real name= fields and a name= outside a RESULT span
# still refuse, and malformed shapes (unquoted,
# unterminated, over-cap, quote-junk) are not masked
# and still refuse via _has_malformed_name. A label
# that exists only inside the name is then not a field:
# it neither duplicates a real one nor stands in for a
# missing area=/pos=/nth=.
_QUOTED_NAME_RE = re.compile(
    r"(\bname=\")([^\"]{0,64})(\"(?=\s|$))")


def _mask_quoted_name(result):
    return _QUOTED_NAME_RE.sub(
        lambda m: m.group(1) + " " * len(m.group(2))
        + m.group(3), result)


# Every refusal scan above enumerates known lowercase
# labels, and the three forms are found with re.search
# over tempered hunts, so two token classes dropped
# silently wherever they sat and the row still parsed
# as a complete witness (#255/#256): an uppercase /
# mixed-case variant of a known label or a wholly
# unknown label (HP=9/9, level=20), and bare non-label
# words - a refusal-shaped prefix in front of a done
# row, garbage in a hunt region, trailing prose, a
# second bare done marker. The consumer vocabulary is
# closed (rgx_bridge_dm.nss InspectObject + the area
# form, the RESULT form in the docstring above): one
# anchored row, fields only, nothing else. So
# enumerate the tokens: every whitespace-separated
# token must be a known lowercase label in either
# punctuation (the cross-form / colon-spelling guards
# above still refuse the spellings a form never
# consumes), the quoted name= token (content masked
# before this runs, so label-shaped or bare words
# inside the quotes are name text, not tokens), or
# the leading done marker - only at the start, so a
# second marker trailing a complete row refuses.
# A RESULT loc: area tag spelling a label is inside
# the single loc: token and stays legal; absent
# labels (older consumers) are unaffected.
_KNOWN_INSPECT_TOKEN_RE = re.compile(
    r"name=\"[^\"]*\""
    r"|(?:RESULT:)?oid:\S*"
    r"|(?:type|tag|name|resref|area|pos|nth|hp|pc|dm"
    r"|frozen|locked|open|creatures|placeables)=\S*"
    r"|(?:type|loc|nth|tag|area|pos|hp|pc|name"
    r"|resref|creatures|placeables|dm|frozen|locked"
    r"|open):\S*")
_DONE_MARKER_RE = re.compile(r"done:\s+inspect(?=\s|$)")


def _has_unknown_or_bare_token(result):
    pos = 0
    first = True
    end = len(result)
    while pos < end:
        while pos < end and result[pos].isspace():
            pos += 1
        if pos >= end:
            break
        if first:
            m = _DONE_MARKER_RE.match(result, pos)
            if m is not None:
                pos = m.end()
                first = False
                continue
        m = _KNOWN_INSPECT_TOKEN_RE.match(result, pos)
        if m is None or m.end() == pos:
            return True
        pos = m.end()
        # The quoted-name alternative can stop mid-token
        # (name="Bob"junk); a token must end at
        # whitespace or the end of the payload.
        if pos < end and not result[pos].isspace():
            return True
        first = False
    return False


def _parse_inspect_result_str(result):
    result = _mask_quoted_name(result)
    if _has_unknown_or_bare_token(result):
        return None
    # Done-form first: it carries oid: too, and the RESULT
    # pattern would match that field alone and drop the
    # area/position/nth the done form carries.
    # oid is a 32-bit object id (<=8 significant hex
    # digits); type/nth are small ints (<=10 significant
    # decimal digits covers int32).
    m2 = _INSPECT_DONE_RE.search(result)
    if m2 is not None and (_has_duplicate_done_field(result)
                           or _has_unconsumed_slot_label(result, m2)
                           or _has_done_form_area_count_label(result)
                           or _has_malformed_aux_value(result)
                           or _has_done_form_wrong_type_label(
                               result, m2.group("type"))
                           or _has_empty_tag_or_resref(
                               result, m2.group("type"))
                           or _has_malformed_tag_like_value(
                               result, _MAX_OBJECT_TAG_CHARS)
                           or _has_malformed_name(result)
                           or _has_empty_area(
                               result, m2.group("type"))
                           # type=area is the area form,
                           # which names itself with tag=
                           # and carries no position. A
                           # type=area row matching here
                           # necessarily carries an
                           # area=/pos= tail (the pattern
                           # requires both): with tag= it
                           # dropped tag= and presented
                           # the tail area, and without
                           # tag= it slipped past that
                           # guard and presented area= -
                           # the containing area in this
                           # form - as the witnessed area
                           # itself, with a position. The
                           # closed-set check covers area
                           # and every other word no
                           # consumer writes.
                           or m2.group("type")
                           not in _DONE_INSPECT_TYPES):
        return None
    if m2 is not None:
        return {
            "oid": (_bounded_oid(m2.group("oid"))
                    if m2.group("oid") is not None else None),
            "type": _bounded_inspect_type(m2.group("type")),
            "area_tag": _bounded_area_tag(m2.group("area")),
            "position": (_bounded_coord(m2.group("x")),
                         _bounded_coord(m2.group("y")),
                         _bounded_coord(m2.group("z"))),
            "nth": (_bounded_int(m2.group("nth"), 10, 10, 0, _INT32_MAX)
                    if m2.group("nth") is not None
                    else None),
        }
    # The area branch is reachable only at requested
    # nth 0 (DoDmInspect refuses a nonzero nth with no
    # object match before the area lookup) and writes
    # nth=0 literally, so a nonzero area nth= is a row
    # no consumer writes; absent nth= (older consumers)
    # stays legal.
    m3 = _INSPECT_AREA_RE.search(result)
    if m3 is not None and ((m3.group("nth") is not None
                            and m3.group("nth").lstrip("0"))
                           or _has_duplicate_done_field(result)
                           or _has_unconsumed_slot_label(result, m3)
                           or _has_malformed_tag_like_value(
                               result, MAX_AREA_TAG_CHARS)
                           or _has_malformed_aux_value(result)
                           or _has_malformed_name(result)
                           or _has_area_form_position_label(result)):
        return None
    if m3 is not None:
        return {
            "oid": (_bounded_oid(m3.group("oid"))
                    if m3.group("oid") is not None else None),
            "type": "area",
            "area_tag": _bounded_area_tag(m3.group("tag")),
            "position": None,
            "nth": (_bounded_int(m3.group("nth"), 10, 10, 0, _INT32_MAX)
                    if m3.group("nth") is not None
                    else None),
        }
    if "done: inspect" in result:
        # A done-form row whose fields are present but
        # malformed (pos with two coords, a missing
        # area/tag, a malformed oid) matched neither
        # done form above. Falling through to the
        # RESULT pattern presented its oid: field alone
        # as an oid-only partial witness - the exact
        # drop the done-first order exists to prevent.
        # Refuse the row instead; RESULT rows never
        # carry the done marker.
        return None
    m = _INSPECT_RESULT_RE.search(result)
    if m is None:
        return None
    # The RESULT pattern is sequential with optional
    # fields, so a duplicate or out-of-order label fell
    # outside the match and dropped silently, presenting
    # a partial witness (oid:1a oid:2b ... presented oid
    # alone; nth:0 nth:3 presented nth 0) - the RESULT-
    # form twin of the done-form hunt tempering above.
    # Any field label outside the consumed span is a
    # field the row carries that the parse did not
    # consume, so refuse the row. Labels inside the span
    # are the consumed fields themselves (an area tag
    # spelling a label, loc:type:1:2:3, stays legal).
    # nth= is the done-form spelling, never consumed
    # here: a cross-form nth=5 outside the span dropped
    # silently to the absent-nth None shape (or
    # first-wins over a slot nth:0), so it refuses too.
    # The other done-form witness labels (type=/tag=/
    # area=/pos=) had the same hole: trailing or
    # leading, they sat outside the span and dropped,
    # presenting the RESULT fields (or oid alone,
    # type/area/position None) though the row names
    # another type/object/place. None is ever consumed
    # here, so any outside the span refuses. The
    # opposite-punctuation spellings oid= and
    # tag:/area:/pos: are consumed by no form at all
    # and dropped the same way outside the span (a
    # second identity/object/place presented as the
    # consumed fields), so they refuse too; inside
    # the span they are the consumed loc: area tag
    # spelling a label and stay legal. The done-form
    # auxiliary labels (hp=/pc=/name=/resref=/
    # creatures=/placeables=) had the same hole:
    # trailing or leading a RESULT row they dropped
    # silently,
    # presenting the RESULT fields (or oid alone) as
    # a complete witness though the row carries
    # done-form fields no RESULT consumer writes.
    # None is ever consumed here, so any outside the
    # span refuses; inside it they are the consumed
    # loc: area tag spelling a label and stay legal.
    # The auxiliary labels in colon spelling (hp:/pc:/
    # name:/resref:/creatures:/placeables:) dropped
    # the same way
    # outside the span - consumed by no form at all -
    # so they refuse too, with the same inside-span
    # area-tag exemption. The type-conditional
    # labels (dm=/frozen=/locked=/open=, and their
    # colon spellings) are done-form fields no
    # RESULT consumer writes, and dropped the same
    # way outside the span, so they refuse too.
    outside = result[:m.start()] + result[m.end():]
    if re.search(r"\b(?:oid|type|loc|nth|tag|area|pos"
                 r"|hp|pc|name|resref|creatures"
                 r"|placeables|dm|frozen|locked|open):"
                 r"|\b(?:oid|type|tag|area|pos|nth|hp|pc"
                 r"|name|resref|creatures|placeables|dm"
                 r"|frozen|locked|open)=",
                 outside):
        return None
    pos = None
    if m.group("x") is not None:
        pos = (_bounded_coord(m.group("x")),
               _bounded_coord(m.group("y")),
               _bounded_coord(m.group("z")))
    type_value = (_bounded_result_type(m.group("type"))
                  if m.group("type") is not None else None)
    if m.group("area") is not None and not re.fullmatch(
            r"[A-Za-z0-9_]*", m.group("area")):
        # loc:a=b:... / loc:a/b:... - the area segment
        # is a GetTag identifier, alphanumeric +
        # underscore only (see
        # _has_malformed_tag_like_value).
        return None
    if m.group("area") == "" and type_value in (
            1, 4, 8, 16, 32, 64, 128, 256, 512):
        # loc:: empty area segment on an in-world
        # type: position with no area named (see
        # _has_empty_area).
        return None
    return {
        "oid": _bounded_oid(m.group("oid")),
        "type": type_value,
        "area_tag": _bounded_area_tag(m.group("area")),
        "position": pos,
        "nth": (_bounded_int(m.group("nth"), 10, 10, 0, _INT32_MAX)
                if m.group("nth") is not None else None),
    }


# (name, type, notnull, pk) as PRAGMA table_info reports the
# CREATE_TABLE_SQL shape; the NWScript consumer creates the
# identical table (rgx_bridge_init.nss), so a pre-existing
# table that differs is the wrong database or a foreign schema
# and refuses by name instead of failing later (#303).
_QUEUE_SCHEMA = [
    ("id", "INTEGER", 0, 1),
    ("created_at", "TEXT", 0, 0),
    ("actor_tag", "TEXT", 0, 0),
    ("action", "TEXT", 1, 0),
    ("target_tag", "TEXT", 0, 0),
    ("location", "TEXT", 0, 0),
    ("message", "TEXT", 0, 0),
    ("param", "TEXT", 0, 0),
    ("status", "TEXT", 1, 0),
    ("result", "TEXT", 0, 0),
    ("sent_at", "TEXT", 0, 0),
]
# Writer-side field caps (#303): generous multiples of every
# legal caller value (tags/resrefs are <=32 chars, message is
# a stack count today), bounded so a runaway field cannot mint
# an unbounded row the consumer then has to swallow.
_FIELD_CAPS = {"action": 64, "actor_tag": 256,
               "target_tag": 256, "location": 256,
               "message": 8192, "param": 4096}
_SQLITE_INT64_MAX = 2 ** 63 - 1


def _check_field(name, value, required):
    if value is None:
        if required:
            raise BridgeError(f"bridge {name} must be a string")
        return
    if not isinstance(value, str):
        raise BridgeError(
            f"bridge {name} must be a string, got "
            f"{type(value).__name__}")
    if len(value) > _FIELD_CAPS[name]:
        raise BridgeError(
            f"bridge {name} exceeds {_FIELD_CAPS[name]} chars")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as e:
        raise BridgeError(
            f"bridge {name} is not encodable text: {e}") from e


class BridgeQueue:
    def __init__(self, db_path: str):
        # Refuse private/temporary databases before connecting
        # (#303): ":memory:"/"" accept rows the server-side
        # consumer, polling a different database, never sees -
        # a misconfiguration presenting as a successful queue.
        if not isinstance(db_path, str) or not db_path.strip() \
                or db_path.strip() == ":memory:":
            raise BridgeError(
                "bridge DB path must name a real database file, "
                f"got {db_path!r}")
        try:
            db_path.encode("utf-8")
        except UnicodeEncodeError as e:
            raise BridgeError(
                f"bridge DB path is not encodable text: {e}"
            ) from e
        self.db_path = db_path
        self._closed = False
        parent = os.path.dirname(os.path.abspath(db_path))
        if not os.path.isdir(parent):
            raise BridgeError(
                f"bridge DB directory does not exist: {parent}")
        conn = None
        try:
            # Explicit busy timeout: the inspect poll SELECTs
            # while the consumer claims/updates the same row;
            # ride out its write transaction instead of
            # surfacing a bare "database is locked" (#303).
            # Journal mode stays the database default - the
            # NWNX consumer shares this file, so WAL is its
            # call, not the writer tail's.
            conn = sqlite3.connect(db_path, timeout=5.0)
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute(CREATE_TABLE_SQL)
            schema = [(r[1], (r[2] or "").upper(), r[3], r[5])
                      for r in conn.execute(
                          "PRAGMA table_info(bridge_action_queue)"
                      ).fetchall()]
            if schema != _QUEUE_SCHEMA:
                raise BridgeError(
                    "bridge_action_queue in "
                    f"{db_path!r} has an incompatible schema "
                    f"{[s[0] for s in schema]}; refusing to "
                    "queue into the wrong database")
            conn.commit()
        except BridgeError:
            if conn is not None:
                conn.close()
            raise
        except (sqlite3.Error, UnicodeEncodeError) as e:
            # A lone-surrogate path raises
            # UnicodeEncodeError, not sqlite3.Error. Close on
            # any failure so no file lock outlives the refusal.
            if conn is not None:
                conn.close()
            raise BridgeError(
                f"cannot open bridge DB {db_path!r}: {e}") from e
        self._conn = conn

    def enqueue(self, action: str, actor_tag: str = "",
                target_tag: str = None, location: str = None,
                message: str = None, param: str = None) -> int:
        """Insert one pending action row; returns its row id."""
        _check_field("action", action, required=True)
        if not action.strip() or any(
                c.isspace() for c in action):
            raise BridgeError(
                f"bridge action must be one verb, got {action!r}")
        # actor_tag "" = default actor; None is not that.
        _check_field("actor_tag", actor_tag, required=True)
        _check_field("target_tag", target_tag, required=False)
        _check_field("location", location, required=False)
        _check_field("message", message, required=False)
        _check_field("param", param, required=False)
        created_at = datetime.now(timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S")
        try:
            cur = self._conn.execute(
                "INSERT INTO bridge_action_queue "
                "(created_at, actor_tag, action, target_tag, "
                " location, message, param, status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')",
                (created_at, actor_tag, action, target_tag,
                 location, message, param))
            self._conn.commit()
        except (sqlite3.Error, UnicodeEncodeError,
                OverflowError) as e:
            # A lone-surrogate field raises
            # UnicodeEncodeError from the sqlite
            # parameter binding, not sqlite3.Error:
            # it escaped every BridgeError wrap. Roll back so
            # a failed insert cannot land as a phantom row on
            # a later successful commit of a reused queue.
            try:
                self._conn.rollback()
            except sqlite3.Error:
                pass
            raise BridgeError(f"bridge insert failed: {e}") from e
        return cur.lastrowid

    def row(self, row_id: int) -> dict:
        # Real int only: "1"/1.0/True match id 1 by column
        # affinity and None presents as a clean miss (#303).
        if isinstance(row_id, bool) \
                or not isinstance(row_id, int) \
                or not -_SQLITE_INT64_MAX - 1 <= row_id \
                <= _SQLITE_INT64_MAX:
            raise BridgeError(
                f"bridge row id must be an int64, got "
                f"{row_id!r}")
        try:
            cur = self._conn.execute(
                "SELECT id, created_at, actor_tag, action, "
                "target_tag, location, message, param, status, "
                "result, sent_at FROM bridge_action_queue "
                "WHERE id = ?", (row_id,))
            r = cur.fetchone()
            cols = [d[0] for d in cur.description]
        except (sqlite3.Error, UnicodeEncodeError,
                OverflowError) as e:
            # Same BridgeError contract as enqueue: pollers
            # catch BridgeError only, so a locked/corrupt DB
            # or a closed queue must not escape bare.
            raise BridgeError(f"bridge row read failed: {e}") \
                from e
        if r is None:
            return None
        return dict(zip(cols, r))

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self._conn.close()
        except sqlite3.Error as e:
            raise BridgeError(
                f"bridge DB close failed: {e}") from e
