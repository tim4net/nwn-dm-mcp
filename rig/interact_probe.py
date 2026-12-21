#!/usr/bin/env python3
"""Interaction-verbs live probe (INTERACT.md, Probe plan).

Runs on xps-1 against the SPIKE only (127.0.0.1:51220),
as taptest3 / legalplayer3 - a throwaway seat, never a
tester's RGX seat, the DM seat, or playbot2. The vault's
tediagine.bic must be parked before connecting (the
vault-list poison) and restored after; see the lane
report.

Phases (argv[1]):
  examine          sweep (6, 0x05) over every live oid in
                   the seat's (5, 1) stream; dump replies.
  use <stone_oid>  (6, 0x0B) bit sweep 0x00/0x40/0x80/0xC0
                   on the stone, 30 s observation window
                   per variant, census + location-record
                   witnesses per variant.
  use              candidate-id Use sweep (no argument).
  door <oid> <bits>  Use on a door with the given bit
                   byte, then the ChangeDoorState (6, 3)
                   WORD sweep 0/1/2, re-examining the
                   door after each step.

Every phase writes its evidence JSON under
/home/saskia/tapwork/ and disconnects cleanly.
"""
import datetime
import json
import math
import os
import re
import secrets
import sqlite3
import struct
import subprocess
import sys
import tempfile
import time

# Repo-relative src only: the imported package must be the
# checkout this script lives in, never a fixed home path
# that may be a different (stale) tree (#456 class 8/minor).
_REPO_ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_REPO_ROOT, "src"))

from nwn_dm_mcp import hydrogen  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    load_cdkey_token, parse_examine_reply)
from nwn_dm_mcp.bridge import BridgeQueue  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    build_input_turn_on_spot, build_message, parse_frame)
from nwn_dm_mcp.session import (  # noqa: E402
    AREA_LOADED, MODULE_LOADED, NWNSession, PlayerSession,
    _walk_messages, iter_message_kinds)

# hydrogen.load() runs in connect()/connect_as(), not at
# import, so desk tests can import this module.

DB = "/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee"
OUT = os.environ.get("PROBE_OUT", "/home/saskia/tapwork")

# Seat identity comes from config (env-overridable), never
# from literals scattered at call sites, so a seat rotation
# is one change and cannot silently probe the wrong seat.
SEATS = {
    "a": {
        "account": os.environ.get("PROBE_A_ACCOUNT", "taptest3"),
        "public_id": os.environ.get("PROBE_A_PUBLIC_ID",
                                    "N6DCP6YA"),
        "character": os.environ.get("PROBE_A_CHARACTER",
                                    "legalplayer3"),
        "cdkey_ini": os.environ.get(
            "PROBE_A_CDKEY",
            "/home/saskia/nwn-dm-mcp-runtime/botwork/playbot3"
            "/cdkey.ini"),
        # Bridge actor tag of seat a character (its .bic
        # Tag; legalplayer3 = RGX_IRONHELM). One identity
        # source: bridge_move and db_pos both derive from
        # this seat record (#456 class 6).
        "actor_tag": os.environ.get("PROBE_A_ACTOR_TAG",
                                    "RGX_IRONHELM"),
    },
    "b": {
        "accounts": os.environ.get(
            "PROBE_B_ACCOUNTS", "bot4,playbot4").split(","),
        "public_id": os.environ.get("PROBE_B_PUBLIC_ID",
                                    "ADTMLW9U"),
        "character": os.environ.get("PROBE_B_CHARACTER",
                                    "legalplayer4"),
        "cdkey_ini": os.environ.get(
            "PROBE_B_CDKEY",
            "/home/saskia/nwn-dm-mcp-runtime/botwork/bot4"
            "/cdkey.ini"),
    },
}
# The location-record witness tracks the connected probe
# character, not some other character.
CHARNAME = SEATS["a"]["character"]
MAX_CENSUS = 20000
MAX_FRAMES = 20000
# Unique per process even on same-second pid reuse.
RUN_ID = "%s-%d-%s" % (time.strftime("%Y%m%dT%H%M%S"),
                       os.getpid(), secrets.token_hex(4))
_evidence_seq = 0


class ProbeIncomplete(Exception):
    """The probe could not establish its preconditions or
    witnesses; the run is INCOMPLETE, never a silent done."""


def validate_seat_config(seats=None):
    """Fail closed on empty/malformed seat identity before
    any connect: an empty env override must not silently
    probe the wrong (or no) seat (#456 class 6)."""
    seats = SEATS if seats is None else seats
    a = seats["a"]
    for key in ("account", "public_id", "character",
                "cdkey_ini", "actor_tag"):
        v = a.get(key)
        if not isinstance(v, str) or not v.strip() \
                or v != v.strip() or any(c.isspace()
                                         for c in v):
            raise ProbeIncomplete(
                "seat a %s malformed: %r" % (key, v))
    # Character override without actor-tag override would
    # move/witness two different identities.
    if "PROBE_A_CHARACTER" in os.environ \
            and "PROBE_A_ACTOR_TAG" not in os.environ:
        raise ProbeIncomplete(
            "PROBE_A_CHARACTER set without PROBE_A_ACTOR_TAG: "
            "bridge actor identity unbound")
    b = seats["b"]
    accounts = b.get("accounts") or []
    if not accounts or any(not isinstance(x, str)
                           or not x.strip() or x != x.strip()
                           for x in accounts) \
            or len(set(accounts)) != len(accounts):
        raise ProbeIncomplete(
            "seat b accounts malformed: %r" % (accounts,))
    for key in ("public_id", "character", "cdkey_ini"):
        v = b.get(key)
        if not isinstance(v, str) or not v.strip() \
                or v != v.strip():
            raise ProbeIncomplete(
                "seat b %s malformed: %r" % (key, v))
    return seats


def _repo_main_sha():
    """Revision of the tree this script lives in, read
    from that tree - never a caller-asserted env claim
    (#456 class 4). "unknown-no-git" when not a checkout."""
    try:
        p = subprocess.run(
            ["git", "-C", _REPO_ROOT, "rev-parse", "HEAD"],
            capture_output=True, text=True, timeout=10)
    except Exception:
        return "unknown-no-git"
    sha = (p.stdout or "").strip()
    if p.returncode == 0 and re.fullmatch(r"[0-9a-f]{40}",
                                          sha):
        return sha
    return "unknown-no-git"


def _strict_jsonable(obj, path="$"):
    """Explicit conversion for evidence: bytes become a
    tagged hex dict, sets sorted lists, tuples lists.
    Anything else unserializable raises instead of being
    silently stringified by default=str (#456 class 4)."""
    if obj is None or isinstance(obj, (bool, int, str)):
        return obj
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ProbeIncomplete(
                "non-finite float in evidence at %s" % path)
        return obj
    if isinstance(obj, (bytes, bytearray)):
        return {"__bytes_hex__": bytes(obj).hex()}
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if not isinstance(k, str):
                k = str(k)
            out[k] = _strict_jsonable(v, path + "." + k)
        return out
    if isinstance(obj, (list, tuple)):
        return [_strict_jsonable(v, "%s[%d]" % (path, i))
                for i, v in enumerate(obj)]
    if isinstance(obj, (set, frozenset)):
        return [_strict_jsonable(v, path)
                for v in sorted(obj, key=repr)]
    raise ProbeIncomplete(
        "unserializable evidence value at %s: %r"
        % (path, type(obj)))


_CENSUS_SESSIONS = []


def _census_accounting():
    return [s.census_accounting()
            for s in _CENSUS_SESSIONS]


def _bound_replies(parsed, oid, exact=False):
    """Parseable replies bound to oid. Unparseable/error
    replies never count as replies (#456 class 7)."""
    return [p for p in parsed
            if isinstance(p, dict) and not p.get("error")
            and p.get("oid") is not None
            and _oid_matches(p["oid"], oid, exact=exact)]


def _wait_for_replies(s, mark, oid=None, deadline_s=6.0,
                      poll_s=0.25):
    """Deadline wait for a bound reply instead of a fixed
    sleep + slice: returns (parsed_all, bound) once a
    bound reply lands or the deadline passes. Replies to
    earlier targets inside the window do not satisfy a
    bound wait (#456 class 7)."""
    deadline = time.time() + deadline_s
    while True:
        parsed = [parse_reply(r)
                  for r in s.examine_replies[mark:]]
        bound = (_bound_replies(parsed, oid)
                 if oid is not None else
                 [p for p in parsed if not p.get("error")
                  and p.get("oid") is not None])
        if bound or time.time() >= deadline:
            return parsed, bound
        time.sleep(min(poll_s,
                       max(0.0, deadline - time.time())))


def _teardown(local_vars):
    """Shared phase teardown (#456 class 3): restores are
    attempted on every path and a restore failure changes
    the verdict - ProbeIncomplete is raised when no other
    exception is already in flight. Disconnect is
    best-effort (phases disconnect explicitly, then this
    runs again)."""
    errors = []
    if local_vars.get("_npc_moved"):
        try:
            bridge_move_home()
        except Exception as e:
            errors.append("NPC home restore failed: %r" % e)
    if local_vars.get("_visit_moved"):
        try:
            bridge_move(None, "dmfi_start_area:54:34:0")
        except Exception as e:
            errors.append("visit move-back failed: %r" % e)
    if local_vars.get("_dm_disconnected"):
        try:
            if not _dm_in_world():
                _dm_call("call", "dm_connect", "--args",
                         "{\"port\": 51220}", timeout=30)
                if not _dm_in_world():
                    errors.append(
                        "DM seat still not in-world after "
                        "restore reconnect")
        except Exception as e:
            errors.append("DM restore failed: %r" % e)
    restore_frame_hook()
    for sess in (local_vars.get("b"), local_vars.get("a"),
                 local_vars.get("s")):
        if sess is not None:
            try:
                sess.disconnect()
            except Exception:
                pass
    for e in errors:
        print(e, flush=True)
    if errors and sys.exc_info()[0] is None:
        raise ProbeIncomplete("; ".join(errors))
    return errors


def require_in_world(st, who="seat"):
    if not st or st.get("phase") != "in-world":
        raise ProbeIncomplete(
            "%s not in-world: phase=%r state=%r"
            % (who, (st or {}).get("phase"),
               (st or {}).get("state")))
    return st


def write_evidence(name, data, complete=False):
    """Atomic, run-stamped evidence (#456 classes 1,4,5).
    Default complete=False: only a phase that passed its
    verdict gates writes complete=True, as its final save.
    Provenance is derived from this tree; the tmp file is
    mkstemp-exclusive in OUT (no predictable path, no
    symlink following); JSON is strict; census accounting
    (kept/excluded/dropped) rides every envelope."""
    global _evidence_seq
    os.makedirs(OUT, mode=0o700, exist_ok=True)
    now = datetime.datetime.now()
    stamp = now.strftime("%Y%m%dT%H%M%S.%f")
    base = os.path.basename(name)
    if base.endswith(".json"):
        base = base[:-5]
    _evidence_seq += 1
    path = os.path.join(
        OUT, "%s.%s.%s.%04d.json"
        % (base, stamp, RUN_ID, _evidence_seq))
    envelope = {
        "run_id": RUN_ID, "written_at": stamp,
        "main_sha": _repo_main_sha(),
        "main_sha_env_claim": os.environ.get(
            "PROBE_MAIN_SHA"),
        "package_file": os.path.abspath(
            sys.modules["nwn_dm_mcp"].__file__)
        if "nwn_dm_mcp" in sys.modules else None,
        "complete": bool(complete),
        "phase": data.get("phase") if isinstance(data, dict)
        else None,
        "census": _census_accounting(),
        "frame_errors": list(FRAME_ERRORS),
        "frame_errors_dropped": FRAME_ERRORS_DROPPED[0],
        "frames_overflow": FRAMES_OVERFLOW[0],
        "data": _strict_jsonable(data),
    }
    fd, tmp = tempfile.mkstemp(dir=OUT, prefix=".evidence-",
                               suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            json.dump(envelope, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def await_bridge_row(q, row_id, wait_s=45):
    """Poll a bridge row to a terminal state and gate on
    it (#456 minor): first poll is immediate, wait_s is
    validated, and a done row whose result carries an
    explicit refusal/failure marker does not pass. The
    queue is closed on every path."""
    if isinstance(wait_s, bool) \
            or not isinstance(wait_s, (int, float)) \
            or not math.isfinite(wait_s) \
            or not 0 < wait_s <= 600:
        q.close()
        raise ProbeIncomplete("bad wait_s %r" % (wait_s,))
    row = None
    try:
        deadline = time.time() + wait_s
        while True:
            row = q.row(row_id)
            if row and row.get("status") != "pending":
                break
            if time.time() >= deadline:
                break
            time.sleep(min(2.0,
                           max(0.0, deadline - time.time())))
    finally:
        q.close()
    if not row or row.get("status") != "done":
        raise ProbeIncomplete(
            "bridge row %r not done: %r" % (row_id, row))
    result = row.get("result") or ""
    if isinstance(result, str) and re.search(
            r"\b(refused|failed|failure|error|no stand-in|"
            r"not found)\b", result, re.I):
        raise ProbeIncomplete(
            "bridge row %r done but result refuses: %r"
            % (row_id, result[:200]))
    return row


def bridge_move_home():
    q = BridgeQueue(DB)
    row_id = q.enqueue("move", actor_tag=NPC_TAG,
                       location=NPC_HOME)
    return await_bridge_row(q, row_id, wait_s=45)


def _oid_matches(reply_oid, form, exact=False):
    """Masked match by default (server replies carry the
    roster form); exact=True when the sent form itself is
    the variable under test, so a masked alias cannot
    satisfy the wire form or vice versa (#456 class 7)."""
    if isinstance(reply_oid, bool) \
            or not isinstance(reply_oid, int) \
            or isinstance(form, bool) \
            or not isinstance(form, int):
        return False
    if exact:
        return reply_oid == form
    return (reply_oid & 0x7FFFFFFF) == (form & 0x7FFFFFFF)


def parse_args(argv):
    """Validate phase + arity + ranges before any connect.
    Returns (phase, args_tuple). Raises ValueError."""
    if not argv:
        raise ValueError("usage: interact_probe.py <phase> "
                         "[args]")
    phase, rest = argv[0], argv[1:]
    no_arg = {"examine", "diag", "hunt", "ctrl", "ctrl2",
              "hunt2", "visit", "dmvisit", "dmvisit2",
              "pair", "pair2"}
    if phase in no_arg:
        if rest:
            raise ValueError("%s takes no arguments" % phase)
        return phase, ()
    def strict_int(text, what, lo, hi):
        # No underscores, whitespace, signs or 0b/0o forms:
        # int(x, 0) accepted all of those (#456 minor).
        if not re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+",
                            text or ""):
            raise ValueError("%s not a strict int: %r"
                             % (what, text))
        v = int(text, 16) if text[:2].lower() == "0x" \
            else int(text, 10)
        if not lo <= v <= hi:
            raise ValueError("%s out of range: %r"
                             % (what, text))
        return v
    if phase == "use":
        if not rest:
            return "use_candidates", ()
        if len(rest) != 1:
            raise ValueError("use takes at most one oid")
        return "use_stone", (
            strict_int(rest[0], "oid", 1, 0xFFFFFFFF),)
    if phase == "door":
        if len(rest) != 2:
            raise ValueError("door takes <oid> <bits>")
        return "door", (
            strict_int(rest[0], "oid", 1, 0xFFFFFFFF),
            strict_int(rest[1], "bits", 0, 0xFF))
    raise ValueError("unknown phase %r" % phase)



class CensusSession(PlayerSession):
    """PlayerSession + a full message census (#456
    class 5): seen / kept / excluded / dropped counted
    separately - malformed and overflow messages never
    inflate the kept counts, the two excluded families
    are accounted explicitly, and census_accounting()
    rides every evidence envelope so a capped census
    cannot read as a complete one."""

    EXCLUDED = ((0x36, 0x02), (0x05, 0x01))

    def __init__(self):
        super().__init__()
        self.census = []
        self.census_dropped = 0
        self.dropped_reasons = {}
        self.kind_counts = {}       # seen (compat)
        self.kept_counts = {}
        self.excluded_counts = {}
        _CENSUS_SESSIONS.append(self)

    def census_accounting(self):
        for attr, default in (("kept_counts", {}),
                              ("excluded_counts", {}),
                              ("dropped_reasons", {}),
                              ("census", []),
                              ("census_dropped", 0),
                              ("kind_counts", {})):
            if not hasattr(self, attr):
                setattr(self, attr, default)
        fmt = lambda d: {"%d,%d" % k: v
                         for k, v in sorted(d.items())}
        return {
            "seen_counts": fmt(self.kind_counts),
            "kept_counts": fmt(self.kept_counts),
            "excluded_counts": fmt(self.excluded_counts),
            "excluded_families": ["%d,%d" % k
                                  for k in self.EXCLUDED],
            "kept": len(self.census),
            "dropped": self.census_dropped,
            "dropped_reasons": dict(self.dropped_reasons),
            "max_census": MAX_CENSUS,
            "capped": self.census_dropped > 0,
        }

    def _drop(self, reason):
        self.census_dropped += 1
        self.dropped_reasons[reason] = \
            self.dropped_reasons.get(reason, 0) + 1

    def _handle_data_payload(self, payload):
        # Dispatch first: a payload the session handler
        # rejects is never counted as census evidence.
        super()._handle_data_payload(payload)
        # Lazy-init accounting attrs (desk fakes may build
        # the session without __init__).
        for attr, default in (("kept_counts", {}),
                              ("excluded_counts", {}),
                              ("dropped_reasons", {})):
            if not hasattr(self, attr):
                setattr(self, attr, default)
        for off, d, maj, mino, total in _walk_messages(payload):
            key = (maj, mino)
            self.kind_counts[key] = self.kind_counts.get(key, 0) + 1
            if key in self.EXCLUDED:
                self.excluded_counts[key] = \
                    self.excluded_counts.get(key, 0) + 1
                continue
            if off < 0 or total < 7 or off + total > len(payload):
                self._drop("out_of_bounds")
                continue
            if len(self.census) >= MAX_CENSUS:
                self._drop("cap")
                continue
            self.kept_counts[key] = \
                self.kept_counts.get(key, 0) + 1
            self.census.append({
                "at": time.time(), "dir": d, "major": maj,
                "minor": mino,
                "body": payload[off + 7:off + total].hex()})


def _load_flood(path="/home/saskia/nwn-dm-mcp-runtime/"
                       "flood_frames.txt"):
    """Bounded flood-frame load (#456 minor): size/line
    caps, empty list and bad hex are INCOMPLETE, never a
    silent connect with no flood."""
    if os.path.getsize(path) > 1024 * 1024:
        raise ProbeIncomplete("flood file too large: %s"
                              % path)
    with open(path) as f:
        lines = [ln.strip() for ln in f if ln.strip()]
    if not lines or len(lines) > 4096:
        raise ProbeIncomplete(
            "flood frames count bad: %d" % len(lines))
    try:
        flood = [bytes.fromhex(ln) for ln in lines]
    except ValueError as e:
        raise ProbeIncomplete("flood hex bad: %s" % e)
    if any(not fr for fr in flood):
        raise ProbeIncomplete("empty flood frame")
    return flood


def connect():
    validate_seat_config()
    hydrogen.load()
    seat = SEATS["a"]
    cdkey = load_cdkey_token(seat["cdkey_ini"])
    flood = _load_flood()
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, seat["account"],
                   seat["public_id"], "", cdkey, flood,
                   in_world_timeout=45.0,
                   character=seat["character"])
    print("connect:", st.get("phase"), st.get("state"), flush=True)
    require_in_world(st, seat["account"])
    return s


def wait_stream(s, timeout=40.0):
    """Membership stability (#456 class 8): equal counts
    with different membership (leave+join) are not stable,
    and timeout raises even when the stream is nonempty
    but never stabilized."""
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) or timeout <= 0:
        raise ProbeIncomplete("bad timeout %r" % (timeout,))
    t0 = time.time()
    last_sig, stable, last_n = None, 0, 0
    while time.time() - t0 < timeout:
        snap = s.object_stream_snapshot()
        sig = frozenset(
            (e.get("object_id"), e.get("wire_oid"),
             e.get("kind")) for e in snap)
        last_n = len(snap)
        if sig and sig == last_sig:
            stable += 1
            if stable >= 3:
                print("stream objects:", last_n, flush=True)
                return last_n
        else:
            stable, last_sig = 0, sig
        time.sleep(min(1.0, max(
            0.0, timeout - (time.time() - t0))))
    raise ProbeIncomplete(
        "object stream not stable after %.0fs "
        "(last count %d, stable polls %d)"
        % (timeout, last_n, stable))


def db_pos(charname=None, account=None, max_age_s=1800):
    """Location-record witness (#456 class 6): exactly
    one row, for the expected account, with a parseable
    fresh updated_at - a stale row from a prior run, a
    duplicate, or another account rows never satisfy it.
    Returns the row list (one row) for evidence compat."""
    name = charname or CHARNAME
    acct = account or SEATS["a"]["account"]
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    try:
        rows = con.execute(
            "SELECT account, x, y, z, updated_at"
            " FROM arc1_player_location WHERE charname = ?",
            (name,)).fetchall()
    finally:
        con.close()
    if len(rows) != 1:
        raise ProbeIncomplete(
            "db_pos %r: %d rows, want exactly 1"
            % (name, len(rows)))
    row = rows[0]
    if row[0] != acct:
        raise ProbeIncomplete(
            "db_pos %r account %r != expected %r"
            % (name, row[0], acct))
    try:
        updated = datetime.datetime.strptime(
            str(row[4]), "%Y-%m-%d %H:%M:%S").replace(
                tzinfo=datetime.timezone.utc)
    except (ValueError, TypeError):
        raise ProbeIncomplete(
            "db_pos %r updated_at unparseable: %r"
            % (name, row[4]))
    age = (datetime.datetime.now(datetime.timezone.utc)
           - updated).total_seconds()
    if age < -300 or age > max_age_s:
        raise ProbeIncomplete(
            "db_pos %r stale: updated_at %r age %.0fs "
            "(max %ss)" % (name, row[4], age, max_age_s))
    return rows


def kinds_delta(s, mark):
    return {"%d,%d" % k: v - mark.get(k, 0)
            for k, v in s.kind_counts.items()
            if v - mark.get(k, 0)}


def parse_reply(r):
    if not isinstance(r, dict):
        return {"minor": None, "raw": None,
                "error": "reply not a dict"}
    minor = r.get("minor")
    body = r.get("body")
    if isinstance(minor, bool) \
            or not isinstance(minor, int) \
            or not 0 <= minor <= 0xFF \
            or not isinstance(body, (bytes, bytearray)):
        return {"minor": minor,
                "raw": body.hex() if isinstance(
                    body, (bytes, bytearray)) else None,
                "error": "malformed reply shape"}
    payload = b"P" + bytes([0x1B, minor]) + b"\x00" * 4 \
        + bytes(body)
    p = parse_examine_reply(payload)
    if p is None:
        # Explicit error marker: unparseable replies are
        # excluded from every reply count (#456 class 7).
        return {"minor": minor, "raw": bytes(body).hex(),
                "error": "unparseable examine reply"}
    return {"oid": p.get("target_oid"), "kind": p.get("kind"),
            "strings": p.get("strings"),
            "raw": p.get("raw")}


def phase_examine():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        s = connect()
        wait_stream(s)
        snap = s.object_stream_snapshot()
        oids = sorted(e["wire_oid"] for e in snap)
        if not oids:
            raise ProbeIncomplete(
                "examine sweep: stream delivered 0 targets")
        mark = len(s.examine_replies)
        for oid in oids:
            s.examine(oid)
            time.sleep(0.25)
        parsed, _any = _wait_for_replies(
            s, mark, oid=None, deadline_s=6.0)
        bound = [p for p in parsed
                 if not p.get("error")
                 and any(_oid_matches(p.get("oid"), o)
                         for o in oids)]
        out = {"phase": "examine", "stream": snap,
               "targets_sent": len(oids), "replies": parsed,
               "bound_replies": len(bound),
               "census_counts": {"%d,%d" % k: v
                                 for k, v in s.kind_counts.items()},
               "db_pos": db_pos(),
               "own": s.perception_snapshot()["own"]}
        for p in parsed:
            print("REPLY oid=%s kind=%s strings=%s"
                  % (p.get("oid"), p.get("kind"), p.get("strings")),
                  flush=True)
        print("bound replies: %d of %d sent"
              % (len(bound), len(oids)), flush=True)
        if not bound:
            write_evidence("/interact_examine.json", out,
                           complete=False)
            raise ProbeIncomplete(
                "examine sweep: 0 bound replies to %d sent"
                % len(oids))
        write_evidence("/interact_examine.json", out,
                       complete=True)
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_use_stone(stone_oid):
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        s = connect()
        wait_stream(s)
        # Confirm the target in this connection first.
        mark = len(s.examine_replies)
        s.examine(stone_oid)
        conf, conf_bound = _wait_for_replies(
            s, mark, oid=stone_oid, deadline_s=6.0)
        print("stone confirm:", conf, flush=True)
        if not conf_bound:
            write_evidence(
                "/interact_use.json",
                {"phase": "use", "stone_oid": stone_oid,
                 "confirm": conf, "results": []},
                complete=False)
            raise ProbeIncomplete(
                "stone confirm: no bound reply for oid "
                "0x%08x" % stone_oid)
        print("db before:", db_pos(), flush=True)
        results = []
        for bits in (0x00, 0x40, 0x80, 0xC0):
            mark_kinds = dict(s.kind_counts)
            mark_census = len(s.census)
            mark_texts = len(s.perception_snapshot()
                             ["server_texts"])
            s.use_object(stone_oid, bits)
            time.sleep(30)
            res = {"bits": bits,
                   "kinds_delta": kinds_delta(s, mark_kinds),
                   "new_events": s.census[mark_census:],
                   "db_pos": db_pos(),
                   # per-variant delta, not cumulative
                   "server_texts": s.perception_snapshot()
                   ["server_texts"][mark_texts:]}
            results.append(res)
            print("BITS 0x%02x delta=%s db=%s"
                  % (bits, res["kinds_delta"], res["db_pos"]),
                  flush=True)
            write_evidence("/interact_use.json", {"phase": "use", "stone_oid": stone_oid,
                           "confirm": conf, "results": results}, complete=False)
        write_evidence("/interact_use.json", {"phase": "use", "stone_oid": stone_oid,
                       "confirm": conf, "results": results}, complete=True)
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def door_reply(s, oid, mark):
    """First parseable bound reply in the window: a stale
    duplicate later in the window never overrides the
    fresh reply (#456 class 7)."""
    rs = _bound_replies(
        [parse_reply(r) for r in s.examine_replies[mark:]],
        oid)
    return rs[0] if rs else None


def phase_door(door_oid, bits):
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        s = connect()
        wait_stream(s)
        steps = []

        def door_step(name, extra=None):
            mark = len(s.examine_replies)
            s.examine(door_oid)
            _parsed, bound = _wait_for_replies(
                s, mark, oid=door_oid, deadline_s=6.0)
            step = {"step": name,
                    "reply": bound[0] if bound else None,
                    "bound_replies": len(bound)}
            if extra:
                step.update(extra)
            steps.append(step)
            if not bound:
                write_evidence(
                    "/interact_door.json",
                    {"phase": "door", "door_oid": door_oid,
                     "bits": bits, "steps": steps},
                    complete=False)
                raise ProbeIncomplete(
                    "door %s: no bound reply for oid 0x%08x"
                    % (name, door_oid))
            return step

        door_step("baseline")
        mark_kinds = dict(s.kind_counts)
        s.use_object(door_oid, bits)
        time.sleep(30)
        door_step("after_use_0x%02x" % bits,
                  {"kinds_delta": kinds_delta(s, mark_kinds),
                   "db_pos": db_pos()})
        for word in (0, 1, 2):
            mark_kinds = dict(s.kind_counts)
            s.change_door_state(door_oid, word)
            time.sleep(8)
            door_step("doorstate_word_%d" % word,
                      {"kinds_delta":
                       kinds_delta(s, mark_kinds)})
            print("WORD %d -> %s"
                  % (word, steps[-1]["reply"]), flush=True)
            write_evidence("/interact_door.json", {"phase": "door", "door_oid": door_oid,
                           "bits": bits, "steps": steps}, complete=False)
        write_evidence("/interact_door.json", {"phase": "door", "door_oid": door_oid,
                       "bits": bits, "steps": steps}, complete=True)
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_diag():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Dwell 120 s printing the entry-choreography flags
        and stream counters every 15 s; re-send the bare
        (4, 3) at ~30 s and the bare (3, 2) at ~60 s to see
        whether either wakes the (5, 1) entry sync."""
        s = connect()
        for i in range(8):
            time.sleep(15)
            st = s.status()
            print("t+%ds module_loaded=%s area_loaded=%s stream=%d"
                  " msgs51=%d ticks=%d kinds=%s"
                  % ((i + 1) * 15, st["module_loaded_sent"],
                     s.perception_snapshot()["stream"]
                     ["area_loaded_sent"],
                     len(s.object_stream_snapshot()),
                     s.object_stream_messages, s.stream_ticks,
                     {"%d,%d" % k: v for k, v in s.kind_counts.items()}),
                  flush=True)
            if i == 1:
                s._raw_queue.put(AREA_LOADED)
                print("re-sent (4, 3)", flush=True)
            if i == 3:
                s._send_data(0x4A, MODULE_LOADED)
                print("re-sent (3, 2)", flush=True)
        st = s.status()
        out = {"phase": "diag",
               "module_loaded_sent": st["module_loaded_sent"],
               "area_loaded_sent": s.perception_snapshot()
               ["stream"]["area_loaded_sent"],
               "object_stream_messages":
                   s.object_stream_messages,
               "stream_ticks": s.stream_ticks,
               "census_counts": {"%d,%d" % k: v
                                 for k, v in s.kind_counts.items()},
               "census": s.census,
               "stream": s.object_stream_snapshot(),
               "server_texts": s.perception_snapshot()
               ["server_texts"],
               "db_pos": db_pos()}
        witnessed = bool(out["stream"]) or \
            out["object_stream_messages"] > 0 or \
            out["stream_ticks"] > 0
        write_evidence("/interact_diag.json", out,
                       complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "diag: no stream, (5,1) messages or ticks "
                "witnessed in 120s dwell")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_hunt():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """The (5, 1) stream never enumerated the Hall's static
        objects (see the lane report): on entry a seat gets
        only its own PlayerUpdate, and the entry sync an
        occupant receives when another creature loads in
        carried exactly two area-object ids, 0x7a6c0544 /
        0x7a6d0544 (tests/test_object_stream.py) - the Hall
        has exactly two doors. Hypothesis: object ids are
        (counter << 16) | 0x0544 in this area, the two known
        ids are the doors, and the whole authored set lives
        in the same column. Sweep the column with examine
        (read-only) and let the replies map it."""
        s = connect()
        wait_stream(s)
        # Controls first: my own creature in roster form (the
        # first examine run's target - it drew no reply) and in
        # wire form (high bit set, as the stream carries it).
        own = s.perception_snapshot()["own"]["object_id"]
        ctrl = {}
        for label, form in (("roster", own),
                            ("wire", own | 0x80000000)):
            mark = len(s.examine_replies)
            s.examine(form)
            _p, bound = _wait_for_replies(
                s, mark, oid=form, deadline_s=4.0)
            ctrl[label] = {
                "form_sent": form,
                "bound": bound,
                "exact_form_matches": [
                    p for p in bound
                    if _oid_matches(p.get("oid"), form,
                                    exact=True)]}
        print("controls: roster 0x%08x -> %d bound (%d exact)"
              " / wire 0x%08x -> %d bound (%d exact)"
              % (own, len(ctrl["roster"]["bound"]),
                 len(ctrl["roster"]["exact_form_matches"]),
                 own | 0x80000000,
                 len(ctrl["wire"]["bound"]),
                 len(ctrl["wire"]["exact_form_matches"])),
              flush=True)
        ctrl_bound = sum(len(c["bound"])
                         for c in ctrl.values())
        known = [0x7A6C0544, 0x7A6D0544]
        column = [(xx << 16) | 0x0544 for xx in range(0x7A00, 0x7B00)]
        oids = sorted(set(known) | set(column))
        mark = len(s.examine_replies)
        for oid in oids:
            s.examine(oid)
            time.sleep(0.2)
        parsed, _any = _wait_for_replies(
            s, mark, oid=None, deadline_s=8.0)
        bound = [p for p in parsed
                 if not p.get("error")
                 and any(_oid_matches(p.get("oid"), o)
                         for o in oids)]
        out = {"phase": "hunt", "sent": len(oids),
               "controls": ctrl, "replies": parsed,
               "bound_replies": len(bound),
               "census_counts": {"%d,%d" % k: v
                                 for k, v in s.kind_counts.items()},
               "db_pos": db_pos()}
        # Column silent + controls silent = witness
        # machinery unproven; column silent with a control
        # answering is a real negative mapping.
        witnessed = bool(bound) or ctrl_bound > 0
        write_evidence("/interact_hunt.json", out,
                       complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "hunt: 0 bound replies to %d sent and "
                "own-creature controls silent" % len(oids))
        from collections import Counter
        print("kind histogram:", Counter(p.get("kind")
                                         for p in parsed), flush=True)
        for p in parsed:
            print("REPLY oid=0x%08x kind=%s strings=%s"
                  % (p.get("oid") or 0, p.get("kind"),
                     p.get("strings")), flush=True)
        print("bound replies: %d of %d sent"
              % (len(bound), len(oids)), flush=True)
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


FRAME_KINDS = {}
FRAME_ERRORS = []
FRAME_ERRORS_DROPPED = [0]
FRAMES_OVERFLOW = [0]
_frame_hook_orig = None
_frame_sess_seq = [0]


def install_frame_hook(frames=None):
    """Count message kinds at the raw-frame level (#456
    class 8): kind multiplicity/order kept as counted
    tuples, frames list capped with overflow surfaced,
    FRAME_ERRORS cap drops counted, sessions tagged with
    a per-process sequence (id() is reused after GC)."""
    global _frame_hook_orig
    restore_frame_hook()
    FRAME_KINDS.clear()
    del FRAME_ERRORS[:]
    FRAME_ERRORS_DROPPED[0] = 0
    FRAMES_OVERFLOW[0] = 0
    orig_recv = NWNSession.recv_plaintext
    _frame_hook_orig = orig_recv

    def recv_logged(self, timeout=None):
        data = orig_recv(self, timeout)
        if data and frames is not None:
            if len(frames) >= MAX_FRAMES:
                FRAMES_OVERFLOW[0] += 1
            else:
                seq = getattr(self, "_probe_frame_seq", None)
                if seq is None:
                    _frame_sess_seq[0] += 1
                    seq = _frame_sess_seq[0]
                    self._probe_frame_seq = seq
                frames.append({"t": time.time(),
                               "len": len(data),
                               "sess": id(self),
                               "sess_seq": seq,
                               "head": data[:48].hex()})
        if data and data[0] == 0x4D:
            try:
                fr = parse_frame(data)
                payload = fr["payload"]
                kinds = []
                if payload[:1] == b"P":
                    kinds = [(maj, mino) for d, maj, mino
                             in iter_message_kinds(payload)
                             if d == 0x50]
                key = (fr["type"], tuple(kinds))
                FRAME_KINDS[key] = FRAME_KINDS.get(key, 0) + 1
                if any(maj == 0x1B for maj, _ in kinds):
                    print("FRAME-LEVEL (0x1B) SEEN type=0x%02x %s"
                          % (fr["type"], payload.hex()),
                          flush=True)
            except Exception as e:
                if len(FRAME_ERRORS) < 100:
                    FRAME_ERRORS.append(repr(e))
                else:
                    FRAME_ERRORS_DROPPED[0] += 1
        return data

    NWNSession.recv_plaintext = recv_logged
    return restore_frame_hook


def restore_frame_hook():
    global _frame_hook_orig
    if _frame_hook_orig is not None:
        NWNSession.recv_plaintext = _frame_hook_orig
        _frame_hook_orig = None


def phase_ctrl():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Construction discrimination for examine: three wire
        forms against certainly-valid targets (roster
        creatures), with a frame-level census running."""
        import struct as _struct
        install_frame_hook()
        s = connect()
        wait_stream(s)
        time.sleep(5)
        roster = s.roster_snapshot()
        print("roster:", [(e["name"], hex(e["object_id"]))
                           for e in roster], flush=True)
        own = s.perception_snapshot()["own"]["object_id"]
        others = [e["object_id"] for e in roster
                  if e["object_id"] != own]
        target = (others[0] | 0x80000000) if others \
            else (own | 0x80000000)
        print("variant target: 0x%08x" % target, flush=True)
        forms = {
            "a_len_trailing": None,  # the shipped builder
            "b_len_notrail": b"p" + bytes([0x06, 0x05])
            + _struct.pack("<I", 2 + 4 + 4)
            + _struct.pack("<I", target),
            "c_bare": b"p" + bytes([0x06, 0x05])
            + _struct.pack("<I", target),
        }
        verdicts = {}
        for name, raw in forms.items():
            mark = len(s.examine_replies)
            if raw is None:
                s.examine(target)
            else:
                s._raw_queue.put(raw)
            got, bound = _wait_for_replies(
                s, mark, oid=target, deadline_s=4.0)
            verdicts[name] = {"replies": got, "bound": bound}
            print("form %s -> bound %s" % (name, bound),
                  flush=True)
        # The shipped form against every roster creature, both
        # oid spellings.
        extra = {}
        for e in roster:
            for form_oid in (e["object_id"],
                             e["object_id"] | 0x80000000):
                mark = len(s.examine_replies)
                s.examine(form_oid)
                got, bound = _wait_for_replies(
                    s, mark, oid=form_oid, deadline_s=3.0)
                extra["0x%08x" % form_oid] = {
                    "replies": got, "bound": bound,
                    "exact_form_matches": [
                        p for p in bound
                        if _oid_matches(p.get("oid"), form_oid,
                                        exact=True)]}
        print("per-target bound:",
              {k: len(v["bound"]) for k, v in extra.items()},
              flush=True)
        out = {"phase": "ctrl", "roster": roster,
               "verdicts": verdicts, "extra": extra,
               "frame_kinds": {"0x%02x %s" % (t, ks): v
                               for (t, ks), v in FRAME_KINDS.items()},
               "census_counts": {"%d,%d" % k: v
                                 for k, v in s.kind_counts.items()}}
        bound_total = sum(len(v["bound"])
                          for v in verdicts.values()) + \
            sum(len(v["bound"]) for v in extra.values())
        out["bound_replies"] = bound_total
        write_evidence("/interact_ctrl.json", out,
                       complete=bound_total > 0)
        if not bound_total:
            raise ProbeIncomplete(
                "ctrl: no bound reply to any form/target; "
                "construction discrimination unproven")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_ctrl2():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Input-family controls + a certainly-valid target.

        The ctrl run's targets were compromised (self-examine
        may be client-local; the only other roster creature
        was in another area). Here: verify the send path with
        a shout, probe two target-free Input verbs (TurnOnSpot,
        Rest), then bridge-spawn a diag creature in the Hall
        while the seat watches - its oid arrives in the seat's
        own stream - and examine THAT."""
        install_frame_hook()
        s = connect()
        wait_stream(s)
        time.sleep(3)
        log = {}

        # 1. Send-path control: a shout and its echo.
        s.shout("INTERACT CTRL2 MARKER")
        time.sleep(4)
        log["shout_echo"] = [e for e in s.chat_snapshot(50)
                              if e.get("text")
                              == "INTERACT CTRL2 MARKER"]
        print("shout echo:", bool(log["shout_echo"]), flush=True)
        if not log["shout_echo"]:
            write_evidence("/interact_ctrl2.json",
                           {"phase": "ctrl2", **log},
                           complete=False)
            raise ProbeIncomplete(
                "ctrl2: shout echo missing; send path "
                "unproven")

        # 2. TurnOnSpot toward +y (current facing is 180).
        mark_kinds = dict(s.kind_counts)
        mark_stream = len(s.object_stream_snapshot())
        s._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
        time.sleep(10)
        log["turn"] = {"kinds_delta": kinds_delta(s, mark_kinds),
                       "stream": s.object_stream_snapshot()}
        print("turn delta:", log["turn"]["kinds_delta"], flush=True)

        # 3. Rest, both spellings.
        for name, raw in (
                ("len", build_message(0x06, 0x0D, b"\x00")),
                ("bare", b"p\x06\x0d")):
            mark_kinds = dict(s.kind_counts)
            s._raw_queue.put(raw)
            time.sleep(12)
            log["rest_" + name] = kinds_delta(s, mark_kinds)
            print("rest %s delta: %s"
                  % (name, log["rest_" + name]), flush=True)

        # 4. Bridge-spawn a diag creature in the Hall and
        # watch the stream for its arrival.
        before = {e["wire_oid"] for e in s.object_stream_snapshot()}
        q = BridgeQueue(DB)
        row_id = q.enqueue("spawn", actor_tag="",
                           target_tag="spike_interact_diag",
                           location="dmfi_start_area:50:38:0",
                           param="commoner003")
        print("spawn row:", row_id, flush=True)
        row = await_bridge_row(q, row_id, wait_s=40)
        log["spawn_row"] = row
        print("spawn result:", row, flush=True)
        time.sleep(6)
        snap = s.object_stream_snapshot()
        new = [e for e in snap if e["wire_oid"] not in before]
        log["stream_new"] = new
        log["stream_all"] = snap
        print("stream new:", new, flush=True)

        # 5. Examine the spawned creature, wire form then
        # roster form.
        log["examine"] = {}
        creatures = [e for e in new
                     if e["kind"] == "creature"]
        for e in creatures:
            for label, oid in (("wire", e["wire_oid"]),
                               ("roster", e["object_id"])):
                mark = len(s.examine_replies)
                s.examine(oid)
                got, bound = _wait_for_replies(
                    s, mark, oid=oid, deadline_s=4.0)
                log["examine"]["%s_0x%08x" % (label, oid)] = {
                    "replies": got, "bound": bound}
                print("examine %s 0x%08x -> bound %s"
                      % (label, oid, bound), flush=True)

        log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                              for (t, ks), v in FRAME_KINDS.items()}
        log["census_counts"] = {"%d,%d" % k: v
                                for k, v in s.kind_counts.items()}
        log["census"] = s.census
        log["phase"] = "ctrl2"
        write_evidence("/interact_ctrl2.json", log,
                       complete=bool(creatures))
        if not creatures:
            raise ProbeIncomplete(
                "ctrl2: spawn row done but no new creature "
                "streamed; examine target unobtained")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_hunt2():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Examine against CURRENT-instance Hall ids: the
        one area object this seat's stream actually delivered
        today (0x7A6D0545, arrived during ctrl2's rest), the
        two Dec 4 sync ids, and the consecutive windows
        around them - if allocation is consecutive, the
        windows hold dozens of real objects of every type,
        and any examinable type must answer if the verb
        works at all."""
        install_frame_hook()
        s = connect()
        wait_stream(s)
        time.sleep(2)
        own = s.perception_snapshot()["own"]["object_id"]
        mark = len(s.examine_replies)
        s.examine(own | 0x80000000)
        _p, ctrl_bound = _wait_for_replies(
            s, mark, oid=own | 0x80000000, deadline_s=4.0)
        print("own control bound:", len(ctrl_bound),
              flush=True)
        named = [0x7A6D0545, 0x7A6D0544, 0x7A6C0544]
        named_log = {}
        for oid in named:
            mark = len(s.examine_replies)
            s.examine(oid)
            got, bound = _wait_for_replies(
                s, mark, oid=oid, deadline_s=4.0)
            named_log["0x%08x" % oid] = {
                "replies": got, "bound": bound}
            print("named 0x%08x -> bound %s" % (oid, bound),
                  flush=True)
        window = [(hi << 16) | lo
                  for hi in (0x7A6C, 0x7A6D)
                  for lo in range(0x0530, 0x0571)]
        mark = len(s.examine_replies)
        window_oids = sorted(set(window) - set(named))
        for oid in window_oids:
            s.examine(oid)
            time.sleep(0.2)
        parsed, _any = _wait_for_replies(
            s, mark, oid=None, deadline_s=8.0)
        bound = [p for p in parsed
                 if not p.get("error")
                 and any(_oid_matches(p.get("oid"), o)
                         for o in window_oids)]
        from collections import Counter
        print("window kind histogram:",
              Counter(p.get("kind") for p in parsed), flush=True)
        for p in parsed:
            print("REPLY oid=0x%08x kind=%s strings=%s"
                  % (p.get("oid") or 0, p.get("kind"),
                     p.get("strings")), flush=True)
        named_bound = sum(len(v["bound"])
                          for v in named_log.values())
        out = {"phase": "hunt2", "replies": parsed,
               "bound_replies": len(bound),
               "named": named_log,
               "own_control_bound": len(ctrl_bound),
               "census": s.census,
               "census_counts": {"%d,%d" % k: v
                                 for k, v in s.kind_counts.items()},
               "frame_kinds": {"0x%02x %s" % (t, ks): v
                               for (t, ks), v in FRAME_KINDS.items()},
               "stream": s.object_stream_snapshot()}
        witnessed = bool(bound) or named_bound > 0 \
            or bool(ctrl_bound)
        write_evidence("/interact_hunt2.json", out,
                       complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "hunt2: no bound reply (named/window) and "
                "own control silent")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def self_pos(s):
    """Own position from the stream (#456 class 8):
    exactly one matching creature entry; an origin
    position is a position, not absence; duplicates are
    ambiguous, never first-match-wins."""
    own = s.perception_snapshot()["own"]["object_id"]
    matches = [e for e in s.object_stream_snapshot()
               if e["kind"] == "creature"
               and e.get("position") is not None
               and (e.get("object_id") == own
                    or e.get("wire_oid") == own
                    or e.get("wire_oid")
                    == (own | 0x80000000))]
    if len(matches) > 1:
        raise ProbeIncomplete(
            "self_pos ambiguous: %d entries for own 0x%08x"
            % (len(matches), own))
    return matches[0]["position"] if matches else None


def phase_use_candidates():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Use sweep on the current-instance candidate ids.

        Examine is silent everywhere, but Use rides a
        different downstream (AddUseObjectAction queues a
        walk-to-and-fire action; no GUI-panel send). The
        candidates are the ids this module instance itself
        synced as Hall area objects: the Dec 4 pair plus
        0x7A6D0545, delivered to this seat during ctrl2.
        Witnesses: census deltas (dialog family, new kinds),
        server texts, and the seat's own position in the
        stream (a queued walk-to moves the creature)."""
        install_frame_hook()
        s = connect()
        wait_stream(s)
        time.sleep(2)
        def texts():
            return [e.get("text") for e in list(s.server_messages)]

        log = {"phase": "use", "start_pos": self_pos(s), "tries": []}
        print("start pos:", log["start_pos"], flush=True)
        if log["start_pos"] is None:
            raise ProbeIncomplete(
                "use candidates: own position unwitnessed "
                "in stream; movement witness unbound")
        candidates = [0x7A6D0544, 0x7A6C0544, 0x7A6D0545]
        for oid in candidates:
            for bits in (0x40, 0x00, 0x80, 0xC0):
                mark_kinds = dict(s.kind_counts)
                mark_texts = len(texts())
                mark_chats = len(s.chat_snapshot(200))
                s.use_object(oid, bit_byte=bits)
                time.sleep(6)
                entry = {"oid": "0x%08x" % oid, "bits": bits,
                         "kinds_delta": kinds_delta(s, mark_kinds),
                         "texts": texts()[mark_texts:],
                         "chats": s.chat_snapshot(200)[mark_chats:],
                         "pos": self_pos(s)}
                log["tries"].append(entry)
                print("use 0x%08x bits 0x%02x -> kinds %s texts %s "
                      "pos %s" % (oid, bits, entry["kinds_delta"],
                                  entry["texts"], entry["pos"]),
                      flush=True)
                if entry["pos"] is not None and \
                        entry["pos"] != log["start_pos"]:
                    print("MOVED - stopping sweep", flush=True)
                    log["moved"] = entry
                    break
            if "moved" in log:
                break
        log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                              for (t, ks), v in FRAME_KINDS.items()}
        log["census"] = s.census
        witnessed = "moved" in log or any(
            t["kinds_delta"] or t["texts"] or t["chats"]
            for t in log["tries"])
        write_evidence("/interact_use.json", log,
                       complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "use candidates: no movement, kinds, text "
                "or chat witness on any variant")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def bridge_move(s, location, wait_s=45):
    """Move the seat-a character: actor tag derives from
    the same seat record db_pos/CHARNAME witness, so the
    moved actor and witnessed character cannot diverge
    (#456 class 6). s is accepted for call-site compat."""
    validate_seat_config()
    q = BridgeQueue(DB)
    row_id = q.enqueue("move",
                       actor_tag=SEATS["a"]["actor_tag"],
                       location=location)
    return await_bridge_row(q, row_id, wait_s=wait_s)


def phase_visit():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """The decisive examine test: a server-pushed,
        same-area, non-self creature oid.

        playbot1's Eltharion sits in chiontharbank. Bridge-
        move the probe creature there (the bridge move verb
        is live in the current consumer), collect its
        creature entry from the seat's own (5,1) stream,
        and examine exactly that oid. Then move back to
        the Hall so the probe character's saved location
        is unchanged."""
        install_frame_hook()
        s = connect()
        wait_stream(s)
        time.sleep(2)
        log = {"phase": "visit"}
        own_ids = {e["object_id"]
                   for e in s.object_stream_snapshot()}
        log["own_ids"] = sorted(own_ids)
        _visit_moved = True
        row = bridge_move(s, "chiontharbank:180:78:0")
        log["move_out"] = row
        print("move out:", row, flush=True)
        time.sleep(10)
        snap = s.object_stream_snapshot()
        log["stream_after_move"] = snap
        print("stream after move:", snap, flush=True)
        others = [e for e in snap
                  if e["kind"] == "creature"
                  and e["object_id"] not in own_ids]
        log["examine"] = {}
        for e in others:
            for label, oid in (("wire", e["wire_oid"]),
                               ("roster", e["object_id"])):
                mark = len(s.examine_replies)
                s.examine(oid)
                got, bound = _wait_for_replies(
                    s, mark, oid=oid, deadline_s=4.0)
                log["examine"]["%s_0x%08x" % (label, oid)] = {
                    "replies": got, "bound": bound,
                    "exact_form_matches": [
                        p for p in bound
                        if _oid_matches(p.get("oid"), oid,
                                        exact=True)]}
                print("examine %s 0x%08x -> bound %s"
                      % (label, oid, bound), flush=True)
        row = bridge_move(s, "dmfi_start_area:54:34:0")
        _visit_moved = False
        log["move_back"] = row
        print("move back:", row, flush=True)
        time.sleep(6)
        log["frame_kinds"] = {"0x%02x %s" % (t, ks): v
                              for (t, ks), v in FRAME_KINDS.items()}
        log["census_counts"] = {"%d,%d" % k: v
                                for k, v in s.kind_counts.items()}
        log["others"] = len(others)
        write_evidence("/interact_visit.json", log,
                       complete=bool(others))
        if not others:
            raise ProbeIncomplete(
                "visit: no non-self creature streamed after "
                "move; examine target unobtained")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


DM_REMOTE = ["python3", "/home/saskia/nwn-dm-mcp/tools/dm_remote.py"]
NPC_TAG = "dmfi_start_area_setting_npc"     # the Settings Adjuster
NPC_HOME = "dmfi_start_area:75.2:55.3:0"    # its authored spot
NPC_NEAR = "dmfi_start_area:57:37:0"        # ~3.6 m from the seat


def _dm_call(*argv, **kw):
    """DM remote call with verdict (#456 class 3):
    return code checked, stderr kept separate in the
    failure, timeout bounded (short in teardown)."""
    timeout = kw.get("timeout", 60)
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not 0 < timeout <= 300:
        raise ProbeIncomplete("bad dm timeout %r"
                              % (timeout,))
    try:
        p = subprocess.run(DM_REMOTE + list(argv),
                           capture_output=True, text=True,
                           timeout=timeout)
    except subprocess.TimeoutExpired:
        raise ProbeIncomplete(
            "dm_remote %r timed out after %ss"
            % (argv[:2], timeout))
    if p.returncode != 0:
        raise ProbeIncomplete(
            "dm_remote %r rc=%d stderr=%r stdout=%r"
            % (argv[:2], p.returncode,
               (p.stderr or "")[-300:],
               (p.stdout or "")[-300:]))
    return (p.stdout or "").strip()


def _dm_in_world():
    """True/False only on a clean status read; transport
    or rc failure raises instead of reading as down and
    triggering a reconnect against a healthy seat."""
    lines = [ln.strip()
             for ln in _dm_call("status", timeout=30)
             .splitlines()]
    if not any(ln.startswith("phase:") for ln in lines):
        raise ProbeIncomplete(
            "dm status unparseable: %r" % (lines[:5],))
    return "phase: in-world" in lines


def _stream_map(s):
    return {e["object_id"]: e for e in s.object_stream_snapshot()}


def stream_entry(s, oid):
    for e in s.object_stream_snapshot():
        if e["object_id"] == oid:
            return e
    return None


def entry_pos(s, oid):
    e = stream_entry(s, oid)
    return e["position"] if e else None


def probe_examine(s, oid, label, log):
    """Examine one oid, wire form first, roster fallback
    (#456 classes 2,7): deadline wait per form, only
    parseable replies bound to the target count, and
    each reply records form_sent vs reply oid with an
    exact_form_match flag - a masked alias never proves
    the form that was sent. Duplicates dropped."""
    forms = []
    for form in (oid, oid & 0x7FFFFFFF, oid | 0x80000000):
        if form not in forms:
            forms.append(form)
    seen = []
    seen_keys = set()
    for form in forms:
        mark = len(s.examine_replies)
        s.examine(form)
        parsed, bound = _wait_for_replies(
            s, mark, oid=form, deadline_s=4.0)
        for p in bound:
            key = (p.get("oid"), p.get("raw"))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            seen.append({
                "form": "0x%08x" % form,
                "form_sent": form,
                "exact_form_match":
                    _oid_matches(p.get("oid"), form,
                                 exact=True),
                **p})
        if seen:
            break
    log.append({"step": label, "oid": "0x%08x" % oid,
                "replies": seen})
    print("examine %s 0x%08x -> %s"
          % (label, oid,
             [(r.get("kind"), r.get("strings")) for r in seen]),
          flush=True)
    return seen


def probe_use_sweep(s, oid, label, log, window=10.0,
                    bits_seq=(0x40, 0x00, 0x80, 0xC0)):
    """The Use bit sweep on one target, with the witness
    set recorded per variant: census deltas, new census
    events, server texts, the seat's own position (stream
    + location record) and the target's stream entry."""
    own = s.perception_snapshot()["own"]["object_id"]
    results = []
    for bits in bits_seq:
        mark_kinds = dict(s.kind_counts)
        mark_census = len(s.census)
        mark_texts = len(list(s.server_messages))
        before = {"stream": entry_pos(s, own), "db": db_pos()}
        s.use_object(oid, bit_byte=bits)
        time.sleep(window)
        entry = {
            "bits": bits,
            "kinds_delta": kinds_delta(s, mark_kinds),
            "new_events": s.census[mark_census:],
            "texts": [e.get("text") for e
                      in list(s.server_messages)][mark_texts:],
            "pos_before": before,
            "pos_after": {"stream": entry_pos(s, own),
                          "db": db_pos()},
            "target_entry": stream_entry(s, oid)}
        results.append(entry)
        print("use %s 0x%08x bits 0x%02x -> kinds %s texts %s "
              "pos %s -> %s"
              % (label, oid, bits, entry["kinds_delta"],
                 entry["texts"], before["stream"],
                 entry["pos_after"]["stream"]), flush=True)
    log.append({"step": label, "oid": "0x%08x" % oid,
                "sweep": results})
    return results


def phase_dmvisit():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Guaranteed-valid targets, at last (INTERACT.md,
        third pass). Two independent target sources, one run:

        A. The DM seat cycle: disconnect Saskia's DM seat and
           reconnect it through its own driver. The DM avatar
           re-loads at the module entry point; this seat is
           sitting at the entry cluster in the Hall, so the
           avatar's load-in should stream its creature oid
           here (occupants receive a loading creature's sync).
           The same load-in may re-sync the Hall's area
           objects (the Dec 4 door pair) to this seat.
        B. A bridge move of the Hall's Settings Adjuster
           (unique authored tag) to a spot beside the seat:
           the bridge consumer resolves any tag, the walk
           streams UpdateObject records, and the NPC's oid is
           then certainly valid and same-area. It is moved
           back to its authored spot at the end.

        Then: examine every obtained creature (expect
        (0x1B, 0x03)), the Use bit sweep on each, and for any
        door oid the examine/use/doorstate sequence with raw
        reply bodies kept for the state-field diff."""
        log = {"phase": "dmvisit", "steps": []}

        def save(complete=False):
            write_evidence("/interact_dmvisit.json", log,
                           complete=complete)

        s = connect()
        wait_stream(s)
        time.sleep(3)
        own = s.perception_snapshot()["own"]["object_id"]
        baseline = _stream_map(s)
        known = set(baseline)
        new_entries = []
        log["baseline"] = {"stream": s.object_stream_snapshot(),
                           "roster": s.roster_snapshot(),
                           "own": s.perception_snapshot()["own"]}
        log["dm_roster_before"] = _dm_call("call", "dm_roster")
        save()
        print("baseline stream:", sorted(hex(k) for k in known),
              flush=True)

        def watch(seconds, grace=45.0):
            t0 = time.time()
            creature_at = None
            while time.time() - t0 < seconds:
                for oid, e in _stream_map(s).items():
                    if oid not in known:
                        known.add(oid)
                        rec = {"entry": e}
                        new_entries.append(rec)
                        log["steps"].append({"new_entry": e})
                        print("NEW ENTRY kind=%s oid=0x%08x pos=%s"
                              % (e["kind"], oid, e["position"]),
                              flush=True)
                        if e["kind"] == "creature" \
                                and creature_at is None:
                            creature_at = time.time() - t0
                if creature_at is not None and \
                        time.time() - t0 > creature_at + grace:
                    break
                time.sleep(2)
            save()

        # ---- A. the DM cycle
        _dm_disconnected = True
        log["steps"].append(
            {"dm_disconnect": _dm_call("call", "dm_disconnect")})
        save()
        print("DM disconnected; cycling reconnects", flush=True)
        deadline = time.time() + 420
        attempt = 0
        while time.time() < deadline:
            if not _dm_in_world():
                attempt += 1
                out = _dm_call("call", "dm_connect", "--args",
                               "{\"port\": 51220}")
                log["steps"].append({"dm_connect_attempt": attempt,
                                     "out": out})
                save()
                print("dm_connect attempt", attempt, flush=True)
            watch(45)
            if any(e["entry"]["kind"] == "creature"
                   for e in new_entries):
                break
        log["dm_in_world_after"] = _dm_in_world()
        if not log["dm_in_world_after"]:
            save()
            raise ProbeIncomplete(
                "DM seat not back in-world after reconnect cycle")
        log["dm_roster_after"] = _dm_call("call", "dm_roster")
        save()
        print("DM watch done; new entries:",
              [(e["entry"]["kind"], hex(e["entry"]["object_id"]))
               for e in new_entries], flush=True)

        # ---- B. the Adjuster walk
        q = BridgeQueue(DB)
        _npc_moved = True
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_NEAR)
        row = await_bridge_row(q, row_id, wait_s=30)
        log["steps"].append({"npc_move_row": row})
        save()
        print("npc move row:", row, flush=True)
        watch(120)

        creatures = [e["entry"] for e in new_entries
                     if e["entry"]["kind"] == "creature"]
        areas = [e["entry"] for e in new_entries
                 if e["entry"]["kind"] == "area"]
        areas += [e for e in log["baseline"]["stream"]
                  if e["kind"] == "area"]
        log["targets"] = {"creatures": creatures, "areas": areas}
        save()
        print("targets: creatures=%s areas=%s"
              % ([hex(e["object_id"]) for e in creatures],
                 [hex(e["object_id"]) for e in areas]), flush=True)

        # ---- C. examine everything first (immediate replies)
        for e in creatures:
            probe_examine(s, e["wire_oid"], "examine_creature",
                          log["steps"])
            save()
        door = None
        door_base = None
        for e in areas[:4]:
            got = probe_examine(s, e["wire_oid"], "examine_area",
                                log["steps"])
            save()
            for r in got:
                if r.get("kind") == "door":
                    door = e["wire_oid"]
                    door_base = r["raw"]
                    break
            if door is not None:
                break
        log["door"] = {"oid": ("0x%08x" % door) if door else None,
                       "baseline_raw": door_base}
        save()

        # ---- D. use sweeps on the creatures
        for e in creatures:
            probe_use_sweep(s, e["wire_oid"], "use_creature",
                            log["steps"])
            save()

        # ---- E. the door sequence
        if door is not None:
            dlog = {"oid": "0x%08x" % door, "baseline": door_base,
                    "uses": [], "words": []}

            def reexamine():
                mark = len(s.examine_replies)
                s.examine(door)
                _parsed, bound = _wait_for_replies(
                    s, mark, oid=door, deadline_s=4.0)
                for p in bound:
                    if p.get("kind") == "door":
                        return p["raw"]
                return None

            changed_by = None
            for bits in (0x40, 0x00, 0x80, 0xC0):
                mark_kinds = dict(s.kind_counts)
                s.use_object(door, bit_byte=bits)
                time.sleep(8)
                raw = reexamine()
                dlog["uses"].append(
                    {"bits": bits,
                     "kinds_delta": kinds_delta(s, mark_kinds),
                     "raw_after": raw,
                     "changed": raw is not None
                     and raw != door_base})
                print("door use bits 0x%02x -> changed %s"
                      % (bits, dlog["uses"][-1]["changed"]),
                      flush=True)
                save()
                if dlog["uses"][-1]["changed"]:
                    changed_by = bits
                    break
            dlog["changed_by"] = changed_by
            cur = dlog["uses"][-1]["raw_after"] if dlog["uses"] \
                else door_base
            for word in (0, 1, 2):
                mark_kinds = dict(s.kind_counts)
                s.change_door_state(door, word)
                time.sleep(6)
                raw = reexamine()
                dlog["words"].append(
                    {"word": word,
                     "kinds_delta": kinds_delta(s, mark_kinds),
                     "raw_after": raw,
                     "changed_vs_prev": raw is not None
                     and raw != cur})
                print("door word %d -> changed %s"
                      % (word, dlog["words"][-1]["changed_vs_prev"]),
                      flush=True)
                if raw is not None:
                    cur = raw
                save()
            log["door_seq"] = dlog
            save()

        # ---- F. put the Adjuster back, then leave
        q = BridgeQueue(DB)
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_HOME)
        row = await_bridge_row(q, row_id, wait_s=30)
        _npc_moved = False
        log["steps"].append({"npc_home_row": row})
        log["final_stream"] = s.object_stream_snapshot()
        log["census_counts"] = {"%d,%d" % k: v
                                for k, v in s.kind_counts.items()}
        save(complete=bool(creatures))
        if not creatures:
            raise ProbeIncomplete(
                "dmvisit: no creature target obtained from "
                "DM cycle or Adjuster walk")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_dmvisit2():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Third pass, second run: Merrick is already back
        in-world (the dmvisit DM cycle landed him). His oid is
        in this seat's roster - examine it directly, and use a
        shout heard (or not) by the DM session as an
        independent same-area test. Then the Adjuster walk
        for a stream-delivered target, sweeps on whatever
        creature oids were obtained, and the door sequence
        for any area entry that answers as a door."""
        log = {"phase": "dmvisit2", "steps": []}

        def save(complete=False):
            write_evidence("/interact_dmvisit2.json", log,
                           complete=complete)

        s = connect()
        wait_stream(s)
        time.sleep(3)
        baseline = _stream_map(s)
        known = set(baseline)
        new_entries = []
        log["baseline"] = {"stream": s.object_stream_snapshot(),
                           "roster": s.roster_snapshot(),
                           "own": s.perception_snapshot()["own"]}
        save()

        def watch(seconds, grace=30.0):
            t0 = time.time()
            creature_at = None
            while time.time() - t0 < seconds:
                for oid, e in _stream_map(s).items():
                    if oid not in known:
                        known.add(oid)
                        new_entries.append({"entry": e})
                        log["steps"].append({"new_entry": e})
                        print("NEW ENTRY kind=%s oid=0x%08x pos=%s"
                              % (e["kind"], oid, e["position"]),
                              flush=True)
                        if e["kind"] == "creature" \
                                and creature_at is None:
                            creature_at = time.time() - t0
                if creature_at is not None and \
                        time.time() - t0 > creature_at + grace:
                    break
                time.sleep(2)
            save()

        # ---- A. Merrick via the roster
        merrick = None
        for e in s.roster_snapshot():
            if "merrick" in (e.get("name") or "").lower():
                merrick = e
        log["merrick_roster"] = merrick
        save()
        print("merrick roster:", merrick, flush=True)
        if merrick:
            probe_examine(s, merrick["object_id"],
                          "examine_merrick_roster", log["steps"])
            save()
        # Same-area test: the DM session hears area shouts.
        s.shout("DMVISIT2 AREA MARKER")
        time.sleep(6)
        dm_chat = _dm_call("call", "dm_chat", "--args",
                           "{\"limit\": 30}")
        log["dm_heard_marker"] = "DMVISIT2 AREA MARKER" in dm_chat
        log["steps"].append({"dm_chat_tail": dm_chat})
        save()
        print("dm heard marker:", log["dm_heard_marker"], flush=True)

        # ---- B. the Adjuster walk
        q = BridgeQueue(DB)
        _npc_moved = True
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_NEAR)
        row = await_bridge_row(q, row_id, wait_s=30)
        log["steps"].append({"npc_move_row": row})
        save()
        print("npc move row:", row, flush=True)
        watch(150)

        creatures = [e["entry"] for e in new_entries
                     if e["entry"]["kind"] == "creature"]
        areas = [e["entry"] for e in new_entries
                 if e["entry"]["kind"] == "area"]
        areas += [e for e in log["baseline"]["stream"]
                  if e["kind"] == "area"]
        log["targets"] = {"creatures": creatures, "areas": areas}
        save()
        print("targets: creatures=%s areas=%s"
              % ([hex(e["object_id"]) for e in creatures],
                 [hex(e["object_id"]) for e in areas]), flush=True)

        # ---- C. examine the stream creatures
        for e in creatures:
            probe_examine(s, e["wire_oid"], "examine_creature",
                          log["steps"])
            save()

        # ---- D. doors: first area entry that answers as one
        door = None
        door_base = None
        for e in areas[:4]:
            got = probe_examine(s, e["wire_oid"], "examine_area",
                                log["steps"])
            save()
            for r in got:
                if r.get("kind") == "door":
                    door = e["wire_oid"]
                    door_base = r["raw"]
                    break
            if door is not None:
                break
        log["door"] = {"oid": ("0x%08x" % door) if door else None,
                       "baseline_raw": door_base}
        save()

        # ---- E. use sweeps: stream creatures, then Merrick
        for e in creatures:
            probe_use_sweep(s, e["wire_oid"], "use_creature",
                            log["steps"])
            save()
        if merrick:
            probe_use_sweep(s, merrick["object_id"],
                            "use_merrick", log["steps"],
                            window=8.0)
            save()

        # ---- F. the door sequence
        if door is not None:
            dlog = {"oid": "0x%08x" % door, "baseline": door_base,
                    "uses": [], "words": []}

            def reexamine():
                mark = len(s.examine_replies)
                s.examine(door)
                _parsed, bound = _wait_for_replies(
                    s, mark, oid=door, deadline_s=4.0)
                for p in bound:
                    if p.get("kind") == "door":
                        return p["raw"]
                return None

            changed_by = None
            for bits in (0x40, 0x00, 0x80, 0xC0):
                mark_kinds = dict(s.kind_counts)
                s.use_object(door, bit_byte=bits)
                time.sleep(8)
                raw = reexamine()
                dlog["uses"].append(
                    {"bits": bits,
                     "kinds_delta": kinds_delta(s, mark_kinds),
                     "raw_after": raw,
                     "changed": raw is not None
                     and raw != door_base})
                print("door use bits 0x%02x -> changed %s"
                      % (bits, dlog["uses"][-1]["changed"]),
                      flush=True)
                save()
                if dlog["uses"][-1]["changed"]:
                    changed_by = bits
                    break
            dlog["changed_by"] = changed_by
            cur = dlog["uses"][-1]["raw_after"] if dlog["uses"] \
                else door_base
            for word in (0, 1, 2):
                mark_kinds = dict(s.kind_counts)
                s.change_door_state(door, word)
                time.sleep(6)
                raw = reexamine()
                dlog["words"].append(
                    {"word": word,
                     "kinds_delta": kinds_delta(s, mark_kinds),
                     "raw_after": raw,
                     "changed_vs_prev": raw is not None
                     and raw != cur})
                print("door word %d -> changed %s"
                      % (word, dlog["words"][-1]["changed_vs_prev"]),
                      flush=True)
                if raw is not None:
                    cur = raw
                save()
            log["door_seq"] = dlog
            save()

        # ---- G. put the Adjuster back, then leave
        q = BridgeQueue(DB)
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_HOME)
        row = await_bridge_row(q, row_id, wait_s=30)
        _npc_moved = False
        log["steps"].append({"npc_home_row": row})
        log["final_stream"] = s.object_stream_snapshot()
        log["census_counts"] = {"%d,%d" % k: v
                                for k, v in s.kind_counts.items()}
        witnessed = bool(merrick) or bool(creatures)
        save(complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "dmvisit2: neither Merrick roster entry nor "
                "a streamed creature target obtained")
        s.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def connect_as(account, public_id, cdkey_ini, character):
    validate_seat_config()
    for what, v in (("account", account),
                    ("public_id", public_id),
                    ("cdkey_ini", cdkey_ini),
                    ("character", character)):
        if not isinstance(v, str) or not v.strip():
            raise ProbeIncomplete(
                "connect_as %s malformed: %r" % (what, v))
    hydrogen.load()
    cdkey = load_cdkey_token(cdkey_ini)
    flood = _load_flood()
    s = CensusSession()
    st = s.connect("127.0.0.1", 51220, account, public_id, "",
                   cdkey, flood, in_world_timeout=45.0,
                   character=character)
    print("connect %s: %s %s"
          % (account, st.get("phase"), st.get("state")), flush=True)
    require_in_world(st, account)
    return s


def phase_pair():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Third pass, third run: the two-seat load-in test.

        dmvisit2's negatives (Merrick via roster: silent;
        the Adjuster via bridge move: never streamed) share
        one untested branch - a plain player creature that
        LOADS IN while a protocol seat watches, the Dec 4
        perception configuration. Seat A (taptest3) holds
        the Hall; seat B (bot4 / Legal4, an unassigned rig
        fixture) connects second and lands at the entry
        cluster beside A. Every witness is captured raw:
        A's full census (bodies included) settles whether
        B's load-in and the Adjuster's walk produced (5, 1)
        records the parser dropped, or none at all. A then
        examines B by roster oid and by stream oid, before
        and after B turns and speaks (perception witnesses),
        and runs the Use sweep on B."""
        log = {"phase": "pair", "steps": []}

        def save(complete=False):
            write_evidence("/interact_pair.json", log,
                           complete=complete)

        a = connect()
        wait_stream(a)
        time.sleep(3)
        a_known = set(_stream_map(a))
        log["a_baseline"] = {"stream": a.object_stream_snapshot(),
                             "roster": a.roster_snapshot()}
        save()
        print("A baseline:", sorted(hex(k) for k in a_known),
              flush=True)

        def a_watch(seconds):
            t0 = time.time()
            seen = []
            while time.time() - t0 < seconds:
                for oid, e in _stream_map(a).items():
                    if oid not in a_known:
                        a_known.add(oid)
                        seen.append(e)
                        print("A NEW ENTRY kind=%s oid=0x%08x "
                              "pos=%s" % (e["kind"], oid,
                                          e["position"]), flush=True)
                time.sleep(2)
            log["steps"].append({"a_watch_new": seen})
            save()
            return seen

        # ---- 1. the Adjuster walk, with A's census raw
        mark = len(a.census)
        q = BridgeQueue(DB)
        _npc_moved = True
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_NEAR)
        row = await_bridge_row(q, row_id, wait_s=30)
        log["steps"].append({"npc_move_row": row})
        save()
        a_watch(60)
        log["steps"].append(
            {"adjuster_window_census": a.census[mark:]})
        save()

        # ---- 2. seat B loads in
        b = None
        for account in SEATS["b"]["accounts"]:
            try:
                b = connect_as(
                    account, SEATS["b"]["public_id"],
                    SEATS["b"]["cdkey_ini"],
                    SEATS["b"]["character"])
                log["b_account"] = account
                break
            except Exception as e:
                log["steps"].append(
                    {"b_connect_fail": {"account": account,
                                        "error": str(e)}})
                save()
                print("B connect as %s failed: %s" % (account, e),
                      flush=True)
                time.sleep(20)
        if b is None:
            log["fatal"] = "seat B never connected"
            save()
            raise ProbeIncomplete("seat B never connected")
        wait_stream(b)
        time.sleep(2)
        log["b_stream"] = b.object_stream_snapshot()
        log["b_roster"] = b.roster_snapshot()
        save()
        new = a_watch(40)
        roster_b = None
        for e in a.roster_snapshot():
            if "legal4" in (e.get("name") or "").lower():
                roster_b = e
        log["a_roster_after_b"] = a.roster_snapshot()
        log["b_roster_entry"] = roster_b
        save()
        print("B roster entry (A view):", roster_b, flush=True)
        print("A new entries after B load-in:", new, flush=True)

        stream_b = None
        for e in new:
            if e["kind"] == "creature":
                stream_b = e
        targets = []
        if roster_b:
            targets.append(("roster", roster_b["object_id"]))
        if stream_b and (not roster_b
                         or stream_b["object_id"]
                         != roster_b["object_id"]):
            targets.append(("stream", stream_b["wire_oid"]))
        elif stream_b:
            targets.append(("stream", stream_b["wire_oid"]))

        # ---- 3. examine B, then B turns, then B speaks;
        # examine again after each perception witness
        for label, oid in targets:
            probe_examine(a, oid, "examine_b_" + label,
                          log["steps"])
            save()
        b._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
        print("B turned", flush=True)
        time.sleep(12)
        a_watch(5)
        for label, oid in targets:
            probe_examine(a, oid, "examine_b_after_turn_" + label,
                          log["steps"])
            save()
        b.shout("PAIR B MARKER")
        time.sleep(6)
        log["a_heard_b"] = [e for e in a.chat_snapshot(50)
                            if e.get("text") == "PAIR B MARKER"]
        save()
        print("A heard B:", bool(log["a_heard_b"]), flush=True)
        for label, oid in targets:
            probe_examine(a, oid, "examine_b_after_shout_" + label,
                          log["steps"])
            save()

        # ---- 4. use sweep on B (roster oid), B as witness
        if roster_b:
            own_b = b.perception_snapshot()["own"]["object_id"]
            results = []
            for bits in (0x40, 0x00, 0x80, 0xC0):
                mk_a = dict(a.kind_counts)
                mk_b = dict(b.kind_counts)
                pos_a0 = entry_pos(a, a.perception_snapshot()
                                   ["own"]["object_id"])
                pos_b0 = entry_pos(b, own_b)
                a.use_object(roster_b["object_id"], bit_byte=bits)
                time.sleep(8)
                results.append({
                    "bits": bits,
                    "a_kinds": kinds_delta(a, mk_a),
                    "b_kinds": kinds_delta(b, mk_b),
                    "a_pos": [pos_a0, entry_pos(
                        a, a.perception_snapshot()
                        ["own"]["object_id"])],
                    "b_pos": [pos_b0, entry_pos(b, own_b)],
                    "a_db": db_pos()})
                print("pair use bits 0x%02x -> A %s B %s apos %s"
                      % (bits, results[-1]["a_kinds"],
                         results[-1]["b_kinds"],
                         results[-1]["a_pos"]), flush=True)
                save()
            log["steps"].append({"use_b_sweep": results})
            save()

        # ---- 5. the Adjuster, if it ever streamed
        adj = [e for e in a.object_stream_snapshot()
               if e["kind"] == "creature"
               and e["object_id"] not in
               {a.perception_snapshot()["own"]["object_id"]}
               and (not roster_b
                    or e["object_id"] != roster_b["object_id"])]
        log["other_creatures"] = adj
        for e in adj:
            probe_examine(a, e["wire_oid"], "examine_other",
                          log["steps"])
            save()

        # ---- 6. cleanup + full census dump
        q = BridgeQueue(DB)
        row_id = q.enqueue("move", actor_tag=NPC_TAG,
                           location=NPC_HOME)
        row = await_bridge_row(q, row_id, wait_s=30)
        _npc_moved = False
        log["steps"].append({"npc_home_row": row})
        log["a_census"] = a.census
        log["b_census"] = b.census
        log["a_census_counts"] = {"%d,%d" % k: v
                                  for k, v in a.kind_counts.items()}
        log["b_census_counts"] = {"%d,%d" % k: v
                                  for k, v in b.kind_counts.items()}
        witnessed = bool(roster_b) and bool(
            log.get("a_heard_b") or stream_b)
        save(complete=witnessed)
        if not witnessed:
            raise ProbeIncomplete(
                "pair: B roster/perception witness missing "
                "(roster_b=%r heard=%r stream_b=%r)"
                % (bool(roster_b), bool(log.get("a_heard_b")),
                   bool(stream_b)))
        b.disconnect()
        a.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def phase_pair2():
    try:
        _npc_moved = _visit_moved = _dm_disconnected = False
        """Third pass, fourth run: the raw-wire examine test.

        pair proved the target (B: same area, perceived,
        stream-delivered) and the binary proves the case
        chain (reader mask, GetGameObject, unconditional
        sender call). What was never watched during an
        examine send is the raw wire itself: every earlier
        census hooked the payload path, which only sees
        submessages the walker dispatches. This run wraps
        recv_plaintext and logs EVERY frame (type, length,
        head hex) while A examines B, with a rest send as
        the same-session dispatcher control and a use send
        as the second control."""
        frames = []
        install_frame_hook(frames)
        log = {"phase": "pair2", "steps": []}

        def save(complete=False):
            write_evidence("/interact_pair2.json", log,
                           complete=complete)

        a = connect()
        time.sleep(3)
        b = connect_as(SEATS["b"]["accounts"][0],
                       SEATS["b"]["public_id"],
                       SEATS["b"]["cdkey_ini"],
                       SEATS["b"]["character"])
        time.sleep(3)
        roster_b = None
        for e in a.roster_snapshot():
            if "legal4" in (e.get("name") or "").lower():
                roster_b = e
        log["b_roster_entry"] = roster_b
        save()
        print("B roster entry:", roster_b, flush=True)
        if roster_b is None:
            log["fatal"] = "B not in A roster"
            save()
            raise ProbeIncomplete("B not in A roster")
        oid = roster_b["object_id"]

        a_id = id(a)

        def window(label, fn, seconds=9):
            f0 = len(frames)
            c0 = len(a.examine_replies)
            fn()
            time.sleep(seconds)
            new_frames = [f for f in frames[f0:]
                          if f["sess"] == a_id
                          and f.get("sess_seq")
                          == getattr(a, "_probe_frame_seq",
                                     None)]
            log["steps"].append({
                "window": label, "frames": new_frames,
                "frame_kinds": {"%d,%d" % k: v
                                for k, v in
                                a.kind_counts.items()},
                "examine_replies": a.examine_replies[c0:]})
            save()
            print("%s: %d frames, replies %s"
                  % (label, len(new_frames),
                     a.examine_replies[c0:]), flush=True)
            return new_frames

        # control: rest (same dispatcher family; the xps-1
        # deployed tree has neither rest() nor its builder -
        # send the length-fielded form inline, exactly as
        # the pass-1 ctrl2 proof did)
        window("rest_control",
               lambda: a._raw_queue.put(
                   build_message(0x06, 0x0D, b"\x00")))
        # examine, roster spelling then wire spelling
        window("examine_roster_form",
               lambda: a.examine(oid))
        window("examine_wire_form",
               lambda: a.examine(oid | 0x80000000))
        # B turns (perception witness), then examine again
        b._raw_queue.put(build_input_turn_on_spot(54.0, 200.0))
        time.sleep(6)
        log["a_stream_after_turn"] = a.object_stream_snapshot()
        save()
        window("examine_after_turn", lambda: a.examine(oid))
        # bare form against the valid target
        bare = b"p\x06\x05" + struct.pack("<I", oid) + b"\x00"
        window("examine_bare_form",
               lambda: a._raw_queue.put(bare))
        # control: use (queues the action; burst expected)
        window("use_control",
               lambda: a.use_object(oid, bit_byte=0x40))
        log["a_census"] = a.census
        log["frames_captured"] = len(frames)
        save(complete=bool(frames))
        if not frames:
            raise ProbeIncomplete(
                "pair2: frame hook captured no frames; "
                "raw-wire witness unproven")
        b.disconnect()
        a.disconnect()
        print("done", flush=True)
    finally:
        _teardown(locals())


def main(argv=None):
    try:
        phase, args = parse_args(
            list(sys.argv[1:] if argv is None else argv))
    except ValueError as e:
        print("INCOMPLETE: %s" % e, flush=True)
        return 2
    dispatch = {
        "examine": phase_examine,
        "use_stone": phase_use_stone,
        "use_candidates": phase_use_candidates,
        "door": phase_door,
        "diag": phase_diag,
        "hunt": phase_hunt,
        "ctrl": phase_ctrl,
        "ctrl2": phase_ctrl2,
        "hunt2": phase_hunt2,
        "visit": phase_visit,
        "dmvisit": phase_dmvisit,
        "dmvisit2": phase_dmvisit2,
        "pair": phase_pair,
        "pair2": phase_pair2,
    }
    try:
        validate_seat_config()
        dispatch[phase](*args)
    except ProbeIncomplete as e:
        print("INCOMPLETE: %s" % e, flush=True)
        return 2
    except Exception as e:
        print("FAIL: %r" % (e,), flush=True)
        return 1
    print("PASS: %s" % phase, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
