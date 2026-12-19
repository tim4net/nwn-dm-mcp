"""Per-seat event emission: frame-time events for wake hooks.

A protocol seat parses the world's traffic on its hold thread
- chat, roster pushes, party messages - and until now the
only way to notice any of it was to poll the session (a tool
call) or to tail the server's log a minute behind. This module
is the fast lane: the session layer hands every parsed item to
a qualification function THE MOMENT it is recorded, and the
qualifying ones are appended to the seat's event stream - a
JSONL file the seat's feed server (tools/seat_feed.py) serves
over a localhost long-poll, in the shape the fleet's Discord
gateway feeds already use. A watcher on the agent's side
long-polls (or short-polls) that feed and wakes within
seconds of the frame, not a minute later.

The split is deliberate:

- SeatEventConfig says WHICH items qualify for one seat:
  the channels that always count as addressed to the seat
  (a tell is delivered only to its target; the DM channels
  reach DM-class seats only), the names that count as the
  seat being addressed in ambient channels (talk / shout /
  party / ...), and whether roster joins and party traffic
  qualify. A player seat clones the whole mechanism with
  only config changes - its own name, its own channels.
- EventSink is the stream itself: a thread-safe JSONL
  appender that stamps each event with a sequence number
  (continuing across process restarts, so a feed consumer's
  `since` survives) and a frame-time timestamp, and never
  raises - a broken events file must not kill the hold loop
  that keeps the seat in the world.
- qualify_chat() is pure: parsed chat entry in, event dict
  or None out. The session layer supplies the entries from
  its recorders; tests drive the function directly.

Event shapes (one JSON object per line):

  chat:  {"seq", "ts", "seat", "kind": "chat", "channel",
          "minor", "speaker", "speaker_id", "text",
          "position"?}     - ts is the frame-parse time
  join:  {"seq", "ts", "seat", "kind": "join", "character",
          "object_id", "class_id", "self"}
  party: {"seq", "ts", "seat", "kind": "party", "major",
          "minor", "body"} (body is hex; party semantics
          live in the recorder, PLAYER.md Party)

There is no "leave" event: the wire has no leave message
(a departed character simply stops being refreshed in the
roster and ghosts through the server's reap window -
PLAYER.md, Perception), so the stream does not invent one.
"""
import json
import math
import os
import threading
import time
from collections import deque
from dataclasses import dataclass, field

# In-memory mirror bound: the JSONL file is the durable
# stream, so the mirror only needs the recent tail (tests
# and diagnostics). Unbounded, a long-lived seat retained
# every event it ever emitted - a second, ever-growing
# copy of the file in RAM (#107).
MAX_MEMORY_EVENTS = 1000

# Channels that reach only their addressee(s) by construction.
# A tell is delivered to its target alone; a server tell is
# aimed at one session; the DM channels are scoped to
# DM-class sessions (a player seat never receives them, and
# a DM seat receiving one is being spoken to as the DM).
DM_ALWAYS_CHANNELS = frozenset((
    "tell", "server tell",
    "DM talk", "DM whisper", "DM silent shout",
))
PLAYER_ALWAYS_CHANNELS = frozenset(("tell", "server tell"))

# Every channel name the recorder can stamp on a chat entry
# (protocol.CHAT_CHANNELS values plus the quickchat bark
# channel session.py synthesizes). Env-configured
# always_channels are validated against this set: a typo or
# a capitalization that never equals the recorder channel
# used to replace the default set silently and deafen the
# seat to addressed tells (#296).
KNOWN_CHANNELS = frozenset((
    "talk", "shout", "whisper", "tell", "server tell",
    "party", "silent shout", "DM talk", "DM whisper",
    "DM silent shout", "quickchat",
))
_KNOWN_CHANNELS_FOLDED = {c.casefold(): c for c in KNOWN_CHANNELS}

# Party bodies are hex-encoded into one event line; cap the
# raw body so one record cannot write an unbounded line
# (#296). Truncation is marked on the event, never silent.
MAX_PARTY_BODY_BYTES = 4096

# Startup seq recovery tail-reads at most this many bytes
# backwards from EOF looking for the last stamped seq, in
# bounded chunks - construction must not read a whole
# long-lived (or corrupt newline-free) file into memory
# (#296).
_SEQ_SCAN_CAP_BYTES = 4 * 1024 * 1024
_SEQ_SCAN_CHUNK_BYTES = 64 * 1024


@dataclass
class SeatEventConfig:
    """What qualifies as an event for one seat.

    seat:          identity string stamped on every event
                   (e.g. "saskia-dm", "tharivol-player").
    own_names:     names that ARE this seat (its character's
                   name forms). Used to tag the seat's own
                   roster join and to suppress its own chat
                   echo (a seat hears its shout back; its own
                   speech is not news to its agent).
    mention_names: names that count as the seat being
                   addressed in an ambient channel. Keep them
                   distinctive - matching is a case-insensitive
                   substring test on the chat text.
    always_channels: channels that qualify on arrival alone.
    mention:       when True, a chat entry on any other
                   channel whose text names the seat also
                   qualifies.
    emit_joins:    roster pushes for previously unseen
                   characters qualify as join events.
    emit_party:    incoming party traffic (major 14 and
                   party-chat records) qualifies.
    """

    seat: str
    own_names: tuple = ()
    mention_names: tuple = ()
    always_channels: frozenset = PLAYER_ALWAYS_CHANNELS
    mention: bool = True
    emit_joins: bool = True
    emit_party: bool = True

    def __post_init__(self):
        # A bare string is a sequence of one-letter names:
        # own_names="Hero" used to char-split silently, so
        # mention matching fired on any chat containing one
        # of those letters and always_channels="tell" became
        # a frozenset of letters no channel ever equals
        # (#296). Refuse loudly; config_from_env splits its
        # comma lists before constructing.
        if not isinstance(self.seat, str) or not self.seat:
            raise ValueError(
                f"seat must be a non-empty str, got "
                f"{self.seat!r}")
        for name in ("own_names", "mention_names",
                     "always_channels"):
            value = getattr(self, name)
            if isinstance(value, (str, bytes)):
                raise TypeError(
                    f"{name} must be a sequence of names, not "
                    f"a bare {type(value).__name__}: "
                    f"{value!r}")
            try:
                items = tuple(value)
            except TypeError:
                raise TypeError(
                    f"{name} must be a sequence of names, got "
                    f"{value!r}") from None
            for item in items:
                if not isinstance(item, str):
                    raise TypeError(
                        f"{name} members must be str, got "
                        f"{item!r}")
            setattr(self, name, items)
        self.always_channels = frozenset(self.always_channels)
        for name in ("mention", "emit_joins", "emit_party"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(
                    f"{name} must be bool, got "
                    f"{getattr(self, name)!r}")
        self._own_folded = frozenset(
            n.casefold() for n in self.own_names if n)
        self._mention_folded = tuple(
            n.casefold() for n in self.mention_names if n)

    def is_self_name(self, first, last=None):
        """True when a (first, last) speaker/character name
        pair names this seat. Non-str input is a no-match,
        never a raise into the recorder (#296)."""
        if not isinstance(first, str) or not first:
            return False
        cands = {first.casefold()}
        if isinstance(last, str) and last:
            cands.add(f"{first} {last}".casefold())
        return bool(cands & self._own_folded)

    def mentions_seat(self, text):
        """True when the text names the seat (any configured
        mention name as a case-insensitive substring).
        Non-str input is a no-match (#296)."""
        if not isinstance(text, str) or not text \
                or not self._mention_folded:
            return False
        folded = text.casefold()
        return any(n in folded for n in self._mention_folded)


class EventSink:
    """One seat's event stream: an append-only JSONL file.

    seq continues from the last stamped seq found in the
    file's tail when the sink opens (bounded tail scan,
    #296 - not the physical line count, which blank,
    garbage, separator, and partial lines inflated into
    gaps), so a consumer's `since` stays meaningful across
    server restarts (lines are never rewritten or removed
    by the sink). One sink per path: two sinks pointed at
    the same file each recover independently and can
    interleave duplicate seqs, and an externally
    truncated/rotated file can reuse seqs a consumer cursor
    already passed - rotation is operator-side and must
    move the consumer cursor with it. emit() stamps
    seq + ts, writes one line, flushes and fsyncs, and
    swallows every error - the hold loop must never die
    because the events file did. With path None the sink
    keeps events in memory only (tests).
    The in-memory mirror is bounded (MAX_MEMORY_EVENTS,
    recent tail); the file keeps the full stream. Mirror
    evictions are counted separately (`evicted` in stats):
    eviction is not a drop - a file-backed sink loses
    nothing when the mirror rolls - so it must not inflate
    `dropped`, which counts failed emits only (a write
    failure, or an event that cannot be serialized - #260:
    serialization is attempted before seq is consumed or
    the mirror is touched, so a failed emit leaves seq,
    mirror, and file mutually consistent and no seq is
    reused after a restart). A file whose last line is
    unterminated (writer died mid-write) gets a leading
    separator newline on the next successful emit, so the
    new event is never fused onto the partial line (#258).
    """

    def __init__(self, path=None):
        self.path = os.path.expanduser(path) if path else None
        self._lock = threading.Lock()
        self._seq = 0
        self.emitted = 0
        self.dropped = 0
        self.evicted = 0
        # Memory mode / test mirror, bounded to the recent
        # tail; seq/emitted still count every event.
        self._events = deque(maxlen=MAX_MEMORY_EVENTS)
        # True when the file does not end with a newline:
        # the next emit must isolate that partial tail line
        # with a separator instead of fusing onto it (#258).
        self._needs_separator = False
        if self.path:
            try:
                os.makedirs(os.path.dirname(self.path) or ".",
                            exist_ok=True)
                if os.path.exists(self.path):
                    self._seq, self._needs_separator = \
                        self._recover_seq()
            except OSError:
                # Unwritable path: emit() will count drops;
                # construction must not fail the session.
                pass

    def _recover_seq(self):
        """(last stamped seq, tail unterminated?) from a
        bounded backwards scan of the file tail (#296).
        The last parseable line carrying an int seq stamp
        wins; blank, garbage, separator, and partial lines
        neither inflate nor reset the sequence. No stamp in
        the scanned tail reads as seq 0."""
        with open(self.path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size == 0:
                return 0, False
            f.seek(size - 1)
            unterminated = f.read(1) != b"\n"
            remaining = min(size, _SEQ_SCAN_CAP_BYTES)
            buf = b""
            while remaining > 0:
                step = min(_SEQ_SCAN_CHUNK_BYTES, remaining)
                remaining -= step
                f.seek(size - (min(size, _SEQ_SCAN_CAP_BYTES)
                               - remaining))
                buf = f.read(step) + buf
                lines = buf.split(b"\n")
                # lines[0] may be a fragment of a line that
                # starts before the scanned window; only
                # trust it once the window reaches BOF.
                complete = lines if remaining == 0 \
                    and size <= _SEQ_SCAN_CAP_BYTES \
                    else lines[1:]
                for line in reversed(complete):
                    seq = self._stamped_seq(line)
                    if seq is not None:
                        return seq, unterminated
            return 0, unterminated

    @staticmethod
    def _stamped_seq(line):
        line = line.strip()
        if not line:
            return None
        try:
            obj = json.loads(line)
        except (ValueError, RecursionError):
            return None
        if not isinstance(obj, dict):
            return None
        seq = obj.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) \
                or seq < 0:
            return None
        return seq

    def emit(self, event, ts=None):
        """Append one event dict; returns the stamped event,
        or None when the write failed (counted, never raised).
        `ts` lets the caller stamp the frame-parse time
        instead of the emit time."""
        with self._lock:
            # Every input is validated inside the guard: a
            # non-dict event, a non-numeric / non-finite ts,
            # a deeply nested event (RecursionError), and
            # non-finite float fields (allow_nan=False -
            # bare NaN/Infinity tokens are refused by strict
            # JSON parsers) are all counted drops, never
            # raises into the hold loop (#296).
            try:
                if not isinstance(event, dict):
                    raise TypeError("event is not a dict")
                raw_ts = time.time() if ts is None else ts
                if isinstance(raw_ts, bool) or not isinstance(
                        raw_ts, (int, float)):
                    raise TypeError("ts is not numeric")
                stamp_ts = round(float(raw_ts), 3)
                if not math.isfinite(stamp_ts):
                    raise ValueError("ts is not finite")
                stamped = dict(event)
                stamped["seq"] = self._seq + 1
                stamped["ts"] = stamp_ts
                # Serialize (and UTF-8 encode, so lone
                # surrogates fail here too) BEFORE consuming
                # seq or touching the mirror: a
                # non-serializable field must be counted as
                # a drop, not escape emit() leaving a
                # phantom mirror entry and a seq gap the
                # file never saw (#260). This runs in
                # memory-only mode too, so the mirror stays
                # json.dumps()-able as documented.
                payload = (json.dumps(stamped, allow_nan=False)
                           + "\n").encode("utf-8")
            except (TypeError, ValueError, OverflowError,
                    RecursionError):
                self.dropped += 1
                return None
            if self.path:
                wrote = False
                try:
                    with open(self.path, "ab") as f:
                        if self._needs_separator:
                            f.write(b"\n")
                        f.write(payload)
                        f.flush()
                        wrote = True
                        # The stream is the durable record a
                        # consumer cursor trusts across
                        # restarts; flush alone loses the
                        # tail (and reuses its seqs) on an
                        # OS crash (#296).
                        os.fsync(f.fileno())
                except OSError:
                    self.dropped += 1
                    if wrote:
                        # Payload reached the file but
                        # durability failed: consume the seq
                        # so it is never reused in-process;
                        # restart recovery reads the stamp.
                        self._seq += 1
                    # A partial write may have left an
                    # unterminated tail; re-check so the next
                    # success isolates it instead of fusing.
                    self._needs_separator = \
                        self._tail_unterminated()
                    return None
                self._needs_separator = False
            self._seq += 1
            if len(self._events) == MAX_MEMORY_EVENTS:
                # The append below evicts the oldest mirror
                # entry; count it so the roll is observable
                # instead of silent (#107).
                self.evicted += 1
            # Mirror and caller each get their own (shallow)
            # copy: mutating a returned or snapshot event
            # must not rewrite the sink's history (#296).
            # Nested values stay shared with the caller's
            # original event.
            self._events.append(dict(stamped))
            self.emitted += 1
            return dict(stamped)

    def _tail_unterminated(self):
        """True when the events file exists, is non-empty,
        and does not end with a newline. Best-effort: any
        OSError reads as False (the next emit will surface
        the real failure as a counted drop)."""
        try:
            with open(self.path, "rb") as f:
                f.seek(0, os.SEEK_END)
                if f.tell() == 0:
                    return False
                f.seek(-1, os.SEEK_END)
                return f.read(1) != b"\n"
        except OSError:
            return False

    @property
    def events(self):
        """Snapshot of the in-memory mirror as a plain list
        (oldest first). A list, not the live deque: callers
        can json.dumps() it for diagnostics, iterate it
        while the hold thread emits, and mutate their copy
        without touching the sink."""
        with self._lock:
            return [dict(e) for e in self._events]

    def stats(self):
        with self._lock:
            return {"file": self.path, "emitted": self.emitted,
                    "dropped": self.dropped,
                    "evicted": self.evicted,
                    "mirrored": len(self._events),
                    "mirror_cap": MAX_MEMORY_EVENTS,
                    "last_seq": self._seq}


def qualify_chat(config, entry):
    """Decide whether one parsed chat entry (the dict the
    session recorder stores: channel, minor, speaker_id,
    speaker_name, speaker_name2, text, position?, unparsed?)
    is an event for this seat. Returns the event dict (the
    sink stamps seq/ts/seat) or None.

    Rules, in order:
    - the seat's own speech (its shout echo) never qualifies;
    - a channel in always_channels qualifies on arrival,
      even when the body did not parse (a tell that reached
      the seat IS news, parseable or not);
    - otherwise, with mention enabled, any channel whose
      text names the seat qualifies.
    """
    if config is None or not isinstance(entry, dict):
        return None
    # Malformed recorder fields are a no-match, never a
    # raise into the recorder (#296). None speaker/text is
    # legitimate (server tell, unparsed body); a present
    # non-str value is not.
    for key in ("speaker_name", "speaker_name2", "text"):
        value = entry.get(key)
        if value is not None and not isinstance(value, str):
            return None
    if config.is_self_name(entry.get("speaker_name"),
                           entry.get("speaker_name2")):
        return None
    channel = entry.get("channel")
    text = entry.get("text")
    if isinstance(channel, str) \
            and channel in config.always_channels:
        reason = "addressed"
    elif config.mention and config.mentions_seat(text):
        reason = "mention"
    else:
        return None
    ev = {"seat": config.seat, "kind": "chat",
          "channel": channel, "minor": entry.get("minor"),
          "speaker": entry.get("speaker_name"),
          "speaker_id": entry.get("speaker_id"),
          "text": text, "reason": reason}
    if entry.get("unparsed"):
        ev["unparsed"] = True
    pos = entry.get("position")
    if isinstance(pos, (tuple, list)) and pos:
        # Capped to 3 finite numbers (#296): a dict used to
        # iterate its keys, a long list wrote an unbounded
        # line, and inf/nan coordinates passed rounding
        # through into invalid JSONL.
        coords = []
        for v in pos[:3]:
            if isinstance(v, bool) or not isinstance(
                    v, (int, float)) \
                    or not math.isfinite(float(v)):
                coords = None
                break
            coords.append(round(float(v), 2))
        if coords:
            ev["position"] = coords
    return ev


def join_event(config, entry):
    """The event for one newly-seen roster entry (a PlayModule
    (31, 03) push for a character this seat had not recorded
    before), or None when joins are disabled for the seat."""
    if config is None or not config.emit_joins \
            or not isinstance(entry, dict):
        return None
    name = entry.get("name")
    return {"seat": config.seat, "kind": "join",
            "character": name if isinstance(name, str) else None,
            "object_id": entry.get("object_id"),
            "class_id": entry.get("class_id"),
            # Fall back to the joined name: an entry carrying
            # only `name` used to report self=False for the
            # seat's own join (#296).
            "self": config.is_self_name(
                entry.get("first_name"),
                entry.get("last_name"))
            or config.is_self_name(name)}


def party_event(config, major, minor, body):
    """The event for one incoming party-traffic record, or
    None when party events are disabled for the seat."""
    if config is None or not config.emit_party:
        return None
    if not isinstance(body, (bytes, bytearray, memoryview)):
        # A non-bytes body used to pass through raw and die
        # as a counted serialization drop at emit (the party
        # event silently lost); refuse it here instead
        # (#296). Bytes-like bodies coerce via bytes().
        return None
    raw = bytes(body)
    ev = {"seat": config.seat, "kind": "party",
          "major": major, "minor": minor,
          "body": raw[:MAX_PARTY_BODY_BYTES].hex()}
    if len(raw) > MAX_PARTY_BODY_BYTES:
        ev["body_truncated"] = True
        ev["body_len"] = len(raw)
    return ev


def _split_names(raw):
    if not raw:
        return ()
    return tuple(n.strip() for n in raw.split(",") if n.strip())


def _split_channels(raw, default):
    if not raw or not raw.strip():
        # Whitespace-only is unset, not an explicit empty
        # set: it used to replace the defaults with the
        # empty frozenset and deafen the seat (#306).
        return frozenset(default)
    channels = set()
    for part in raw.split(","):
        name = part.strip()
        if not name:
            continue
        canonical = _KNOWN_CHANNELS_FOLDED.get(name.casefold())
        if canonical is None:
            # Never silently replace the default set with a
            # name that can never equal a recorder channel:
            # the seat just goes deaf (#296). Capitalization
            # normalizes; anything unknown refuses loudly.
            raise ValueError(
                f"unknown channel {name!r}; known channels: "
                f"{sorted(KNOWN_CHANNELS)}")
        channels.add(canonical)
    return frozenset(channels)


def _env_bool(prefix, suffix, default=True):
    raw = os.environ.get(f"{prefix}_{suffix}")
    if raw is None or not raw.strip():
        return default
    value = raw.strip().casefold()
    if value in ("1", "true", "yes", "on"):
        return True
    if value in ("0", "false", "no", "off"):
        return False
    raise ValueError(
        f"{prefix}_{suffix} must be a boolean "
        f"(1/0/true/false/yes/no/on/off), got {raw!r}")


def config_from_env(prefix, seat_default, dm):
    """Build (SeatEventConfig, EventSink) for one session from
    environment variables, or (None, None) when the seat has
    no events file configured (emission off - the default).

        <prefix>_EVENTS_FILE     JSONL path (the switch)
        <prefix>_SEAT_NAME       identity (default: seat_default)
        <prefix>_OWN_NAMES       comma list, the seat itself
        <prefix>_MENTION_NAMES   comma list, addressing names
        <prefix>_ALWAYS_CHANNELS comma list (default: the DM
                                 or player set above);
                                 validated against the known
                                 channel set, capitalization
                                 normalized, unknown refused
        <prefix>_MENTION         boolean; false disables
                                 mention matching
        <prefix>_EMIT_JOINS      boolean; false disables join
                                 events
        <prefix>_EMIT_PARTY      boolean; false disables party
                                 events

    `dm` selects the default always-channel set: DM-class
    seats treat the DM channels as addressed; player seats
    never receive them at all.
    """
    path = (os.environ.get(f"{prefix}_EVENTS_FILE")
            or "").strip() or None
    if not path:
        return None, None
    return (config_fields_from_env(prefix, seat_default, dm),
            EventSink(path))


def parse_always_channels(raw, dm):
    """Parse an always_channels comma list (connect arg)
    against the known channel set; unknown names refuse
    with ValueError, exactly as the env spelling does."""
    return _split_channels(
        raw, DM_ALWAYS_CHANNELS if dm
        else PLAYER_ALWAYS_CHANNELS)


def config_fields_from_env(prefix, seat_default, dm):
    """Build the SeatEventConfig fields from environment
    alone - no sink, and no <prefix>_EVENTS_FILE gate.

    The server layer resolves the events-file path itself
    (arg > env) and overlays connect arguments on these
    fields; gating the fields on the env file existing
    made env always_channels/mention silently vanish
    when the file came from an argument, and building
    the env sink just to read the fields scanned (and
    makedirs-ed) a file that was then thrown away (#306).
    Whitespace-only env values are unset, never values.
    """
    seat = (os.environ.get(f"{prefix}_SEAT_NAME")
            or "").strip() or seat_default
    own = _split_names(os.environ.get(f"{prefix}_OWN_NAMES"))
    mentions = _split_names(
        os.environ.get(f"{prefix}_MENTION_NAMES"))
    if not mentions and f"{prefix}_MENTION_NAMES" \
            not in os.environ:
        mentions = own
    always = _split_channels(
        os.environ.get(f"{prefix}_ALWAYS_CHANNELS"),
        DM_ALWAYS_CHANNELS if dm else PLAYER_ALWAYS_CHANNELS)
    return SeatEventConfig(
        seat=seat, own_names=own, mention_names=mentions,
        always_channels=always,
        mention=_env_bool(prefix, "MENTION"),
        emit_joins=_env_bool(prefix, "EMIT_JOINS"),
        emit_party=_env_bool(prefix, "EMIT_PARTY"))
