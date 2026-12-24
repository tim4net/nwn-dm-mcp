#!/usr/bin/env python3
"""Connect-family validators (#107 residual carried
from PR #164): dm_connect / player_connect /
player_create / dm_who port + in_world_timeout and
the string fields, plus player entry coords and
seat-event names, must refuse coerced args
pre-send, the class #161-#165 closed on the verb
surface. Bare int()/float() turned port=True into
port 1, truncated 5122.9, silently defaulted an
explicit port/timeout 0, let nan/inf park the
login wait, seeded entry (True, nan), and let
non-string host/account/paths crash bare in
expanduser/open/socket outside the tool wrap.

Hardened for the #616 audit: every verdict goes
through the counted check() helper raising
AssertionError explicitly, with a negative
control, so the printed count is identical plain
and -O (class 1). Refusals pin the exact message
against a full valid base per tool, so a refusal
for the wrong cause fails (class 2). Recording
spies on the session-connect / poll / cdkey /
flood seams pin zero calls on every refusal leg
and the exact call on the legal legs (class 3).
Per-tool field matrices cover player_create
port/timeout/host/account/public_id/password_file
and dm_who account/public_id/port bounds, plus
password_file/cdkey_ini/flood_file/bridge_db bad
types and whitespace/surrogate/empty/None legs
per string field (class 4). Port/timeout boundary
pairs, alias spellings, fallback order, env
precedence and shipped-literal defaults are
pinned (class 5). The full world-config dict and
a symmetric entry matrix are pinned (class 6).
Seat-event legs cover every field and branch with
a recording double, valid-attach and detach pins
(class 7). realpath, env-restore verification and
direct _connect_str_arg pins close class 8.

Run: python3 tests/test_connect_validators.py
     python3 -O tests/test_connect_validators.py
"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import server, session as session_mod  # noqa: E402

NAN = float("nan")
INF = float("inf")
SURR = "bad\ud800name"
CHECKS = [0]


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def refuse(fn, args, msg):
    try:
        fn(args)
    except server.ToolError as e:
        check(str(e) == msg,
              f"{fn.__name__} {args!r}: {e!s} != {msg!r}")
    else:
        raise AssertionError(
            f"{fn.__name__} accepted {args!r}")


def port_msg(tool, v):
    return (f"{tool} port must be an integer "
            f"1..65535, got {v!r}")


def timeout_msg(tool, v):
    return (f"{tool} in_world_timeout must be a "
            f"finite number of seconds > 0, got {v!r}")


def str_msg(tool, key, v):
    return f"{tool} {key!r} must be a string, got {v!r}"


def ws_msg(tool, key):
    return (f"{tool} {key!r} is whitespace-only - "
            f"pass a real value or omit it")


def surr_msg(tool, key, v):
    return (f"{tool} {key!r} must be valid Unicode "
            f"text (no lone surrogates - it cannot "
            f"be encoded for the wire or the bridge "
            f"DB), got {v!r}")


def text_of(result):
    return result["content"][0]["text"]


def main():
    # Negative control: check() itself must raise.
    try:
        check(False, "control")
    except AssertionError:
        CHECKS[0] += 1
    else:
        raise AssertionError("check() did not raise")
    CHECKS[0] -= 1  # control pair nets one check

    saved_env = {k: os.environ.pop(k)
                 for k in list(os.environ)
                 if k.startswith("NWN_")}
    tmp = tempfile.mkdtemp(prefix="connect-validators-")
    pass_file = os.path.join(tmp, "pass.txt")
    with open(pass_file, "w") as f:
        f.write("dummy-pw\n")
    bic_file = os.path.join(tmp, "char.bic")
    with open(bic_file, "wb") as f:
        f.write(b"B" * 200)
    events_file = os.path.join(tmp, "events.jsonl")

    # Recording spies on every send-side seam.
    calls = {"dm": [], "player": [], "create": [],
             "poll": [], "cdkey": [], "flood": []}

    def dm_connect_spy(*a, **k):
        calls["dm"].append((a, k))
        return {"server_name": "Srv", "module": "Mod",
                "characters": [],
                "selected_character": None}

    def player_connect_spy(*a, **k):
        calls["player"].append((a, k))
        return {"phase": "in-world", "state": "in-world",
                "server_name": "Srv", "module": "Mod",
                "characters": [],
                "selected_character": None,
                "last_error": None}

    class FakeCreateSession:
        def connect(self, *a, **k):
            calls["create"].append((a, k))
            return {"phase": "in-world",
                    "state": "in-world",
                    "last_error": None,
                    "login_replies": []}

        def disconnect(self):
            return True

    def poll_spy(*a, **k):
        calls["poll"].append((a, k))
        return {"server_name": "Srv", "module": "Mod",
                "version": "1", "count_byte": 2}

    orig = {
        "dm_connect": server.CTX.session.connect,
        "player_connect": server.CTX.player.connect,
        "poll": server.poll_server,
        "cdkey": server.load_cdkey_token,
        "flood": server._load_flood_frames,
        "hydrogen": server.hydrogen.load,
        "create_cls": session_mod.PlayerSession,
        "bridge_db": server.CTX.bridge_db,
        "player_world": server.CTX.player_world,
        "dm_events": (server.CTX.session.event_config,
                      server.CTX.session.event_sink),
        "player_events": (server.CTX.player.event_config,
                          server.CTX.player.event_sink),
    }
    server.CTX.session.connect = dm_connect_spy
    server.CTX.player.connect = player_connect_spy
    server.poll_server = poll_spy
    server.load_cdkey_token = (
        lambda p: calls["cdkey"].append(p) or "CDKEYTOK")
    server._load_flood_frames = (
        lambda p: calls["flood"].append(p) or [b"frame"])
    server.hydrogen.load = lambda: None
    session_mod.PlayerSession = FakeCreateSession

    def zero_calls(label):
        # Send seams only: cdkey/flood file loads
        # legitimately precede the flood_file and
        # bridge_db validators in tool_connect.
        check(all(not calls[k] for k in
                  ("dm", "player", "create", "poll")),
              f"send-side call on refusal: {label} {calls}")
        calls["cdkey"].clear()
        calls["flood"].clear()

    try:
        dm_base = {"host": "127.0.0.1", "public_id": "PUB",
                   "account": "acct", "character": "char1",
                   "password_file": pass_file,
                   "flood_file": "/tmp/flood.bin"}
        player_base = {"host": "127.0.0.1",
                       "public_id": "PUB",
                       "account": "acct",
                       "character": "char1",
                       "flood_file": "/tmp/flood.bin"}
        create_base = {"bic_file": bic_file,
                       "host": "127.0.0.1",
                       "public_id": "PUB",
                       "account": "acct",
                       "flood_file": "/tmp/flood.bin"}
        tools = [(server.tool_connect, "dm_connect",
                  dm_base),
                 (server.tool_player_connect,
                  "player_connect", player_base),
                 (server.tool_player_create,
                  "player_create", create_base)]

        # Port + timeout matrices, every connect tool.
        bad_ports = [True, 5122.9, 5122.0, 0, -1, 65536,
                     70000, [], {}, "soon", " 5121",
                     "5121 ", "+5121", "0x1401", "05121",
                     "5_121", NAN, INF]
        bad_timeouts = [True, 0, -5, NAN, INF, -INF, [],
                        {}, "soon", "nan", "inf", "-inf"]
        for fn, tool, base in tools:
            for v in bad_ports:
                refuse(fn, {**base, "port": v},
                       port_msg(tool, v))
                zero_calls(f"{tool} port {v!r}")
            for v in bad_timeouts:
                refuse(fn, {**base, "in_world_timeout": v},
                       timeout_msg(tool, v))
                zero_calls(f"{tool} timeout {v!r}")

        # String-field matrices per tool. cdkey_ini /
        # flood_file validate under tool name "connect"
        # (shared loader); bridge_db is dm-only.
        str_fields = {
            "dm_connect": [("host", "dm_connect"),
                           ("account", "dm_connect"),
                           ("public_id", "dm_connect"),
                           ("character", "dm_connect"),
                           ("password_file", "dm_connect"),
                           ("cdkey_ini", "connect"),
                           ("flood_file", "connect"),
                           ("bridge_db", "dm_connect")],
            "player_connect": [("host", "player_connect"),
                               ("account", "player_connect"),
                               ("public_id", "player_connect"),
                               ("character", "player_connect"),
                               ("password_file",
                                "player_connect"),
                               ("cdkey_ini", "connect"),
                               ("flood_file", "connect")],
            "player_create": [("bic_file", "player_create"),
                              ("host", "player_create"),
                              ("account", "player_create"),
                              ("public_id", "player_create"),
                              ("password_file",
                               "player_create"),
                              ("cdkey_ini", "connect"),
                              ("flood_file", "connect")],
        }
        for fn, tool, base in tools:
            for key, msg_tool in str_fields[tool]:
                for v in (123, True, [], {}):
                    refuse(fn, {**base, key: v},
                           str_msg(msg_tool, key, v))
                    zero_calls(f"{tool} {key} {v!r}")
                refuse(fn, {**base, key: "   "},
                       ws_msg(msg_tool, key))
                zero_calls(f"{tool} {key} whitespace")
                refuse(fn, {**base, key: SURR},
                       surr_msg(msg_tool, key, SURR))
                zero_calls(f"{tool} {key} surrogate")

        # Required-field refusals pin their own message
        # (empty/None/omitted all fall through to it).
        for empty in ("", None):
            args = {**dm_base, "host": empty}
            if empty is None:
                del args["host"]
            refuse(server.tool_connect, args,
                   "no server host: pass the 'host' "
                   "argument or set NWN_DM_HOST")
            args = {**dm_base, "public_id": empty}
            if empty is None:
                del args["public_id"]
            refuse(server.tool_connect, args,
                   "no public CD key id: pass 'public_id' "
                   "or set NWN_PUBLIC_ID (it is public "
                   "information, broadcast in cleartext "
                   "polls)")
            args = {**dm_base, "character": empty}
            if empty is None:
                del args["character"]
            refuse(server.tool_connect, args,
                   "DM entry needs a character resref: "
                   "pass 'character' or set "
                   "NWN_DM_CHARACTER - the DM vault list "
                   "is empty by construction, so there "
                   "is no default to fall back to")
            args = {**create_base, "bic_file": empty}
            if empty is None:
                del args["bic_file"]
            refuse(server.tool_player_create, args,
                   "player_create needs 'bic_file': the "
                   "path of the .bic to upload")
            zero_calls("required-field refusals")

        # dm_who: full matrix, zero polls on refusal.
        who_base = {"host": "127.0.0.1", "account": "acct",
                    "public_id": "PUB"}
        for v in bad_ports:
            refuse(server.tool_who, {**who_base, "port": v},
                   port_msg("dm_who", v))
        for key in ("host", "account", "public_id"):
            for v in (123, True, []):
                refuse(server.tool_who, {**who_base, key: v},
                       str_msg("dm_who", key, v))
            refuse(server.tool_who, {**who_base, key: "  "},
                   ws_msg("dm_who", key))
            refuse(server.tool_who, {**who_base, key: SURR},
                   surr_msg("dm_who", key, SURR))
        zero_calls("dm_who refusals")
        out = text_of(server.tool_who(
            {**who_base, "port": "5121"}))
        check(calls["poll"] == [
            (("127.0.0.1", 5121, "acct", "PUB"),
             {"timeout": 3.0})], f"poll call {calls}")
        check("Server: Srv (module: Mod, build: 1)" in out
              and "BNXR poll count byte: 2" in out, out)
        calls["poll"].clear()

        # Legal full shapes reach the seam exactly once
        # with resolved values (shipped defaults pinned:
        # port 5122, dm/player timeout 25.0, create 60.0).
        out = text_of(server.tool_connect(dict(dm_base)))
        check(calls["dm"] == [
            (("127.0.0.1", 5122, "acct", "PUB",
              "dummy-pw", "CDKEYTOK", [b"frame"]),
             {"in_world_timeout": 25.0,
              "character": "char1"})],
            f"dm connect call {calls['dm']}")
        check("Connected and in-world as DM 'acct'." in out
              and "at 127.0.0.1:5122" in out, out)
        out = text_of(server.tool_player_connect(
            {**player_base, "port": 1,
             "in_world_timeout": "0.001"}))
        check(calls["player"] == [
            (("127.0.0.1", 1, "acct", "PUB", "",
              "CDKEYTOK", [b"frame"]),
             {"in_world_timeout": 0.001,
              "character": "char1"})],
            f"player connect call {calls['player']}")
        check("at 127.0.0.1:1" in out, out)
        out = text_of(server.tool_player_create(
            {**create_base, "port": 65535}))
        check(calls["create"] == [
            (("127.0.0.1", 65535, "acct", "PUB", "",
              "CDKEYTOK", [b"frame"]),
             {"in_world_timeout": 60.0,
              "upload_bic": b"B" * 200})],
            f"create call {calls['create']}")
        check("at 127.0.0.1:65535" in out, out)
        for k in calls:
            calls[k].clear()

        # Env precedence: env fills omission, arg wins,
        # whitespace env is unset, bad env port refuses
        # with the env value in the message.
        os.environ["NWN_DM_HOST"] = "envhost"
        os.environ["NWN_DM_PORT"] = "6001"
        os.environ["NWN_IN_WORLD_TIMEOUT"] = "7.5"
        args = {k: v for k, v in dm_base.items()
                if k != "host"}
        server.tool_connect(args)
        a, k = calls["dm"][-1]
        check(a[0] == "envhost" and a[1] == 6001
              and k["in_world_timeout"] == 7.5,
              f"env fill {calls['dm']}")
        server.tool_connect({**dm_base, "port": 6002,
                             "in_world_timeout": 9})
        a, k = calls["dm"][-1]
        check(a[0] == "127.0.0.1" and a[1] == 6002
              and k["in_world_timeout"] == 9.0,
              f"arg wins {calls['dm']}")
        os.environ["NWN_DM_PORT"] = "bogus"
        refuse(server.tool_connect, dict(dm_base),
               port_msg("dm_connect", "bogus"))
        os.environ["NWN_DM_HOST"] = "   "
        os.environ["NWN_DM_PORT"] = "6001"
        refuse(server.tool_connect, args,
               "no server host: pass the 'host' "
               "argument or set NWN_DM_HOST")
        for k in ("NWN_DM_HOST", "NWN_DM_PORT",
                  "NWN_IN_WORLD_TIMEOUT"):
            del os.environ[k]
        for k in calls:
            calls[k].clear()

        # Direct port/timeout/string helper pins:
        # boundaries, fallback order, bad fallback,
        # empty-string fallback, strip semantics.
        check(server._connect_port({"port": 1}, "t") == 1,
              "port 1 legal")
        check(server._connect_port(
            {"port": 65535}, "t") == 65535, "port max")
        check(server._connect_port(
            {"port": "5121"}, "t") == 5121, "port string")
        check(server._connect_port({}, "t") == 5122,
              "port shipped default")
        check(server._connect_port(
            {"port": None}, "t", None, "", "5123") == 5123,
            "fallback order skips None/empty")
        check(server._connect_port(
            {"port": ""}, "t", "5123", "5124") == 5123,
            "first fallback wins")
        refuse(lambda a: server._connect_port(a, "t",
                                              "bogus"),
               {}, port_msg("t", "bogus"))
        check(server._connect_timeout(
            {"in_world_timeout": "30"}, "t",
            "NWN_IN_WORLD_TIMEOUT", 25.0) == 30.0,
            "timeout string")
        check(server._connect_timeout(
            {"in_world_timeout": ""}, "t",
            "NWN_IN_WORLD_TIMEOUT", 25.0) == 25.0,
            "timeout empty falls back")
        check(server._connect_timeout(
            {}, "t", "NWN_IN_WORLD_TIMEOUT", 25.0) == 25.0,
            "timeout default literal")
        os.environ["NWN_IN_WORLD_TIMEOUT"] = "3.25"
        check(server._connect_timeout(
            {}, "t", "NWN_IN_WORLD_TIMEOUT", 25.0) == 3.25,
            "timeout env")
        del os.environ["NWN_IN_WORLD_TIMEOUT"]
        check(server._str_arg({"host": ""}, "host", "t")
              is None, "str empty is omission")
        check(server._str_arg({"host": " h "}, "host", "t")
              == " h ", "str_arg keeps whitespace")
        check(server._connect_str_arg(
            {"host": " h "}, "host", "t") == "h",
            "connect str strips")
        check(server._connect_str_arg(
            {"host": None}, "host", "t") is None,
            "connect str None omission")
        refuse(lambda a: server._connect_str_arg(
            a, "host", "t"), {"host": " \t"},
            ws_msg("t", "host"))

        # World config: full dict pin, symmetric entry
        # matrix, env legs.
        check(server._player_world_config(
            {}, "acct", "Char") is None, "no db, no cfg")
        cfg = server._player_world_config(
            {"world_db": "~/x.db", "entry_x": 0,
             "entry_y": "12.5"}, "acct", "Char")
        check(cfg == {
            "db": os.path.expanduser("~/x.db"),
            "account": "acct", "charname": "Char",
            "bridge_tag": None,
            "entry_area": "dmfi_start_area",
            "entry_x": 0.0, "entry_y": 12.5},
            f"full cfg {cfg}")
        cfg = server._player_world_config(
            {"world_db": "/tmp/x.db"}, "acct", "Char")
        check(cfg["entry_x"] == 54.0
              and cfg["entry_y"] == 34.0,
              f"entry shipped defaults {cfg}")
        for key in ("entry_x", "entry_y"):
            for v in (True, [], {}, "soon", 10 ** 400):
                refuse(
                    lambda a: server._player_world_config(
                        a, "acct", "Char"),
                    {"world_db": "/tmp/x.db", key: v},
                    f"player_connect {key!r} must be a "
                    f"finite number, got {v!r}")
            for v in (NAN, INF, -INF, "nan", "inf",
                      "-inf", 1e39, -1e39):
                refuse(
                    lambda a: server._player_world_config(
                        a, "acct", "Char"),
                    {"world_db": "/tmp/x.db", key: v},
                    f"player_connect {key!r} must be a "
                    f"finite number within float32 "
                    f"range, got {v!r}")
            cfg = server._player_world_config(
                {"world_db": "/tmp/x.db",
                 key: server._FLOAT32_MAX}, "acct", "Char")
            check(cfg[key] == server._FLOAT32_MAX,
                  f"{key} float32 max legal")
        for key in ("world_db", "bridge_tag", "entry_area"):
            for v in (123, True, []):
                refuse(
                    lambda a: server._player_world_config(
                        a, "acct", "Char"),
                    {"world_db": "/tmp/x.db", key: v},
                    str_msg("player_connect", key, v))
            refuse(lambda a: server._player_world_config(
                       a, "acct", "Char"),
                   {"world_db": "/tmp/x.db", key: "  "},
                   ws_msg("player_connect", key))
            refuse(lambda a: server._player_world_config(
                       a, "acct", "Char"),
                   {"world_db": "/tmp/x.db", key: SURR},
                   surr_msg("player_connect", key, SURR))
        os.environ["NWN_PLAYER_WORLD_DB"] = "/tmp/env.db"
        os.environ["NWN_PLAYER_ENTRY_X"] = "11.5"
        os.environ["NWN_PLAYER_ENTRY_AREA"] = "env_area"
        cfg = server._player_world_config(
            {"entry_x": ""}, "acct", "Char")
        check(cfg["db"] == "/tmp/env.db"
              and cfg["entry_x"] == 11.5
              and cfg["entry_area"] == "env_area",
              f"world env legs {cfg}")
        for k in ("NWN_PLAYER_WORLD_DB",
                  "NWN_PLAYER_ENTRY_X",
                  "NWN_PLAYER_ENTRY_AREA"):
            del os.environ[k]

        # Seat events: recording double, every field
        # and branch.
        class Sess:
            def __init__(self):
                self.seen = []

            def configure_events(self, config, sink):
                self.seen.append((config, sink))

        def seat(args, dm=True, prefix="NWN_DM",
                 default="acct-dm"):
            sess = Sess()
            sink = server._configure_seat_events(
                sess, prefix, args, default, dm=dm)
            return sess, sink

        def seat_refuse(args, msg, dm=True):
            sess = Sess()
            try:
                server._configure_seat_events(
                    sess, "NWN_DM", args, "acct-dm", dm=dm)
            except server.ToolError as e:
                check(str(e) == msg, f"{e!s} != {msg!r}")
            else:
                raise AssertionError(
                    f"seat events accepted {args!r}")
            check(sess.seen == [],
                  f"configure called on refusal {args!r}")

        ev = {"events_file": events_file}
        seat_refuse({"events_file": 123},
                    str_msg("connect", "events_file", 123))
        seat_refuse({"events_file": "  "},
                    ws_msg("connect", "events_file"))
        seat_refuse({"events_file": SURR},
                    surr_msg("connect", "events_file", SURR))
        seat_refuse({**ev, "seat_name": []},
                    str_msg("connect", "seat_name", []))
        seat_refuse({**ev, "seat_name": "  "},
                    ws_msg("connect", "seat_name"))
        for key in ("own_names", "mention_names"):
            seat_refuse({**ev, key: ["A"]},
                        str_msg("connect", key, ["A"]))
            seat_refuse({**ev, key: SURR},
                        surr_msg("connect", key, SURR))
        seat_refuse({**ev, "always_channels": 7},
                    str_msg("connect", "always_channels", 7))
        seat_refuse({**ev, "always_channels": SURR},
                    surr_msg("connect", "always_channels",
                             SURR))
        seat_refuse({**ev, "mention": "yes"},
                    "connect 'mention' must be a boolean, "
                    "got 'yes'")
        seat_refuse({**ev, "mention": 1},
                    "connect 'mention' must be a boolean, "
                    "got 1")
        # Fields validate even with emission off.
        seat_refuse({"seat_name": "  "},
                    ws_msg("connect", "seat_name"))
        seat_refuse({"mention": "yes"},
                    "connect 'mention' must be a boolean, "
                    "got 'yes'")

        # Detach pin: no file, explicit (None, None).
        sess, sink = seat({})
        check(sink is None
              and sess.seen == [(None, None)],
              f"detach {sess.seen}")
        sess, sink = seat({"events_file": ""})
        check(sess.seen == [(None, None)],
              f"empty file detaches {sess.seen}")

        # Valid attach: full config pin, sink identity.
        sess, sink = seat({**ev, "seat_name": " myseat ",
                           "own_names": "Alice, Bob",
                           "always_channels": "tell",
                           "mention": True})
        check(len(sess.seen) == 1
              and sess.seen[0][1] is sink
              and sink is not None, f"attach {sess.seen}")
        cfg = sess.seen[0][0]
        check(cfg.seat == "myseat"
              and cfg.own_names == ("Alice", "Bob")
              and cfg.mention_names == ("Alice", "Bob")
              and cfg.always_channels == frozenset(
                  ("tell",))
              and cfg.mention is True,
              f"seat cfg {cfg}")
        # Explicit empty lists clear, not fall back.
        sess, _ = seat({**ev, "own_names": "",
                        "mention_names": "",
                        "always_channels": ""})
        cfg = sess.seen[0][0]
        check(cfg.own_names == ()
              and cfg.mention_names == ()
              and cfg.always_channels == frozenset(),
              f"explicit clear {cfg}")
        # Player prefix defaults: seat default carried.
        sess, _ = seat(ev, dm=False, prefix="NWN_PLAYER",
                       default="acct-player")
        check(sess.seen[0][0].seat == "acct-player",
              f"player seat default {sess.seen}")
        # Arg beats env; env fills omission.
        os.environ["NWN_DM_SEAT_NAME"] = "envseat"
        os.environ["NWN_DM_OWN_NAMES"] = "EnvName"
        sess, _ = seat(ev)
        cfg = sess.seen[0][0]
        check(cfg.seat == "envseat"
              and cfg.own_names == ("EnvName",),
              f"seat env fill {cfg}")
        sess, _ = seat({**ev, "seat_name": "argseat",
                        "own_names": "ArgName"})
        cfg = sess.seen[0][0]
        check(cfg.seat == "argseat"
              and cfg.own_names == ("ArgName",),
              f"seat arg wins {cfg}")
        del os.environ["NWN_DM_SEAT_NAME"]
        del os.environ["NWN_DM_OWN_NAMES"]
    finally:
        server.CTX.session.connect = orig["dm_connect"]
        server.CTX.player.connect = orig["player_connect"]
        server.poll_server = orig["poll"]
        server.load_cdkey_token = orig["cdkey"]
        server._load_flood_frames = orig["flood"]
        server.hydrogen.load = orig["hydrogen"]
        session_mod.PlayerSession = orig["create_cls"]
        server.CTX.bridge_db = orig["bridge_db"]
        server.CTX.player_world = orig["player_world"]
        server.CTX.session.configure_events(
            *orig["dm_events"])
        server.CTX.player.configure_events(
            *orig["player_events"])
        for k in [k for k in list(os.environ)
                  if k.startswith("NWN_")]:
            del os.environ[k]
        os.environ.update(saved_env)

    # Env restore verified, not assumed.
    check(all(os.environ.get(k) == v
              for k, v in saved_env.items()),
          "env restore")
    print(f"test_connect_validators: ok "
          f"({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
