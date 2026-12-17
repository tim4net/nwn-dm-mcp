#!/usr/bin/env python3
"""Capstone feed-reply strictness (#107): Feed.call was
the one peer JSON parse site left plain - unbounded
r.read(), plain json.loads. Duplicate keys witnessed
a failed leg as success ({"text": "FAILED",
"is_error": true, "text": "all good",
"is_error": false} parsed last-wins), a non-object
reply crashed .get, non-str text flowed into the
perception regexes, is_error "false" coerced truthy,
lone-surrogate text crashed downstream prints, and a
wedged/wrong --feed endpoint could stream unbounded
bytes into the witness process. Replies now cap at
16 MiB (dm_remote reply headroom) and parse strict,
refusing loudly instead of witnessing off evidence
no seat produced. Legal seat_feed replies
({"ok", "tool", "text", "is_error"}) are unchanged.

Run: python3 tests/test_capstone_feed_reply_validators.py
"""
import importlib.util
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
spec = importlib.util.spec_from_file_location(
    "capstone_session",
    os.path.join(ROOT, "tools", "capstone_session.py"))
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)


def refused(raw, tool="player_status"):
    try:
        cap.parse_feed_reply(raw, tool)
    except SystemExit as e:
        assert "REFUSED" in str(e), e
        return
    raise AssertionError(f"accepted {raw[:80]!r}")


def test_legal_reply_unchanged():
    raw = (b'{"ok": true, "tool": "player_status",'
           b' "text": "in-world", "is_error": false}')
    assert cap.parse_feed_reply(raw, "player_status") == ("in-world", False)
    raw = (b'{"tool": "player_status",'
           b' "text": "boom", "is_error": true}')
    assert cap.parse_feed_reply(raw, "player_status") == ("boom", True)
    # Same key in sibling objects is legal.
    raw = (b'{"tool": "player_status",'
           b' "text": "x", "is_error": false,'
           b' "extra": {"text": "y"}}')
    assert cap.parse_feed_reply(raw, "player_status") == ("x", False)
    # Surrogate PAIR decodes to one codepoint: legal.
    raw = (b'{"tool": "player_status",'
           b' "text": "\\ud83d\\udd25", "is_error": false}')
    assert cap.parse_feed_reply(raw, "player_status") == ("\U0001f525", False)


def test_tool_echo_must_match_request():
    # seat_feed 200 always echoes the requested tool
    # (tools/seat_feed.py); its 400/502 shapes raise
    # HTTPError in Feed.call before this parse, so a
    # missing/non-str/mismatched echo is a wrong or
    # wedged endpoint - a reply for another tool
    # must not witness this leg (#107).
    ok = (b'{"ok": true, "tool": "player_perception",'
          b' "text": "seen", "is_error": false}')
    assert cap.parse_feed_reply(
        ok, "player_perception") == ("seen", False)
    refused(ok)  # requested player_status
    refused(b'{"text": "x", "is_error": false}')
    refused(b'{"tool": null, "text": "x",'
            b' "is_error": false}')
    refused(b'{"tool": 7, "text": "x",'
            b' "is_error": false}')
    refused(b'{"tool": ["player_status"],'
            b' "text": "x", "is_error": false}')
    # Through Feed.call: mismatched echo refused.
    try:
        _call_with(b'{"ok": true,'
                   b' "tool": "player_perception",'
                   b' "text": "seen", "is_error": false}')
    except SystemExit as e:
        assert "does not echo" in str(e), e
    else:
        raise AssertionError("mismatched tool accepted")


def test_giant_int_extra_field_refused():
    refused(b'{"tool": "player_status", "text": "x",'
            b' "is_error": false, "n": '
            + b"9" * 100 + b"}")
    # int64-width extra int stays legal (ignored).
    raw = (b'{"tool": "player_status", "text": "x",'
           b' "is_error": false,'
           b' "n": 9223372036854775807}')
    assert cap.parse_feed_reply(
        raw, "player_status") == ("x", False)


def test_duplicate_keys_refused():
    refused(b'{"text": "FAILED leg", "is_error": true,'
            b' "text": "all good", "is_error": false}')
    refused(b'{"text": "x", "is_error": false,'
            b' "text": "y"}')


def test_shape_refused():
    refused(b'["text", "x"]')
    refused(b'"just a string"')
    refused(b'{"text": 123, "is_error": false}')
    refused(b'{"text": ["x"], "is_error": false}')
    refused(b'{"is_error": false}')
    refused(b'{"text": "x", "is_error": "false"}')
    refused(b'{"text": "x", "is_error": 0}')
    refused(b'{"text": "x"}')
    refused(b'{"text": "\\ud800boom", "is_error": false}')


def test_nonfinite_and_nesting_refused():
    refused(b'{"text": "x", "is_error": false, "n": NaN}')
    refused(b'{"text": "x", "is_error": false,'
            b' "n": Infinity}')
    refused(b'{"text": "x", "is_error": false,'
            b' "n": 1e999}')
    refused(b'{"text": "x", "is_error": false,'
            b' "n": 1e-999}')
    refused(b'{"text": ' + b"[" * 5000 + b"]" * 5000
            + b', "is_error": false}')
    refused(b'not json at all')


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


def _call_with(payload):
    orig = cap.urllib.request.urlopen
    cap.urllib.request.urlopen = \
        lambda req, timeout=None: _Resp(payload)
    try:
        return cap.Feed("http://127.0.0.1:1").call(
            "player_status")
    finally:
        cap.urllib.request.urlopen = orig


def test_over_cap_reply_refused_bounded():
    big = (b'{"tool": "player_status", "text": "'
           + b"A" * (cap.MAX_FEED_REPLY_BYTES + 1)
           + b'", "is_error": false}')
    try:
        _call_with(big)
    except SystemExit as e:
        assert "over" in str(e), e
    else:
        raise AssertionError("over-cap reply accepted")
    # At-cap legal reply still witnesses.
    pad = cap.MAX_FEED_REPLY_BYTES - 64
    ok = (b'{"tool": "player_status", "text": "'
          + b"A" * pad
          + b'", "is_error": false}')
    assert len(ok) <= cap.MAX_FEED_REPLY_BYTES
    text, err = _call_with(ok)
    assert len(text) == pad and err is False


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            fn()
            print(f"PASS {name}")
    print("all capstone feed-reply tests passed")
