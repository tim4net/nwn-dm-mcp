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
    for lineno, line in enumerate(lines, 1):
        text = line.strip()
        if not text:
            continue
        try:
            frame = bytes.fromhex(text)
        except ValueError:
            raise ValueError(
                "flood line %d is not valid hex" % lineno)
        if not frame:
            raise ValueError(
                "flood line %d is an empty frame" % lineno)
        frames.append(frame)
    if not frames:
        raise ValueError("flood file is empty: no frames")
    return frames


def chat_tail_lines(entries, seen_seq):
    """Render new chat entries as CHAT lines.

    Returns (lines, new_seen_seq, missed) where missed is
    how many sequence numbers were skipped before the first
    new entry (ring eviction / truncation - a witness gap
    the caller must not report as success). Entries at or
    below seen_seq, and duplicate seqs, print once. A
    malformed entry raises ValueError: a witness that
    cannot order what it heard is incomplete, not clean.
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
    for seq, entry in checked:
        if seq <= seen:
            continue
        if not lines:
            missed = max(0, seq - seen - 1)
        lines.append("CHAT: " + json.dumps(
            {k: (v.hex() if isinstance(v, bytes) else v)
             for k, v in entry.items()}, default=str))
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

        def _handle_data_payload(self, payload):
            snapshot = bytes(payload)
            self.payloads.append(snapshot)
            try:
                for d, maj, mino in \
                        iter_message_kinds(snapshot):
                    self.kinds[(d, maj, mino)] += 1
            except Exception:  # noqa: BLE001 - witness hook
                pass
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


def run_listen(sess, *, hold_s, dump_path, flood, cdkey,
               sleep=time.sleep, monotonic=time.monotonic):
    """Connect, hold, dump, disconnect. Returns 0 only for
    a complete witness; every failure path still dumps the
    recorded payloads and disconnects the seat."""
    if PORT != 5122:
        print("error: spike only (port 5122), refusing "
              "port %r" % (PORT,), file=sys.stderr)
        return 1
    rc = 0
    try:
        print(f"connecting {HOST}:{PORT} as {ACCOUNT} ...",
              flush=True)
        status = sess.connect(
            HOST, PORT, ACCOUNT, PUBLIC_ID, "", cdkey,
            flood, in_world_timeout=30.0,
            character=CHARACTER)
        print("status:", json.dumps(
            _status_subset(status), default=str), flush=True)
        if sess.state != "in-world":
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
    try:
        payloads = getattr(sess, "payloads", [])
        with open(dump_path, "w") as f:
            for payload in payloads:
                f.write(bytes(payload).hex() + "\n")
        print(f"payloads recorded: {len(payloads)} "
              f"-> {dump_path}", flush=True)
    except Exception as exc:  # noqa: BLE001 - CLI edge
        print("error: payload dump failed: %s: %s"
              % (type(exc).__name__, exc), file=sys.stderr)
        rc = 1
    finally:
        try:
            sess.disconnect()
            print("disconnected", flush=True)
        except Exception as exc:  # noqa: BLE001 - CLI edge
            print("error: disconnect failed: %s: %s"
                  % (type(exc).__name__, exc),
                  file=sys.stderr)
            rc = 1
    return rc


def _load_session_factory():
    """Import the protocol stack, preferring the checkout
    this tool lives in over the historical player-bot tree,
    so the witness is parsed by the code under test. The
    fallback keeps a standalone copy on the player-bot
    host working."""
    os.environ.setdefault(
        "HYDROGEN_LIB",
        os.path.expanduser(
            "~/nwn-player-bot/libhydrogen-old.so"))
    here = os.path.dirname(os.path.abspath(__file__))
    local_src = os.path.join(here, "..", "src")
    for candidate in (local_src, os.path.join(REPO, "src")):
        if os.path.isdir(os.path.join(candidate,
                                      "nwn_dm_mcp")):
            sys.path.insert(0, os.path.abspath(candidate))
            break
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
    try:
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
    return run_listen(sess, hold_s=args.hold,
                      dump_path=args.dump, flood=flood,
                      cdkey=cdkey)


if __name__ == "__main__":
    sys.exit(main())
