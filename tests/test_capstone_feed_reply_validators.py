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

Hardened for the #619 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative control
and an AST zero-bare-assert self-check, so the
printed count is identical plain and -O (class 1).
Shape legs carry a correct tool echo and pin the
exact refusal reason per branch, each paired with a
legal control (class 2). The ok field is pinned as
ignored - is_error is the error channel, the quirk
test_capstone_session.py already pins at CLI level -
so ok:false success text, ok:true error text, and
non-bool ok all stay legal here (class 3). The shipped
cap literal, exact-cap and cap+1 totals, and the
recorded read size are pinned (class 4). Feed.call
request shape, timeout, args forwarding, scheme and
allowlist refusals, and every transport wrap branch
are pinned with a recording stub (class 5).
Duplicate keys are legged across fields, nesting,
escaped spellings and same-value pairs (class 6).
Numeric boundaries are paired at 19/20 digits and
both int64 ends, with signed non-finite/underflow
and object-nesting legs (class 7). realpath, an
explicit test registry, raw-type and field-variant
matrices, and stub close/restore assertions close
class 8.

Run: python3 tests/test_capstone_feed_reply_validators.py
     python3 -O tests/test_capstone_feed_reply_validators.py
"""
import ast
import importlib.util
import io
import json
import os
import urllib.error

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
spec = importlib.util.spec_from_file_location(
    "capstone_session",
    os.path.join(ROOT, "tools", "capstone_session.py"))
cap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cap)

CHECKS = [0]
CAP = 16777216  # shipped 16 MiB, pinned literal (#619)


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def legal(raw, tool="player_status"):
    return cap.parse_feed_reply(raw, tool)


def refused(raw, msg, tool="player_status"):
    try:
        cap.parse_feed_reply(raw, tool)
    except SystemExit as e:
        check(str(e) == msg,
              f"{raw[:80]!r}: {e!s} != {msg!r}")
    else:
        raise AssertionError(f"accepted {raw[:80]!r}")


def refused_prefix(raw, prefix, tool="player_status"):
    try:
        cap.parse_feed_reply(raw, tool)
    except SystemExit as e:
        check(str(e).startswith(prefix),
              f"{raw[:80]!r}: {e!s} lacks {prefix!r}")
    else:
        raise AssertionError(f"accepted {raw[:80]!r}")


def malformed(detail):
    return f"REFUSED: malformed feed reply: {detail}"


ECHO = ("REFUSED: feed reply tool %r does not echo "
        "requested tool 'player_status'")
TEXT_MSG = ("REFUSED: feed reply text is not a "
            "surrogate-free string")
ERR_MSG = "REFUSED: feed reply is_error is not a bool"
BASE = (b'{"ok": true, "tool": "player_status",'
        b' "text": "in-world", "is_error": false}')


def test_harness_negative_control():
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    check(CHECKS[0] == before + 1, "check counts failures")
    src = open(os.path.realpath(__file__),
               encoding="utf-8").read()
    tree = ast.parse(src)
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check(bare == [], f"bare asserts remain: {bare!r}")


def test_legal_reply_unchanged():
    check(legal(BASE) == ("in-world", False), "base legal")
    raw = (b'{"ok": false, "tool": "player_status",'
           b' "text": "boom", "is_error": true}')
    check(legal(raw) == ("boom", True), "error legal")
    # Same key in sibling objects is legal.
    raw = (b'{"tool": "player_status",'
           b' "text": "x", "is_error": false,'
           b' "extra": {"text": "y"},'
           b' "a": {"k": 1}, "b": {"k": 2}}')
    check(legal(raw) == ("x", False), "sibling keys legal")
    # Surrogate PAIR decodes to one codepoint: legal.
    raw = (b'{"tool": "player_status",'
           b' "text": "\\ud83d\\udd25", "is_error": false}')
    check(legal(raw) == ("\U0001f525", False), "pair legal")
    # Empty text is a legal (if useless) reply.
    raw = (b'{"tool": "player_status",'
           b' "text": "", "is_error": false}')
    check(legal(raw) == ("", False), "empty text legal")


def test_ok_field_contract():
    # Contract decided and pinned: ok is ignored,
    # is_error is the error channel. seat_feed sends
    # ok == (not is_error) on 200, but
    # test_capstone_session.py pins ok=false with
    # is_error=false as accepted at CLI level, so
    # every ok shape stays legal here and only
    # is_error decides the outcome.
    check(legal(BASE) == ("in-world", False), "ok true legal")
    raw = (b'{"ok": false, "tool": "player_status",'
           b' "text": "all good", "is_error": false}')
    check(legal(raw) == ("all good", False),
          "ok false success legal quirk")
    raw = (b'{"ok": true, "tool": "player_status",'
           b' "text": "FAILED", "is_error": true}')
    check(legal(raw) == ("FAILED", True),
          "ok true error legal quirk")
    for any_ok in (b'"true"', b"1", b"0", b"null", b"[]"):
        raw = (b'{"ok": ' + any_ok
               + b', "tool": "player_status",'
               b' "text": "x", "is_error": false}')
        check(legal(raw) == ("x", False),
              f"ok {any_ok!r} ignored")
    # ok absent stays legal on both outcomes.
    raw = (b'{"tool": "player_status",'
           b' "text": "x", "is_error": false}')
    check(legal(raw) == ("x", False), "ok absent legal")
    raw = (b'{"tool": "player_status",'
           b' "text": "x", "is_error": true}')
    check(legal(raw) == ("x", True), "ok absent err legal")


def test_tool_echo_must_match_request():
    ok = (b'{"ok": true, "tool": "player_perception",'
          b' "text": "seen", "is_error": false}')
    check(legal(ok, "player_perception") == ("seen", False),
          "matching echo legal")
    refused(ok, ECHO % "player_perception")
    refused(b'{"text": "x", "is_error": false}', ECHO % None)
    refused(b'{"tool": null, "text": "x",'
            b' "is_error": false}', ECHO % None)
    refused(b'{"tool": 7, "text": "x",'
            b' "is_error": false}', ECHO % 7)
    refused(b'{"tool": ["player_status"],'
            b' "text": "x", "is_error": false}',
            ECHO % ["player_status"])
    refused(b'{"tool": "Player_Status", "text": "x",'
            b' "is_error": false}', ECHO % "Player_Status")
    refused(b'{"tool": " player_status", "text": "x",'
            b' "is_error": false}', ECHO % " player_status")
    refused(b'{"tool": "player_status ", "text": "x",'
            b' "is_error": false}', ECHO % "player_status ")


def test_shape_refused_exact_branch():
    # Every leg carries a correct tool echo, so the
    # text / is_error branch itself is what refuses.
    check(legal(BASE) == ("in-world", False), "control legal")
    not_obj = "REFUSED: feed reply is not a JSON object"
    refused(b'["text", "x"]', not_obj)
    refused(b'"just a string"', not_obj)
    refused(b"123", not_obj)
    refused(b"null", not_obj)
    refused(b"true", not_obj)
    for bad_text in (b"123", b'["x"]', b"true", b"null",
                     b'{"x": 1}'):
        refused(b'{"tool": "player_status", "text": '
                + bad_text + b', "is_error": false}',
                TEXT_MSG)
    refused(b'{"tool": "player_status",'
            b' "is_error": false}', TEXT_MSG)
    refused(b'{"tool": "player_status",'
            b' "text": "\\ud800boom", "is_error": false}',
            TEXT_MSG)
    refused(b'{"tool": "player_status",'
            b' "text": "boom\\udc00", "is_error": false}',
            TEXT_MSG)
    for bad_err in (b'"false"', b"0", b"1", b"null",
                    b"[]", b'"true"'):
        refused(b'{"tool": "player_status", "text": "x",'
                b' "is_error": ' + bad_err + b"}",
                ERR_MSG)
    refused(b'{"tool": "player_status", "text": "x"}',
            ERR_MSG)


def test_duplicate_keys_refused():
    check(legal(BASE) == ("in-world", False), "control legal")
    dup = "duplicate JSON key: %r"
    refused(b'{"tool": "player_status",'
            b' "text": "FAILED leg", "is_error": true,'
            b' "text": "all good", "is_error": false}',
            malformed(dup % "text"))
    # Same-value duplicate still refuses.
    refused(b'{"tool": "player_status", "text": "x",'
            b' "text": "x", "is_error": false}',
            malformed(dup % "text"))
    # Duplicate of the echo field itself.
    refused(b'{"tool": "player_status",'
            b' "tool": "player_status", "text": "x",'
            b' "is_error": false}',
            malformed(dup % "tool"))
    refused(b'{"tool": "player_status", "text": "x",'
            b' "is_error": false, "is_error": true}',
            malformed(dup % "is_error"))
    # Escaped spelling equal after decoding.
    refused(b'{"tool": "player_status", "text": "x",'
            b' "\\u0074ext": "y", "is_error": false}',
            malformed(dup % "text"))
    # Duplicate inside a nested extra object.
    refused(b'{"tool": "player_status", "text": "x",'
            b' "is_error": false,'
            b' "extra": {"a": 1, "a": 2}}',
            malformed(dup % "a"))


def test_numeric_boundaries():
    def extra(val):
        return (b'{"tool": "player_status", "text": "x",'
                b' "is_error": false, "n": ' + val + b"}")
    # Legal: int64 ends, 19-digit past int64 (the rule
    # is digit count, pinned as shipped), floats, zero
    # mantissa exponent, negative zero.
    for good in (b"9223372036854775807",
                 b"-9223372036854775808",
                 b"9999999999999999999",
                 b"-9999999999999999999",
                 b"1.5", b"-0.0", b"0e999", b"0.0"):
        check(legal(extra(good)) == ("x", False),
              f"legal number {good!r}")
    giant = "JSON integer over 19 digits: %r..."
    refused(extra(b"9" * 20), malformed(giant % ("9" * 20)))
    refused(extra(b"-" + b"9" * 20),
            malformed(giant % ("-" + "9" * 20)))
    refused(extra(b"9" * 100),
            malformed(giant % ("9" * 24)))
    const = "non-finite JSON constant: %r"
    refused(extra(b"NaN"), malformed(const % "NaN"))
    refused(extra(b"Infinity"),
            malformed(const % "Infinity"))
    refused(extra(b"-Infinity"),
            malformed(const % "-Infinity"))
    nonfin = "non-finite JSON number: %r"
    refused(extra(b"1e999"), malformed(nonfin % "1e999"))
    refused(extra(b"-1e999"), malformed(nonfin % "-1e999"))
    under = "JSON number underflows to zero: %r"
    refused(extra(b"1e-999"), malformed(under % "1e-999"))
    refused(extra(b"-1e-999"), malformed(under % "-1e-999"))


def test_nesting_and_malformed():
    check(legal(BASE) == ("in-world", False), "control legal")
    # Legal depth control, array and object forms.
    raw = (b'{"tool": "player_status", "text": "x",'
           b' "is_error": false, "n": '
           + b"[" * 50 + b"1" + b"]" * 50 + b"}")
    check(legal(raw) == ("x", False), "legal array depth")
    raw = (b'{"tool": "player_status", "text": "x",'
           b' "is_error": false, "n": '
           + b'{"a": ' * 50 + b"1" + b"}" * 50 + b"}")
    check(legal(raw) == ("x", False), "legal object depth")
    prefix = ("REFUSED: malformed feed reply: "
              "maximum recursion depth exceeded")
    # 20000 deep: shallower nesting parses fine in
    # CPython and the old 5000 leg only refused at
    # the tool-echo branch, never at recursion.
    raw = (b'{"tool": "player_status", "text": "x",'
           b' "is_error": false, "n": '
           + b"[" * 20000 + b"]" * 20000 + b"}")
    refused_prefix(raw, prefix)
    raw = (b'{"tool": "player_status", "text": "x",'
           b' "is_error": false, "n": '
           + b'{"a": ' * 20000 + b"1" + b"}" * 20000 + b"}")
    refused_prefix(raw, prefix)
    refused(b"not json at all",
            malformed("Expecting value: line 1 "
                      "column 1 (char 0)"))
    refused(b"",
            malformed("Expecting value: line 1 "
                      "column 1 (char 0)"))
    refused(b"{} garbage",
            malformed("Extra data: line 1 "
                      "column 4 (char 3)"))
    refused(b"\xff{}",
            malformed("'utf-8' codec can't decode byte "
                      "0xff in position 0: "
                      "invalid start byte"))


def test_raw_input_types():
    check(legal(BASE.decode()) == ("in-world", False),
          "str input legal")
    check(legal(bytearray(BASE)) == ("in-world", False),
          "bytearray input legal")
    # BOM-prefixed bytes decode via json encoding
    # detection; pinned as shipped behaviour.
    check(legal(b"\xef\xbb\xbf" + BASE)
          == ("in-world", False), "BOM input legal")


class _Resp(io.BytesIO):
    def __init__(self, payload, read_exc=None):
        super().__init__(payload)
        self.read_sizes = []
        self.read_exc = read_exc

    def read(self, size=-1):
        self.read_sizes.append(size)
        if self.read_exc is not None:
            raise self.read_exc
        return super().read(size)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.close()


class _Call:
    """Recording urlopen stub; restores and verifies."""

    def __init__(self, payload=b"", exc=None,
                 read_exc=None):
        self.payload = payload
        self.exc = exc
        self.read_exc = read_exc
        self.requests = []
        self.timeouts = []
        self.resps = []
        self.orig = cap.urllib.request.urlopen

    def __enter__(self):
        def stub(req, timeout=None):
            self.requests.append(req)
            self.timeouts.append(timeout)
            if self.exc is not None:
                raise self.exc
            resp = _Resp(self.payload, self.read_exc)
            self.resps.append(resp)
            return resp
        cap.urllib.request.urlopen = stub
        return self

    def __exit__(self, *a):
        cap.urllib.request.urlopen = self.orig
        check(cap.urllib.request.urlopen is self.orig,
              "urlopen restored")


def call_refused(call, msg, tool="player_status",
                 args=None, base="http://127.0.0.1:1"):
    try:
        cap.Feed(base).call(tool, args)
    except SystemExit as e:
        check(str(e) == msg, f"{e!s} != {msg!r}")
    else:
        raise AssertionError(f"call accepted, want {msg!r}")


def test_feed_call_request_shape():
    payload = (b'{"ok": true, "tool": "player_say",'
               b' "text": "said", "is_error": false}')
    with _Call(payload) as call:
        got = cap.Feed("http://127.0.0.1:1/").call(
            "player_say", {"text": "hi"})
        check(got == ("said", False), "call result")
        check(len(call.requests) == 1, "one request")
        req = call.requests[0]
        check(req.full_url == "http://127.0.0.1:1/call",
              f"url {req.full_url!r}")
        check(req.get_method() == "POST", "POST method")
        check(req.data == json.dumps(
            {"tool": "player_say",
             "args": {"text": "hi"}}).encode(),
            f"body {req.data!r}")
        check(req.get_header("Content-type")
              == "application/json", "content type")
        check(call.timeouts == [180],
              f"timeout {call.timeouts!r}")
        check(call.resps[0].read_sizes == [CAP + 1],
              f"read size {call.resps[0].read_sizes!r}")
        check(call.resps[0].closed, "response closed")
    # args omitted forwards an empty object.
    with _Call(BASE) as call:
        check(cap.Feed("https://127.0.0.1:1").call(
            "player_status") == ("in-world", False),
            "https no-args call")
        check(call.requests[0].data == json.dumps(
            {"tool": "player_status", "args": {}}).encode(),
            "empty args body")


def test_feed_call_refusals_and_wraps():
    # Scheme refusal happens before any request.
    for base, scheme in (("file:///etc/passwd", "file"),
                         ("ftp://127.0.0.1", "ftp"),
                         ("127.0.0.1:1", "")):
        try:
            cap.Feed(base)
        except SystemExit as e:
            check(str(e) == (
                f"REFUSED: --feed scheme {scheme!r} is not "
                "http/https; not a seat feed"),
                f"scheme {base!r}: {e!s}")
        else:
            raise AssertionError(f"scheme accepted {base!r}")
    # Non-allowlisted tool refuses pre-request.
    with _Call(BASE) as call:
        call_refused(
            call,
            "REFUSED: dm_jump is not a player tool; "
            "capstone is unaided by construction",
            tool="dm_jump")
        check(call.requests == [], "allowlist pre-request")
    # Transport failures wrap with exact messages.
    wraps = [
        (urllib.error.URLError("conn refused"),
         "REFUSED: feed call player_status failed: "
         "<urlopen error conn refused>"),
        (TimeoutError("timed out"),
         "REFUSED: feed call player_status failed: "
         "timed out"),
        (ConnectionError("reset by peer"),
         "REFUSED: feed call player_status failed: "
         "reset by peer"),
        (urllib.error.HTTPError(
            "http://127.0.0.1:1/call", 502,
            "Bad Gateway", {}, io.BytesIO(b"{}")),
         "REFUSED: feed call player_status failed: "
         "HTTP Error 502: Bad Gateway"),
    ]
    for exc, msg in wraps:
        with _Call(exc=exc) as call:
            call_refused(call, msg)
            check(len(call.requests) == 1, "wrap requested")
    # A read that raises mid-body wraps the same way.
    with _Call(BASE,
               read_exc=ConnectionError("reset mid-body")
               ) as call:
        call_refused(
            call,
            "REFUSED: feed call player_status failed: "
            "reset mid-body")
        check(call.resps[0].closed, "failed resp closed")
    # Mismatched echo through Feed.call refuses exact.
    payload = (b'{"ok": true, "tool": "player_perception",'
               b' "text": "seen", "is_error": false}')
    with _Call(payload) as call:
        call_refused(call, ECHO % "player_perception")


def test_over_cap_reply_refused_bounded():
    check(cap.MAX_FEED_REPLY_BYTES == CAP,
          "shipped cap literal")
    prefix = b'{"tool": "player_status", "text": "'
    suffix = b'", "is_error": false}'
    pad = CAP - len(prefix) - len(suffix)
    exact = prefix + b"A" * pad + suffix
    check(len(exact) == CAP, "exact-cap fixture length")
    with _Call(exact) as call:
        text, err = cap.Feed("http://127.0.0.1:1").call(
            "player_status")
        check(len(text) == pad and err is False,
              "exact-cap reply witnesses")
        check(call.resps[0].read_sizes == [CAP + 1],
              "exact-cap read size")
        check(call.resps[0].closed, "exact-cap closed")
    over = prefix + b"A" * (pad + 1) + suffix
    check(len(over) == CAP + 1, "cap+1 fixture length")
    with _Call(over) as call:
        call_refused(
            call,
            f"REFUSED: feed reply over {CAP} bytes; not "
            "witnessing a leg off an unbounded reply")
        check(call.resps[0].read_sizes == [CAP + 1],
              "over-cap read size bounded")
        check(call.resps[0].closed, "over-cap closed")


TESTS = [
    test_harness_negative_control,
    test_legal_reply_unchanged,
    test_ok_field_contract,
    test_tool_echo_must_match_request,
    test_shape_refused_exact_branch,
    test_duplicate_keys_refused,
    test_numeric_boundaries,
    test_nesting_and_malformed,
    test_raw_input_types,
    test_feed_call_request_shape,
    test_feed_call_refusals_and_wraps,
    test_over_cap_reply_refused_bounded,
]


def main():
    for fn in TESTS:
        fn()
        print(f"PASS {fn.__name__}")
    print(f"test_capstone_feed_reply_validators: ok "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
