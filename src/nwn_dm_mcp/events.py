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
        self.own_names = tuple(self.own_names)
        self.mention_names = tuple(self.mention_names)
        self.always_channels = frozenset(self.always_channels)
        self._own_folded = frozenset(
            n.casefold() for n in self.own_names if n)
        self._mention_folded = tuple(
            n.casefold() for n in self.mention_names if n)

    def is_self_name(self, first, last=None):
        """True when a (first, last) speaker/character name
        pair names this seat."""
        if not first:
            return False
        cands = {first.casefold()}
        if last:
            cands.add(f"{first} {last}".casefold())
        return bool(cands & self._own_folded)

    def mentions_seat(self, text):
        """True when the text names the seat (any configured
        mention name as a case-insensitive substring)."""
        if not text or not self._mention_folded:
            return False
        folded = text.casefold()
        return any(n in folded for n in self._mention_folded)


class EventSink:
    """One seat's event stream: an append-only JSONL file.

    seq continues from the file's current line count when the
    sink opens, so a consumer's `since` stays meaningful
    across server restarts (lines are never rewritten or
    removed by the sink). emit() stamps seq + ts, writes one
    line, flushes, and swallows every error - the hold loop
    must never die because the events file did. With path
    None the sink keeps events in memory only (tests).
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
                    with open(self.path, "rb") as f:
                        last = b""
                        for line in f:
                            self._seq += 1
                            last = line[-1:]
                        self._needs_separator = bool(
                            self._seq and last != b"\n")
            except OSError:
                # Unwritable path: emit() will count drops;
                # construction must not fail the session.
                pass

    def emit(self, event, ts=None):
        """Append one event dict; returns the stamped event,
        or None when the write failed (counted, never raised).
        `ts` lets the caller stamp the frame-parse time
        instead of the emit time."""
        with self._lock:
            stamped = dict(event)
            stamped["seq"] = self._seq + 1
            stamped["ts"] = round(ts if ts is not None
                                  else time.time(), 3)
            # Serialize (and UTF-8 encode, so lone surrogates
            # fail here too) BEFORE consuming seq or touching
            # the mirror: a non-serializable field raises
            # TypeError, which must be counted as a drop, not
            # escape emit() leaving a phantom mirror entry
            # and a seq gap the file never saw (#260). This
            # runs in memory-only mode too, so the mirror
            # stays json.dumps()-able as documented.
            try:
                payload = (json.dumps(stamped) + "\n").encode(
                    "utf-8")
            except (TypeError, ValueError):
                self.dropped += 1
                return None
            if self.path:
                try:
                    with open(self.path, "ab") as f:
                        if self._needs_separator:
                            f.write(b"\n")
                        f.write(payload)
                        f.flush()
                except OSError:
                    self.dropped += 1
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
            self._events.append(stamped)
            self.emitted += 1
            return stamped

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
            return list(self._events)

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
    if config is None:
        return None
    if config.is_self_name(entry.get("speaker_name"),
                           entry.get("speaker_name2")):
        return None
    channel = entry.get("channel")
    text = entry.get("text")
    if channel in config.always_channels:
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
    if pos:
        try:
            ev["position"] = [round(float(v), 2) for v in pos]
        except (TypeError, ValueError):
            pass
    return ev


def join_event(config, entry):
    """The event for one newly-seen roster entry (a PlayModule
    (31, 03) push for a character this seat had not recorded
    before), or None when joins are disabled for the seat."""
    if config is None or not config.emit_joins:
        return None
    return {"seat": config.seat, "kind": "join",
            "character": entry.get("name"),
            "object_id": entry.get("object_id"),
            "class_id": entry.get("class_id"),
            "self": config.is_self_name(
                entry.get("first_name"), entry.get("last_name"))}


def party_event(config, major, minor, body):
    """The event for one incoming party-traffic record, or
    None when party events are disabled for the seat."""
    if config is None or not config.emit_party:
        return None
    return {"seat": config.seat, "kind": "party",
            "major": major, "minor": minor,
            "body": body.hex() if isinstance(body,
                                             (bytes, bytearray))
            else body}


def _split_names(raw):
    if not raw:
        return ()
    return tuple(n.strip() for n in raw.split(",") if n.strip())


def _split_channels(raw, default):
    if not raw:
        return frozenset(default)
    return frozenset(c.strip() for c in raw.split(",")
                     if c.strip())


def config_from_env(prefix, seat_default, dm):
    """Build (SeatEventConfig, EventSink) for one session from
    environment variables, or (None, None) when the seat has
    no events file configured (emission off - the default).

        <prefix>_EVENTS_FILE     JSONL path (the switch)
        <prefix>_SEAT_NAME       identity (default: seat_default)
        <prefix>_OWN_NAMES       comma list, the seat itself
        <prefix>_MENTION_NAMES   comma list, addressing names
        <prefix>_ALWAYS_CHANNELS comma list (default: the DM
                                 or player set above)
        <prefix>_MENTION         "0" disables mention matching

    `dm` selects the default always-channel set: DM-class
    seats treat the DM channels as addressed; player seats
    never receive them at all.
    """
    path = os.environ.get(f"{prefix}_EVENTS_FILE") or None
    if not path:
        return None, None
    seat = os.environ.get(f"{prefix}_SEAT_NAME") or seat_default
    own = _split_names(os.environ.get(f"{prefix}_OWN_NAMES"))
    mentions = _split_names(
        os.environ.get(f"{prefix}_MENTION_NAMES"))
    if not mentions:
        mentions = own
    always = _split_channels(
        os.environ.get(f"{prefix}_ALWAYS_CHANNELS"),
        DM_ALWAYS_CHANNELS if dm else PLAYER_ALWAYS_CHANNELS)
    mention = (os.environ.get(f"{prefix}_MENTION") or "1") \
        not in ("0", "false", "no")
    config = SeatEventConfig(
        seat=seat, own_names=own, mention_names=mentions,
        always_channels=always, mention=mention)
    return config, EventSink(path)
