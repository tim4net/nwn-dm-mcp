#!/usr/bin/env python3
"""Read-only chat-witness listen on the NWN spike (5122 only).

Joins as the player bot, holds in-world for --hold seconds
(default HOLD_S) while recording every DATA payload (hex)
and the parsed chat tail, then disconnects. Sends no chat.
Purpose: capture real major-9 frames to verify the chat
parser against wire truth.

Exit code tells the truth about the witness (#270): 0 only
if the seat reached in-world, stayed there for the whole
hold, and the chat tail had no sequence gap. Importing this
module has no side effects; hydrogen/session imports and
the HYDROGEN_LIB default happen inside main().
"""
import argparse
import collections
import json
import math
import os
import sys
import tempfile
import time

HOST = "100.70.128.95"
PORT = 5122
ACCOUNT = "glimmer"
PUBLIC_ID = "EG4JTAPD"
REPO = os.path.expanduser("~/nwn-player-bot/nwn-dm-mcp")
CDKEY_INI = os.path.expanduser("~/nwn-player-bot/cdkey.ini")
FLOOD = os.path.expanduser("~/flood_frames.txt")
CHARACTER = "legalplayer1"
HOLD_S = 60
MAX_HOLD_S = 3600.0
# chat_snapshot merges the 200-entry chat ring and the
# 200-entry bark ring; a limit below 400 can silently
# truncate a busy tail and jump seen_seq past the loss.
SNAPSHOT_LIMIT = 400
POLL_S = 2.0
# Flood caps mirror server.py (#306): the capture is small
# by construction, so an oversized file is a named error,
# not an unbounded read handed to connect (#317).
MAX_FLOOD_FRAMES = 8192
MAX_FLOOD_FRAME_BYTES = 65536
MAX_FLOOD_TOTAL_BYTES = 8 * 1024 * 1024
# Recording caps (#317): a full hold must not grow RAM
# without bound; hitting a cap marks the witness
# incomplete (rc 1) instead of OOM or silent truncation.
MAX_PAYLOAD_COUNT = 200000
MAX_PAYLOAD_TOTAL_BYTES = 256 * 1024 * 1024


def _hold_seconds(text):
    try:
        value = float(text)
    except (TypeError, ValueError):
        raise argparse.ArgumentTypeError(
            "hold must be a number of seconds")
    if not math.isfinite(value) or not 0 < value <= MAX_HOLD_S:
        raise argparse.ArgumentTypeError(
            "hold must be in (0, %g] seconds" % MAX_HOLD_S)
    return value


def parse_args(argv=None):
    ap = argparse.ArgumentParser(
        description="Read-only chat-witness listen on the "
                    "NWN spike (port 5122 only). Sends no "
                    "chat.")
    ap.add_argument("--hold", type=_hold_seconds,
                    default=float(HOLD_S),
                    help="seconds to hold in-world "
                         "(default %(default)g)")
    ap.add_argument("--flood", default=FLOOD,
                    help="flood frames file, one hex frame "
                         "per line (default %(default)s)")
    ap.add_argument("--cdkey-ini", default=CDKEY_INI,
                    help="cdkey.ini path "
                         "(default %(default)s)")
    ap.add_argument("--dump", default=os.path.expanduser(
        "~/nwn-player-bot/chat_listen_payloads.txt"),
        help="payload dump path (default %(default)s)")
    return ap.parse_args(argv)


def parse_flood_frames(lines):
    """Hex lines -> flood frames. Blank lines are skipped;
    anything else malformed, and an empty file, are a clean
    ValueError naming the line, not a downstream surprise."""
    frames = []
    total = 0
    for lineno, line in enumerate(lines, 1):
        text = line.strip()
        if not text:
            continue
        if len(text) > 2 * MAX_FLOOD_FRAME_BYTES:
            raise ValueError(
                "flood line %d is over the %d-byte "
                "per-frame cap" % (lineno,
                                    MAX_FLOOD_FRAME_BYTES))
        try:
            frame = bytes.fromhex(text)
        except ValueError:
            raise ValueError(
                "flood line %d is not valid hex" % lineno)
        if not frame:
            raise ValueError(
                "flood line %d is an empty frame" % lineno)
        if len(frame) > MAX_FLOOD_FRAME_BYTES:
            raise ValueError(
                "flood line %d is over the %d-byte "
                "per-frame cap" % (lineno,
                                    MAX_FLOOD_FRAME_BYTES))
        total += len(frame)
        if total > MAX_FLOOD_TOTAL_BYTES:
            raise ValueError(
                "flood line %d pushes the total over "
                "the %d-byte cap" % (lineno,
                                      MAX_FLOOD_TOTAL_BYTES))
        frames.append(frame)
        if len(frames) > MAX_FLOOD_FRAMES:
            raise ValueError(
                "flood line %d pushes the count over "
                "the %d-frame cap" % (lineno,
                                       MAX_FLOOD_FRAMES))
    if not frames:
        raise ValueError("flood file is empty: no frames")
    return frames


def _render_value(value):
    """Lossless-enough JSON rendering for a CHAT line
    (#317): bytes-like values become hex at any depth,
    non-string dict keys and non-JSON scalars are marked
    explicitly instead of silently becoming strings or
    Python reprs."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).hex()
    if isinstance(value, dict):
        rendered = {}
        for key, item in value.items():
            if isinstance(key, str):
                name = key
            else:
                name = "__nonstring_key__%s:%r" % (
                    type(key).__name__, key)
            rendered[name] = _render_value(item)
        return rendered
    if isinstance(value, (list, tuple)):
        return [_render_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return {"__set__": sorted(
            (_render_value(item) for item in value),
            key=repr)}
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float) and math.isfinite(value):
        return value
    return {"__lossy__": type(value).__name__,
            "repr": repr(value)}


def chat_tail_lines(entries, seen_seq):
    """Render new chat entries as CHAT lines.

    Returns (lines, new_seen_seq, missed) where missed is
    how many sequence numbers were skipped anywhere in
    the tail (ring eviction / truncation - a witness gap
    the caller must not report as success), accumulated
    across every step, not just before the first new
    entry (#317). Entries at or below seen_seq print
    zero times; an identical duplicate seq prints once,
    but a duplicate seq carrying different content raises
    ValueError, as does any malformed entry: a witness
    that cannot order what it heard is incomplete, not
    clean.
    """
    checked = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError(
                "chat entry is not a dict: %r" % (entry,))
        seq = entry.get("seq")
        if isinstance(seq, bool) or not isinstance(seq, int) \
                or seq < 1:
            raise ValueError(
                "chat entry has no valid seq: %r" % (seq,))
        checked.append((seq, entry))
    checked.sort(key=lambda pair: pair[0])
    lines = []
    seen = seen_seq
    missed = 0
    rendered_by_seq = {}
    for seq, entry in checked:
        rendered = _render_value(entry)
        canonical = json.dumps(rendered, sort_keys=True)
        prior = rendered_by_seq.setdefault(seq, canonical)
        if prior != canonical:
            raise ValueError(
                "duplicate chat seq %d with conflicting "
                "content" % seq)
        if seq <= seen:
            continue
        missed += seq - seen - 1
        lines.append("CHAT: " + json.dumps(rendered))
        seen = seq
    return lines, seen, missed


def format_kinds(kinds):
    return {f"{d:02x} {maj} {mino}": c
            for (d, maj, mino), c in sorted(kinds.items())}


def make_recording_player(base_cls, iter_message_kinds):
    """PlayerSession subclass recording every DATA payload.

    The recording hook must never break the session it
    witnesses: payloads are snapshotted as bytes (a mutable
    buffer mutated later cannot corrupt the dump), a
    kind-walk failure is swallowed, and the real handler
    always runs.
    """

    class RecordingPlayer(base_cls):
        def __init__(self):
            super().__init__()
            self.payloads = []
            self.kinds = collections.Counter()
            self.payload_bytes = 0
            self.payload_overflow = False
            self.recording_error = False

        def _handle_data_payload(self, payload):
            # Bytes-like only (#317): bytes(None) would
            # raise before the real handler ran, and
            # bytes(int) would fabricate zero bytes into
            # the dump. Either marks the witness
            # incomplete; the handler always runs.
            if isinstance(payload,
                          (bytes, bytearray, memoryview)):
                snapshot = bytes(payload)
                if len(self.payloads) >= MAX_PAYLOAD_COUNT \
                        or self.payload_bytes + len(snapshot) \
                        > MAX_PAYLOAD_TOTAL_BYTES:
                    self.payload_overflow = True
                else:
                    self.payloads.append(snapshot)
                    self.payload_bytes += len(snapshot)
                try:
                    for d, maj, mino in \
                            iter_message_kinds(snapshot):
                        self.kinds[(d, maj, mino)] += 1
                except Exception:  # noqa: BLE001 - hook
                    pass
            else:
                self.recording_error = True
            super()._handle_data_payload(payload)

    return RecordingPlayer


def _status_subset(status):
    if not isinstance(status, dict):
        raise ValueError(
            "connect returned a non-dict status: %r"
            % (type(status).__name__,))
    return {k: status.get(k) for k in
            ("state", "phase", "server_name", "module",
             "selected_character")}


def _atomic_dump(dump_path, payloads):
    """Write the payload dump via temp file in the same
    directory + fsync + os.replace (#317): a crash or a
    bad payload mid-write leaves any prior witness
    intact instead of truncating it first. Returns the
    number of payloads written (the dump cutoff)."""
    snapshot = list(payloads)
    directory = os.path.dirname(
        os.path.abspath(dump_path))
    fd, tmp_path = tempfile.mkstemp(
        dir=directory, prefix=".chat_listen_dump-",
        suffix=".tmp")
    try:
        with os.fdopen(fd, "w") as f:
            for payload in snapshot:
                if not isinstance(
                        payload,
                        (bytes, bytearray, memoryview)):
                    raise ValueError(
                        "recorded payload is not "
                        "bytes-like: %r"
                        % (type(payload).__name__,))
                f.write(bytes(payload).hex() + "\n")
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, dump_path)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return len(snapshot)


def run_listen(sess, *, hold_s, dump_path, flood, cdkey,
               sleep=time.sleep, monotonic=time.monotonic,
               protected_paths=(), expected_module=None,
               expected_server_name=None):
    """Connect, hold, dump, disconnect. Returns 0 only for
    a complete witness; every failure path after connect
    still dumps the recorded payloads and disconnects the
    seat. Invalid arguments refuse before connecting, so
    a prior dump and the input files stay untouched."""
    if PORT != 5122:
        print("error: spike only (port 5122), refusing "
              "port %r" % (PORT,), file=sys.stderr)
        return 1
    if isinstance(hold_s, bool) \
            or not isinstance(hold_s, (int, float)) \
            or not math.isfinite(hold_s) \
            or not 0 < hold_s <= MAX_HOLD_S:
        print("error: hold_s must be in (0, %g] seconds, "
              "got %r; not connecting"
              % (MAX_HOLD_S, hold_s), file=sys.stderr)
        return 1
    if dump_path:
        dump_real = os.path.realpath(
            os.path.expanduser(str(dump_path)))
        for protected in protected_paths:
            if protected and dump_real == os.path.realpath(
                    os.path.expanduser(str(protected))):
                print("error: dump path %s resolves to "
                      "protected input %s; refusing"
                      % (dump_path, protected),
                      file=sys.stderr)
                return 1
    rc = 0
    try:
        print(f"connecting {HOST}:{PORT} as {ACCOUNT} ...",
              flush=True)
        status = sess.connect(
            HOST, PORT, ACCOUNT, PUBLIC_ID, "", cdkey,
            flood, in_world_timeout=30.0,
            character=CHARACTER)
        subset = _status_subset(status)
        print("status:", json.dumps(
            subset, default=str), flush=True)
        # Witness identity (#317): in-world as the wrong
        # character, or a status state disagreeing with
        # the session state, witnesses a different seat
        # than the one named - fail, do not hold.
        identity_errors = []
        selected = subset.get("selected_character")
        if selected is not None and selected != CHARACTER:
            identity_errors.append(
                "selected_character %r != %r"
                % (selected, CHARACTER))
        if subset.get("state") is not None \
                and subset.get("state") != sess.state:
            identity_errors.append(
                "status state %r != session state %r"
                % (subset.get("state"), sess.state))
        if expected_module is not None \
                and subset.get("module") != expected_module:
            identity_errors.append(
                "module %r != expected %r"
                % (subset.get("module"), expected_module))
        if expected_server_name is not None \
                and subset.get("server_name") \
                != expected_server_name:
            identity_errors.append(
                "server_name %r != expected %r"
                % (subset.get("server_name"),
                   expected_server_name))
        if identity_errors:
            print("error: witness identity unverified: %s; "
                  "witness incomplete"
                  % "; ".join(identity_errors),
                  file=sys.stderr)
            rc = 1
        elif sess.state != "in-world":
            print("error: never reached in-world "
                  "(state %s); witness incomplete"
                  % sess.state, file=sys.stderr)
            rc = 1
        else:
            deadline = monotonic() + hold_s
            seen_seq = 0
            while monotonic() < deadline:
                sleep(max(0.0, min(
                    POLL_S, deadline - monotonic())))
                tail = sess.chat_snapshot(
                    limit=SNAPSHOT_LIMIT, since_seq=seen_seq)
                lines, seen_seq, missed = chat_tail_lines(
                    tail, seen_seq)
                for line in lines:
                    print(line, flush=True)
                if missed:
                    print("CHAT GAP: %d entries missed "
                          "before seq %d; witness "
                          "incomplete" % (missed, seen_seq),
                          file=sys.stderr, flush=True)
                    rc = 1
                if sess.state != "in-world":
                    print("error: state left in-world: %s; "
                          "witness incomplete" % sess.state,
                          file=sys.stderr, flush=True)
                    rc = 1
                    break
        try:
            print("final status:",
                  json.dumps(sess.status(), default=str),
                  flush=True)
            print("message kinds seen:",
                  format_kinds(getattr(sess, "kinds", {})),
                  flush=True)
        except Exception as exc:  # noqa: BLE001 - CLI edge
            print("error: final status failed: %s: %s"
                  % (type(exc).__name__, exc),
                  file=sys.stderr)
            rc = 1
    except Exception as exc:  # noqa: BLE001 - CLI edge
        print("error: %s: %s" % (type(exc).__name__, exc),
              file=sys.stderr)
        rc = 1
    if getattr(sess, "payload_overflow", False):
        print("error: payload recording cap hit; witness "
              "incomplete", file=sys.stderr)
        rc = 1
    if getattr(sess, "recording_error", False):
        print("error: non-bytes payload reached the "
              "recording hook; witness incomplete",
              file=sys.stderr)
        rc = 1
    dumped = None
    try:
        payloads = getattr(sess, "payloads", [])
        dumped = _atomic_dump(dump_path, payloads)
        print(f"payloads recorded: {dumped} "
              f"-> {dump_path} (dump cutoff: payloads "
              f"recorded after this point are excluded)",
              flush=True)
    except Exception as exc:  # noqa: BLE001 - CLI edge
        print("error: payload dump failed: %s: %s"
              % (type(exc).__name__, exc), file=sys.stderr)
        rc = 1
    finally:
        try:
            sess.disconnect()
            print("disconnected", flush=True)
            late = len(getattr(sess, "payloads", []))
            if dumped is not None and late > dumped:
                print("note: %d payload(s) recorded after "
                      "the dump cutoff were excluded"
                      % (late - dumped), flush=True)
        except Exception as exc:  # noqa: BLE001 - CLI edge
            print("error: disconnect failed: %s: %s"
                  % (type(exc).__name__, exc),
                  file=sys.stderr)
            rc = 1
    return rc


def _select_src_tree(local_src, repo_src):
    """Pick the protocol src tree and say which one ran
    (#317): silently falling back to the stale player-bot
    tree would let old code parse the witness while the
    output claims nothing. Returns (path, is_fallback);
    path is None when neither tree exists."""
    for candidate, fallback in ((local_src, False),
                                (repo_src, True)):
        if os.path.isdir(os.path.join(candidate,
                                      "nwn_dm_mcp")):
            chosen = os.path.abspath(candidate)
            if fallback:
                print("warning: local src tree missing; "
                      "fallback to player-bot tree %s - "
                      "witness parsed by that code, not "
                      "this checkout" % chosen,
                      file=sys.stderr, flush=True)
            else:
                print("src tree: %s" % chosen, flush=True)
            return chosen, fallback
    print("warning: no local or player-bot src tree "
          "found; importing nwn_dm_mcp from sys.path",
          file=sys.stderr, flush=True)
    return None, False


def _load_session_factory():
    """Import the protocol stack, preferring the checkout
    this tool lives in over the historical player-bot tree,
    so the witness is parsed by the code under test. The
    fallback keeps a standalone copy on the player-bot
    host working, but is announced, never silent."""
    if "HYDROGEN_LIB" not in os.environ:
        os.environ["HYDROGEN_LIB"] = os.path.expanduser(
            "~/nwn-player-bot/libhydrogen-old.so")
        print("warning: HYDROGEN_LIB unset; defaulting "
              "to %s" % os.environ["HYDROGEN_LIB"],
              file=sys.stderr, flush=True)
    else:
        print("HYDROGEN_LIB: %s" % os.environ["HYDROGEN_LIB"],
              flush=True)
    here = os.path.dirname(os.path.abspath(__file__))
    local_src = os.path.join(here, "..", "src")
    chosen, _fallback = _select_src_tree(
        local_src, os.path.join(REPO, "src"))
    if chosen is not None:
        sys.path.insert(0, chosen)
    from nwn_dm_mcp import hydrogen
    from nwn_dm_mcp.protocol import load_cdkey_token
    from nwn_dm_mcp.session import (
        PlayerSession, iter_message_kinds)
    hydrogen.load()
    recording = make_recording_player(
        PlayerSession, iter_message_kinds)
    return recording, load_cdkey_token


def main(argv=None, *, session_factory=None, load_cdkey=None,
         hydrogen_load=None):
    args = parse_args(argv)
    # An injected hydrogen_load cannot be honored when
    # the real loader must run (it loads hydrogen
    # itself); refuse loudly instead of dropping it
    # silently (#317).
    if hydrogen_load is not None and (
            session_factory is None or load_cdkey is None):
        print("error: hydrogen_load cannot be combined "
              "with real session loading; inject both "
              "session_factory and load_cdkey or neither",
              file=sys.stderr)
        return 1
    try:
        # Bound the read itself: hex text for a capped
        # flood is at most 2 chars per decoded byte
        # plus one newline per frame.
        size = os.path.getsize(args.flood)
        if size > 2 * MAX_FLOOD_TOTAL_BYTES \
                + MAX_FLOOD_FRAMES:
            raise ValueError(
                "flood file is %d bytes, over the cap"
                % size)
        with open(args.flood) as f:
            flood = parse_flood_frames(f)
    except (OSError, ValueError) as exc:
        print("error: flood frames: %s" % exc,
              file=sys.stderr)
        return 1
    try:
        if session_factory is None or load_cdkey is None:
            factory, loader = _load_session_factory()
            if session_factory is None:
                session_factory = factory
            if load_cdkey is None:
                load_cdkey = loader
        elif hydrogen_load is not None:
            hydrogen_load()
        cdkey = load_cdkey(args.cdkey_ini)
        sess = session_factory()
    except Exception as exc:  # noqa: BLE001 - CLI edge
        print("error: setup failed: %s: %s"
              % (type(exc).__name__, exc), file=sys.stderr)
        return 1
    return run_listen(
        sess, hold_s=args.hold, dump_path=args.dump,
        flood=flood, cdkey=cdkey,
        protected_paths=(args.flood, args.cdkey_ini,
                         os.path.abspath(__file__)))


if __name__ == "__main__":
    sys.exit(main())
