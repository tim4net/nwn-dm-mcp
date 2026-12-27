#!/usr/bin/env python3
"""HTTP transport tests for the MCP server (#485 audit).

Covers:
  - the HTTP transport refuses to start without a usable
    NWN_MCP_TOKEN (empty and whitespace-only, stderr pinned)
  - /health answers without auth with an exact identity
    body; everything else needs the bearer token
  - malformed-auth and route/method matrices with the
    exact 401/404 shapes
  - initialize / tools/list / dm_status over HTTP POST
    with exact JSON-RPC pins (id echo, negotiated
    protocolVersion, capabilities, serverInfo, duplicate
    tool detection, per-tool schema shape, exact status)
  - the declared Content-Length matrix: over-cap, huge,
    negative, non-numeric, signed/underscored spellings,
    duplicate headers, digit-count limits, chunked and
    Transfer-Encoding shapes, declared-vs-actual splits,
    auth-before-length ordering, header/error pins, and
    EOF as the connection-close proof
  - dm_connect treats port 5121 like any other port:
    against a precondition-checked dead target it fails
    with a network error, never a refusal

Run: python3 tests/test_http.py
(HYDROGEN_LIB must point at a pre-overhaul build for the
dm_connect leg; without it that leg is skipped and the
final verdict says PASS (partial) instead of plain PASS,
so a runner scraping the last line can tell them apart.)

Verdict is an explicit counter + sys.exit, so it
survives python3 -O (bare asserts would vanish and the
old file reported PASS with zero checks evaluated).
"""
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
TOKEN = "test-token-not-a-real-secret"
PARSE_ERROR = {"jsonrpc": "2.0", "id": None,
               "error": {"code": -32700,
                         "message": "parse error"}}
UNAUTHORIZED = {"error": "unauthorized"}
NOT_FOUND = {"error": "not found"}

CHECKS = 0
FAILURES = []
SKIPPED = []


def check(cond, label, detail=""):
    global CHECKS
    CHECKS += 1
    if not cond:
        FAILURES.append(label)
        print("FAIL %s %r" % (label, detail))


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def scrubbed_env(env_extra):
    # Allowlist only: ambient NWN_/HYDROGEN_ variables
    # from the runner must not silently change what is
    # tested. HYDROGEN_LIB is passed through explicitly
    # by the caller when the dm_connect leg is wanted,
    # so the leg gate is visible in the verdict.
    env = {}
    for key in ("PATH", "HOME", "LANG", "LC_ALL",
                "TMPDIR", "SystemRoot"):
        if key in os.environ:
            env[key] = os.environ[key]
    env["PYTHONPATH"] = os.path.join(ROOT, "src")
    env.update(env_extra)
    return env


def spawn(port, env_extra, stderr_file):
    return subprocess.Popen(
        [sys.executable, "-m", "nwn_dm_mcp", "--http",
         "--bind", "127.0.0.1", "--http-port", str(port)],
        env=scrubbed_env(env_extra),
        stdout=subprocess.DEVNULL, stderr=stderr_file)


def stop(proc, label):
    # Terminate-then-kill: a hung server must neither
    # leak nor mask the real failure with a cleanup
    # exception. Returns True when the child is reaped.
    if proc.poll() is not None:
        return True
    proc.terminate()
    try:
        proc.wait(timeout=10)
        return True
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=10)
            return True
        except subprocess.TimeoutExpired:
            check(False, label + ": child reaped",
                  "still running after kill")
            return False


def wait_exit(proc, timeout=15):
    try:
        return proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        stop(proc, "wait_exit")
        return None


def read_stderr(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode("utf-8", "replace")
    except OSError:
        return ""


def post(port, obj, token=None):
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/mcp",
        data=json.dumps(obj).encode(), method="POST",
        headers={"Content-Type": "application/json"})
    if token is not None:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, dict(r.headers), \
                json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            doc = json.loads(raw)
        except ValueError:
            doc = {"_raw": raw}
        return e.code, dict(e.headers), doc


def parse_responses(data):
    """Split raw bytes into (status, headers, body)
    responses; pipelined replies arrive back to back."""
    out = []
    rest = data
    while rest:
        head, sep, rest = rest.partition(b"\r\n\r\n")
        if not sep:
            out.append((None, {}, rest))
            break
        lines = head.split(b"\r\n")
        status = int(lines[0].split(b" ", 2)[1])
        headers = {}
        for line in lines[1:]:
            name, _, value = line.partition(b":")
            headers[name.strip().lower().decode()] = \
                value.strip().decode()
        length = int(headers.get("content-length", "0"))
        body, rest = rest[:length], rest[length:]
        out.append((status, headers, body))
    return out


def raw_request(port, request, shutdown_write=False,
                timeout=10):
    """Send raw bytes, read to EOF. Returns
    (responses, eof): eof False means the connection
    was kept alive past the timeout, which is itself
    the close-proof failure for refusal shapes."""
    chunks = []
    eof = False
    with socket.create_connection(("127.0.0.1", port),
                                  timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(request)
        if shutdown_write:
            s.shutdown(socket.SHUT_WR)
        try:
            while True:
                chunk = s.recv(65536)
                if not chunk:
                    eof = True
                    break
                chunks.append(chunk)
        except socket.timeout:
            pass
    return parse_responses(b"".join(chunks)), eof


def build_request(method, path, headers, body=b""):
    lines = [method + b" " + path + b" HTTP/1.1",
             b"Host: 127.0.0.1"]
    lines += [k + b": " + v for k, v in headers]
    return b"\r\n".join(lines) + b"\r\n\r\n" + body


def auth_headers(body, token=TOKEN):
    return [(b"Authorization",
             b"Bearer " + token.encode()),
            (b"Content-Type", b"application/json"),
            (b"Content-Length", str(len(body)).encode())]


PING = json.dumps({"jsonrpc": "2.0", "id": 1,
                   "method": "ping"}).encode()


def check_json_shape(label, resp, want_status, want_doc):
    status, headers, body = resp
    check(status == want_status, label + ": status",
          (status, body[:200]))
    check(headers.get("content-type") ==
          "application/json",
          label + ": content-type", headers)
    check(headers.get("content-length") ==
          str(len(body)),
          label + ": content-length header", headers)
    try:
        doc = json.loads(body.decode("utf-8"))
    except ValueError:
        doc = None
    check(doc == want_doc, label + ": exact body", body[:200])
    return doc


def wait_health(port, proc, stderr_path, timeout=15):
    # Identity-pinned: any HTTP 200 is not enough, the
    # exact health body must answer, and a bind-race
    # loser surfaces its captured stderr.
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(
                    f"http://127.0.0.1:{port}/health",
                    timeout=2) as r:
                if r.status == 200 and \
                        json.loads(r.read().decode()) == \
                        {"status": "ok"}:
                    return True
        except Exception:
            time.sleep(0.2)
    check(False, "server came up",
          read_stderr(stderr_path)[-500:])
    return False


EXPECTED_TOOLS = {
    "dm_connect", "dm_disconnect", "dm_status", "dm_who",
    "dm_roster", "dm_say", "dm_chat", "dm_jump", "dm_spawn",
    "dm_give",
    "dm_area_objects", "dm_freeze", "dm_inspect", "dm_perception",
    "player_connect", "player_disconnect", "player_status",
    "player_say", "player_chat", "player_invite",
    "player_accept", "player_shout", "player_tell",
    "player_perception",
    "player_move", "player_level_up", "player_create",
    "player_use", "player_examine", "player_dialog",
    "player_dialog_reply", "player_attack", "player_rest",
    "player_cast", "player_cast_spell_like",
    "player_resolve_tag",
    "player_memorize", "player_container",
    "player_pickup",
    "player_store", "player_inventory",
    "player_party_list", "player_party_leave",
    "player_party_kick", "player_party_say",
    "player_follow",
    "player_unmemorize", "player_respawn",
    "player_lock", "player_unlock",
    "player_toggle_mode", "player_use_skill",
    "player_use_feat", "player_trade",
    "player_drive", "player_drive_abort",
    "dm_runscript", "dm_setvar", "dm_heal", "dm_kill",
    "dm_goto", "dm_select", "player_follow_drive",
    "player_party_transfer", "player_door_state",
    "player_area_loaded_reanswer",
    "player_quickchat",
}


def startup_refusals(td):
    # Empty and whitespace-only tokens both refuse,
    # exit 2, with the reason on stderr (any other
    # exit-2 path must not pass).
    for label, token in (("empty", ""), ("spaces", "   "),
                         ("tabs", "\t \t")):
        err_path = os.path.join(td, "err-" + label)
        with open(err_path, "wb") as err:
            proc = spawn(free_port(),
                         {"NWN_MCP_TOKEN": token}, err)
            rc = wait_exit(proc)
        check(rc == 2, "no-token %s: exit 2" % label, rc)
        check("NWN_MCP_TOKEN is not set" in
              read_stderr(err_path),
              "no-token %s: stderr reason" % label,
              read_stderr(err_path)[-300:])


def auth_matrix(port):
    # Every malformed credential shape is the exact
    # 401, and the connection closes (unread body
    # cannot poison keep-alive). Lowercase/uppercase
    # scheme is legal HTTP and must pass.
    bad = [
        ("missing", []),
        ("wrong", [(b"Authorization", b"Bearer wrong")]),
        ("basic", [(b"Authorization",
                    b"Basic " + TOKEN.encode())]),
        ("scheme only", [(b"Authorization", b"Bearer")]),
        ("empty token", [(b"Authorization", b"Bearer ")]),
        ("double space",
         [(b"Authorization", b"Bearer  " + TOKEN.encode())]),
        ("trailing space",
         [(b"Authorization", b"Bearer " + TOKEN.encode() + b" ")]),
        ("tab separator",
         [(b"Authorization", b"Bearer\t" + TOKEN.encode())]),
        ("duplicate good+bad",
         [(b"Authorization", b"Bearer " + TOKEN.encode()),
          (b"Authorization", b"Bearer wrong")]),
        ("duplicate bad+good",
         [(b"Authorization", b"Bearer wrong"),
          (b"Authorization", b"Bearer " + TOKEN.encode())]),
        ("duplicate good+good",
         [(b"Authorization", b"Bearer " + TOKEN.encode()),
          (b"Authorization", b"Bearer " + TOKEN.encode())]),
    ]
    for label, headers in bad:
        req = build_request(
            b"POST", b"/mcp",
            headers + [(b"Content-Length",
                        str(len(PING)).encode())], PING)
        resps, eof = raw_request(port, req)
        check(len(resps) == 1, "auth %s: one response" % label,
              resps)
        if resps:
            check_json_shape("auth " + label, resps[0],
                             401, UNAUTHORIZED)
            check("www-authenticate" not in resps[0][1],
                  "auth %s: no www-authenticate" % label,
                  resps[0][1])
        check(eof, "auth %s: connection closes" % label)
    for label, scheme in (("lowercase", b"bearer"),
                          ("uppercase", b"BEARER")):
        req = build_request(
            b"POST", b"/mcp",
            [(b"Authorization", scheme + b" " + TOKEN.encode()),
             (b"Content-Length", str(len(PING)).encode()),
             (b"Connection", b"close")], PING)
        resps, eof = raw_request(port, req)
        check(len(resps) == 1, "auth %s: one response" % label)
        if resps:
            check_json_shape(
                "auth " + label, resps[0], 200,
                {"jsonrpc": "2.0", "id": 1, "result": {}})
    # Token in the query string is not a credential:
    # the path itself is not a route.
    req = build_request(
        b"POST", b"/mcp?token=" + TOKEN.encode(),
        [(b"Content-Length", str(len(PING)).encode())], PING)
    resps, eof = raw_request(port, req)
    check(len(resps) == 1, "auth query token: one response")
    if resps:
        check_json_shape("auth query token", resps[0],
                         404, NOT_FOUND)
    check(eof, "auth query token: connection closes")


def route_matrix(port):
    cases = [
        ("GET /mcp authed", b"GET", b"/mcp",
         auth_headers(PING), PING, 404, NOT_FOUND),
        ("GET /unknown", b"GET", b"/unknown",
         [(b"Connection", b"close")], b"", 404, NOT_FOUND),
        ("POST /health authed", b"POST", b"/health",
         auth_headers(PING), PING, 404, NOT_FOUND),
        ("POST /unknown authed", b"POST", b"/unknown",
         auth_headers(PING), PING, 404, NOT_FOUND),
        ("POST /unknown unauthed", b"POST", b"/unknown",
         [(b"Content-Length", str(len(PING)).encode())],
         PING, 404, NOT_FOUND),
        ("GET /health declared body", b"GET", b"/health",
         [(b"Content-Length", b"4")], b"junk",
         200, {"status": "ok"}),
    ]
    for label, method, path, headers, body, want, doc \
            in cases:
        resps, eof = raw_request(
            port, build_request(method, path, headers, body))
        check(len(resps) == 1, label + ": one response", resps)
        if resps:
            check_json_shape(label, resps[0], want, doc)
        check(eof, label + ": connection closes")
    # Unimplemented method: stdlib 501, terminal.
    resps, eof = raw_request(port, build_request(
        b"PUT", b"/mcp", auth_headers(PING), PING))
    check(len(resps) == 1 and resps[0][0] == 501,
          "PUT /mcp: 501", resps)
    check(eof, "PUT /mcp: connection closes")
    if resps:
        check(resps[0][1].get("connection") == "close",
              "PUT /mcp: connection close header", resps[0][1])


def rpc_surface(port):
    code, headers, resp = post(port, {
        "jsonrpc": "2.0", "id": 11, "method": "initialize",
        "params": {"protocolVersion": "2025-03-26",
                   "capabilities": {},
                   "clientInfo": {"name": "test",
                                  "version": "0"}}}, TOKEN)
    check(code == 200, "initialize: status", code)
    check(resp == {
        "jsonrpc": "2.0", "id": 11,
        "result": {"protocolVersion": "2025-03-26",
                   "capabilities": {"tools": {}},
                   "serverInfo": {"name": "nwn-dm-mcp",
                                  "version": "0.1.0"}}},
        "initialize: exact result", resp)
    # Unknown version negotiates to ours, never echoes.
    code, headers, resp = post(port, {
        "jsonrpc": "2.0", "id": "init-2",
        "method": "initialize",
        "params": {"protocolVersion": "1999-01-01",
                   "capabilities": {},
                   "clientInfo": {"name": "test",
                                  "version": "0"}}}, TOKEN)
    check(code == 200 and resp.get("id") == "init-2" and
          resp["result"]["protocolVersion"] == "2025-03-26",
          "initialize unknown version: negotiated", resp)

    code, headers, resp = post(
        port, {"jsonrpc": "2.0", "id": 12,
               "method": "tools/list"}, TOKEN)
    check(code == 200 and resp.get("id") == 12 and
          resp.get("jsonrpc") == "2.0",
          "tools/list: envelope", (code, resp.get("id")))
    tools = resp["result"]["tools"]
    names = [t["name"] for t in tools]
    check(len(names) == len(set(names)),
          "tools/list: no duplicate tools",
          [n for n in names if names.count(n) > 1])
    check(set(names) == EXPECTED_TOOLS,
          "tools/list: exact tool set",
          sorted(set(names) ^ EXPECTED_TOOLS))
    shape_ok = all(
        set(t) == {"name", "description", "inputSchema"}
        and isinstance(t["description"], str)
        and t["description"]
        and t["inputSchema"].get("type") == "object"
        and isinstance(
            t["inputSchema"].get("properties"), dict)
        for t in tools)
    check(shape_ok, "tools/list: per-tool schema shape")

    code, headers, resp = post(port, {
        "jsonrpc": "2.0", "id": 13, "method": "tools/call",
        "params": {"name": "dm_status", "arguments": {}}},
        TOKEN)
    check(code == 200 and resp.get("id") == 13,
          "dm_status: envelope", code)
    check(resp["result"] == {
        "content": [{"type": "text", "text":
                     "Session state: disconnected "
                     "(phase: disconnected)\n"
                     "Frames in/out: 0/0; chats sent: 0; "
                     "chats heard: 0 (dm_chat)\n"
                     "Bridge DB: not configured"}],
        "isError": False},
        "dm_status: exact disconnected text", resp)


def length_matrix(port):
    # Refused pre-read shapes: exact 400/-32700, EOF
    # close proof. A handler that tried to read the
    # declared body would park instead of answering.
    auth = (b"Authorization", b"Bearer " + TOKEN.encode())
    refused = [
        ("over cap", [auth, (b"Content-Length", b"1048577")],
         b""),
        ("huge", [auth, (b"Content-Length", b"1000000000000")],
         b""),
        ("negative", [auth, (b"Content-Length", b"-1")], b""),
        ("non-numeric", [auth, (b"Content-Length", b"banana")],
         b""),
        ("signed", [auth,
                    (b"Content-Length",
                     b"+" + str(len(PING)).encode())], PING),
        ("underscored", [auth, (b"Content-Length", b"1_0")],
         b""),
        ("empty", [auth, (b"Content-Length", b"")], b""),
        ("duplicate same",
         [auth, (b"Content-Length", str(len(PING)).encode()),
          (b"Content-Length", str(len(PING)).encode())], PING),
        ("duplicate differing",
         [auth, (b"Content-Length", str(len(PING)).encode()),
          (b"Content-Length", b"0")], PING),
        ("19 significant digits",
         [auth, (b"Content-Length", b"1" + b"0" * 18)], b""),
        ("5000 digits",
         [auth, (b"Content-Length", b"9" * 5000)], b""),
        ("chunked zero length",
         [auth, (b"Transfer-Encoding", b"chunked"),
          (b"Content-Length", b"0")], b""),
        ("chunked actual body",
         [auth, (b"Transfer-Encoding", b"chunked")],
         b"%x\r\n%s\r\n0\r\n\r\n" % (len(PING), PING)),
        ("transfer-encoding plus length",
         [auth, (b"Transfer-Encoding", b"chunked"),
          (b"Content-Length", str(len(PING)).encode())], PING),
        ("empty then chunked TE",
         [auth, (b"Transfer-Encoding", b""),
          (b"Transfer-Encoding", b"chunked"),
          (b"Content-Length", str(len(PING)).encode())], PING),
    ]
    for label, headers, body in refused:
        resps, eof = raw_request(
            port, build_request(b"POST", b"/mcp", headers, body))
        check(len(resps) == 1, "length %s: one response" % label,
              resps)
        if resps:
            check_json_shape("length " + label, resps[0],
                             400, PARSE_ERROR)
        check(eof, "length %s: connection closes" % label)

    # Auth runs before length framing: an unauthenticated
    # over-cap declaration is 401, never 400.
    resps, eof = raw_request(port, build_request(
        b"POST", b"/mcp", [(b"Content-Length", b"2000000")]))
    check(len(resps) == 1, "length unauth over-cap: one response")
    if resps:
        check_json_shape("length unauth over-cap", resps[0],
                         401, UNAUTHORIZED)
    check(eof, "length unauth over-cap: connection closes")

    # Leading zeros are a legal spelling of the length.
    resps, eof = raw_request(port, build_request(
        b"POST", b"/mcp",
        [auth, (b"Content-Length",
                b"000" + str(len(PING)).encode()),
         (b"Connection", b"close")], PING))
    check(len(resps) == 1, "length leading zeros: one response")
    if resps:
        check_json_shape("length leading zeros", resps[0], 200,
                         {"jsonrpc": "2.0", "id": 1,
                          "result": {}})

    # Declared shorter than sent: the trailing bytes
    # parse as a pipelined second request and still
    # face the auth gate; they never execute as part
    # of the first request.
    second = build_request(
        b"POST", b"/mcp",
        [(b"Content-Length", str(len(PING)).encode())], PING)
    resps, eof = raw_request(port, build_request(
        b"POST", b"/mcp", auth_headers(PING), PING + second))
    check(len(resps) == 2,
          "length declared-short: two responses", resps)
    if len(resps) == 2:
        check_json_shape("length declared-short first",
                         resps[0], 200,
                         {"jsonrpc": "2.0", "id": 1,
                          "result": {}})
        check_json_shape("length declared-short second",
                         resps[1], 401, UNAUTHORIZED)
    check(eof, "length declared-short: closes after refusal")

    # Declared longer than sent, then EOF: the short
    # read is a framing failure, not a request; a
    # parseable prefix must not execute.
    resps, eof = raw_request(port, build_request(
        b"POST", b"/mcp",
        [auth, (b"Content-Length", b"999")], PING),
        shutdown_write=True)
    check(len(resps) == 1,
          "length declared-long close: one response", resps)
    if resps:
        check_json_shape("length declared-long close",
                         resps[0], 400, PARSE_ERROR)
    check(eof, "length declared-long close: connection closes")

    # Exactly at the 1 MiB cap is still legal, and the
    # server is unharmed after every refusal above.
    body = json.dumps({"jsonrpc": "2.0", "id": 9,
                       "method": "ping"}).encode()
    body += b" " * (1024 * 1024 - len(body))
    resps, eof = raw_request(port, build_request(
        b"POST", b"/mcp",
        [auth, (b"Content-Length", str(len(body)).encode()),
         (b"Connection", b"close")], body))
    check(len(resps) == 1, "length at cap: one response")
    if resps:
        check_json_shape("length at cap", resps[0], 200,
                         {"jsonrpc": "2.0", "id": 9,
                          "result": {}})
    code, headers, resp = post(
        port, {"jsonrpc": "2.0", "id": 10, "method": "ping"},
        TOKEN)
    check(code == 200 and resp == {"jsonrpc": "2.0", "id": 10,
                                   "result": {}},
          "length matrix: server unharmed", (code, resp))


def connect_leg(port, td):
    # Port 5121 is a normal port: a connect attempt to
    # a dead target fails on the network, not on a
    # refusal. Hermetic precondition first: if anything
    # already listens on 5121, never attempt a live
    # connect with dummy credentials.
    if not os.environ.get("HYDROGEN_LIB"):
        SKIPPED.append("port 5121 connect leg (no HYDROGEN_LIB)")
        print("port 5121 connect leg: SKIPPED "
              "(no HYDROGEN_LIB)")
        return
    probe = socket.socket()
    probe.settimeout(2)
    try:
        probe.connect(("127.0.0.1", 5121))
    except ConnectionRefusedError:
        pass
    except OSError as e:
        SKIPPED.append("port 5121 connect leg "
                       "(precondition inconclusive)")
        print("port 5121 connect leg: SKIPPED "
              "(precondition inconclusive: %s)" % e)
        return
    else:
        SKIPPED.append("port 5121 connect leg "
                       "(5121 already listening)")
        print("port 5121 connect leg: SKIPPED "
              "(5121 already listening; refusing to "
              "attempt a live connect)")
        return
    finally:
        probe.close()

    pw = os.path.join(td, "pw")
    with open(pw, "w") as f:
        f.write("dummy-password\n")
    ini = os.path.join(td, "cdkey.ini")
    with open(ini, "w") as f:
        # Synthetic 41-char stored-key shape (#339).
        f.write("[CDKEY]\nKey1=ABCDE-12345-FGHIJ-"
                "67890-KLMNP-QRSTU-VWXYZ\n")
    flood = os.path.join(td, "flood.txt")
    with open(flood, "w") as f:
        f.write("4d00000000ffff0a00010003700100\n")
    started = time.time()
    code, headers, resp = post(port, {
        "jsonrpc": "2.0", "id": 4, "method": "tools/call",
        "params": {"name": "dm_connect", "arguments": {
            "host": "127.0.0.1", "port": 5121,
            "account": "dm", "public_id": "DUMMYID0",
            "password_file": pw, "cdkey_ini": ini,
            "flood_file": flood}}}, TOKEN)
    elapsed = time.time() - started
    check(code == 200 and resp.get("id") == 4,
          "5121 leg: envelope", code)
    result = resp["result"]
    content = result["content"]
    check(len(content) == 1 and content[0]["type"] == "text",
          "5121 leg: single text content", content)
    text = content[0]["text"]
    check(result.get("isError") is True,
          "5121 leg: isError", text)
    check("refus" not in text.lower(),
          "5121 leg: no refusal wording", text)
    check(re.search(r"connect|timed out|unreachable|"
                    r"errno|failed|network", text.lower())
          is not None,
          "5121 leg: network failure shape", text)
    check(elapsed < 25, "5121 leg: elapsed bound", elapsed)


def main():
    with tempfile.TemporaryDirectory() as td:
        startup_refusals(td)

        # With a token: retry past the free-port TOCTOU
        # race; a bind loser exits 2 with cannot-bind
        # on captured stderr and the next port is tried.
        proc = None
        port = None
        err_path = os.path.join(td, "server-err")
        env = {"NWN_MCP_TOKEN": TOKEN}
        if os.environ.get("HYDROGEN_LIB"):
            env["HYDROGEN_LIB"] = os.environ["HYDROGEN_LIB"]
        for attempt in range(3):
            port = free_port()
            with open(err_path, "wb") as err:
                proc = spawn(port, env, err)
            if wait_health(port, proc, err_path):
                break
            stop(proc, "spawn attempt %d" % attempt)
            proc = None
        check(proc is not None, "server spawn: up",
              read_stderr(err_path)[-500:])
        if proc is None:
            return finish()
        try:
            # Health identity, exact body + headers.
            resps, eof = raw_request(port, build_request(
                b"GET", b"/health",
                [(b"Connection", b"close")]))
            check(len(resps) == 1, "health: one response")
            if resps:
                check_json_shape("health", resps[0], 200,
                                 {"status": "ok"})
            auth_matrix(port)
            route_matrix(port)
            rpc_surface(port)
            length_matrix(port)
            connect_leg(port, td)
        finally:
            stop(proc, "server shutdown")
    return finish()


def finish():
    if FAILURES:
        print("test_http: FAIL (%d checks, %d failures: %s)"
              % (CHECKS, len(FAILURES), ", ".join(FAILURES)))
        return 1
    if SKIPPED:
        print("test_http: PASS (partial: %d checks, "
              "skipped %s)" % (CHECKS, "; ".join(SKIPPED)))
        return 0
    print("test_http: PASS (%d checks)" % CHECKS)
    return 0


if __name__ == "__main__":
    sys.exit(main())
