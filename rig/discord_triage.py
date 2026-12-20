#!/usr/bin/env python3
"""Discord gateway log triage (#370).

Prints events at or after `since` (default 2026-12-07T06:58:00+00:00)
from each bot log under DISCORD_GATEWAY_EVENTS
(default ~/discord-gateway/events), sorted by instant and deduped
by message id. `since` and event timestamps are parsed as
timestamps and compared as instants, never lexicographically.
Malformed lines, schema-invalid events, and duplicates are counted
in a summary line instead of vanishing; an unreadable bot file
makes the exit nonzero so a partial sweep cannot read as a full
one. Untrusted content is stripped of control/escape characters
before printing and truncation is marked.

Usage: python3 rig/discord_triage.py [since-iso-timestamp]
"""
import json
import os
import re
import sys
from datetime import datetime, timezone

NAMES = ["saskia", "glimmer", "tharivol", "eltharion"]
DEFAULT_SINCE = "2026-12-07T06:58:00+00:00"
CONTENT_LIMIT = 500

_ANSI_RE = re.compile(
    r"\x1b(?:\[[0-9;?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)"
    r"|[@-Z\\-_])")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


def parse_timestamp(value, label):
    """Parse an ISO timestamp that must carry a timezone."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(
            "%s must be an ISO timestamp string, got %r"
            % (label, value))
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as e:
        raise ValueError(
            "%s is not a valid ISO timestamp: %r"
            % (label, value)) from e
    if parsed.tzinfo is None:
        raise ValueError(
            "%s must carry a timezone offset: %r" % (label, value))
    return parsed.astimezone(timezone.utc)


def sanitize(text):
    """Neutralize terminal escapes/control chars in untrusted text."""
    text = _ANSI_RE.sub("", text)
    text = text.replace("\r\n", " | ").replace("\n", " | ")
    text = text.replace("\r", " | ").replace("\t", " ")
    return _CONTROL_RE.sub("", text)


def truncate(text, limit=CONTENT_LIMIT):
    if len(text) <= limit:
        return text
    return text[:limit] + "...[truncated %d chars]" % (
        len(text) - limit)


def _valid_event(ev):
    """Return (instant, record) or None for a schema-invalid event."""
    if not isinstance(ev, dict):
        return None
    try:
        instant = parse_timestamp(ev.get("timestamp"), "timestamp")
    except ValueError:
        return None
    author = ev.get("author")
    if not isinstance(author, dict) \
            or not isinstance(author.get("username"), str):
        return None
    content = ev.get("content")
    if not isinstance(content, str):
        return None
    mid = ev.get("id")
    channel = ev.get("channel_id")
    if isinstance(mid, bool) or not isinstance(mid, (str, int)):
        return None
    if isinstance(channel, bool) \
            or not isinstance(channel, (str, int)):
        return None
    return instant, {
        "id": str(mid),
        "channel": sanitize(str(channel)),
        "author": sanitize(author["username"]),
        "content": truncate(sanitize(content)),
    }


def main(argv=None, base_dir=None, names=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) > 1:
        print("REFUSED: unexpected extra argument %r; usage: "
              "discord_triage.py [since-iso-timestamp]" % argv[1],
              file=sys.stderr)
        return 2
    try:
        since = parse_timestamp(
            argv[0] if argv else DEFAULT_SINCE, "since")
    except ValueError as e:
        print("REFUSED:", e, file=sys.stderr)
        return 2
    if base_dir is None:
        base_dir = os.environ.get(
            "DISCORD_GATEWAY_EVENTS",
            os.path.join(os.path.expanduser("~"),
                         "discord-gateway", "events"))
    if not isinstance(base_dir, str) or not base_dir.strip():
        print("REFUSED: DISCORD_GATEWAY_EVENTS must be a "
              "non-empty directory path", file=sys.stderr)
        return 2

    counts = {"skipped_malformed": 0, "skipped_invalid": 0,
              "duplicates": 0, "files_failed": 0}
    seen_ids = set()
    records = []
    for name in (NAMES if names is None else names):
        path = os.path.join(base_dir, "%s.jsonl" % name)
        try:
            with open(path, encoding="utf-8") as f:
                lines = f.readlines()
        except (OSError, UnicodeDecodeError) as e:
            print(name, "ERR", sanitize(str(e)), file=sys.stderr)
            counts["files_failed"] += 1
            continue
        for line in lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                counts["skipped_malformed"] += 1
                continue
            valid = _valid_event(ev)
            if valid is None:
                counts["skipped_invalid"] += 1
                continue
            instant, record = valid
            if instant < since:
                continue
            if record["id"] in seen_ids:
                counts["duplicates"] += 1
                continue
            seen_ids.add(record["id"])
            records.append((instant, record))

    records.sort(key=lambda item: (item[0], item[1]["id"]))
    for instant, record in records:
        print("%s %s ch=%s id=%s :: %s" % (
            instant.isoformat(), record["author"],
            record["channel"], record["id"], record["content"]))
    print("summary: printed=%d skipped_malformed=%d "
          "skipped_invalid=%d duplicates=%d files_failed=%d" % (
              len(records), counts["skipped_malformed"],
              counts["skipped_invalid"], counts["duplicates"],
              counts["files_failed"]))
    return 1 if counts["files_failed"] else 0


if __name__ == "__main__":
    sys.exit(main())
