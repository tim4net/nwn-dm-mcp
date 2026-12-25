#!/usr/bin/env python3
"""MCP transport residual validators (#351), audit-
hardened (#701).

Every verdict goes through counted check()/check_eq()
helpers raising AssertionError, so the verdict survives
python3 -O (the old file had 12 bare asserts and printed
PASS unconditionally). An AST self-check pins zero bare
asserts, a negative control proves check() can fail, the
runner has an exact test-count floor, and the final line
pins the exact check count, identical plain and -O.

Exact pins: a notification (no id member) never
dispatches and never answers, whatever its method,
params shape, or arguments, across two stubbed verbs
plus tools/list; explicit-null-id and notification-name-
with-id replies pinned as full envelopes, including
surrogate-echo sanitization in method-not-found and
unknown-tool errors; the malformed-id matrix (list,
dict, bool, NaN, +/-inf, lone-surrogate string, bytes)
crossed with notification and request methods, silent
drop versus exact -32600 envelope, zero dispatch;
non-object messages exact -32600; initialize full result
dict (protocolVersion, capabilities, serverInfo tied to
server.__version__), good set pinned equal to
KNOWN_PROTOCOL_VERSIONS, bad-version and params-shape
matrices negotiating down, repeat initialize identical;
_text full envelope both is_error ways, non-str coercion,
lone-surrogate sanitization (str and non-str repr),
valid astral passthrough, strict UTF-8 encodability;
startup spelling with stderr pins per branch and env
save/restore verified: NWN_MCP_PORT env spelling matrix,
range branch distinct from spelling branch, leading-zero
acceptance, --http-port range and flag-without---http
refusals, bind flag and NWN_MCP_BIND env spelling,
malformed env ignored on the stdio path; token unset /
empty / whitespace-only exact stderr and return 2;
duplicate Authorization over a live socket (zero, two in
every order, wrong scheme, empty presented, lower-case
scheme accepted, exact token accepted) and the
serialization guard answering -32603 with the id
preserved when a handler returns an unserializable
result; notification over HTTP is 202 with empty body.

Residuals pinned as-is, not endorsed: --http-port goes
through argparse type=int, so "+8765", "8_765" and
whitespace-padded spellings the env path refuses are
accepted via the flag; a token with surrounding spaces
but non-blank content (" abc ") starts the server and
is the literal bearer, spaces included; an internal-
whitespace bind address passes the spelling check and
would fail later at bind time; env port "00080" is
accepted as port 80.

Run: python3 tests/test_transport_351_residual.py
"""
import ast
import contextlib
import io
import json
import os
import socket
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server  # noqa: E402

CHECKS = [0]
EXPECTED_CHECKS = 279
EXPECTED_TESTS = 9
TOKEN = "test-token-351"
SURR = chr(0xD800)
REPL = chr(0xFFFD)


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            "%s: got %r want %r" % (label, got, want))


def err_env(msg_id, code, message):
    return {"jsonrpc": "2.0", "id": msg_id,
            "error": {"code": code, "message": message}}


def ok_env(msg_id, result):
    return {"jsonrpc": "2.0", "id": msg_id,
            "result": result}


@contextlib.contextmanager
def env_vars(**kw):
    saved = {k: os.environ.get(k) for k in kw}
    try:
        for k, v in kw.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


@contextlib.contextmanager
def stub_handlers():
    calls = []
    names = ("player_respawn", "dm_status")
    saved = {n: server._TOOL_MAP[n]["handler"]
             for n in names}
    for n in names:
        def make(name):
            return lambda a: calls.append((name, a)) or {
                "content": [{"type": "text", "text": name}],
                "isError": False}
        server._TOOL_MAP[n]["handler"] = make(n)
    try:
        yield calls
    finally:
        for n in names:
            server._TOOL_MAP[n]["handler"] = saved[n]
    check_eq(
        {n: server._TOOL_MAP[n]["handler"] for n in names},
        saved, "handlers restored exact")


def test_self_check():
    with open(os.path.abspath(__file__),
              encoding="utf-8") as f:
        tree = ast.parse(f.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check_eq(len(asserts), 0, "zero bare asserts")
    for fn, args in ((check, (False, "neg")),
                     (check_eq, (1, 2, "neg"))):
        try:
            fn(*args)
        except AssertionError:
            check(True, "negative control %s" % fn.__name__)
        else:
            check(False, "negative control %s" % fn.__name__)
    check_eq(len(TESTS), EXPECTED_TESTS, "test floor")


def test_notification_never_dispatches():
    with stub_handlers() as calls:
        msgs = [
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": {"name": "player_respawn",
                        "arguments": {}}},
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": {"name": "dm_status",
                        "arguments": {"x": 1}}},
            {"jsonrpc": "2.0", "method": "tools/list"},
            {"jsonrpc": "2.0", "method": "ping"},
            {"jsonrpc": "2.0", "method": "initialize",
             "params": {"protocolVersion": "2024-11-05"}},
            {"jsonrpc": "2.0", "method": "bogus"},
            {"jsonrpc": "2.0",
             "method": "notifications/unknown"},
            {"jsonrpc": "2.0",
             "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "initialized"},
            # Wide early return: params shape, method
            # type and garbage arguments are never
            # examined for a notification.
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": "x"},
            {"jsonrpc": "2.0", "method": 42},
            {"jsonrpc": "2.0", "method": None},
            {"jsonrpc": "2.0", "method": ["tools/call"]},
            {"jsonrpc": "2.0"},
            {},
        ]
        for msg in msgs:
            check_eq(server._handle(msg), None,
                     "notification silent %r" % (msg,))
        check_eq(calls, [], "no verb dispatched")
        # Explicit null id is a request: full envelopes.
        check_eq(
            server._handle({"jsonrpc": "2.0", "id": None,
                            "method": "bogus"}),
            err_env(None, -32601, "method not found: bogus"),
            "null-id bogus envelope")
        check_eq(
            server._handle({"jsonrpc": "2.0", "id": None,
                            "method": "ping"}),
            ok_env(None, {}), "null-id ping envelope")
        check_eq(
            server._handle({"jsonrpc": "2.0", "id": "abc",
                            "method": "ping"}),
            ok_env("abc", {}), "string-id ping envelope")
        check_eq(
            server._handle({"jsonrpc": "2.0", "id": 1.5,
                            "method": "ping"}),
            ok_env(1.5, {}), "float-id ping envelope")
        # Notification name WITH an id: method not found.
        for method in ("notifications/initialized",
                       "notifications/unknown", "initialized"):
            check_eq(
                server._handle({"jsonrpc": "2.0", "id": 7,
                                "method": method}),
                err_env(7, -32601,
                        "method not found: " + method),
                "notification name with id %s" % method)
        # Surrogate in echoed method is sanitized.
        check_eq(
            server._handle(
                {"jsonrpc": "2.0", "id": 7,
                 "method": "notifications/" + SURR}),
            err_env(7, -32601,
                    "method not found: notifications/" + REPL),
            "surrogate method echo sanitized")
        check_eq(
            server._handle({"jsonrpc": "2.0", "id": 7,
                            "method": "bogus" + SURR}),
            err_env(7, -32601, "method not found: bogus" + REPL),
            "surrogate bogus echo sanitized")
        # Non-string method names the type, never reprs.
        for method, tname in ((42, "int"), (None, "NoneType"),
                              (["x"], "list"), ({"a": 1}, "dict"),
                              (True, "bool")):
            check_eq(
                server._handle({"jsonrpc": "2.0", "id": 7,
                                "method": method}),
                err_env(7, -32601,
                        "method not found: <%s>" % tname),
                "non-string method %r" % (method,))
        # Params non-dict on a request: exact -32602,
        # before method dispatch (ping included).
        for params in ("x", 42, [], False, 0):
            check_eq(
                server._handle({"jsonrpc": "2.0", "id": 7,
                                "method": "ping",
                                "params": params}),
                err_env(7, -32602,
                        "invalid params: params must be "
                        "an object"),
                "params non-dict %r" % (params,))
        # Unknown tool / unknown argument echoes.
        check_eq(
            server._handle(
                {"jsonrpc": "2.0", "id": 7,
                 "method": "tools/call",
                 "params": {"name": "nope" + SURR,
                            "arguments": {}}}),
            err_env(7, -32602, "unknown tool: nope" + REPL),
            "unknown tool echo sanitized")
        check_eq(
            server._handle(
                {"jsonrpc": "2.0", "id": 7,
                 "method": "tools/call",
                 "params": {"name": "player_respawn",
                            "arguments": {"zzz" + SURR: 1}}}),
            err_env(7, -32602,
                    "invalid params: unknown argument(s) "
                    "for player_respawn: zzz" + REPL +
                    " (allowed: -)"),
            "unknown argument echo sanitized")
        check_eq(calls, [], "still no dispatch")


def test_malformed_id_matrix():
    bad_ids = [[], {}, True, False, float("nan"),
               float("inf"), float("-inf"),
               "id" + SURR, b"x"]
    with stub_handlers() as calls:
        for bad in bad_ids:
            for method in ("notifications/initialized",
                           "notifications/unknown",
                           "initialized"):
                check_eq(
                    server._handle(
                        {"jsonrpc": "2.0", "id": bad,
                         "method": method}),
                    None,
                    "malformed id %r notification %s"
                    % (bad, method))
            for method in ("ping", "tools/call",
                           "initialize", "bogus"):
                check_eq(
                    server._handle(
                        {"jsonrpc": "2.0", "id": bad,
                         "method": method,
                         "params": {
                             "name": "player_respawn",
                             "arguments": {}}}),
                    err_env(None, -32600,
                            "invalid request: id must be a "
                            "string, number, or null"),
                    "malformed id %r request %s"
                    % (bad, method))
        check_eq(calls, [], "malformed id never dispatches")
    for msg in ([], "x", 42, None, True, 1.5):
        check_eq(
            server._handle(msg),
            err_env(None, -32600,
                    "invalid request: message must be "
                    "an object"),
            "non-object message %r" % (msg,))


def init_result(version):
    return {"protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "nwn-dm-mcp",
                           "version": server.__version__}}


def test_initialize_negotiates():
    check_eq(server.PROTOCOL_VERSION, "2025-03-26",
             "protocol version pin")
    check_eq(server.KNOWN_PROTOCOL_VERSIONS,
             frozenset({"2024-11-05", "2025-03-26",
                        "2025-06-18"}),
             "known set pin")
    check(server.PROTOCOL_VERSION
          in server.KNOWN_PROTOCOL_VERSIONS,
          "own version is known")
    for good in sorted(server.KNOWN_PROTOCOL_VERSIONS):
        check_eq(
            server._handle(
                {"jsonrpc": "2.0", "id": 1,
                 "method": "initialize",
                 "params": {"protocolVersion": good}}),
            ok_env(1, init_result(good)),
            "good version %s full result" % good)
    bads = ("2099-01-01", "x" * 100000, "2025-03-26\n",
            "", None, 42, True, ["2025-03-26"],
            {"v": "2025-03-26"}, " 2025-03-26",
            "2025-03-26 ", "2025-03-26" + SURR,
            "2025/03/26", "2024-11-5")
    for bad in bads:
        check_eq(
            server._handle(
                {"jsonrpc": "2.0", "id": 1,
                 "method": "initialize",
                 "params": {"protocolVersion": bad}}),
            ok_env(1, init_result(server.PROTOCOL_VERSION)),
            "bad version negotiates down %r"
            % (str(bad)[:30],))
    # Params omitted / None / missing key negotiate down.
    for msg in (
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize"},
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize", "params": None},
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize", "params": {}},
            {"jsonrpc": "2.0", "id": 1,
             "method": "initialize",
             "params": {"capabilities": {}}}):
        check_eq(server._handle(msg),
                 ok_env(1, init_result(
                     server.PROTOCOL_VERSION)),
                 "initialize params shape %r" % (msg,))
    # Params non-dict refuses before negotiation.
    check_eq(
        server._handle({"jsonrpc": "2.0", "id": 1,
                        "method": "initialize",
                        "params": "2025-03-26"}),
        err_env(1, -32602,
                "invalid params: params must be an object"),
        "initialize params non-dict")
    # Repeat initialize is idempotent, exact same dict.
    msg = {"jsonrpc": "2.0", "id": 9, "method": "initialize",
           "params": {"protocolVersion": "2025-06-18"}}
    first = server._handle(msg)
    check_eq(server._handle(msg), first,
             "repeat initialize identical")
    check_eq(first, ok_env(9, init_result("2025-06-18")),
             "repeat initialize full result")


def test_text_envelope():
    def want(text, is_error=False):
        return {"content": [{"type": "text", "text": text}],
                "isError": is_error}
    check_eq(server._text("x"), want("x"), "_text str")
    check_eq(server._text("x", is_error=True),
             want("x", True), "_text is_error")
    check_eq(server._text(12345), want("12345"),
             "_text int")
    check_eq(server._text(None), want("None"), "_text None")
    check_eq(server._text(True), want("True"), "_text bool")
    check_eq(server._text(["a", 1]), want("['a', 1]"),
             "_text list")
    check_eq(server._text({"a": 1}), want("{'a': 1}"),
             "_text dict")
    check_eq(server._text(""), want(""), "_text empty")

    class Fake:
        def __str__(self):
            return "fake-result"
    check_eq(server._text(Fake()), want("fake-result"),
             "_text object str")

    class SurrogateFake:
        def __str__(self):
            return "bad" + SURR + "text"
    check_eq(server._text("bad" + SURR + "text"),
             want("bad" + REPL + "text"),
             "_text surrogate str sanitized")
    check_eq(server._text(SurrogateFake()),
             want("bad" + REPL + "text"),
             "_text surrogate repr sanitized")
    check_eq(server._text(SURR + SURR), want(REPL + REPL),
             "_text double surrogate")
    astral = chr(0x1F525)
    check_eq(server._text("ok" + astral), want("ok" + astral),
             "_text astral passthrough")
    out = server._text("bad" + SURR)
    encoded = out["content"][0]["text"].encode("utf-8")
    check_eq(encoded, ("bad" + REPL).encode("utf-8"),
             "_text strict utf-8 encodable")
    check_eq(json.loads(json.dumps(out)), out,
             "_text json round trip")


def main_refusal(argv, needle, label):
    buf = io.StringIO()
    try:
        with contextlib.redirect_stderr(buf):
            server.main(argv)
    except SystemExit as e:
        check_eq(e.code, 2, label + " exit code")
        check(needle in buf.getvalue(),
              "%s stderr lacks %r: %r"
              % (label, needle, buf.getvalue()[-200:]))
        return
    check(False, label + " accepted")


def test_startup_spelling():
    saved = {k: os.environ.get(k) for k in
             ("NWN_MCP_PORT", "NWN_MCP_BIND",
              "NWN_MCP_TOKEN")}
    orig_http, orig_stdio = server.run_http, server.run_stdio
    calls = []
    server.run_http = lambda b, p: calls.append((b, p)) or 0
    server.run_stdio = lambda: calls.append(("stdio",)) or 0
    try:
        # Env port spelling matrix: spelling branch.
        for env in ("8_765", "+8765", " 8765", "8765 ",
                    "٨٧٦٥", "123456", "", "87a65",
                    "-8765", "8765\n"):
            with env_vars(NWN_MCP_PORT=env,
                          NWN_MCP_BIND=None):
                main_refusal(
                    ["--http"],
                    "NWN_MCP_PORT must be plain ASCII "
                    "digits, got %r" % env,
                    "env port spelling %r" % env)
        check_eq(calls, [], "spelling refusals never serve")
        # Range branch is distinct: spelling passes.
        for env in ("0", "65536", "99999"):
            with env_vars(NWN_MCP_PORT=env,
                          NWN_MCP_BIND=None):
                main_refusal(
                    ["--http"],
                    "HTTP port must be in 1..65535, got %d"
                    % int(env),
                    "env port range %r" % env)
        # Leading zeros accepted as-is; valid env port.
        with env_vars(NWN_MCP_PORT="00080",
                      NWN_MCP_BIND=None):
            check_eq(server.main(["--http"]), 0,
                     "leading-zero env port accepted")
        check_eq(calls[-1], ("127.0.0.1", 80),
                 "leading-zero port value")
        with env_vars(NWN_MCP_PORT="65535",
                      NWN_MCP_BIND="127.0.0.2"):
            check_eq(server.main(["--http"]), 0,
                     "env bind and max port accepted")
        check_eq(calls[-1], ("127.0.0.2", 65535),
                 "env bind/port values")
        with env_vars(NWN_MCP_PORT="1", NWN_MCP_BIND=None):
            check_eq(server.main(["--http"]), 0,
                     "min env port accepted")
        check_eq(calls[-1], ("127.0.0.1", 1), "min port")
        # Bind spelling: flag and env, same branch.
        for bind in ("", " ", " 127.0.0.1", "127.0.0.1 ",
                     "\t127.0.0.1"):
            with env_vars(NWN_MCP_PORT="8765",
                          NWN_MCP_BIND=None):
                main_refusal(
                    ["--http", "--bind", bind],
                    "bind address must not be empty or "
                    "whitespace-padded",
                    "flag bind %r" % bind)
            with env_vars(NWN_MCP_PORT="8765",
                          NWN_MCP_BIND=bind):
                main_refusal(
                    ["--http"],
                    "bind address must not be empty or "
                    "whitespace-padded",
                    "env bind %r" % bind)
        # Flag bind wins over a malformed env bind.
        with env_vars(NWN_MCP_PORT="8765",
                      NWN_MCP_BIND=" padded "):
            check_eq(server.main(
                ["--http", "--bind", "127.0.0.1"]), 0,
                "flag bind wins over env")
        check_eq(calls[-1], ("127.0.0.1", 8765),
                 "flag bind value")
        # Internal-whitespace bind passes spelling as-is.
        with env_vars(NWN_MCP_PORT="8765",
                      NWN_MCP_BIND=None):
            check_eq(server.main(
                ["--http", "--bind", "127.0.0.1 junk"]), 0,
                "internal-space bind passes spelling")
        check_eq(calls[-1], ("127.0.0.1 junk", 8765),
                 "internal-space bind value")
        # Flag port range, both ends and negative.
        for port in ("0", "65536", "-1"):
            with env_vars(NWN_MCP_PORT=None,
                          NWN_MCP_BIND=None):
                main_refusal(
                    ["--http", "--http-port", port],
                    "HTTP port must be in 1..65535, got %s"
                    % port,
                    "flag port range %s" % port)
        # Flag spelling bypass pinned as-is: argparse
        # type=int accepts what the env path refuses.
        for spelling in ("+8765", "8_765", " 8765"):
            with env_vars(NWN_MCP_PORT="bogus",
                          NWN_MCP_BIND=None):
                check_eq(server.main(
                    ["--http", "--http-port", spelling]), 0,
                    "flag port spelling %r accepted as-is"
                    % spelling)
            check_eq(calls[-1], ("127.0.0.1", 8765),
                     "flag spelling value %r" % spelling)
        # --bind/--http-port without --http refuse, and
        # a malformed env port is ignored on stdio path.
        main_refusal(["--bind", "127.0.0.1"],
                     "--bind/--http-port require --http",
                     "bind without http")
        main_refusal(["--http-port", "8765"],
                     "--bind/--http-port require --http",
                     "port without http")
        with env_vars(NWN_MCP_PORT="bogus",
                      NWN_MCP_BIND=" padded "):
            check_eq(server.main([]), 0,
                     "stdio ignores malformed env")
        check_eq(calls[-1], ("stdio",), "stdio reached")
    finally:
        server.run_http, server.run_stdio = \
            orig_http, orig_stdio
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    check_eq({k: os.environ.get(k) for k in saved}, saved,
             "env restored exact")
    check(server.run_http is orig_http
          and server.run_stdio is orig_stdio,
          "run functions restored")


def test_token_refusals():
    want = ("nwn-dm-mcp: NWN_MCP_TOKEN is not set; the "
            "HTTP transport requires a bearer token\n")
    for token in (None, "", "   ", "\t\n "):
        buf = io.StringIO()
        with env_vars(NWN_MCP_TOKEN=token):
            with contextlib.redirect_stderr(buf):
                rc = server.run_http("127.0.0.1", 0)
        check_eq(rc, 2, "token %r return" % (token,))
        check_eq(buf.getvalue(), want,
                 "token %r stderr exact" % (token,))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def raw_request(port, request):
    with socket.create_connection(
            ("127.0.0.1", port), timeout=10) as c:
        c.sendall(request)
        data = b""
        while True:
            chunk = c.recv(65536)
            if not chunk:
                break
            data += chunk
    head, _, body = data.partition(b"\r\n\r\n")
    status = int(head.split(b" ")[1])
    doc = json.loads(body) if body else None
    return status, doc, body


def start_server(token):
    port = free_port()
    with env_vars(NWN_MCP_TOKEN=token):
        t = threading.Thread(
            target=server.run_http,
            args=("127.0.0.1", port), daemon=True)
        t.start()
        # Uncounted health probe: deterministic count.
        saved = CHECKS[0]
        try:
            for _ in range(100):
                try:
                    status, doc, _ = raw_request(
                        port,
                        b"GET /health HTTP/1.1\r\n"
                        b"Host: 127.0.0.1\r\n"
                        b"Connection: close\r\n\r\n")
                    if status == 200 and doc == {
                            "status": "ok"}:
                        break
                except (OSError, ValueError, IndexError):
                    time.sleep(0.05)
            else:
                raise AssertionError("server did not start")
        finally:
            CHECKS[0] = saved
    return port


def post(port, auth_headers, msg):
    body = json.dumps(msg).encode("utf-8")
    req = (b"POST /mcp HTTP/1.1\r\nHost: 127.0.0.1\r\n"
           b"Content-Type: application/json\r\n")
    for h in auth_headers:
        req += b"Authorization: " + h + b"\r\n"
    req += (b"Content-Length: %d\r\n"
            b"Connection: close\r\n\r\n" % len(body)) + body
    return raw_request(port, req)


def test_http_duplicate_auth():
    port = start_server(TOKEN)
    ping = {"jsonrpc": "2.0", "id": 5, "method": "ping"}
    good = ("Bearer " + TOKEN).encode()
    bad = b"Bearer wrong-token"
    unauth = {"error": "unauthorized"}
    cases = [
        ([], 401, unauth, "zero auth headers"),
        ([good, good], 401, unauth, "duplicate good"),
        ([good, bad], 401, unauth, "good then bad"),
        ([bad, good], 401, unauth, "bad then good"),
        ([bad], 401, unauth, "wrong token"),
        ([b"Basic " + TOKEN.encode()], 401, unauth,
         "wrong scheme"),
        ([b"Bearer"], 401, unauth, "empty presented"),
        ([b"Bearer "], 401, unauth, "blank presented"),
        ([good], 200, ok_env(5, {}), "exact token"),
        ([("bearer " + TOKEN).encode()], 200,
         ok_env(5, {}), "lower-case scheme"),
        ([("BEARER " + TOKEN).encode()], 200,
         ok_env(5, {}), "upper-case scheme"),
    ]
    for headers, want_status, want_doc, label in cases:
        status, doc, _ = post(port, headers, ping)
        check_eq(status, want_status, label + " status")
        check_eq(doc, want_doc, label + " body")
    # Notification over HTTP: 202, empty body, no dispatch.
    with stub_handlers() as calls:
        status, doc, body = post(
            port, [good],
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": {"name": "player_respawn",
                        "arguments": {}}})
        check_eq(status, 202, "http notification status")
        check_eq(body, b"", "http notification empty body")
        check_eq(calls, [], "http notification no dispatch")
        # Serialization guard: unserializable handler
        # result answers -32603 with the id preserved.
        orig = server._TOOL_MAP["player_respawn"]["handler"]
        server._TOOL_MAP["player_respawn"]["handler"] = \
            lambda a: {"bad": object()}
        try:
            status, doc, _ = post(
                port, [good],
                {"jsonrpc": "2.0", "id": 99,
                 "method": "tools/call",
                 "params": {"name": "player_respawn",
                            "arguments": {}}})
        finally:
            server._TOOL_MAP["player_respawn"]["handler"] = \
                orig
        check_eq(status, 200, "unserializable status")
        check_eq(doc, err_env(99, -32603,
                              "internal error: "
                              "unserializable result"),
                 "unserializable envelope")


def test_http_padded_token():
    # Padded-but-nonblank token is the literal bearer.
    port = start_server(" abc ")
    ping = {"jsonrpc": "2.0", "id": 5, "method": "ping"}
    for header, want_status, label in (
            (b"Bearer abc", 401, "unpadded presented"),
            (b"Bearer  abc", 401, "leading space only"),
            (b"Bearer  abc ", 200, "exact padded bearer"),
            (b"bearer  abc ", 200, "padded lower scheme")):
        status, doc, _ = post(port, [header], ping)
        check_eq(status, want_status, label + " status")
        check_eq(doc, ok_env(5, {}) if want_status == 200
                 else {"error": "unauthorized"},
                 label + " body")


TESTS = [
    test_self_check,
    test_notification_never_dispatches,
    test_malformed_id_matrix,
    test_initialize_negotiates,
    test_text_envelope,
    test_startup_spelling,
    test_token_refusals,
    test_http_duplicate_auth,
    test_http_padded_token,
]


if __name__ == "__main__":
    if len(TESTS) != EXPECTED_TESTS:
        print("FAIL test count %d != %d"
              % (len(TESTS), EXPECTED_TESTS))
        sys.exit(1)
    failed = 0
    for fn in TESTS:
        try:
            fn()
            print("PASS", fn.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", fn.__name__, repr(e))
    print("%d/%d passed, %d checks"
          % (len(TESTS) - failed, len(TESTS), CHECKS[0]))
    if EXPECTED_CHECKS and CHECKS[0] != EXPECTED_CHECKS:
        print("FAIL check count %d != %d"
              % (CHECKS[0], EXPECTED_CHECKS))
        sys.exit(1)
    sys.exit(1 if failed else 0)
