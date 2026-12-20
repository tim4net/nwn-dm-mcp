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
# from EOF looking for stamped seqs - construction must not
# read a whole long-lived (or corrupt newline-free) file
# into memory (#296). The window is read in one bounded
# pass (#362: the old backwards chunk prepend copied the
# growing buffer per chunk, quadratic on a corrupt tail).
_SEQ_SCAN_CAP_BYTES = 4 * 1024 * 1024

# A stamped seq above this is not a stamp (#362): absurd
# values (near 2^63, hand-edited or foreign) used to be
# accepted and propagated to every consumer cursor. The
# bound is the largest integer JSON consumers in other
# languages represent exactly.
MAX_SEQ = 2 ** 53 - 1

# One emitted JSONL line is capped (#362): chat text was
# unbounded, so one event could write an unbounded line a
# feed consumer then had to swallow whole. Oversize
# top-level string fields truncate with a marker instead
# of dropping the wake.
MAX_EVENT_PAYLOAD_BYTES = 64 * 1024
MAX_CHAT_TEXT_CHARS = 4096
MAX_NAME_CHARS = 256

# ts sanity (#362): negative and far-future stamps are
# counted drops, not cursor poison. Frame-parse times are
# wall-clock now; a week of clock skew is generous.
_MAX_TS_FUTURE_SKEW_S = 7 * 86400


def _valid_int(value, lo, hi):
    return isinstance(value, int) \
        and not isinstance(value, bool) \
        and lo <= value <= hi


@dataclass(frozen=True)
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
    _own_folded: frozenset = field(
        default=frozenset(), init=False, repr=False,
        compare=False)
    _mention_folded: tuple = field(
        default=(), init=False, repr=False, compare=False)

    def __post_init__(self):
        # Frozen (#362): the folded caches below are derived
        # state; a mutable config let own_names/mention_names
        # assignment desync them silently while the other
        # fields took effect immediately - half-live config.
        # Reconfigure by constructing a new config (the
        # server layer already does, per connect).
        # A bare string is a sequence of one-letter names:
        # own_names="Hero" used to char-split silently, so
        # mention matching fired on any chat containing one
        # of those letters and always_channels="tell" became
        # a frozenset of letters no channel ever equals
        # (#296). Refuse loudly; config_from_env splits its
        # comma lists before constructing.
        if not isinstance(self.seat, str) \
                or not self.seat.strip():
            raise ValueError(
                f"seat must be a non-blank str, got "
                f"{self.seat!r}")
        object.__setattr__(self, "seat", self.seat.strip())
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
            object.__setattr__(self, name, items)
        # Names normalize here, on every construction path
        # (#362): padded own/mention names used to never
        # match, and blank members were dead weight that
        # read as configured. Blank refuses loudly.
        for name in ("own_names", "mention_names"):
            cleaned = []
            for item in getattr(self, name):
                stripped = item.strip()
                if not stripped:
                    raise ValueError(
                        f"{name} members must be non-blank, "
                        f"got {item!r}")
                if stripped not in cleaned:
                    cleaned.append(stripped)
            object.__setattr__(self, name, tuple(cleaned))
        # Channels validate + canonicalize here too (#362):
        # #296 fixed typo deafening only on the env path, so
        # direct construction with "Tell" or a typo still
        # built a seat that never hears addressed chat. An
        # explicitly empty set stays allowed - the connect
        # layer uses it as an explicit clear, not a typo.
        channels = set()
        for item in self.always_channels:
            canonical = _KNOWN_CHANNELS_FOLDED.get(
                item.strip().casefold())
            if canonical is None:
                raise ValueError(
                    f"unknown channel {item!r}; known "
                    f"channels: {sorted(KNOWN_CHANNELS)}")
            channels.add(canonical)
        object.__setattr__(
            self, "always_channels", frozenset(channels))
        for name in ("mention", "emit_joins", "emit_party"):
            if not isinstance(getattr(self, name), bool):
                raise TypeError(
                    f"{name} must be bool, got "
                    f"{getattr(self, name)!r}")
        object.__setattr__(self, "_own_folded", frozenset(
            n.casefold() for n in self.own_names))
        object.__setattr__(self, "_mention_folded", tuple(
            n.casefold() for n in self.mention_names))

    def is_self_name(self, first, last=None, speaker_id=None,
                     own_object_id=None):
        """True when a (first, last) speaker/character name
        pair names this seat, or - where the caller supplies
        both - the speaker oid is the seat own oid (#362: a
        nameless echo from our own oid is still our echo).
        The last name alone can be the self name. Non-str /
        non-int input is a no-match, never a raise into the
        recorder (#296)."""
        if _valid_int(speaker_id, 0, 0xFFFFFFFF) \
                and _valid_int(own_object_id, 0, 0xFFFFFFFF) \
                and speaker_id == own_object_id:
            return True
        cands = set()
        first_s = first.strip() if isinstance(first, str) \
            else ""
        last_s = last.strip() if isinstance(last, str) else ""
        if first_s:
            cands.add(first_s.casefold())
        if last_s:
            cands.add(last_s.casefold())
        if first_s and last_s:
            cands.add(f"{first_s} {last_s}".casefold())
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
        # Path spelling is validated by name (#362): a
        # non-str path used to raise TypeError out of
        # expanduser (escaping the construction contract),
        # a bytes path made stats() non-JSON-serializable,
        # and a whitespace-only path created a file named
        # spaces. None is memory-only; anything else must
        # be a non-blank str. The path is absolutized here
        # so a later cwd change cannot move the stream.
        if path is not None:
            if not isinstance(path, str):
                raise TypeError(
                    f"events path must be str or None, got "
                    f"{path!r}")
            if not path.strip():
                raise ValueError(
                    f"events path must be non-blank, got "
                    f"{path!r}")
        self.path = os.path.abspath(os.path.expanduser(path)) \
            if path else None
        self._lock = threading.Lock()
        self._seq = 0
        self.emitted = 0
        self.dropped = 0
        self.evicted = 0
        self.fsync_failures = 0
        self.partial_writes = 0
        self.seq_out_of_order = 0
        # Misconfiguration (existing directory, unwritable
        # parent) is named in stats (#362) instead of
        # looking exactly like write failure at emit time.
        self.path_error = None
        # Memory mode / test mirror, bounded to the recent
        # tail; seq/emitted still count every event.
        self._events = deque(maxlen=MAX_MEMORY_EVENTS)
        # True when the file does not end with a newline:
        # the next emit must isolate that partial tail line
        # with a separator instead of fusing onto it (#258).
        self._needs_separator = False
        if self.path:
            try:
                if os.path.isdir(self.path):
                    raise IsADirectoryError(
                        f"events path is a directory: "
                        f"{self.path}")
                os.makedirs(os.path.dirname(self.path) or ".",
                            exist_ok=True)
                if os.path.exists(self.path):
                    self._seq, self._needs_separator = \
                        self._recover_seq()
            except OSError as e:
                # Unwritable path: emit() will count drops;
                # construction must not fail the session.
                # The cause is named in stats (#362).
                self.path_error = f"{type(e).__name__}: {e}"

    def _recover_seq(self):
        """(recovered seq, tail unterminated?) from one
        bounded read of the file tail (#296, #362). The
        MAXIMUM stamped seq in the window wins, not the
        last: an out-of-order tail (two interleaved sinks,
        a restored older file) used to recover backwards
        and reuse seqs a consumer cursor already passed.
        Out-of-order stamps are counted in stats. Blank,
        garbage, separator, and partial lines neither
        inflate nor reset the sequence. No stamp in the
        scanned tail reads as seq 0."""
        with open(self.path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            if size == 0:
                return 0, False
            window = min(size, _SEQ_SCAN_CAP_BYTES)
            f.seek(size - window)
            buf = f.read(window)
        unterminated = not buf.endswith(b"\n")
        lines = buf.split(b"\n")
        if window < size:
            # lines[0] is a fragment of a line that starts
            # before the scanned window; never trust it.
            lines = lines[1:]
        best = 0
        prev = None
        for line in lines:
            seq = self._stamped_seq(line)
            if seq is None:
                continue
            if prev is not None and seq < prev:
                self.seq_out_of_order += 1
            prev = seq
            if seq > best:
                best = seq
        return best, unterminated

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
        # A stamp is an event line (#362): a foreign JSON
        # object that merely carries a seq key must not
        # hijack the sequence, and absurd seqs are refused.
        if not isinstance(obj.get("kind"), str):
            return None
        seq = obj.get("seq")
        if not _valid_int(seq, 0, MAX_SEQ):
            return None
        return seq

    @staticmethod
    def _check_str_keys(obj):
        """Refuse non-str dict keys anywhere in the event
        (#362): json silently stringifies int keys and drops
        tuple keys, so the file would not carry what the
        caller sent. Iterative walk, depth-bounded by the
        serializer guard that follows."""
        stack = [obj]
        seen = 0
        while stack:
            cur = stack.pop()
            seen += 1
            if seen > 100000:
                raise ValueError("event too deeply nested")
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if not isinstance(k, str):
                        raise TypeError(
                            f"event keys must be str, got {k!r}")
                    stack.append(v)
            elif isinstance(cur, (list, tuple)):
                stack.extend(cur)

    @staticmethod
    def _serialize_capped(stamped):
        """JSONL payload bytes, capped at
        MAX_EVENT_PAYLOAD_BYTES (#362). Oversize top-level
        string fields truncate longest-first with a
        _truncated marker on the event (mutated in place so
        mirror and return carry the same verdict); an event
        that still cannot fit is a ValueError counted drop.
        Serialize + UTF-8 encode here so lone surrogates and
        non-finite floats fail before seq is consumed."""
        payload = (json.dumps(stamped, allow_nan=False)
                   + "\n").encode("utf-8")
        while len(payload) > MAX_EVENT_PAYLOAD_BYTES:
            strs = [(len(v), k) for k, v in stamped.items()
                    if isinstance(v, str) and v]
            if not strs:
                raise ValueError("event payload over cap")
            _, key = max(strs)
            excess = len(payload) - MAX_EVENT_PAYLOAD_BYTES
            keep = max(0, len(stamped[key]) - excess - 64)
            if keep >= len(stamped[key]):
                keep = len(stamped[key]) // 2
            stamped[key] = stamped[key][:keep]
            stamped["_truncated"] = True
            payload = (json.dumps(stamped, allow_nan=False)
                       + "\n").encode("utf-8")
        return payload

    def emit(self, event, ts=None):
        """Append one event dict; returns the stamped event,
        or None when not delivered (counted, never raised).
        `ts` lets the caller stamp the frame-parse time
        instead of the emit time.

        One delivered verdict, mirrored in file, mirror, and
        stats (#362): a full write whose fsync fails IS
        delivered (emitted, mirrored, returned) with the
        durability loss counted separately; a partial write
        is NOT delivered (dropped, not mirrored) but its seq
        is consumed so it is never reused over the partial
        line. The lock is held across write+fsync on
        purpose: seq order must equal file order, and a
        second lock would let mirror order diverge from
        both. A slow disk stalls readers behind one fsync;
        that is the documented price of the ordering."""
        with self._lock:
            # Every input is validated inside the guard: a
            # non-dict event, a non-numeric / non-finite /
            # out-of-range ts, caller seq/ts keys (refused,
            # not silently overwritten - #362), non-str keys,
            # a deeply nested event (RecursionError), and
            # non-finite float fields (allow_nan=False -
            # bare NaN/Infinity tokens are refused by strict
            # JSON parsers) are all counted drops, never
            # raises into the hold loop (#296).
            try:
                if not isinstance(event, dict):
                    raise TypeError("event is not a dict")
                if "seq" in event or "ts" in event:
                    raise ValueError(
                        "event must not carry seq/ts; the "
                        "sink stamps both")
                self._check_str_keys(event)
                raw_ts = time.time() if ts is None else ts
                if isinstance(raw_ts, bool) or not isinstance(
                        raw_ts, (int, float)):
                    raise TypeError("ts is not numeric")
                if not 0 <= raw_ts <= time.time() \
                        + _MAX_TS_FUTURE_SKEW_S:
                    raise ValueError("ts out of range")
                stamp_ts = round(float(raw_ts), 3)
                if not math.isfinite(stamp_ts):
                    raise ValueError("ts is not finite")
                if self._seq >= MAX_SEQ:
                    raise ValueError("seq space exhausted")
                stamped = dict(event)
                stamped["seq"] = self._seq + 1
                stamped["ts"] = stamp_ts
                # Serialize BEFORE consuming seq or touching
                # the mirror: a non-serializable field must
                # be counted as a drop, not escape emit()
                # leaving a phantom mirror entry and a seq
                # gap the file never saw (#260). This runs
                # in memory-only mode too, so the mirror
                # stays json.dumps()-able as documented.
                payload = self._serialize_capped(stamped)
            except (TypeError, ValueError, OverflowError,
                    RecursionError):
                self.dropped += 1
                return None
            if self.path:
                data = (b"\n" if self._needs_separator
                        else b"") + payload
                written = 0
                opened = False
                try:
                    with open(self.path, "ab") as f:
                        opened = True
                        # Write-all loop with byte accounting
                        # (#362): f.write return values were
                        # ignored, so a short write read as
                        # success.
                        view = memoryview(data)
                        while written < len(data):
                            n = f.write(view[written:])
                            if not n:
                                raise OSError(
                                    "short write to events "
                                    "file")
                            written += n
                        f.flush()
                        try:
                            # The stream is the durable
                            # record a consumer cursor trusts
                            # across restarts; flush alone
                            # loses the tail (and reuses its
                            # seqs) on an OS crash (#296).
                            os.fsync(f.fileno())
                        except OSError:
                            # Payload is in the file; only
                            # durability failed. Delivered
                            # verdict stands, loss counted.
                            self.fsync_failures += 1
                except OSError:
                    self.dropped += 1
                    if opened:
                        # The file was open for append, so a
                        # partial stamped line may be in it
                        # (buffered writes make exact byte
                        # accounting impossible on failure):
                        # consume the seq so it is never
                        # reused while a consumer may have
                        # seen the partial tail (#362). A gap
                        # is recoverable; reuse is not.
                        self.partial_writes += 1
                        self._seq += 1
                    # A partial write may have left an
                    # unterminated tail; re-check so the next
                    # success isolates it instead of fusing.
                    self._needs_separator = \
                        self._tail_unterminated()
                    return None
                self._needs_separator = False
                self.path_error = None
            self._seq += 1
            if len(self._events) == MAX_MEMORY_EVENTS:
                # The append below evicts the oldest mirror
                # entry; count it so the roll is observable
                # instead of silent (#107).
                self.evicted += 1
            # Mirror and caller each get their own (shallow)
            # copy: mutating a returned or snapshot event
            # must not rewrite the sink history (#296).
            # Nested values stay shared with the caller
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
                    "fsync_failures": self.fsync_failures,
                    "partial_writes": self.partial_writes,
                    "seq_out_of_order": self.seq_out_of_order,
                    "path_error": self.path_error,
                    "mirrored": len(self._events),
                    "mirror_cap": MAX_MEMORY_EVENTS,
                    "last_seq": self._seq}


def _capped_name(value):
    """(name-or-None, truncated?) with the name length
    bounded (#362); non-str reads as None."""
    if not isinstance(value, str):
        return None, False
    if len(value) > MAX_NAME_CHARS:
        return value[:MAX_NAME_CHARS], True
    return value, False


def qualify_chat(config, entry, own_object_id=None):
    """Decide whether one parsed chat entry (the dict the
    session recorder stores: channel, minor, speaker_id,
    speaker_name, speaker_name2, text, position?, unparsed?)
    is an event for this seat. Returns the event dict (the
    sink stamps seq/ts/seat) or None. own_object_id, where
    the caller knows it, suppresses the seat own echo even
    when the speaker name did not parse (#362).

    Rules, in order:
    - the seat own speech (its shout echo) never qualifies;
    - a channel in always_channels qualifies on arrival,
      even when the body did not parse (a tell that reached
      the seat IS news, parseable or not);
    - otherwise, with mention enabled, any channel whose
      text names the seat qualifies.
    """
    if not isinstance(config, SeatEventConfig) \
            or not isinstance(entry, dict):
        return None
    # Malformed recorder fields are a no-match, never a
    # raise into the recorder (#296, #362). None speaker/
    # text is legitimate (server tell, unparsed body); a
    # present value of the wrong type or range refuses
    # HERE, where the cause is nameable, instead of riding
    # into the event and dying as a sink-side drop.
    for key in ("speaker_name", "speaker_name2", "text"):
        value = entry.get(key)
        if value is not None and not isinstance(value, str):
            return None
    channel = entry.get("channel")
    if not isinstance(channel, str) or not channel:
        return None
    minor = entry.get("minor")
    if minor is not None and not _valid_int(minor, 0, 255):
        return None
    speaker_id = entry.get("speaker_id")
    if speaker_id is not None and not _valid_int(
            speaker_id, 0, 0xFFFFFFFF):
        return None
    if config.is_self_name(entry.get("speaker_name"),
                           entry.get("speaker_name2"),
                           speaker_id=speaker_id,
                           own_object_id=own_object_id):
        return None
    text = entry.get("text")
    if channel in config.always_channels:
        reason = "addressed"
    elif config.mention and config.mentions_seat(text):
        reason = "mention"
    else:
        return None
    speaker, speaker_trunc = _capped_name(
        entry.get("speaker_name"))
    ev = {"seat": config.seat, "kind": "chat",
          "channel": channel, "minor": minor,
          "speaker": speaker,
          "speaker_id": speaker_id,
          "text": text, "reason": reason}
    if speaker_trunc:
        ev["speaker_truncated"] = True
    if text is not None and len(text) > MAX_CHAT_TEXT_CHARS:
        ev["text"] = text[:MAX_CHAT_TEXT_CHARS]
        ev["text_truncated"] = True
        ev["text_len"] = len(text)
    if entry.get("unparsed") is True:
        ev["unparsed"] = True
    pos = entry.get("position")
    if isinstance(pos, (tuple, list)) and len(pos) == 3:
        # Exactly 3 finite numbers (#296, #362): partial
        # coordinates and silent truncation both misstate
        # where the speaker stood, inf/nan passed rounding
        # into invalid JSONL, and a huge-int coordinate
        # raised OverflowError out of float() into the
        # recorder. Bad position drops the field, not the
        # wake.
        coords = []
        for v in pos:
            if isinstance(v, bool) or not isinstance(
                    v, (int, float)):
                coords = None
                break
            try:
                fv = float(v)
            except OverflowError:
                coords = None
                break
            if not math.isfinite(fv):
                coords = None
                break
            coords.append(round(fv, 2))
        if coords:
            ev["position"] = coords
    return ev


def join_event(config, entry, own_object_id=None):
    """The event for one newly-seen roster entry (a PlayModule
    (31, 03) push for a character this seat had not recorded
    before), or None when joins are disabled for the seat.
    Field contracts match qualify_chat (#362): a present
    object_id/class_id of the wrong type or range refuses
    here instead of dying as a sink-side drop."""
    if not isinstance(config, SeatEventConfig) \
            or not config.emit_joins \
            or not isinstance(entry, dict):
        return None
    object_id = entry.get("object_id")
    if object_id is not None and not _valid_int(
            object_id, 0, 0xFFFFFFFF):
        return None
    class_id = entry.get("class_id")
    if class_id is not None and not _valid_int(
            class_id, 0, 255):
        return None
    name, name_trunc = _capped_name(entry.get("name"))
    ev = {"seat": config.seat, "kind": "join",
          "character": name,
          "object_id": object_id,
          "class_id": class_id,
          # Fall back to the joined name: an entry carrying
          # only `name` used to report self=False for the
          # seat own join (#296). Oid self-check where the
          # caller supplies it (#362).
          "self": config.is_self_name(
              entry.get("first_name"),
              entry.get("last_name"),
              speaker_id=object_id,
              own_object_id=own_object_id)
          or config.is_self_name(entry.get("name"))}
    if name_trunc:
        ev["character_truncated"] = True
    return ev


def party_event(config, major, minor, body):
    """The event for one incoming party-traffic record, or
    None when party events are disabled for the seat.
    major/minor are wire bytes, validated here (#362)."""
    if not isinstance(config, SeatEventConfig) \
            or not config.emit_party:
        return None
    if not _valid_int(major, 0, 255) \
            or not _valid_int(minor, 0, 255):
        return None
    if not isinstance(body, (bytes, bytearray, memoryview)):
        # A non-bytes body used to pass through raw and die
        # as a counted serialization drop at emit (the party
        # event silently lost); refuse it here instead
        # (#296). Bytes-like bodies coerce via bytes().
        return None
    # Slice before copy (#362): bytes(body) materialized the
    # whole oversize body before the cap that exists to
    # bound it. A memoryview slice copies only the cap.
    view = memoryview(body)
    body_len = len(view)
    ev = {"seat": config.seat, "kind": "party",
          "major": major, "minor": minor,
          "body": view[:MAX_PARTY_BODY_BYTES].tobytes().hex()}
    if body_len > MAX_PARTY_BODY_BYTES:
        ev["body_truncated"] = True
        ev["body_len"] = body_len
    return ev


def _split_names(raw):
    if raw is None:
        return ()
    if not isinstance(raw, str):
        raise TypeError(
            f"names list must be str, got {raw!r}")
    return tuple(n.strip() for n in raw.split(",") if n.strip())


def _split_channels(raw, default):
    if raw is not None and not isinstance(raw, str):
        raise TypeError(
            f"channels list must be str, got {raw!r}")
    if not raw or not raw.strip().strip(",").strip():
        # Whitespace-only AND commas-only are unset, not an
        # explicit empty set (#306, #362): both used to
        # replace the defaults with the empty frozenset and
        # deafen the seat. An explicit clear lives on the
        # connect-argument path, not in env spelling.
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
    _check_env_args(prefix, seat_default, dm)
    raw_path = os.environ.get(f"{prefix}_EVENTS_FILE")
    # Whitespace-only is unset; any other spelling is the
    # path verbatim (#362: stripping mangled a real filename
    # with leading/trailing spaces). EventSink absolutizes.
    if raw_path is None or not raw_path.strip():
        return None, None
    return (config_fields_from_env(prefix, seat_default, dm),
            EventSink(raw_path))


def _check_env_args(prefix, seat_default, dm):
    """prefix/seat_default/dm are programmer inputs; refuse
    wrong types by name instead of letting any truthy dm
    select DM channels (#362)."""
    if not isinstance(prefix, str) or not prefix.strip():
        raise TypeError(
            f"env prefix must be a non-blank str, got "
            f"{prefix!r}")
    if not isinstance(seat_default, str) \
            or not seat_default.strip():
        raise TypeError(
            f"seat_default must be a non-blank str, got "
            f"{seat_default!r}")
    if not isinstance(dm, bool):
        raise TypeError(f"dm must be bool, got {dm!r}")


def parse_always_channels(raw, dm):
    """Parse an always_channels comma list (connect arg)
    against the known channel set; unknown names refuse
    with ValueError, exactly as the env spelling does.
    Commas-only/blank spelling is unset (defaults), never
    a deafening empty set (#362); the connect layer owns
    explicit-clear spelling before calling this."""
    if not isinstance(dm, bool):
        raise TypeError(f"dm must be bool, got {dm!r}")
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
    _check_env_args(prefix, seat_default, dm)
    seat = (os.environ.get(f"{prefix}_SEAT_NAME")
            or "").strip() or seat_default
    own = _split_names(os.environ.get(f"{prefix}_OWN_NAMES"))
    mentions = _split_names(
        os.environ.get(f"{prefix}_MENTION_NAMES"))
    if not mentions:
        # Blank/commas-only MENTION_NAMES is unset, not an
        # explicit empty set (#362): a templating accident
        # that blanks the variable used to deafen mention
        # matching instead of falling back to own names,
        # unlike every other whitespace-is-unset spelling.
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
