#!/usr/bin/env python3
"""server.py connect/config residual (#306): a failed
connect must not mutate standing state (bridge DB, seat
events), the bridge DB must be clearable/re-pointable,
seat-event config builds exactly one sink with one
arg > env > default precedence, an empty flood file
refuses, password files are shape-validated, and
whitespace-only connect strings refuse instead of
flowing through as real values.

Run: python3 tests/test_connect_config_306_residual.py
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "src"))

from nwn_dm_mcp import events, server  # noqa: E402
from nwn_dm_mcp.session import SessionError  # noqa: E402

ENV_KEYS = [k for k in list(os.environ)
            if k.startswith("NWN_")]


class StubSession:
    def __init__(self, fail=False):
        self.event_config = None
        self.event_sink = None
        self.fail = fail
        self.seen = None

    def configure_events(self, config, sink):
        self.event_config = config
        self.event_sink = sink

    def connect(self, *a, **kw):
        self.seen = (a, kw)
        if self.fail:
            raise SessionError("login refused (stub)")
        return {"server_name": "stub", "module": "stub",
                "characters": [],
                "selected_character": kw.get("character"),
                "ifo_confirmed": False,
                "phase": "in-world", "state": "in-world",
                "last_error": None}


def write(d, name, text):
    p = os.path.join(d, name)
    with open(p, "w") as f:
        f.write(text)
    return p


def base_args(d, **extra):
    args = {
        "host": "127.0.0.1", "public_id": "PUB",
        "account": "acct", "character": "hero",
        "password_file": write(d, "pass", "secret\n"),
        "cdkey_ini": write(
            d, "cdkey.ini",
            # Synthetic 41-char stored-key shape (#339).
            "[CDKEY]\nKey1=ABCDE-12345-FGHIJ-67890-"
            "KLMNP-QRSTU-VWXYZ\n"),
        "flood_file": write(d, "flood", "aabb\nccdd\n"),
    }
    args.update(extra)
    return args


def expect_tool_error(fn, args, needle=None):
    try:
        fn(args)
    except server.ToolError as e:
        if needle:
            assert needle in str(e), (needle, str(e))
        return str(e)
    raise AssertionError(f"{fn.__name__} accepted {args!r}")


def main():
    saved_env = {k: os.environ.pop(k) for k in ENV_KEYS}
    saved = (server.CTX.session, server.CTX.player,
             server.CTX.bridge_db, server.hydrogen.load)
    server.hydrogen.load = lambda: None
    try:
        with tempfile.TemporaryDirectory() as d:
            # 1. Failed DM connect leaves bridge DB and
            # seat events exactly as they were.
            stub = StubSession(fail=True)
            old_cfg = events.SeatEventConfig(seat="old-seat")
            old_sink = events.EventSink()
            stub.configure_events(old_cfg, old_sink)
            server.CTX.session = stub
            server.CTX.bridge_db = "/old/bridge.db"
            ev = os.path.join(d, "new-events.jsonl")
            expect_tool_error(
                server.tool_connect,
                base_args(d, bridge_db="/new/bridge.db",
                          events_file=ev,
                          seat_name="new-seat"),
                "login refused")
            assert server.CTX.bridge_db == "/old/bridge.db", \
                server.CTX.bridge_db
            assert stub.event_config is old_cfg
            assert stub.event_sink is old_sink

            # Character fail-fast also mutates nothing.
            args = base_args(d, bridge_db="/new/bridge.db",
                             events_file=ev)
            del args["character"]
            expect_tool_error(server.tool_connect, args,
                              "character")
            assert server.CTX.bridge_db == "/old/bridge.db"
            assert stub.event_config is old_cfg

            # 2. Successful connect commits; explicit
            # empty bridge_db clears (env does not
            # resurrect it); absent bridge_db resolves
            # env fresh at use time.
            stub = StubSession()
            server.CTX.session = stub
            os.environ["NWN_BRIDGE_DB"] = "/env/bridge.db"
            server.tool_connect(
                base_args(d, bridge_db="/arg/bridge.db"))
            assert server._bridge_db() == "/arg/bridge.db"
            server.tool_connect(base_args(d, bridge_db=""))
            assert server._bridge_db() is None, \
                server._bridge_db()
            server.tool_connect(base_args(d))
            assert server._bridge_db() == "/env/bridge.db"
            os.environ["NWN_BRIDGE_DB"] = "/env2/bridge.db"
            assert server._bridge_db() == "/env2/bridge.db"
            del os.environ["NWN_BRIDGE_DB"]
            assert server._bridge_db() is None

            # 3. One sink, one precedence: env fields
            # apply even when the file came from args;
            # arg fields win over env; exactly one
            # EventSink is constructed.
            os.environ["NWN_DM_EVENTS_FILE"] = \
                os.path.join(d, "env-events.jsonl")
            os.environ["NWN_DM_OWN_NAMES"] = "Env Own"
            os.environ["NWN_DM_ALWAYS_CHANNELS"] = "tell"
            os.environ["NWN_DM_MENTION"] = "0"
            made = []
            real_sink = server.EventSink

            def counting_sink(path=None):
                made.append(path)
                return real_sink(path)

            server.EventSink = counting_sink
            try:
                stub = StubSession()
                server.CTX.session = stub
                server.tool_connect(base_args(
                    d, events_file=ev, seat_name="arg-seat"))
                assert made == [ev], made
                cfg = stub.event_config
                assert cfg.seat == "arg-seat", cfg
                assert cfg.own_names == ("Env Own",), cfg
                assert cfg.always_channels == \
                    frozenset({"tell"}), cfg
                assert cfg.mention is False, cfg
                # Arg-side always_channels / mention and
                # explicit empty name lists clear.
                server.tool_connect(base_args(
                    d, events_file=ev, own_names=" , ",
                    mention_names="",
                    always_channels="shout, tell",
                    mention=True))
                cfg = stub.event_config
                assert cfg.own_names == (), cfg
                assert cfg.mention_names == (), cfg
                assert cfg.always_channels == \
                    frozenset({"shout", "tell"}), cfg
                assert cfg.mention is True, cfg
                # Unknown channel refuses, state intact.
                before = stub.event_config
                expect_tool_error(
                    server.tool_connect,
                    base_args(d, events_file=ev,
                              always_channels="bogus"),
                    "unknown channel")
                assert stub.event_config is before
                # Non-bool mention refuses.
                expect_tool_error(
                    server.tool_connect,
                    base_args(d, events_file=ev,
                              mention="yes"),
                    "mention")
            finally:
                server.EventSink = real_sink
                for k in ("NWN_DM_EVENTS_FILE",
                          "NWN_DM_OWN_NAMES",
                          "NWN_DM_ALWAYS_CHANNELS",
                          "NWN_DM_MENTION"):
                    os.environ.pop(k, None)

            # 4. Empty / oversize flood refuses (DM and
            # the shared player loader).
            stub = StubSession()
            server.CTX.session = stub
            expect_tool_error(
                server.tool_connect,
                base_args(d, flood_file=write(
                    d, "flood-empty", "\n  \n")),
                "no frames")
            assert stub.seen is None
            expect_tool_error(
                server.tool_connect,
                base_args(d, flood_file=write(
                    d, "flood-many", "aa\n" * 9000)),
                "flood")
            expect_tool_error(
                server.tool_connect,
                base_args(d, flood_file=write(
                    d, "flood-wide", "aa" * 70000 + "\n")),
                "flood")

            # 5. Password file shape: multi-line and
            # oversize refuse; edge spaces are part of
            # the password and survive; one trailing
            # newline is the file terminator.
            expect_tool_error(
                server.tool_connect,
                base_args(d, password_file=write(
                    d, "pass2", "one\ntwo\n")),
                "password")
            expect_tool_error(
                server.tool_connect,
                base_args(d, password_file=write(
                    d, "pass3", "x" * 5000 + "\n")),
                "password")
            stub = StubSession()
            server.CTX.session = stub
            server.tool_connect(base_args(
                d, password_file=write(d, "pass4",
                                       " spaced \n")))
            assert stub.seen[0][4] == " spaced ", stub.seen
            # Player twin: multi-line refuses too.
            pstub = StubSession()
            server.CTX.player = pstub
            pargs = base_args(d, password_file=write(
                d, "ppass", "one\ntwo\n"))
            del pargs["character"]
            expect_tool_error(server.tool_player_connect,
                              pargs, "password")
            # Failed player connect restores seat events.
            pstub = StubSession(fail=True)
            pstub.configure_events(old_cfg, old_sink)
            server.CTX.player = pstub
            pargs = base_args(d, events_file=ev)
            del pargs["character"]
            expect_tool_error(server.tool_player_connect,
                              pargs, "login refused")
            assert pstub.event_config is old_cfg
            assert pstub.event_sink is old_sink

            # 6. Whitespace-only connect strings refuse;
            # padded values strip. Env whitespace is
            # unset, not a value.
            for extra in ({"host": " "}, {"account": "  "},
                          {"public_id": "\t"},
                          {"character": " "},
                          {"bridge_db": " "},
                          {"events_file": " "},
                          {"seat_name": " "},
                          {"flood_file": " "},
                          {"password_file": " "}):
                expect_tool_error(
                    server.tool_connect,
                    base_args(d, **extra), "whitespace")
            stub = StubSession()
            server.CTX.session = stub
            server.tool_connect(base_args(
                d, host=" 127.0.0.1 ", account=" acct "))
            assert stub.seen[0][0] == "127.0.0.1"
            assert stub.seen[0][2] == "acct"
            os.environ["NWN_DM_HOST"] = "   "
            args = base_args(d)
            del args["host"]
            expect_tool_error(server.tool_connect, args,
                              "no server host")
            del os.environ["NWN_DM_HOST"]
            # Whitespace-only env events file is off,
            # not a file named space.
            os.environ["NWN_DM_EVENTS_FILE"] = " "
            stub = StubSession()
            server.CTX.session = stub
            server.tool_connect(base_args(d))
            assert stub.event_config is None
            assert not os.path.exists(
                os.path.join(d, " "))
            del os.environ["NWN_DM_EVENTS_FILE"]

            # 7. events helpers: whitespace channels
            # keep the default set; config fields build
            # without a sink.
            os.environ["EV306_ALWAYS_CHANNELS"] = "  "
            cfg = events.config_fields_from_env(
                "EV306", "seat", dm=False)
            assert cfg.always_channels == \
                events.PLAYER_ALWAYS_CHANNELS, cfg
            del os.environ["EV306_ALWAYS_CHANNELS"]
    finally:
        (server.CTX.session, server.CTX.player,
         server.CTX.bridge_db,
         server.hydrogen.load) = saved
        for k in [k for k in os.environ
                  if k.startswith("NWN_")]:
            del os.environ[k]
        os.environ.update(saved_env)
    print("test_connect_config_306_residual: PASS")


if __name__ == "__main__":
    main()
