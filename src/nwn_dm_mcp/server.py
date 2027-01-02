"""MCP server for the NWN:EE DM session core.

Transports:
  stdio  newline-delimited JSON-RPC 2.0 on stdin/stdout (the MCP
         stdio convention).
  http   POST-based JSON-RPC 2.0 over HTTP (--http), for hosting
         the server next to the game server and reaching it over
         a private network. Requires a bearer token from the
         NWN_MCP_TOKEN environment variable on every request
         (constant-time comparison); without a token configured
         the HTTP transport refuses to start. Bind the address
         with --bind / NWN_MCP_BIND (default 127.0.0.1) - bind a
         private-network interface, never a public one.

The implementation is deliberately minimal and dependency-free
(the official SDK's API churned under us; the protocol surface
needed here - initialize, ping, tools/list, tools/call - is
small and stable). On stdio, stdout carries ONLY JSON-RPC
messages; diagnostics go to stderr.

Tools:
  wire-side (session core): dm_connect, dm_disconnect, dm_status,
                            dm_who, dm_roster, dm_say, dm_chat
  bridge-side (SQLite):     dm_jump, dm_spawn, dm_freeze,
                            dm_inspect, dm_give,
                            dm_area_objects, dm_pcattack
  player (session core):    player_connect, player_disconnect,
                            player_status, player_say,
                            player_chat, player_invite,
                            player_accept, player_use,
                            player_examine, player_dialog,
                            player_dialog_reply,
                            player_rest, player_cast,
                            player_cast_spell_like,
                            player_resolve_tag,
                            player_memorize

Configuration is by tool argument or environment variable, never
hardcoded: NWN_DM_HOST, NWN_DM_PORT, NWN_ACCOUNT, NWN_PUBLIC_ID,
NWN_DM_PASS_FILE, NWN_PLAYER_PASS_FILE, NWN_CDKEY_INI,
NWN_FLOOD_FILE, NWN_BRIDGE_DB,
plus HYDROGEN_LIB for the pre-overhaul LibHydrogen build.

Seat event emission (events.py) is configured per session with
the NWN_DM_* / NWN_PLAYER_* families: <prefix>_EVENTS_FILE (the
switch), <prefix>_SEAT_NAME, <prefix>_OWN_NAMES,
<prefix>_MENTION_NAMES, <prefix>_ALWAYS_CHANNELS,
<prefix>_MENTION - or the matching connect arguments.
"""
import argparse
import hmac
import json
import os
import sqlite3
import sys
import threading
import time

from . import __version__, hydrogen
from .bridge import (AREA_OBJECT_TYPES, BridgeError, BridgeQueue,
                     parse_area_objects_result,
                     parse_inspect_result)
from .events import (EventSink, SeatEventConfig,
                     config_fields_from_env,
                     parse_always_channels)
from .poll import poll_server
from .protocol import (load_cdkey_token,
                       resolve_quickchat_voice_id)
from .session import DMSession, PlayerSession, SessionError

PROTOCOL_VERSION = "2025-03-26"
# Versions this server actually speaks (#351): an
# unknown client version negotiates DOWN to ours
# instead of being echoed back as if agreed.
KNOWN_PROTOCOL_VERSIONS = frozenset({
    "2024-11-05", "2025-03-26", "2025-06-18",
})


class ToolError(Exception):
    """A tool failure whose message is shown to the caller."""


class Context:

    def __init__(self):
        self.session = DMSession()
        self.player = PlayerSession()
        # Bridge DB tri-state (#306): a path string set by
        # a successful dm_connect, False for explicitly
        # cleared (bridge_db=""), or None for unset - in
        # which case NWN_BRIDGE_DB is read fresh at use
        # time. Capturing the env at import made a changed
        # NWN_BRIDGE_DB silently ignored for the life of
        # the process and left no spelling for "no DB".
        self.bridge_db = None
        # Player-seat world state, resolved at player_connect
        # (see _player_world_config): account/character plus
        # the module world-DB placement + bridge movement
        # configuration for the connected seat.
        self.player_world = None


CTX = Context()


def _env(name):
    # Whitespace-only env is unset, not a value: a host
    # or path of " " flowed through as real and failed
    # far from its cause (#306). Values strip - none of
    # the env-configured fields carry meaningful edge
    # whitespace.
    v = (os.environ.get(name) or "").strip()
    return v or None


def _bridge_db():
    """The bridge DB in force: the path a successful
    dm_connect committed, None when explicitly cleared,
    else NWN_BRIDGE_DB read fresh (#306)."""
    if isinstance(CTX.bridge_db, str) and CTX.bridge_db:
        return CTX.bridge_db
    if CTX.bridge_db is False:
        return None
    return _env("NWN_BRIDGE_DB")


def _name_list_arg(args, key):
    """An explicitly passed name-list argument, parsed.
    None when the argument is absent (env/default then
    apply); an explicitly empty list parses to () and
    CLEARS - it used to fall back to env/config, so
    there was no way to clear names on reconnect (#306).
    """
    if key not in args or args[key] is None:
        return None
    value = args[key]
    if not isinstance(value, str):
        raise ToolError(
            f"connect {key!r} must be a string, "
            f"got {value!r}")
    _refuse_lone_surrogates(value, "connect", key)
    return tuple(n.strip() for n in value.split(",")
                 if n.strip())


def _configure_seat_events(session, prefix, args, seat_default,
                           dm):
    """Attach a seat's frame-time event emission (events.py)
    from connect arguments or environment, before connect.
    One precedence for every field: arg > env > default.

        events_file    arg or <prefix>_EVENTS_FILE - the
                       switch; unset means emission off
        seat_name      arg or <prefix>_SEAT_NAME
        own_names      arg (comma list) or <prefix>_OWN_NAMES
        mention_names  arg (comma list) or
                       <prefix>_MENTION_NAMES (default: own)
        always_channels arg (comma list) or
                       <prefix>_ALWAYS_CHANNELS
        mention        arg (bool) or <prefix>_MENTION

    An explicitly empty own_names/mention_names/
    always_channels list clears that field. Exactly one
    sink is built, for the resolved path: the env sink
    used to be constructed (makedirs + full scan) and
    thrown away, and env fields vanished when the file
    came from an argument (#306).

    Reconfigures on every connect, so a reconnect picks up
    the current configuration; with no events file the
    session is explicitly detached. Raises ToolError on
    a bad field; the caller stages/restores around it."""
    # Fields validate even when emission is off: a
    # whitespace seat_name or bogus channel passed
    # alongside no events file is still a refused
    # connect argument, not a silent no-op.
    path = _connect_str_arg(args, "events_file",
                            "connect") \
        or _env(f"{prefix}_EVENTS_FILE")
    seat_arg = _connect_str_arg(args, "seat_name",
                                "connect")
    try:
        env_config = config_fields_from_env(
            prefix, seat_default, dm)
    except ValueError as e:
        raise ToolError(str(e))
    own = _name_list_arg(args, "own_names")
    if own is None:
        own = env_config.own_names
    mentions = _name_list_arg(args, "mention_names")
    if mentions is None:
        if f"{prefix}_MENTION_NAMES" in os.environ:
            mentions = env_config.mention_names
        else:
            mentions = own
    always = env_config.always_channels
    if "always_channels" in args \
            and args["always_channels"] is not None:
        raw = args["always_channels"]
        if not isinstance(raw, str):
            raise ToolError(
                f"connect 'always_channels' must be a "
                f"string, got {raw!r}")
        _refuse_lone_surrogates(raw, "connect",
                                "always_channels")
        if raw.strip().strip(",").strip():
            try:
                always = parse_always_channels(raw, dm)
            except ValueError as e:
                raise ToolError(str(e))
        else:
            always = frozenset()
    mention = env_config.mention
    if "mention" in args and args["mention"] is not None:
        if not isinstance(args["mention"], bool):
            raise ToolError(
                f"connect 'mention' must be a boolean, "
                f"got {args['mention']!r}")
        mention = args["mention"]
    if not path:
        session.configure_events(None, None)
        return None
    config = SeatEventConfig(
        seat=seat_arg or env_config.seat,
        own_names=own, mention_names=mentions,
        always_channels=always,
        mention=mention,
        emit_joins=env_config.emit_joins,
        emit_party=env_config.emit_party)
    sink = EventSink(path)
    session.configure_events(config, sink)
    return sink


def _seat_events_line(se):
    dropped = f", {se['dropped']} dropped" if se["dropped"] \
        else ""
    evicted = f", {se['evicted']} mirror-evicted" \
        if se.get("evicted") else ""
    return (f"Seat events: {se['file']} "
            f"(last seq {se['last_seq']}, "
            f"{se['emitted']} emitted{dropped}{evicted})")


def _text(s, is_error=False):
    # Tool/exception text is the last echo surface the
    # envelope fix (#190) did not cover: a handler
    # raising with a client string in the message, or
    # returning game text carrying one, put a lone-
    # surrogate escape on the wire that no strict
    # reader can decode. Sanitize at this choke point
    # (_safe_echo is defined with the envelope code
    # below; resolved at call time) (#107).
    if not isinstance(s, str):
        # A non-str result passed through untouched and
        # killed json.dumps in both transports AFTER the
        # tool ran - lost reply, retry shape (#351).
        s = str(s)
    s = _safe_echo(s)
    return {"content": [{"type": "text", "text": s}],
            "isError": is_error}


# Password/flood file caps (#306): both files are small
# by construction; an unbounded read hex-decoded the
# whole flood file into memory and a multi-line password
# file sent a password containing a newline.
_PASSWORD_FILE_CAP = 4096
_FLOOD_FILE_CAP = 8 * 1024 * 1024
_FLOOD_FRAME_CAP = 8192
_FLOOD_FRAME_BYTES_CAP = 65536


def _read_password_file(pass_file, label):
    """Read a one-line password file. One trailing
    newline (CRLF or LF) is the file terminator; edge
    spaces are part of the password and survive. A
    second line, a NUL, or an oversize file refuses
    instead of sending a mangled password (#306). The
    value itself never appears in an error."""
    try:
        with open(pass_file, "rb") as f:
            raw = f.read(_PASSWORD_FILE_CAP + 1)
    except OSError as e:
        raise ToolError(f"cannot read {label} password file "
                        f"{pass_file}: {e.strerror or e}")
    if len(raw) > _PASSWORD_FILE_CAP:
        raise ToolError(
            f"{label} password file {pass_file} is over "
            f"{_PASSWORD_FILE_CAP} bytes - not a one-line "
            f"password file")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise ToolError(
            f"{label} password file {pass_file} is not "
            f"valid UTF-8 text") from None
    if text.endswith("\r\n"):
        text = text[:-2]
    elif text.endswith(("\n", "\r")):
        text = text[:-1]
    if "\n" in text or "\r" in text or "\x00" in text:
        raise ToolError(
            f"{label} password file {pass_file} holds "
            f"more than one line - refusing to send a "
            f"password containing a newline")
    return text


def _load_flood_frames(flood_file):
    """Load the settings-flood hex file, bounded. A
    named file with zero frames refuses: it passed the
    required-flood gate and idled in the lobby, the
    exact failure the gate exists to prevent (#306)."""
    try:
        with open(os.path.expanduser(flood_file),
                  "rb") as f:
            raw = f.read(_FLOOD_FILE_CAP + 1)
    except OSError as e:
        raise ToolError(
            f"cannot read flood file {flood_file}: {e}")
    if len(raw) > _FLOOD_FILE_CAP:
        raise ToolError(
            f"flood file {flood_file} is over "
            f"{_FLOOD_FILE_CAP} bytes - not a settings "
            f"flood capture")
    try:
        lines = [ln.strip()
                 for ln in raw.decode("utf-8").splitlines()
                 if ln.strip()]
    except UnicodeDecodeError:
        raise ToolError(
            f"flood file {flood_file} is not valid "
            f"UTF-8 hex text") from None
    if not lines:
        raise ToolError(
            f"flood file {flood_file} holds no frames - "
            f"the flood replay is required, without it "
            f"the server never sends the character "
            f"message and the session idles in the lobby")
    if len(lines) > _FLOOD_FRAME_CAP:
        raise ToolError(
            f"flood file {flood_file} holds "
            f"{len(lines)} frames, over the "
            f"{_FLOOD_FRAME_CAP}-frame cap")
    frames = []
    for ln in lines:
        try:
            frame = bytes.fromhex(ln)
        except ValueError as e:
            raise ToolError(
                f"cannot read flood file {flood_file}: {e}")
        if len(frame) > _FLOOD_FRAME_BYTES_CAP:
            raise ToolError(
                f"flood file {flood_file} holds a "
                f"{len(frame)}-byte frame, over the "
                f"{_FLOOD_FRAME_BYTES_CAP}-byte cap")
        frames.append(frame)
    return frames


# ------------------------------------------------------------------ tools


def tool_connect(args):
    host = _connect_str_arg(args, "host", "dm_connect") \
        or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' argument "
                        "or set NWN_DM_HOST")
    port = _connect_port(args, "dm_connect",
                         _env("NWN_DM_PORT"))
    account = _connect_str_arg(args, "account", "dm_connect") \
        or _env("NWN_ACCOUNT") or "dm"
    public_id = _connect_str_arg(args, "public_id",
                                 "dm_connect") \
        or _env("NWN_PUBLIC_ID")
    in_world_timeout = _connect_timeout(
        args, "dm_connect", "NWN_IN_WORLD_TIMEOUT", 25.0)
    character = _connect_str_arg(args, "character",
                                 "dm_connect") \
        or _env("NWN_DM_CHARACTER")
    if not public_id:
        raise ToolError("no public CD key id: pass 'public_id' or "
                        "set NWN_PUBLIC_ID (it is public "
                        "information, broadcast in cleartext polls)")
    if not character:
        # Fail fast, before anything is staged: the DM
        # vault list is empty by construction on this
        # build, so without a configured character the
        # direct load is never sent and the session
        # idles in the lobby until the in-world timeout
        # (Dec 3, 2026).
        raise ToolError(
            "DM entry needs a character resref: pass "
            "'character' or set NWN_DM_CHARACTER - the DM "
            "vault list is empty by construction, so there "
            "is no default to fall back to")
    pass_file = os.path.expanduser(
        _connect_str_arg(args, "password_file", "dm_connect")
        or _env("NWN_DM_PASS_FILE")
        or "~/.nwn-dm-pass")
    password = _read_password_file(pass_file, "DM")
    if not password:
        raise ToolError(f"DM password file {pass_file} is empty; "
                        "the server silently drops passwordless "
                        "logins")
    cdkey_ini = os.path.expanduser(
        _connect_str_arg(args, "cdkey_ini", "connect")
        or _env("NWN_CDKEY_INI")
        or "~/.local/share/Neverwinter Nights/cdkey.ini")
    try:
        cdkey = load_cdkey_token(cdkey_ini)
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot load CD key from {cdkey_ini}: {e}")
    flood_file = _connect_str_arg(args, "flood_file",
                                  "connect") \
        or _env("NWN_FLOOD_FILE")
    if not flood_file:
        raise ToolError(
            "no settings-flood file: pass 'flood_file' or set "
            "NWN_FLOOD_FILE. The flood replay is required - "
            "without it the server never sends the character "
            "message and the session never reaches in-world state "
            "(AUTH.md SS6)")
    flood_frames = _load_flood_frames(flood_file)
    # Bridge DB resolves fresh on every connect (#306):
    # an explicit path commits on success, bridge_db=""
    # clears it (env does not resurrect it), and absent
    # leaves it unset so NWN_BRIDGE_DB is read at use
    # time. It used to be sticky: a reconnect could
    # neither clear nor re-point it.
    if args.get("bridge_db") == "":
        bridge_db = False
    else:
        bridge_db = _connect_str_arg(args, "bridge_db",
                                     "dm_connect")
    try:
        hydrogen.load()
    except Exception as e:
        raise ToolError(f"libhydrogen unavailable ({e}); set "
                        "HYDROGEN_LIB to a pre-overhaul build "
                        "(see hydrogen.py)")
    # Stage standing-state mutations and restore them on
    # any failure (#306): a refused connect used to
    # leave bridge tools queueing into the newly named
    # DB and seat events emitting to the newly named
    # file - state from a connect that never happened.
    # Staging before the login keeps frame-time emission
    # during connect; only success commits.
    prior_bridge_db = CTX.bridge_db
    prior_events = (CTX.session.event_config,
                    CTX.session.event_sink)
    try:
        _configure_seat_events(CTX.session, "NWN_DM", args,
                               f"{account}-dm", dm=True)
        CTX.bridge_db = bridge_db
        st = CTX.session.connect(
            host, port, account, public_id,
            password, cdkey, flood_frames,
            in_world_timeout=in_world_timeout,
            character=character)
    except SessionError as e:
        CTX.bridge_db = prior_bridge_db
        CTX.session.configure_events(*prior_events)
        raise ToolError(str(e))
    except ToolError:
        CTX.bridge_db = prior_bridge_db
        CTX.session.configure_events(*prior_events)
        raise
    except (OSError, ValueError) as e:
        CTX.bridge_db = prior_bridge_db
        CTX.session.configure_events(*prior_events)
        raise ToolError(f"seat events configuration "
                        f"failed: {e}")
    lines = [
        f"Connected and in-world as DM '{account}'.",
        f"Server: {st['server_name'] or '(unnamed)'} "
        f"(module: {st['module'] or '?'}) at {host}:{port}.",
    ]
    if st.get("characters"):
        chars = ", ".join(
            f"{c['name']} [{c['resref']}]"
            for c in st["characters"])
        lines.append(f"DM vault characters: {chars}")
    if st.get("selected_character"):
        lines.append(f"Selected character: "
                     f"{st['selected_character']} "
                     f"(entry requested"
                     f"{', confirmed by server' if st.get('ifo_confirmed') else ''})")
    if _bridge_db():
        lines.append(f"Bridge DB: {_bridge_db()}")
    else:
        lines.append("Bridge DB: not configured (bridge tools "
                     "will say so until NWN_BRIDGE_DB is set or "
                     "bridge_db is passed here).")
    return _text("\n".join(lines))

def tool_disconnect(args):
    if CTX.session.disconnect():
        return _text("Disconnected. The server reaps the vanished "
                     "session after ~75-95 s; an immediate "
                     "reconnect with the same CD key may be "
                     "refused until then.")
    return _text("Not connected.")


def tool_status(args):
    st = CTX.session.status()
    lines = [f"Session state: {st['state']} "
             f"(phase: {st.get('phase', st['state'])})"]
    if st["host"]:
        lines.append(f"Target: {st['account']} @ "
                     f"{st['host']}:{st['port']}")
    if st["server_name"]:
        lines.append(f"Server: {st['server_name']} "
                     f"(module: {st['module'] or '?'})")
    if st["connected_for_s"] is not None:
        lines.append(f"Connected for: {st['connected_for_s']} s")
    if st["in_world_for_s"] is not None:
        lines.append(f"In-world for: {st['in_world_for_s']} s")
    if st.get("characters"):
        chars = ", ".join(
            f"{c['name']} [{c['resref']}]"
            for c in st["characters"])
        lines.append(f"DM vault characters: {chars}")
    if st.get("selected_character"):
        lines.append(f"Selected character: "
                     f"{st['selected_character']}")
    if st["host"]:
        # Entry diagnosability (Dec 3, 2026): a lobby stall
        # shows up here without a trace.
        lines.append(
            f"DM character: {st.get('want_character') or '(none configured)'}; "
            f"list received: {'yes' if st.get('character_list_received') else 'no'}; "
            f"direct load sent: {'yes' if st.get('direct_load_sent') else 'no'}")
    lines.append(f"Frames in/out: {st['frames_in']}/"
                 f"{st['frames_out']}; chats sent: "
                 f"{st['chats_sent']}; chats heard: "
                 f"{st['chats_heard']} (dm_chat)")
    if st.get("seat_events"):
        lines.append(_seat_events_line(st["seat_events"]))
    lines.append(f"Bridge DB: "
                 f"{_bridge_db() or 'not configured'}")
    if st["last_error"]:
        lines.append(f"Last error: {st['last_error']}")
    return _text("\n".join(lines))


def tool_who(args):
    st = CTX.session.status()
    host = _connect_str_arg(args, "host", "dm_who") or st["host"] \
        or _env("NWN_DM_HOST")
    port = _connect_port(args, "dm_who", st["port"],
                         _env("NWN_DM_PORT"))
    account = _connect_str_arg(args, "account", "dm_who") \
        or st["account"] or _env("NWN_ACCOUNT") or "dm"
    public_id = _connect_str_arg(args, "public_id", "dm_who") \
        or _env("NWN_PUBLIC_ID") or ""
    lines = []
    polled = None
    if host:
        try:
            polled = poll_server(host, port, account, public_id,
                                 timeout=3.0)
        except Exception:
            polled = None
    if polled:
        # A BNER-only partial answer (BNXR phase failed) still
        # proves the server answered: print what was earned and
        # surface the poll error distinctly, never as the
        # no-answer line, and only print a count byte the reply
        # actually validated (#300).
        lines.append(f"Server: {polled.get('server_name') or '?'} "
                     f"(module: {polled.get('module', '?')}, "
                     f"build: {polled.get('version', '?')})")
        if polled.get("error"):
            lines.append(
                f"Cleartext poll incomplete: {polled['error']} "
                "(the server answered the name probe; the "
                "extended module/count reply did not validate)")
        if "count_byte" in polled:
            lines.append(
                f"BNXR poll count byte: {polled['count_byte']} "
                "(raw value from the extended poll reply; "
                "verified against controlled joins: 1 on an "
                "idle server, 2 with one session in-world - an "
                "approximate connection count, not a roster)")
    elif host:
        lines.append(f"No cleartext poll answer from "
                     f"{host}:{port}.")
    else:
        lines.append("No server known (not connected, no host "
                     "given).")
    if st["state"] == "in-world":
        lines.append(f"Present as DM: '{st['account']}' "
                     f"(in-world for {st['in_world_for_s']} s)")
    lines.append("Note: the count above is the quick approximate "
                 "check. For the named roster (each in-world "
                 "character's name, first class and portrait) "
                 "use dm_roster.")
    return _text("\n".join(lines))


# First-class ids (the NWScript CLASS_TYPE_* base classes);
# anything else is reported by number.
_CLASS_NAMES = {
    0: "Barbarian", 1: "Bard", 2: "Cleric", 3: "Druid",
    4: "Fighter", 5: "Monk", 6: "Paladin", 7: "Ranger",
    8: "Rogue", 9: "Sorcerer", 10: "Wizard",
}


def tool_roster(args):
    st = CTX.session.status()
    if st["state"] != "in-world":
        raise ToolError(
            "dm_roster needs the DM session in-world "
            "(dm_connect first): the roster rides the DM "
            "session's own wire")
    # _finite_arg family: bool wait_s was 1.0 s,
    # wait_s=0 silently became the 2.0 default, and
    # nan reached time.sleep. 0 is a real no-wait;
    # the 10 s clamp for large finite waits stays.
    wait = min(_finite_arg(args, "wait_s", "dm_roster",
                           default=2.0, lo=0), 10.0)
    try:
        CTX.session.request_roster()
    except SessionError as e:
        raise ToolError(str(e))
    if wait:
        time.sleep(wait)
    entries = CTX.session.roster_snapshot()
    lines = [
        f"Roster for {st['server_name'] or '(unnamed server)'} "
        f"(module: {st['module'] or '?'}): "
        f"{len(entries)} character(s) reported in-world."]
    for e in entries:
        cls = _CLASS_NAMES.get(e["class_id"])
        cls_txt = (f"{cls} (class {e['class_id']})" if cls
                   else f"class {e['class_id']}")
        fresh = e["age_s"] <= wait + 1.0
        when = ("reported by this pull" if fresh else
                f"last reported {e['age_s']} s ago")
        lines.append(
            f"- {e['name']} - {cls_txt}, "
            f"portrait {e['portrait']}, "
            f"object 0x{e['object_id']:08x} - {when}")
    if not entries:
        lines.append("(the server has reported no characters "
                     "to this session yet)")
    lines.append(
        "Notes: the PlayModule roster message (31, 03) carries "
        "name, portrait, first class and object id only - no "
        "area or position, so it witnesses presence, not "
        "location. The list is accumulated from the server's "
        "join pushes (the full set at connect, each new "
        "arrival as it joins); a (31, 01) pull refreshes only "
        "the most recently joined character, so it is a "
        "freshness probe for the newest arrival, not a "
        "re-list. There is no leave message: a departed "
        "character lingers through the server's reap window "
        "(~75-95 s) - cross-check dm_who's count, since a "
        "roster entry with no matching connection is a ghost "
        "(observed live: a playtest character still listed "
        "after her session had ended).")
    return _text("\n".join(lines))


def tool_say(args):
    # Chat text family: (args.get("text") or "")
    # .strip() crashed bare AttributeError on a
    # truthy non-string (123, ["x"], True) outside
    # the tool wrap; _str_arg refuses it pre-send.
    # Missing/empty/whitespace keep the non-empty
    # refusal below.
    text = (_str_arg(args, "text", "dm_say")
            or "").strip()
    if not text:
        raise ToolError("dm_say needs a non-empty 'text'")
    try:
        CTX.session.say(text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "DM chat queued on the session (sent on the next hold-loop "
        "tick). Delivery status (2026-12-03 spike tests): a "
        "DM-channel send from this seat was not received by "
        "player seats - consistent with DM-channel scoping to "
        "DM sessions. Chat RECEIVING works on protocol seats: "
        "tells and shouts from GUI and protocol senders are "
        "delivered and readable via dm_chat / player_chat "
        "(PLAYER.md, Chat).")


def tool_dm_runscript(args):
    script = (_str_arg(args, "script",
                       "dm_runscript") or "").strip()
    if not script:
        raise ToolError("dm_runscript needs a non-empty 'script' "
                        "(a module script resref, e.g. "
                        "rgx_a1_clrarc)")
    # 0 (module object) stays legal here; bool/float
    # and over-32-bit do not (True ran on oid 1).
    target = _int_arg(args, "target", "dm_runscript",
                      default=0, lo=0, hi=0xFFFFFFFF)
    try:
        CTX.session.run_script(script, target)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Cheat_RunScript (15, 0x08) queued on the DM session for "
        f"script '{script}' (target object 0x{target:08x}). "
        f"There is no reply frame: verify by the script's effect "
        f"(its DMVOICE line in the spike log, a DB row, a journal "
        f"stage). First use: rgx_a1_clrarc, the Arc 1 flag-clear "
        f"utility, against the stale Nov 28 levee flags that kept "
        f"the Full-Moon Watch trigger from firing.")


def tool_dm_setvar(args):
    name = (_str_arg(args, "name", "dm_setvar")
            or "").strip()
    if not name:
        raise ToolError("dm_setvar needs a non-empty 'name' "
                        "(the local variable name)")
    target = _int_arg(args, "target", "dm_setvar",
                      default=0, lo=0, hi=0xFFFFFFFF)
    value = _int_arg(args, "value", "dm_setvar",
                     default=0, lo=-0x80000000,
                     hi=0x7FFFFFFF)
    try:
        CTX.session.set_var_int(target, name, value)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"DM SetVar INT (31, 0x86) queued on the DM session: "
        f"'{name}' = {value} on object 0x{target:08x}. There is "
        f"no reply frame: verify by the effect (a trigger firing, "
        f"a journal stage). First use: zeroing the stale Nov 28 "
        f"levee flags (RGX_ARC1_LEVEE_DONE / LEVEE2_DONE) on the "
        f"module object so the Full-Moon Watch trigger fires.")


def _dm_target_oid(args, tool):
    # heal/kill/goto/select: same coerced-oid trap
    # as the player tail verbs (True healed oid 1).
    return _tail_oid(args, tool, key="target")


def tool_dm_heal(args):
    target = _dm_target_oid(args, "dm_heal")
    try:
        CTX.session.heal(target)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"DM Heal (31, 0x20) queued on the DM session for "
        f"object 0x{target:08x}. There is no reply frame: "
        f"verify by the target's HP report. First use: "
        f"stabilizing Eltharion, down bleeding at the Arc 1 "
        f"finale trigger (2026-12-10).")


def tool_dm_kill(args):
    target = _dm_target_oid(args, "dm_kill")
    try:
        CTX.session.kill(target)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"DM Kill (31, 0x21) queued on the DM session for "
        f"object 0x{target:08x}. There is no reply frame: "
        f"verify by the death line / journal stage. First "
        f"use: hand-clearing the Arc 1 finale rougarou when "
        f"neither tester seat has an attack verb "
        f"(2026-12-10).")


def tool_dm_goto(args):
    target = _dm_target_oid(args, "dm_goto")
    try:
        CTX.session.goto(target)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"DM Goto (31, 0x22) queued on the DM session for "
        f"object 0x{target:08x}. There is no reply frame: "
        f"verify by dm_perception filling with the target "
        f"area. First use: DM avatar into the Gibberling "
        f"Lair so heal/kill targets are perceived "
        f"(2026-12-10 finale).")


def tool_dm_select(args):
    target = _dm_target_oid(args, "dm_select")
    try:
        CTX.session.select(target)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"DM Select (31, 0x28) queued on the DM session "
        f"for object 0x{target:08x}. Chooser selection "
        f"before a targeted verb; no reply frame.")


def _tool_chat(session, label, args):
    st = session.status()
    limit = _int_arg(args, "limit", label,
                     default=20, lo=-0x80000000,
                     hi=0x7FFFFFFF)
    limit = min(max(limit, 1), 200)
    since_seq = _int_arg(args, "since_seq", label,
                         lo=-0x80000000,
                         hi=0x7FFFFFFF)
    show_raw = _bool_arg(args, "raw", label, False)
    names = {e["object_id"]: e["name"]
             for e in session.roster_snapshot()}
    entries = session.chat_snapshot(limit=limit,
                                    since_seq=since_seq)
    # The witness must not vanish with the connection: chat
    # is buffered from session start, independent of
    # in-world detection, so a session that disconnected
    # (or whose entry confirmation raced) still answers
    # for what it heard. Only a session that heard nothing
    # and is not connected has nothing to report.
    if st["state"] == "disconnected" and not entries \
            and not session.chat_snapshot(limit=1):
        raise ToolError(
            f"the {label} session is not connected and heard "
            "no chat; chat is heard on a live session "
            "(connect first)")
    lines = [
        f"Chat heard by the {label} session "
        f"({st['server_name'] or '(unnamed server)'}, "
        f"module: {st['module'] or '?'}): "
        f"{len(entries)} message(s), oldest first."]
    if st["state"] == "disconnected":
        lines.append(
            "(session currently disconnected; showing chat "
            "recorded before the disconnect)")
    elif st["state"] != "in-world":
        lines.append(
            f"(session state: {st['state']}; chat is "
            "buffered from session start, in-world "
            "confirmation pending)")
    for e in entries:
        speaker = e.get("speaker_name")
        if not speaker and e.get("speaker_id") is not None:
            speaker = names.get(e["speaker_id"])
        if e.get("speaker_id") is None and not speaker:
            who = "server"
        elif speaker:
            who = speaker
        else:
            who = f"object 0x{e['speaker_id']:08x}"
        if e.get("channel") == "quickchat" \
                and e.get("voice_id") is not None:
            body = ("voice line %d (QuickChat bark, "
                    "(22, 0))" % e["voice_id"])
        elif e.get("text") is None:
            body = "(body did not parse; raw below)"
        else:
            body = f'"{e["text"]}"'
        line = (f"- [{e['channel']}] {who}: {body} "
                f"- {e['age_s']} s ago (seq {e.get('seq')})")
        if e.get("position"):
            x, y, z = e["position"]
            line += f" @ ({x}, {y}, {z})"
        if e.get("tail_ok") is False:
            line += " (full-form tail did not validate)"
        if show_raw or (e.get("text") is None
                        and e.get("voice_id") is None):
            line += f"\n  raw: {e['raw']}"
        lines.append(line)
    if not entries:
        lines.append("(nothing heard yet on this session)")
    lines.append(
        "Notes: these are the chat messages the server "
        "actually delivered to this session's wire, parsed "
        "by the incoming chat parser (major 9 receive). "
        "Talk and whisper are proximity channels - absence "
        "can mean out of range, not non-delivery. A speaker "
        "shown as a bare object id carried no name form this "
        "session could read; dm_roster names the object ids.")
    return _text("\n".join(lines))


def _area_line(snap):
    """One current-area line for the perception tools,
    from the latest (4, 1) ClientArea announce. No
    announce yet reads as unknown - honestly, not as a
    guessed area."""
    area = snap.get("area")
    if not area:
        return ("Current area: unknown (no (4, 1) "
                "ClientArea announce heard yet).")
    name = area.get("name")
    label = f"{name} ({area['resref']})" if name \
        else area["resref"]
    x, y, z = area["position"]
    return (f"Current area: {label}, landing "
            f"({x}, {y}, {z}), announced "
            f"{area['age_s']} s ago.")


def _server_text_line(t):
    """One server-text line for the perception tools. A
    (18, 0x0B) entry that carries only a feedback id (no
    printable string) still renders, as [feedback <id>] -
    casts #1-7 were judged on printable text alone, so
    the (6, 0x12) refusal feedback (id 22, no text) was
    invisible to the probes. Entries without an id (older
    stubs) render exactly as before."""
    fb = t.get("feedback_id")
    tag = ""
    if fb is not None:
        name = t.get("feedback_name")
        tag = " [feedback %s%s]" % (
            fb, " " + name if name else "")
    return "- (%s s ago)%s %s" % (t["age_s"], tag, t["text"])


def _server_texts_header(snap):
    """Header for the server-texts block. When the bounded
    ring has evicted older texts (#259) the header says so
    with exact counts - a truncated list must not pose as
    the complete witness. Older snapshots without the
    counters render the plain header."""
    total = snap.get("server_texts_total")
    dropped = snap.get("server_texts_dropped") or 0
    if total is not None and dropped:
        return ("Server texts heard (showing %d of %d; %d "
                "older evicted from the ring):"
                % (len(snap["server_texts"]), total, dropped))
    return "Server texts heard:"


def tool_dm_chat(args):
    return _tool_chat(CTX.session, "DM", args)


def _unparsed_tail_lines(snap):
    """#39 spawn witness line: (5, 1) record types the
    parser stopped at. Present at a spawn = an Add record
    arrived undecoded (tail_hex is the fixture); absent
    at a spawn = the server never sent it."""
    counts = snap["stream"].get("unparsed_tails_5_1") or {}
    if not counts:
        return []
    lines = [f"Unparsed (5, 1) tails by record type: "
             f"{counts} (parser knows 'U' Update + 0x49 "
             f"PlayerUpdate only; a spawn-time tail is the "
             f"Add record to decode - #39)."]
    for e in snap["stream"].get(
            "unparsed_tail_samples", [])[-3:]:
        rt = e["record_type"]
        lines.append(
            f"- tail type "
            f"{f'0x{rt:02x}' if rt is not None else '?'} "
            f"len {e['tail_len']} {e['age_s']} s ago: "
            f"{e['tail_hex']}")
        strs = e.get("strings") or []
        if strs:
            lines.append(
                "  strings: " + "; ".join(
                    f"@{x['offset']} {x['text']!r}"
                    for x in strs))
    return lines


def _player_update_lines(snap):
    """#39 bundled-record witness: the last few
    PlayerUpdate rests with the body/bundled split
    (protocol.playerupdate_body_len, PR #77). A nonempty
    bundled_hex at a spawn is a record that rode after
    the PlayerUpdate in the same (5, 1) - the spawn Add
    the old parser dropped whole; bundled empty on every
    sample around a spawn means no Add rode there, and
    the gate is server-side replication, not the parser.
    body_len/bundled_hex None = a mask group not yet
    decoded, rest_hex kept whole as the fixture."""
    samples = snap["stream"].get(
        "player_update_rest_samples") or []
    if not samples:
        return []
    lines = ["PlayerUpdate rests (last "
             f"{min(len(samples), 5)} of {len(samples)} "
             "kept; nonempty bundled = record rode after "
             "the PlayerUpdate - #39):"]
    for e in samples[-5:]:
        mask = e.get("mask")
        bundled = e.get("bundled_hex")
        if bundled is None:
            bundled_s = "unknown (undecoded mask)"
        elif bundled == "":
            bundled_s = "none"
        else:
            bundled_s = bundled[:512] + (
                f"...[{len(bundled) // 2}B total]"
                if len(bundled) > 512 else "")
        lines.append(
            f"- oid 0x{e['object_id']:08x} "
            f"mask {f'0x{mask:04x}' if mask is not None else '?'} "
            f"rest_len {e['rest_len']} "
            f"body_len {e.get('body_len')} "
            f"{e['age_s']} s ago bundled: {bundled_s}")
    return lines

def _action_event_lines(snap):
    """#279 flee / action-state witness: recent mask-0x40
    and unknown-mask UpdateObject records. Break-combat
    reads as no new actor event naming the attacker
    during/after a flee drive; one appearing is the
    re-engage discriminator. Total is connection-wide
    so deque eviction cannot hide an event silently."""
    stream = snap.get("stream") or {}
    events = stream.get("object_update_events") or []
    total = stream.get("object_update_events_total")
    if not events and not total:
        return []
    lines = [f"Action-state witness events (last "
             f"{min(len(events), 10)} of {total} this "
             f"connection; mask-0x40 / unknown-mask "
             f"(5, 1) records - #279):"]
    for e in events[-10:]:
        target = e.get("action_target_id")
        lines.append(
            f"- actor 0x{e['object_id']:08x} "
            f"mask 0x{e['mask']:04x} "
            f"action_target "
            f"{f'0x{target:08x}' if target is not None else '?'} "
            f"{e['age_s']} s ago "
            f"ff {e.get('ff_group_hex') or '-'} "
            f"record {e.get('record_hex') or '-'}")
    return lines


def _delete_lines(snap):
    """#281 stealth/search witness: Delete tombstones.
    A perceiver seat reads stealth lose as a Delete for
    the stealthed oid (was_present) and reacquire as the
    entry returning; without the tombstone the popped
    entry is indistinguishable from never-seen. Total
    is connection-wide so eviction cannot hide one."""
    stream = snap.get("stream") or {}
    deletes = stream.get("object_stream_deletes") or []
    total = stream.get("object_stream_deletes_total")
    if not deletes and not total:
        return []
    lines = [f"Object-stream Deletes (last "
             f"{min(len(deletes), 10)} of {total} this "
             f"connection; disappearance witness - #281):"]
    for e in deletes[-10:]:
        lines.append(
            f"- oid 0x{e['object_id']:08x} "
            f"was_present={e['was_present']} "
            f"{e['age_s']} s ago")
    return lines


_REPOSITORY_TAG_LABELS = {
    "C": "container", "R": "inventory",
    "I": "equipped slots", "M": "store",
    "c": "other creature's container",
    "r": "other creature's inventory",
    "i": "other creature's equipped slots",
}


def _repository_items_lines(snap):
    """Decoded (5, 1) repository contents, per tag
    (C container / R inventory / I equipped slots /
    M store): item oids surface directly for
    buy/sell/pickup/equip verbs - no hex archaeology
    per open. Contents are diff-streamed, so a tag
    lists what its add records have surfaced since
    the GUI last closed (close clears the server's
    last-update snapshot, forcing a full re-send)."""
    by_tag = snap["stream"].get(
        "repository_items_by_tag") or {}
    lines = []
    for tag in sorted(by_tag):
        slot = by_tag[tag]
        items = [it for it in slot["items"]
                 if it.get("object_id")]
        if not items:
            continue
        label = _REPOSITORY_TAG_LABELS.get(tag, tag)
        lines.append(
            f"Repository items [{tag} {label}] "
            f"({len(items)}, {slot['age_s']} s ago):")
        for it in items:
            name = (f" {it['name']!r}"
                    if it.get("name") else "")
            where = (f"grid {tuple(it['grid'])}"
                     if it.get("grid") else
                     f"slot_mask {it.get('slot_mask')}")
            base = (f" base_item {it['base_item']}"
                    if it.get("base_item") is not None
                    else "")
            lines.append(
                f"- item {it['object_id']}{name} "
                f"{where}{base}")
    if lines:
        return lines
    repo = snap["stream"].get("repository_items")
    if not repo or not repo.get("items"):
        return []
    lines = [f"Repository items ({len(repo['items'])}, "
             f"{repo['age_s']} s ago):"]
    for it in repo["items"]:
        name = f" {it['name']!r}" if it.get("name") else ""
        lines.append(
            f"- item {it['object_id']}{name} "
            f"grid {tuple(it['grid'])} "
            f"base_item {it['base_item']}")
    return lines


def tool_dm_perception(args):
    """The DM session's perception: the same snapshot
    player_perception serves for the player seat, read
    from the DM's wire instead - the in-world roster,
    the live object stream ((5, 1) game-object updates),
    positions of speakers heard, and the server text
    messages (18, 0x0b) the DM has heard.

    This is the cast probe's DM-side witness: the DM
    seat was in range for the cast attempts, and
    dm_chat carries chat only, not combat - so a cast
    line, if the server sends one, can only show here,
    in the server texts (or as a change in the object
    stream). The tool reports exactly what the DM
    session heard; it does not claim combat text rides
    the (18, 0x0b) channel - whether it does is the
    open question this tool exists to answer
    (CAST_REST_RESEARCH.md, cast #3/#4)."""
    st = CTX.session.status()
    if st["state"] == "disconnected":
        raise ToolError("the DM session is not connected; "
                        "perception needs a live session")
    snap = CTX.session.perception_snapshot()
    lines = [
        f"Perception for the DM session "
        f"({snap['server_name'] or '(unnamed server)'}, "
        f"module: {snap['module'] or '?'}), "
        f"state {snap['state']}."]
    own = snap["own"]
    lines.append(
        f"DM character: {own['name'] or '(unknown)'} "
        f"(resref {own['resref'] or '?'}, object "
        f"{own['object_id'] and hex(own['object_id']) or '?'}). "
        "The DM session has no own position on the wire - "
        "positions below are other creatures', or "
        "speakers' at the moment they spoke.")
    lines.append(_area_line(snap))
    lines.append(f"Characters in-world "
                 f"({len(snap['characters'])}):")
    for e in snap["characters"]:
        lines.append(
            f"- {e['name']} (object "
            f"0x{e['object_id']:08x}, class {e['class_id']}, "
            f"reported {e['age_s']} s ago)")
    if snap.get("objects"):
        names = {e["object_id"]: e["name"]
                 for e in snap["characters"]}
        lines.append(
            "Object stream (LIVE, from (5, 1) game-object "
            "updates - event-driven: a position is where "
            "the object was when it last changed, not a "
            "continuous feed):")
        for o in snap["objects"]:
            label = names.get(o["object_id"]) or o.get("name")
            head = (f"- {label} " if label else "- ")
            head += f"object 0x{o['object_id']:08x} " \
                    f"({o['kind']})"
            if o["position"] is not None:
                x, y = o["position"]
                head += f" @ ({x}, {y})"
                if o["target"] is not None:
                    tx, ty = o["target"]
                    head += f" -> moving to ({tx}, {ty})"
            else:
                head += " (no position reported)"
            head += f" - updated {o['age_s']} s ago"
            lines.append(head)
    if snap["heard_positions"]:
        lines.append("Heard positions (speakers, at the "
                     "moment they spoke):")
        for h in snap["heard_positions"]:
            x, y, z = h["position"]
            lines.append(
                f"- {h['speaker_name'] or h['speaker_id']} "
                f"@ ({x}, {y}, {z}) via {h['channel']} "
                f"{h['age_s']} s ago: \"{h['text']}\"")
    if snap["server_texts"]:
        lines.append(_server_texts_header(snap))
        for t in snap["server_texts"]:
            lines.append(_server_text_line(t))
    else:
        lines.append("Server texts heard: none yet on this "
                     "session.")
    lines.append(
        f"Stream: area_loaded_sent="
        f"{snap['stream']['area_loaded_sent']}, "
        f"(54, 2) ticks={snap['stream']['ticks_54_2']}, "
        f"(5, 1) object messages="
        f"{snap['stream'].get('object_messages_5_1', 0)}, "
        f"(4, 1) client-area messages="
        f"{snap['stream'].get('client_area_messages_4_1', 0)}, "
        f"module_loaded_sent="
        f"{snap['stream'].get('module_loaded_sent')}.")
    lines.extend(_repository_items_lines(snap))
    lines.extend(_unparsed_tail_lines(snap))
    lines.extend(_player_update_lines(snap))
    lines.extend(_action_event_lines(snap))
    lines.extend(_delete_lines(snap))
    lines.append(
        "Witness note: server texts are the (18, 0x0b) "
        "module/server text channel - on-enter notices, "
        "script feedback, engine notices such as 'You have "
        "begun to rest'. A cast that produced no line here "
        "is not, on its own, proof the cast never started: "
        "whether combat text rides this channel for a "
        "protocol DM seat is the open question (the "
        "(6, 0x12) body-layout suspect is refuted as "
        "prime - casts #8/#10 reach the uses-left gate), "
        "and the .bic after logout stays the slot witness. "
        "No static area directory is appended here - the "
        "DM's current area is not tracked on the wire "
        "(that section is a player-seat feature).")
    return _text("\n".join(lines))


def tool_player_chat(args):
    return _tool_chat(CTX.player, "player", args)


def _load_cdkey_and_flood(args):
    """Shared cdkey.ini + settings-flood loading for connect
    tools (same sources and errors as tool_connect)."""
    cdkey_ini = os.path.expanduser(
        _connect_str_arg(args, "cdkey_ini", "connect")
        or _env("NWN_CDKEY_INI")
        or "~/.local/share/Neverwinter Nights/cdkey.ini")
    try:
        cdkey = load_cdkey_token(cdkey_ini)
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot load CD key from {cdkey_ini}: {e}")
    flood_file = _connect_str_arg(args, "flood_file",
                                  "connect") \
        or _env("NWN_FLOOD_FILE")
    if not flood_file:
        raise ToolError(
            "no settings-flood file: pass 'flood_file' or set "
            "NWN_FLOOD_FILE. The flood replay is required - "
            "without it the server never sends the character "
            "list and the session never progresses (PLAYER.md)")
    return cdkey, _load_flood_frames(flood_file)


def _player_world_config(args, account, charname):
    """Resolve the player seat's world-DB configuration from
    connect arguments or environment:

        world_db       arg or NWN_PLAYER_WORLD_DB - the
                       module world SQLite DB (the one the
                       module's own scripts write:
                       arc1_player_location +
                       bridge_action_queue live there)
        bridge_tag     arg or NWN_PLAYER_BRIDGE_TAG - the
                       Tag the seat's fixture .bic carries;
                       the module bridge drives that creature
        entry_area     arg or NWN_PLAYER_ENTRY_AREA
                       (default dmfi_start_area)
        entry_x/y      args or NWN_PLAYER_ENTRY_X/Y
                       (defaults: this module's entry point)

    Returns a dict, or None when no world DB is configured
    (placement + bridge movement are then unavailable and
    the seat behaves as it did before they existed)."""
    db = _connect_str_arg(args, "world_db", "player_connect") \
        or _env("NWN_PLAYER_WORLD_DB")
    if not db:
        return None
    # entry coords seed the placement record: bool
    # was 1.0 m, an explicit 0 silently became the
    # default entry point, nan/inf seeded a point
    # no area contains. 0 is a real coordinate.
    entry_x = _finite_arg(
        {"entry_x": args.get("entry_x")
         if args.get("entry_x") not in (None, "")
         else _env("NWN_PLAYER_ENTRY_X")},
        "entry_x", "player_connect", default=54.0,
        hi=_FLOAT32_MAX)
    entry_y = _finite_arg(
        {"entry_y": args.get("entry_y")
         if args.get("entry_y") not in (None, "")
         else _env("NWN_PLAYER_ENTRY_Y")},
        "entry_y", "player_connect", default=34.0,
        hi=_FLOAT32_MAX)
    return {
        "db": os.path.expanduser(db),
        "account": account,
        "charname": charname,
        "bridge_tag": _connect_str_arg(args, "bridge_tag",
                               "player_connect")
        or _env("NWN_PLAYER_BRIDGE_TAG"),
        "entry_area": _connect_str_arg(args, "entry_area",
                               "player_connect")
        or _env("NWN_PLAYER_ENTRY_AREA") or "dmfi_start_area",
        "entry_x": entry_x,
        "entry_y": entry_y,
    }


def _world_location(db_path, account, charname):
    """The module location record for one character:
    {area_tag, area_resref, x, y, z, facing, updated_at} or
    None. This table is the server's own ground truth for
    where a creature stands - the module writes it on
    heartbeat and logout for every PC that has an area."""
    con = sqlite3.connect(db_path, timeout=10)
    try:
        row = con.execute(
            "SELECT area_tag, area_resref, x, y, z, facing,"
            " updated_at FROM arc1_player_location"
            " WHERE account = ? AND charname = ?",
            (account, charname)).fetchone()
    finally:
        con.close()
    if row is None:
        return None
    return {"area_tag": row[0], "area_resref": row[1],
            "x": row[2], "y": row[3], "z": row[4],
            "facing": row[5], "updated_at": row[6]}


_AREA_DIRECTORY = None  # False once a load attempt failed


def _area_directory():
    """The static area directory: authored area contents
    keyed by area resref, built by tools/area_directory.py
    from the module's .are/.git files and stored at
    data/area_directory.json (NWN_AREA_DIRECTORY overrides
    the path). Loaded lazily and cached. None when the
    file is absent - perception then serves live data
    only. This is STATIC / authored state, never live:
    it says how the module was built, not what is in the
    area right now."""
    global _AREA_DIRECTORY
    if _AREA_DIRECTORY is not None:
        return _AREA_DIRECTORY or None
    path = _env("NWN_AREA_DIRECTORY") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__)))),
        "data", "area_directory.json")
    try:
        with open(path, encoding="utf-8") as fh:
            _AREA_DIRECTORY = json.load(fh)
    except (OSError, ValueError):
        _AREA_DIRECTORY = False
        return None
    return _AREA_DIRECTORY


def _perception_area_directory_lines():
    """The static-directory section of player_perception:
    the authored contents of the seat's current area -
    the seat's area from its module location record,
    the contents from the static directory. Labeled
    STATIC in the output so no reader mistakes authored
    state for the live stream."""
    cfg = CTX.player_world
    if not cfg:
        return []
    try:
        loc = _world_location(cfg["db"], cfg["account"],
                              cfg["charname"])
    except sqlite3.Error:
        return []
    if loc is None:
        return []
    doc = _area_directory()
    if doc is None:
        return []
    area = doc.get("areas", {}).get(
        (loc["area_resref"] or "").lower())
    if area is None:
        return [f"Static area directory: no entry for "
                f"area resref {loc['area_resref']!r}."]
    lines = [
        "Authored area contents (STATIC directory built "
        "from the module files - authored state, NOT the "
        "live stream; objects may have moved, opened, "
        "or been destroyed in play):",
        f"Area: {area['name'] or area['resref']} "
        f"(resref {area['resref']}, tag {area['tag']}, "
        f"{area['width_tiles']}x{area['height_tiles']} "
        f"tiles).",
    ]
    for key, label in (("placeables", "Placeables"),
                       ("doors", "Doors"),
                       ("waypoints", "Waypoints"),
                       ("creatures", "Creatures"),
                       ("triggers", "Triggers"),
                       ("stores", "Stores"),
                       ("encounters", "Encounters")):
        objs = area["objects"].get(key, [])
        if not objs:
            continue
        lines.append(f"{label} ({len(objs)}):")
        for o in objs:
            x, y, z = o["position"]
            desc = o["name"] or o["tag"] or o["resref"]
            lines.append(
                f"- {desc} (tag {o['tag'] or '?'}, "
                f"resref {o['resref'] or '?'}) "
                f"@ ({x}, {y}, {z})")
    return lines


def _world_seed_location(cfg):
    """Insert the module-entry location record for the seat
    when none exists, so the module's entry restore jump
    has somewhere to carry the creature (a seat with no
    record loads un-placed and stays that way). Returns
    True when a row was seeded."""
    con = sqlite3.connect(cfg["db"], timeout=10)
    try:
        cur = con.execute(
            "INSERT OR IGNORE INTO arc1_player_location"
            " (account, charname, area_tag, area_resref,"
            " x, y, z, facing, updated_at) VALUES"
            " (?, ?, ?, ?, ?, ?, 0.0, 0.0, datetime('now'))",
            (cfg["account"], cfg["charname"], cfg["entry_area"],
             cfg["entry_area"], cfg["entry_x"], cfg["entry_y"]))
        con.commit()
        return cur.rowcount > 0
    finally:
        con.close()


def _bridge_queue_move(cfg, area_tag, x, y, z):
    """Queue a bridge `move` for the seat's tagged creature.
    The module bridge consumer resolves the actor by Tag and
    runs ActionMoveToLocation - the server-side path that
    moves a protocol seat's creature (PLAYER.md, Movement).
    Returns the queue row id."""
    loc = f"{area_tag}:{x}:{y}:{z}"
    con = sqlite3.connect(cfg["db"], timeout=10)
    try:
        cur = con.execute(
            "INSERT INTO bridge_action_queue"
            " (created_at, actor_tag, action, target_tag,"
            " location, message, param, status) VALUES"
            " (datetime('now'), ?, 'move', '', ?, '', '',"
            " 'pending')",
            (cfg["bridge_tag"], loc))
        con.commit()
        return cur.lastrowid
    finally:
        con.close()


def _bridge_row(db_path, row_id):
    con = sqlite3.connect(db_path, timeout=10)
    try:
        row = con.execute(
            "SELECT status, result FROM bridge_action_queue"
            " WHERE id = ?", (row_id,)).fetchone()
    finally:
        con.close()
    if row is None:
        return None
    return {"status": row[0], "result": row[1]}


def tool_player_connect(args):
    host = _connect_str_arg(args, "host", "player_connect") \
        or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' argument "
                        "or set NWN_DM_HOST")
    port = _connect_port(args, "player_connect",
                         _env("NWN_DM_PORT"))
    account = _connect_str_arg(args, "account", "player_connect") \
        or _env("NWN_ACCOUNT") or "player"
    public_id = _connect_str_arg(args, "public_id", "player_connect") \
        or _env("NWN_PUBLIC_ID")
    in_world_timeout = _connect_timeout(
        args, "player_connect", "NWN_IN_WORLD_TIMEOUT", 25.0)
    character = _connect_str_arg(args, "character", "player_connect")
    if not public_id:
        raise ToolError("no public CD key id: pass 'public_id' or "
                        "set NWN_PUBLIC_ID (it is public "
                        "information, broadcast in cleartext polls)")
    # A player password may legitimately be empty (a server with
    # no player password set): no file is required, unlike the
    # DM login. A file is read only when one is named.
    password = ""
    pass_file = _connect_str_arg(args, "password_file",
                                 "player_connect") \
        or _env("NWN_PLAYER_PASS_FILE")
    if pass_file:
        password = _read_password_file(
            os.path.expanduser(pass_file), "player")
    cdkey, flood_frames = _load_cdkey_and_flood(args)
    try:
        hydrogen.load()
    except Exception as e:
        raise ToolError(f"libhydrogen unavailable ({e}); set "
                        "HYDROGEN_LIB to a pre-overhaul build "
                        "(see hydrogen.py)")
    # Stage seat events, restore on failure (#306): a
    # refused player connect must not leave emission
    # pointing at the newly named file.
    prior_events = (CTX.player.event_config,
                    CTX.player.event_sink)
    try:
        _configure_seat_events(CTX.player, "NWN_PLAYER", args,
                               f"{account}-player", dm=False)
        st = CTX.player.connect(
            host, port, account, public_id, password, cdkey,
            flood_frames, in_world_timeout=in_world_timeout,
            character=character)
    except SessionError as e:
        CTX.player.configure_events(*prior_events)
        raise ToolError(str(e))
    except ToolError:
        CTX.player.configure_events(*prior_events)
        raise
    except (OSError, ValueError) as e:
        CTX.player.configure_events(*prior_events)
        raise ToolError(f"seat events configuration "
                        f"failed: {e}")
    lines = [
        f"Player login accepted for '{account}' "
        f"(phase: {st['phase']}, state: {st['state']}).",
        f"Server: {st['server_name'] or '(unnamed)'} "
        f"(module: {st['module'] or '?'}) at {host}:{port}.",
    ]
    if st["characters"]:
        chars = ", ".join(
            f"{c['name']} [{c['resref']}]"
            for c in st["characters"])
        lines.append(f"Vault characters: {chars}")
    else:
        lines.append("Vault characters: none received (the "
                     "account has no character on this server, "
                     "or the list has not arrived yet)")
    if st["selected_character"]:
        lines.append(f"Selected character: "
                     f"{st['selected_character']} (entry "
                     "requested)")
    if st["phase"] != "in-world" and st["last_error"]:
        lines.append(f"Note: {st['last_error']}")
    # Placement (PLAYER.md): with a world DB configured,
    # make sure the module has a location record for this
    # character - its entry restore is what carries a
    # protocol seat's creature into an area. A seat with no
    # record loads un-placed and stays that way.
    CTX.player_world = None
    charname = None
    for c in st["characters"]:
        if st["selected_character"] and c["resref"].lower() \
                == st["selected_character"].lower():
            charname = c["name"]
            break
    if charname:
        try:
            cfg = _player_world_config(args, account, charname)
        except ToolError:
            raise
        except Exception as e:
            cfg = None
            lines.append(f"Placement: world config error ({e})")
        if cfg is not None:
            CTX.player_world = cfg
            try:
                loc = _world_location(cfg["db"], account,
                                      charname)
                if loc is None:
                    _world_seed_location(cfg)
                    lines.append(
                        "Placement: no location record "
                        "existed; seeded the module entry "
                        f"point ({cfg['entry_x']}, "
                        f"{cfg['entry_y']}) in "
                        f"{cfg['entry_area']} - the module "
                        "restore places the seat there on "
                        "entry.")
                else:
                    lines.append(
                        "Placement: location record "
                        f"({loc['x']}, {loc['y']}) in "
                        f"{loc['area_resref']} (saved "
                        f"{loc['updated_at']}) - the module "
                        "restore carries the seat there on "
                        "entry.")
            except sqlite3.Error as e:
                lines.append(f"Placement: world DB read "
                             f"failed ({e})")
    return _text("\n".join(lines))


def tool_player_create(args):
    """Create a character on the server by uploading a
    .bic (PLAYER.md, Creation). Runs on a THROWAWAY
    PlayerSession - the standing seat (CTX.player) is not
    touched: login, upload (02, 0x13), entry on the
    uploaded character, then a clean disconnect so the
    server saves the character into the account's vault.
    Connection arguments mirror player_connect's; the
    character file is 'bic_file', a path on the driver
    host."""
    bic_file = _connect_str_arg(args, "bic_file", "player_create")
    if not bic_file:
        raise ToolError("player_create needs 'bic_file': "
                        "the path of the .bic to upload")
    bic_file = os.path.expanduser(bic_file)
    try:
        with open(bic_file, "rb") as f:
            bic = f.read()
    except OSError as e:
        raise ToolError(f"cannot read bic file {bic_file}: "
                        f"{e.strerror or e}")
    if len(bic) < 100:
        raise ToolError(f"bic file {bic_file} is only "
                        f"{len(bic)} bytes - not a character")
    host = _connect_str_arg(args, "host", "player_create") \
        or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' "
                        "argument or set NWN_DM_HOST")
    port = _connect_port(args, "player_create",
                         _env("NWN_DM_PORT"))
    account = _connect_str_arg(args, "account", "player_create") \
        or _env("NWN_ACCOUNT") or "player"
    public_id = _connect_str_arg(args, "public_id", "player_create") \
        or _env("NWN_PUBLIC_ID")
    in_world_timeout = _connect_timeout(
        args, "player_create", "NWN_IN_WORLD_TIMEOUT", 60.0)
    if not public_id:
        raise ToolError("no public CD key id: pass "
                        "'public_id' or set NWN_PUBLIC_ID")
    password = ""
    pass_file = _connect_str_arg(args, "password_file",
                                 "player_create") \
        or _env("NWN_PLAYER_PASS_FILE")
    if pass_file:
        password = _read_password_file(
            os.path.expanduser(pass_file), "player")
    cdkey, flood_frames = _load_cdkey_and_flood(args)
    try:
        hydrogen.load()
    except Exception as e:
        raise ToolError(f"libhydrogen unavailable ({e}); "
                        "set HYDROGEN_LIB to a pre-overhaul "
                        "build (see hydrogen.py)")
    from .session import PlayerSession
    sess = PlayerSession()
    verdict = []
    try:
        st = sess.connect(
            host, port, account, public_id, password, cdkey,
            flood_frames, in_world_timeout=in_world_timeout,
            upload_bic=bic)
        phase = st["phase"]
        state = st["state"]
        last_error = st["last_error"]
        verdict = st["login_replies"]
    except SessionError as e:
        verdict = [{"minor": m, "body": b.hex()}
                   for m, b, _t in sess.login_replies]
        sess.disconnect()
        names = {0x05: "Confirm", 0x06: "Deny",
                 0x12: "CharacterFail"}
        seen = ", ".join(
            f"(02, {v['minor']:02x}) {names.get(v['minor'], '?')}"
            f" body {v['body'] or '(empty)'}"
            for v in verdict) or "none"
        raise ToolError(f"creation login failed: {e} "
                        f"(login replies seen: {seen})")
    sess.disconnect()
    names = {0x05: "Confirm", 0x06: "Deny",
             0x12: "CharacterFail"}
    seen = ", ".join(
        f"(02, {v['minor']:02x}) {names.get(v['minor'], '?')}"
        f" body {v['body'] or '(empty)'}"
        for v in verdict) or "none"
    lines = [
        f"Uploaded {len(bic)} bytes from {bic_file} as a "
        f"new character for '{account}' at {host}:{port} "
        f"(wire (02, 0x13)).",
        f"Login replies: {seen}.",
        f"Session reached phase '{phase}' (state "
        f"'{state}') before the clean disconnect that "
        "saves the character to the vault.",
    ]
    if last_error:
        lines.append(f"Note: {last_error}")
    lines.append("Verify with a normal player_connect on "
                 "the same account: the new character "
                 "should appear in the vault list.")
    return _text("\n".join(lines))


def tool_player_disconnect(args):
    CTX.player_world = None
    if CTX.player.disconnect():
        return _text("Player session disconnected. The server "
                     "reaps the vanished session after ~75-95 s; "
                     "an immediate reconnect with the same CD "
                     "key may be refused until then.")
    return _text("Player session not connected.")


def tool_player_status(args):
    st = CTX.player.status()
    lines = [f"Player session state: {st['state']} "
             f"(phase: {st['phase']})"]
    if st["host"]:
        lines.append(f"Target: {st['account']} @ "
                     f"{st['host']}:{st['port']}")
    if st["server_name"]:
        lines.append(f"Server: {st['server_name']} "
                     f"(module: {st['module'] or '?'})")
    if st["connected_for_s"] is not None:
        lines.append(f"Connected for: {st['connected_for_s']} s")
    if st["in_world_for_s"] is not None:
        lines.append(f"In-world for: {st['in_world_for_s']} s")
    if st["characters"]:
        chars = ", ".join(
            f"{c['name']} [{c['resref']}]"
            for c in st["characters"])
        lines.append(f"Vault characters: {chars}")
    if st["selected_character"]:
        lines.append(f"Selected character: "
                     f"{st['selected_character']}")
    lines.append(f"Frames in/out: {st['frames_in']}/"
                 f"{st['frames_out']}; chats sent: "
                 f"{st['chats_sent']}; chats heard: "
                 f"{st['chats_heard']} (player_chat)")
    if st.get("raw_echo_signatures") is not None:
        lines.append(
            "Echo census: raw_signatures=%s "
            "frame_types=%s z=%s out_frame_types=%s "
            "out_messages=%s area_loaded_headers=%s"
            % (st.get("raw_echo_signatures"),
               st.get("frame_type_census"),
               st.get("z_census"),
               st.get("out_frame_type_census"),
               st.get("out_message_census"),
               st.get("area_loaded_send_headers")))
    if st.get("seat_events"):
        lines.append(_seat_events_line(st["seat_events"]))
    if st["last_error"]:
        lines.append(f"Last error: {st['last_error']}")
    return _text("\n".join(lines))


def tool_player_say(args):
    text = (_str_arg(args, "text", "player_say")
            or "").strip()
    if not text:
        raise ToolError("player_say needs a non-empty 'text'")
    try:
        CTX.player.say(text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "Player chat queued on the session (wire message 9/1, "
        "sent on the next hold-loop tick). Delivery status "
        "(2026-12-03 spike tests): talk dies pre-handler for "
        "an UNPLACED seat, but a placed seat's talk is "
        "delivered and logged by the server (CHAT [ch 1]) - "
        "placement is the difference (PLAYER.md, Placement). "
        "Receiving works: player_chat hears tells, shouts "
        "and party chat delivered to this seat (PLAYER.md, "
        "Chat).")


def tool_player_shout(args):
    text = (_str_arg(args, "text", "player_shout")
            or "").strip()
    if not text:
        raise ToolError("player_shout needs a non-empty 'text'")
    try:
        CTX.player.shout(text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "Player shout queued on the session (wire message "
        "9/2). Live-verified 2026-12-03: delivered to "
        "protocol seats and GUI clients alike, and echoed "
        "back to this seat with its own position in the "
        "tail (player_perception reads it).")


def tool_player_tell(args):
    text = (_str_arg(args, "text", "player_tell")
            or "").strip()
    if not text:
        raise ToolError("player_tell needs a non-empty 'text'")
    player_id = args.get("player_id")
    # DWORD on the wire: an over-32-bit id masked in
    # the builder (2**32 -> player 0) and the tell
    # landed on a different connection silently.
    if isinstance(player_id, bool) \
            or not isinstance(player_id, int) \
            or player_id < 0 \
            or player_id > 0xFFFFFFFF:
        raise ToolError(
            "player_tell needs a non-negative 32-bit "
            "integer 'player_id' - the target "
            "connection's server "
            "player slot (the engine log's 'Joined as "
            "Player N' is wire id N-1)")
    try:
        CTX.player.tell(player_id, text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "Player tell queued on the session (wire message "
        "9/4, by-id form). Live-verified 2026-12-03 on the "
        "spike: the target seat records the tell and the "
        "server logs CHAT [ch 4]. Addressing is by server "
        "player id, not character name or roster object "
        "id - see PLAYER.md, Chat.")


def _int_map(raw, what):
    """JSON object with string keys -> {int: int}."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ToolError(f"{what} must be an object mapping "
                        "numbers to numbers")
    out = {}
    for k, v in raw.items():
        # skill_changes: DWORD-mask row 0..31, signed
        # CHAR rank change; True was row/rank 1.
        out[_int_value(k, what + " key", 0, 31)] = \
            _int_value(v, what + " value", -128, 127)
    return out


def _int_list_map(raw, what):
    """JSON object with string keys -> {int: [int, ...]}."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ToolError(f"{what} must be an object mapping "
                        "spell levels to lists of ids")
    out = {}
    for k, v in raw.items():
        # spell levels 0..9, DWORD spell ids; a string
        # value iterated per character ("12" -> [1, 2]).
        if not isinstance(v, (list, tuple)):
            raise ToolError(
                f"{what} values must be lists of "
                f"numbers (got {k!r}: {v!r})")
        out[_int_value(k, what + " key", 0, 9)] = [
            _int_value(x, what + " value", 0,
                       0xFFFFFFFF) for x in v]
    return out


def tool_player_level_up(args):
    # BYTE fields throughout (builder layout): a
    # bool/float class/hit-die/domain/school took a
    # different level-up choice silently, and a
    # string domains/feats iterated per character.
    class_id = _require_int(args, "class_id",
                            "player_level_up", 0, 0xFF)
    hit_die = _require_int(args, "hit_die",
                           "player_level_up", 0, 0xFF)
    ability_gain = _int_arg(args, "ability_gain",
                            "player_level_up",
                            lo=0, hi=0xFF)
    domains = args.get("domains")
    if domains is not None:
        if not isinstance(domains, (list, tuple)) \
                or len(domains) != 2:
            raise ToolError("'domains' must be [domain1, "
                            "domain2] or null")
        domains = [_int_value(d, "'domains' entry",
                              0, 0xFF)
                   for d in domains]
    school = _int_arg(args, "school",
                      "player_level_up", lo=0, hi=0xFF)
    feats_raw = args.get("feats")
    if feats_raw is None:
        feats = []
    elif not isinstance(feats_raw, (list, tuple)):
        raise ToolError("'feats' must be a list of "
                        "feat ids or null")
    else:
        feats = [_int_value(f, "'feats' entry", 0,
                            0xFFFF) for f in feats_raw]
    skill_points = _int_arg(
        args, "skill_points_remaining",
        "player_level_up", default=0, lo=0, hi=0xFFFF)
    familiar_type = _int_arg(
        args, "familiar_type", "player_level_up",
        default=0, lo=-0x80000000, hi=0x7FFFFFFF)
    companion_type = _int_arg(
        args, "companion_type", "player_level_up",
        default=0, lo=-0x80000000, hi=0x7FFFFFFF)
    timeout = _tail_timeout(args, "player_level_up",
                            default=20.0, hi=None)
    try:
        res = CTX.player.level_up(
            class_id, hit_die,
            skill_changes=_int_map(args.get("skill_changes"),
                                   "skill_changes"),
            skill_points_remaining=skill_points,
            feats=feats,
            spells_added=_int_list_map(
                args.get("spells_added"), "spells_added"),
            spells_removed=_int_list_map(
                args.get("spells_removed"), "spells_removed"),
            ability_gain=ability_gain,
            familiar_type=familiar_type,
            # Names strip at the ends like every
            # other text arg (chat/script/setvar):
            # unstripped, " Pip " rode verbatim
            # into the builder and a whitespace-
            # only name was a name, not the ""
            # omission. Internal spaces stay.
            familiar_name=(_str_arg(
                args, "familiar_name",
                "player_level_up") or "").strip(),
            companion_type=companion_type,
            companion_name=(_str_arg(
                args, "companion_name",
                "player_level_up") or "").strip(),
            domains=domains, school=school, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(f"invalid level-up submission: {e}")
    lines = [f"Level-up verdict: {res['outcome']} "
             f"({res['elapsed_s']} s).",
             f"Confirmation: "
             f"{res.get('confirmation') or 'none'}"
             + (f" (answered the {res['phase']})"
                if res.get("phase") else "")
             + f"; submission sent: "
               f"{bool(res.get('submission_sent'))}; "
               f"applied: unknown (this call does not "
               f"read persisted state)."]
    if res["begin_reply"] is not None:
        body = res["begin_reply"]
        lines.append(
            f"Begin reply (1D, 04): {len(body)} bytes, "
            f"offered classes {res.get('offered_classes')}, "
            f"class_offered {res.get('class_offered')}, "
            f"raw {body.hex()}")
    elif res.get("phase") == "begin":
        lines.append("Begin reply (1D, 04): none - the "
                     "Begin itself was denied (1D, 02); "
                     "no submission was sent.")
    else:
        lines.append("Begin reply (1D, 04): none arrived; "
                     "no submission was sent.")
    minors = ", ".join(
        f"0x{ev['minor']:02x}" for ev in res["events"])
    lines.append(f"Level-up family messages seen: "
                 f"{minors or 'none'}.")
    if res["outcome"] == "no-verdict":
        lines.append(
            "No-verdict is not failure (#19): both "
            "proven level-ups applied with NO (1D, 01) "
            "Confirmation on the wire. Ground truth is "
            "the persisted .bic LvlStatList - check it "
            "before resubmitting, or a silent-but-applied "
            "level can be taken twice.")
    lines.append("Wire flow: (1D, 04) Begin -> server Begin "
                 "reply -> (1D, 00) submission -> (1D, 01) "
                 "Confirmation / (1D, 02) Deny. See PLAYER.md, "
                 "Level-up, and "
                 "docs/levelup-confirmation-witness.md.")
    return _text("\n".join(lines))


def tool_player_perception(args):
    st = CTX.player.status()
    if st["state"] == "disconnected":
        raise ToolError("the player session is not connected; "
                        "perception needs a live session")
    snap = CTX.player.perception_snapshot()
    lines = [
        f"Perception for the player session "
        f"({snap['server_name'] or '(unnamed server)'}, "
        f"module: {snap['module'] or '?'}), "
        f"state {snap['state']}."]
    own = snap["own"]
    lines.append(
        f"Own character: {own['name'] or '(unknown)'} "
        f"(resref {own['resref'] or '?'}, object "
        f"{own['object_id'] and hex(own['object_id']) or '?'}). "
        "Own position is not streamed, and the shout "
        "echo's tail is not a valid own-position witness "
        "for a protocol seat (PLAYER.md, Placement); it "
        "is read from the module location record when a "
        "world DB is configured.")
    lines.append(_area_line(snap))
    lines.append(f"Characters in-world "
                 f"({len(snap['characters'])}):")
    for e in snap["characters"]:
        lines.append(
            f"- {e['name']} (object "
            f"0x{e['object_id']:08x}, class {e['class_id']}, "
            f"reported {e['age_s']} s ago)")
    if snap.get("objects"):
        names = {e["object_id"]: e["name"]
                 for e in snap["characters"]}
        lines.append(
            "Object stream (LIVE, from (5, 1) game-object "
            "updates - event-driven: a position is where "
            "the object was when it last changed, not a "
            "continuous feed):")
        for o in snap["objects"]:
            label = names.get(o["object_id"]) or o.get("name")
            head = (f"- {label} " if label else "- ")
            head += f"object 0x{o['object_id']:08x} " \
                    f"({o['kind']})"
            if o["position"] is not None:
                x, y = o["position"]
                head += f" @ ({x}, {y})"
                if o["target"] is not None:
                    tx, ty = o["target"]
                    head += f" -> moving to ({tx}, {ty})"
            else:
                head += " (no position reported)"
            head += f" - updated {o['age_s']} s ago"
            lines.append(head)
    if snap["heard_positions"]:
        lines.append("Heard positions (speakers, at the "
                     "moment they spoke):")
        for h in snap["heard_positions"]:
            x, y, z = h["position"]
            lines.append(
                f"- {h['speaker_name'] or h['speaker_id']} "
                f"@ ({x}, {y}, {z}) via {h['channel']} "
                f"{h['age_s']} s ago: \"{h['text']}\"")
    if snap["server_texts"]:
        lines.append(_server_texts_header(snap))
        for t in snap["server_texts"]:
            lines.append(_server_text_line(t))
    lines.append(
        f"Stream: area_loaded_sent="
        f"{snap['stream']['area_loaded_sent']}, "
        f"(54, 2) ticks={snap['stream']['ticks_54_2']}, "
        f"(5, 1) object messages="
        f"{snap['stream'].get('object_messages_5_1', 0)}, "
        f"(4, 1) client-area messages="
        f"{snap['stream'].get('client_area_messages_4_1', 0)}, "
        f"module_loaded_sent="
        f"{snap['stream'].get('module_loaded_sent')}.")
    lines.extend(_repository_items_lines(snap))
    lines.extend(_unparsed_tail_lines(snap))
    lines.extend(_player_update_lines(snap))
    lines.extend(_action_event_lines(snap))
    lines.extend(_delete_lines(snap))
    lines.extend(_perception_area_directory_lines())
    return _text("\n".join(lines))


def _player_move_bridge(cfg, x, y, z, timeout):
    """Bridge-backed player_move: queue a `move` on the
    module bridge for the seat's tagged creature and watch
    the module's own location record for the result. The
    record is written on the module's ~60 s heartbeat (and
    on logout), so the watch runs longer than a wire move
    and polls it. Returns the move_to result shape plus
    the bridge queue id and final row state."""
    import math

    def pos():
        loc = _world_location(cfg["db"], cfg["account"],
                              cfg["charname"])
        if loc is None:
            return None
        return (loc["x"], loc["y"], loc["z"]), loc

    got = pos()
    if got is None:
        raise ToolError(
            "no location record for this character - the "
            "seat is not placed (reconnect so player_connect "
            "can seed one, or check NWN_PLAYER_WORLD_DB)")
    start, start_loc = got
    row_id = _bridge_queue_move(cfg, start_loc["area_tag"],
                                x, y, z)
    dest = (float(x), float(y), float(z))
    t0 = time.time()
    samples = 0
    last_pos = start
    last_move_at = time.time()
    outcome = None
    bridge_state = None
    while time.time() - t0 < timeout:
        time.sleep(3.0)
        bridge_state = _bridge_row(cfg["db"], row_id)
        if bridge_state and bridge_state["status"] == "refused":
            outcome = "refused"
            break
        got = pos()
        if got is None:
            continue
        p, _loc = got
        samples += 1
        if math.dist(p[:2], last_pos[:2]) > 0.05:
            last_pos = p
            last_move_at = time.time()
        if math.dist(p[:2], dest[:2]) <= 1.0:
            outcome = "arrived"
            break
        if bridge_state and bridge_state["status"] == "done" \
                and time.time() - last_move_at >= 65.0:
            # The bridge action completed and a full save
            # cycle passed with no movement: the walk was
            # accepted and went nowhere (bad destination or
            # an unplaced actor after all).
            outcome = "stuck"
            break
    if outcome is None:
        outcome = "timeout"
    return {"outcome": outcome, "from": start,
            "destination": dest, "end": last_pos,
            "elapsed_s": round(time.time() - t0, 1),
            "samples": samples, "bridge_row": row_id,
            "bridge": bridge_state}


def tool_player_move(args):
    x = _finite_arg(args, "x", "player_move",
                    hi=_FLOAT32_MAX)
    y = _finite_arg(args, "y", "player_move",
                    hi=_FLOAT32_MAX)
    if x is None or y is None:
        raise ToolError("player_move needs numeric 'x' and "
                        "'y' (and optional 'z')")
    z = _finite_arg(args, "z", "player_move",
                    default=0.0, hi=_FLOAT32_MAX)
    cfg = CTX.player_world
    if cfg is not None and cfg.get("bridge_tag"):
        timeout = _tail_timeout(args, "player_move",
                                default=150.0, hi=None)
        try:
            res = _player_move_bridge(cfg, x, y, z, timeout)
        except sqlite3.Error as e:
            raise ToolError(f"world DB error: {e}")
        bridge = res.get("bridge") or {}
        return _text(
            f"Move outcome: {res['outcome']} "
            f"(from {res['from']}, destination "
            f"{res['destination']}, end {res['end']}, "
            f"{res['elapsed_s']} s, {res['samples']} "
            "position samples) via the module bridge "
            f"(queue #{res['bridge_row']}, "
            f"{bridge.get('status')}: "
            f"{bridge.get('result')}). Movement runs "
            "server-side: the wire WalkTo is accepted but "
            "never answered for a protocol seat "
            "(PLAYER.md, Movement).")
    timeout = _tail_timeout(args, "player_move",
                            default=30.0, hi=None)
    try:
        res = CTX.player.move_to(x, y, z, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Move outcome: {res['outcome']} "
        f"(from {res['from']}, destination "
        f"{res['destination']}, end {res['end']}, "
        f"{res['elapsed_s']} s, {res['samples']} position "
        "samples) via the wire WalkTo. Note the 2026-12-03 "
        "spike finding: the walk verbs are accepted but "
        "never answered for a protocol seat, placed or "
        "not; configure NWN_PLAYER_WORLD_DB + "
        "NWN_PLAYER_BRIDGE_TAG for bridge movement "
        "(PLAYER.md, Movement).")


def tool_player_drive(args):
    x = _finite_arg(args, "x", "player_drive",
                    hi=_FLOAT32_MAX)
    y = _finite_arg(args, "y", "player_drive",
                    hi=_FLOAT32_MAX)
    if x is None or y is None:
        raise ToolError("player_drive needs numeric 'x' "
                        "and 'y'")
    kwargs = {}
    if args.get("area_oid") is not None:
        kwargs["area_oid"] = _tail_oid(
            args, "player_drive", key="area_oid")
    # session drive_to ranges: word 0..0xFFF heading
    # override, byte1/byte2 BYTEs; bool word passed
    # its isinstance(int) check as heading 1.
    for name, hi in (("word", 0xFFF),
                     ("byte1", 0xFF), ("byte2", 0xFF)):
        if args.get(name) is not None:
            kwargs[name] = _int_arg(
                args, name, "player_drive",
                lo=0, hi=hi)
    if args.get("timeout") is not None:
        kwargs["timeout"] = _tail_timeout(
            args, "player_drive", hi=None)
    try:
        res = CTX.player.drive_to(x, y, **kwargs)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Drive outcome: {res['outcome']} "
        f"(from {res['from']}, destination "
        f"{res['destination']}, end {res['end']}, "
        f"{res['elapsed_s']} s, {res['samples']} position "
        f"samples) via DriveControl (6/0x1D direction "
        f"stream, {res.get('sends', '?')} sends + abort; "
        f"area_oid 0x{res['area_oid']:08x} from "
        f"{res['area_source']}, word {res['word']}, "
        f"byte1 {res['byte1']}, byte2 {res['byte2']}; "
        "live-proven form 2026-12-12, INTERACT.md). "
        "'stuck' with a correct area oid points at the "
        "creature+0xec / +0x8a4 gates, not the wire. "
        f"Witness (#279): action events "
        f"{res.get('witness', {}).get('action_events_before')} "
        f"-> "
        f"{res.get('witness', {}).get('action_events_after')} "
        f"({len(res.get('witness', {}).get('action_events_during') or [])} "
        f"during drive), server texts "
        f"{res.get('witness', {}).get('server_texts_before')} "
        f"-> "
        f"{res.get('witness', {}).get('server_texts_after')}; "
        "read the during-drive events in player_perception "
        "action-state lines - none naming the attacker on "
        "an arrived drive-away is the break-combat shape, "
        "one appearing is re-engage.")


def tool_player_follow_drive(args):
    object_id = _tail_oid(args,
                          "player_follow_drive")
    kwargs = {}
    if args.get("area_oid") is not None:
        kwargs["area_oid"] = _tail_oid(
            args, "player_follow_drive",
            key="area_oid")
    if args.get("timeout") is not None:
        kwargs["timeout"] = _tail_timeout(
            args, "player_follow_drive", hi=None)
    if args.get("stop_radius") is not None:
        kwargs["stop_radius"] = _finite_arg(
            args, "stop_radius",
            "player_follow_drive", lo=0,
            hi=_FLOAT32_MAX)
    try:
        res = CTX.player.follow_drive(object_id, **kwargs)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Follow outcome: {res['outcome']} "
        f"(target 0x{res['object_id']:x} last perceived "
        f"at {res['target']}, end {res['end']}, "
        f"{res['slices']} drive slices, "
        f"{res['elapsed_s']} s). No server follow verb "
        "exists (associate-command gate, desk pin "
        "2026-12-11); this rides DriveControl slices "
        "toward the (5,1) object-stream position. "
        "target-lost means no fresh perceived position; "
        "stuck means a drive slice stopped locomoting.")


def tool_player_drive_abort(args):
    try:
        CTX.player.drive_abort()
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "AbortDriveControl sent (wire 6/0x21): the "
        "queued action-51 Drive node is removed "
        "server-side; no reply frame - the witness is "
        "position stopping.")


#: player_use bit forms: the two ReadBOOLs of (6, 0x0B)
#: (close_inventory read first, then left_click) encoded
#: as fragment bytes (protocol.USE_FORM_*; #11). The
#: both-BOOLs form 0xB8 is deliberately absent until it
#: is live-probed, and the pre-fragment bytes
#: (0x00 / 0x40 / 0x80 / 0xC0) cannot be produced: they
#: read both-BOOLs-false or bail on underflow.
_USE_FORMS = {"left_click": 0xA8, "radial": 0xA0,
              "close_inventory": 0xB0}


def _strict_int(value):
    # Bare int() accepted alias spellings (#365):
    # whitespace-padded, signed-plus, underscore-grouped,
    # leading-zero, -0, and non-ASCII-digit strings all
    # parsed, so the value that shipped was not always
    # the spelling the caller sent. Numeric strings stay
    # legal in canonical ASCII decimal only.
    if isinstance(value, bool):
        raise TypeError("bool is not an int here")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        body = value[1:] if value.startswith("-") \
            else value
        if body and body.isascii() and body.isdigit() \
                and (body == "0" and value == "0"
                     or not body.startswith("0")):
            return int(value)
        raise ValueError(
            f"non-canonical integer spelling {value!r}")
    raise TypeError(
        f"not an integer: {type(value).__name__}")


def _int_arg(args, key, tool, default=None, lo=None,
             hi=None):
    # Grid/slot/index ints on the capstone-feeding
    # verbs: bare int() turned True into cell/slot 1
    # and truncated 1.9, so a poisoned send read back
    # as the silent occupied-cell/refusal pattern
    # (#107). Refuse bool/float pre-send; a numeric
    # string stays accepted (unambiguous).
    value = args.get(key)
    if value is None:
        return default
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{tool} '{key}' must be an integer, "
            f"got {value!r}")
    try:
        out = _strict_int(value)
    except (TypeError, ValueError):
        raise ToolError(
            f"{tool} '{key}' must be an integer, "
            f"got {value!r}")
    if (lo is not None and out < lo) or \
            (hi is not None and out > hi):
        raise ToolError(
            f"{tool} '{key}' must be an integer "
            f"{lo}..{hi}, got {value!r}")
    return out


def _require_int(args, key, tool, lo, hi):
    # _int_arg for a required field: missing is a
    # refusal, not a None that int()s downstream.
    out = _int_arg(args, key, tool, lo=lo, hi=hi)
    if out is None:
        raise ToolError(
            f"{tool} '{key}' must be an integer "
            f"{lo}..{hi}, got None")
    return out


def _int_value(value, what, lo, hi):
    # One list/map entry (feats, domains, skill/spell
    # maps): same bool/float refusal as _int_arg, so
    # True is not feat/domain/skill 1 and 1.9 does
    # not truncate to a different entry.
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{what} must be an integer {lo}..{hi}, "
            f"got {value!r}")
    try:
        out = _strict_int(value)
    except (TypeError, ValueError):
        raise ToolError(
            f"{what} must be an integer {lo}..{hi}, "
            f"got {value!r}")
    if not lo <= out <= hi:
        raise ToolError(
            f"{what} must be an integer {lo}..{hi}, "
            f"got {value!r}")
    return out


def _bool_arg(args, key, tool, default):
    # bool("false") is True: a string/number flag
    # silently sent the opposite trade/chat state.
    # Only a real JSON boolean (or omission) passes.
    if key not in args:
        return default
    value = args.get(key)
    if not isinstance(value, bool):
        raise ToolError(
            f"{tool} '{key}' must be a boolean, "
            f"got {value!r}")
    return value


# Largest finite float32: coordinates ride the wire
# as float32 (struct "<f"), so a finite float64 past
# this (1e308) crashed the builder pack bare - and
# on the bridge-move path queued a location in
# scientific notation the consumer refuses.
_FLOAT32_MAX = 3.4028235e38


def _finite_arg(args, key, tool, default=None,
                lo=None, hi=None):
    # Coordinates / radii / long waits: bool is 1.0 m,
    # nan/inf is a point no area contains (or a wait
    # that never ends), garbage raised bare float()
    # outside the tool wrap. A huge JSON integer
    # (10**400) raises OverflowError from float(),
    # not ValueError - same bare crash, every verb
    # here. Numeric strings stay. hi bounds the
    # magnitude (float32 coordinates); waits pass no
    # hi and keep their caller-side clamp.
    raw = args.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ToolError(
            f"{tool} '{key}' must be a finite "
            f"number, got {raw!r}")
    try:
        out = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ToolError(
            f"{tool} '{key}' must be a finite "
            f"number, got {raw!r}")
    if out != out or out in (float("inf"),
                             float("-inf")) \
            or (lo is not None and out < lo) \
            or (hi is not None and abs(out) > hi):
        raise ToolError(
            f"{tool} '{key}' must be a finite "
            f"number"
            + (f" >= {lo:g}" if lo is not None else "")
            + (f" within float32 range"
               if hi is not None else "")
            + f", got {raw!r}")
    return out


def _refuse_lone_surrogates(value, tool, key):
    # JSON can carry a lone surrogate escape
    # (a high surrogate with no low partner) that
    # json.loads happily turns into a str no UTF-8
    # encoder accepts. Such a string passed every
    # isinstance check, then detonated downstream:
    # dm_say/player_say queued it and reported
    # success, and the hold loop encode raised
    # UnicodeEncodeError, which the hold loop
    # outer handler turned into a disconnected
    # seat - one ill-formed chat killed the DM
    # session. Bridge tags/resrefs hit the same
    # wall as a bare UnicodeEncodeError from the
    # sqlite insert (not sqlite3.Error, so it
    # escaped the BridgeError wrap). Refuse at
    # the validator, before any queue/row/state
    # is touched. Valid Unicode - astral planes
    # included, a JSON surrogate PAIR decodes to
    # one codepoint - is untouched.
    if any(0xD800 <= ord(c) <= 0xDFFF
           for c in value):
        raise ToolError(
            f"{tool} {key!r} must be valid Unicode "
            f"text (no lone surrogates - it cannot "
            f"be encoded for the wire or the bridge "
            f"DB), got {value!r}")


def _str_arg(args, key, tool):
    # Connect-family string fields: a non-string
    # truthy value (123, [], True) flowed into
    # expanduser/open/socket and raised bare
    # TypeError outside the tool wrap, or logged
    # in as a coerced account/host. Missing and
    # empty string keep the env/default fallback
    # chain the connect tools have always had.
    value = args.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ToolError(
            f"{tool} {key!r} must be a string, "
            f"got {value!r}")
    _refuse_lone_surrogates(value, tool, key)
    return value


def _connect_str_arg(args, key, tool):
    # Connect-family strings strip, and whitespace-only
    # refuses (#306): host/account/seat_name/events_file
    # of " " were truthy and flowed through as real
    # values (an events file literally named space).
    # Chat text keeps _str_arg: its whitespace is content.
    value = _str_arg(args, key, tool)
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        raise ToolError(
            f"{tool} {key!r} is whitespace-only - pass a "
            f"real value or omit it")
    return stripped


def _connect_port(args, tool, *fallbacks):
    # port: bare int() turned True into port 1,
    # truncated 5122.9, silently defaulted 0, and
    # passed 70000/-1 to the socket. Numeric
    # strings (env config) stay legal.
    raw = args.get("port")
    if raw is None or raw == "":
        raw = next((f for f in fallbacks
                    if f is not None and f != ""), 5122)
    return _int_value(raw, f"{tool} port", 1, 65535)


def _connect_timeout(args, tool, env_name, default):
    # in_world_timeout: float(... or default)
    # turned True into 1.0 s, silently defaulted
    # an explicit 0, and let nan/inf park the
    # login wait forever. Numeric strings (env
    # config) stay legal; must be finite > 0.
    raw = args.get("in_world_timeout")
    if raw is None or raw == "":
        raw = _env(env_name) or default
    if isinstance(raw, bool):
        raise ToolError(
            f"{tool} in_world_timeout must be a "
            f"finite number of seconds > 0, "
            f"got {raw!r}")
    try:
        out = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ToolError(
            f"{tool} in_world_timeout must be a "
            f"finite number of seconds > 0, "
            f"got {raw!r}")
    if out != out or out in (float("inf"),
                             float("-inf")) or out <= 0:
        raise ToolError(
            f"{tool} in_world_timeout must be a "
            f"finite number of seconds > 0, "
            f"got {raw!r}")
    return out


def _position_arg(args, tool):
    # Cast ground point: a string position iterated
    # per character ("123" became (1.0, 2.0, 3.0)),
    # bool/nan/inf packed straight onto the wire.
    raw = args.get("position")
    if raw is None:
        return None
    if not isinstance(raw, (list, tuple)) \
            or len(raw) != 3:
        raise ToolError(
            f"{tool} 'position' must be [x, y, z] "
            f"numbers, got {raw!r}")
    pos = []
    for v in raw:
        if isinstance(v, bool):
            raise ToolError(
                f"{tool} 'position' must be "
                f"[x, y, z] finite numbers, "
                f"got {raw!r}")
        try:
            coord = float(v)
        except (TypeError, ValueError, OverflowError):
            raise ToolError(
                f"{tool} 'position' must be "
                f"[x, y, z] finite numbers, "
                f"got {raw!r}")
        if coord != coord or coord in (
                float("inf"), float("-inf")) \
                or abs(coord) > _FLOAT32_MAX:
            raise ToolError(
                f"{tool} 'position' must be "
                f"[x, y, z] finite numbers, "
                f"got {raw!r}")
        pos.append(coord)
    return tuple(pos)


def tool_player_attack(args):
    oid = _tail_oid(args, "player_attack")
    timeout = _tail_timeout(args, "player_attack")
    try:
        res = CTX.player.attack_witnessed(
            oid, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [
        f"Attack queued on the player session (wire "
        f"message 6/02, target object 0x{oid:08x}, sent "
        "on the next hold-loop tick). Desk-pinned wire "
        "form (INTERACT.md pass 28); the live queue/"
        "combat witness is still owed - treat this send "
        "as the probe, not as proven."]
    if res["witnessed"]:
        w = res["witness"]
        lines.append(
            f"Queue witness: a (5, 1) UpdateObject mask "
            f"0x{w['mask']:02x} for this creature with a "
            f"decoded action target naming the target "
            f"arrived within {res['elapsed_s']} "
            "s of the send - the server accepted the "
            "message, resolved the target, and queued "
            "the action.")
    elif res.get("weak_witnesses"):
        for w in res["weak_witnesses"]:
            lines.append(
                f"Weak evidence only (not a queue witness): "
                f"a (5, 1) UpdateObject mask "
                f"0x{w['mask']:02x} by actor "
                f"0x{w['actor_oid']:08x} - {w['evidence']}. "
                "The attack action shape is undecoded, so "
                "this does not prove the server queued the "
                "attack; witness the effect instead: "
                "(18, x) combat-chat traffic, the target "
                "HP, the server log.")
    else:
        lines.append(
            f"No queue witness within {timeout:g} s: no "
            "(5, 1) action-state record naming the target "
            "was observed. That is not proof of failure - "
            "acceptance is server-side, and a target "
            "outside the seat's stream may queue silently "
            "(the R6 streaming blind spot). Witness the "
            "effect instead: (18, x) combat-chat traffic, "
            "the target's HP, the server log.")
    return _text("\n".join(lines))


_MODE_NAMES = {
    "detect": 0, "stealth": 1, "parry": 2,
    "power_attack": 3, "improved_power_attack": 4,
    "counterspell": 5, "flurry": 6, "rapid_shot": 7,
    "expertise": 8, "improved_expertise": 9,
    "defensive_cast": 10, "dirty_fighting": 11,
}
_SKILL_NAMES = {
    "disable_trap": 2, "heal": 4, "hide": 5,
    "move_silently": 8,
    "open_lock": 9, "pickpocket": 13, "search": 14,
    "set_trap": 15, "taunt": 18,
}
_FEAT_NAMES = {
    "disarm": 9, "improved_disarm": 16,
    "improved_knockdown": 17, "knockdown": 23,
}


def _tail_oid(args, tool, key="object_id"):
    # Tail verbs (#129: taunt/knockdown/disarm/modes/
    # search/stealth via use_skill/use_feat/toggle,
    # plus lock/unlock) read a flat witness as the
    # silent feat/skill-gated refusal pattern, so a
    # coerced target oid poisons the read: int(True)
    # sent the verb at oid 1, int(1.9) truncated to
    # oid 1, and 0/negative/over-32-bit oids masked
    # in the builders to some other object. Refuse
    # before anything is sent; a numeric string stays
    # accepted (unambiguous), OBJECT_INVALID
    # 2130706432 stays legal for ground forms.
    value = args.get(key)
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{tool} needs integer '{key}', "
            f"got {value!r} - a bool/float oid would "
            "silently target a different object")
    try:
        oid = _strict_int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{tool} needs integer "
                        f"'{key}' - the target game "
                        "object id (perception "
                        "stream/roster, or DM inspect)")
    if oid <= 0 or oid > 0xFFFFFFFF:
        raise ToolError(
            f"{tool} '{key}' must be a positive "
            f"32-bit object id, got {value!r} - "
            "0/negative/over-range oids mask to a "
            "different object on the wire")
    return oid


def _tail_sub_id(args, key, hi, tool):
    # subskill (BYTE) / subfeat (WORD): same coercion
    # trap as _tail_oid (True became sub-id 1, 1.9
    # truncated, garbage raised a bare ValueError
    # outside the tool wrap). hi mirrors the
    # protocol byte/word field guards.
    value = args.get(key)
    if value is None:
        return 0
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{tool} '{key}' must be an integer "
            f"0..{hi}, got {value!r}")
    try:
        sub = _strict_int(value)
    except (TypeError, ValueError):
        raise ToolError(
            f"{tool} '{key}' must be an integer "
            f"0..{hi}, got {value!r}")
    if not 0 <= sub <= hi:
        raise ToolError(
            f"{tool} '{key}' must be an integer "
            f"0..{hi}, got {value!r}")
    return sub


def _tail_timeout(args, tool, default=6.0, hi=60):
    # timeout=0 is a real request (check once), not
    # the 6 s default the old `or 6.0` made it; a
    # nan timeout never reaches its deadline in
    # _queue_witnessed (time >= nan is False) and
    # inf/huge parks the tool - the toggle-mode cap
    # (#139/#147) applied to the queue-witnessed
    # tail verbs, and (default per handler) to the
    # capstone-feeding attack/container/pickup/
    # store/inventory verbs, whose flat witness
    # reads the same way (#107).
    # hi=None for the long locomotion/level-up
    # waits, whose legitimate runs pass the 60 s
    # witness cap; finite/>= 0 still always.
    cap = f" and <= {hi:g}" if hi is not None else ""
    raw = args.get("timeout")
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ToolError(
            f"{tool} timeout must be a finite number "
            f"of seconds >= 0{cap}, got {raw!r}")
    try:
        timeout = float(raw)
    except (TypeError, ValueError, OverflowError):
        raise ToolError(
            f"{tool} timeout must be a finite number "
            f"of seconds >= 0{cap}, got {raw!r}")
    if timeout < 0 \
            or (hi is not None and timeout > hi) \
            or timeout != timeout \
            or timeout == float("inf"):
        raise ToolError(
            f"{tool} timeout must be a finite number "
            f"of seconds >= 0{cap}, got {raw!r}")
    return timeout


def _tail_position(args, tool):
    # Ground point for use_skill: bool/nan/inf coords
    # packed straight onto the wire before (True is
    # 1.0 m, nan/inf a point no area contains), and
    # garbage raised bare outside the tool wrap.
    pos = []
    for key in ("x", "y", "z"):
        raw = args.get(key)
        if raw is None:
            pos.append(0.0)
            continue
        if isinstance(raw, bool):
            raise ToolError(
                f"{tool} '{key}' must be a finite "
                f"number, got {raw!r}")
        try:
            coord = float(raw)
        except (TypeError, ValueError, OverflowError):
            raise ToolError(
                f"{tool} '{key}' must be a finite "
                f"number, got {raw!r}")
        if coord != coord or coord in (float("inf"),
                                       float("-inf")) \
                or abs(coord) > _FLOAT32_MAX:
            raise ToolError(
                f"{tool} '{key}' must be a finite "
                f"number, got {raw!r}")
        pos.append(coord)
    return tuple(pos)


def _tail_report(label, wire, oid, res, timeout, note):
    lines = [f"{label} sent on the player session "
             f"(wire message {wire}, target object "
             f"0x{oid & 0xFFFFFFFF:08x}). {note}"]
    if res["witnessed"]:
        w = res["witness"]
        lines.append(
            f"Queue witness: a (5, 1) UpdateObject mask "
            f"0x{w['mask']:02x} for this creature naming "
            f"the target within {res['elapsed_s']} s - "
            "the server accepted and queued the action.")
    else:
        lines.append(
            f"No queue witness within {timeout:g} s. Not "
            "proof of failure: acceptance is server-side, "
            "a gated target (already locked/unlocked, "
            "feat/skill absent) queues nothing silently, "
            "and stream blind spots hide records. Witness "
            "the effect: door locked state via bridge "
            "inspect, combat-chat (18, x), feedback, the "
            "object stream.")
    # Effect-window bracket (#282): use_skill/use_feat
    # results carry it; lock/unlock queue results do
    # not. Render it so the flip evidence (feedback id,
    # combat minors, target entry diff, appeared oids)
    # is readable from this one result.
    if "effect_window_s" in res:
        def _entry_s(entry):
            if not entry:
                return "absent"
            mask = entry.get("last_mask")
            return (f"mask "
                    f"{f'0x{mask:04x}' if mask is not None else '?'} "
                    f"opaque "
                    f"{entry.get('position_opaque_hex') or '-'} "
                    f"ff {entry.get('ff_group_hex') or '-'} "
                    f"record "
                    f"{entry.get('last_record_hex') or '-'}")
        lines.append(
            f"Effect window {res['effect_window_s']:g} s: "
            f"target-entry before: "
            f"{_entry_s(res.get('target_entry_before'))}; "
            f"after: "
            f"{_entry_s(res.get('target_entry_after'))} "
            f"({len(res.get('target_entry_records') or [])} "
            "record(s) in window"
            + (", truncated by poll cadence"
               if res.get(
                   "target_entry_records_truncated")
               else "")
            + ").")
        appeared = res.get("appeared_object_ids") or []
        disappeared = res.get(
            "disappeared_object_ids") or []
        if appeared or disappeared:
            lines.append(
                "Appeared oids: "
                + (", ".join(f"0x{o:08x}"
                             for o in appeared)
                   or "none")
                + "; disappeared oids: "
                + (", ".join(f"0x{o:08x}"
                             for o in disappeared)
                   or "none") + ".")
        for t in res.get("server_texts_new") or []:
            fb = t.get("feedback_id")
            name = t.get("feedback_name")
            cls = t.get("feedback_class")
            pred = t.get("predicted_name")
            lines.append(
                "Server text in window: "
                + (f"[feedback {fb}"
                   f"{' ' + name if name else ''}"
                   + (f" ({cls}"
                      f"{': ' + pred if pred else ''})"
                      if cls else "")
                   + "] "
                   if fb is not None else "")
                + f"{t.get('text') or ''}".strip())
        # Pick-pocket transfer bracket (#105): only the
        # skill-13 wrapper carries these keys.
        if "inventory_gained" in res:
            def _items_s(items):
                if items is None:
                    return "unknown (repository unseen)"
                if not items:
                    return "none"
                return ", ".join(
                    f"0x{it['object_id']:08x} "
                    f"{it.get('name') or '(unnamed)'} "
                    f"[{it.get('tag_before') or '-'} -> "
                    f"{it.get('tag_after') or '-'}]"
                    for it in items)
            lines.append(
                "Own-inventory bracket (R/I union by "
                "oid): gained "
                + _items_s(res.get("inventory_gained"))
                + "; lost "
                + _items_s(res.get("inventory_lost"))
                + ".")
            lines.append(
                "Transfer bar: queue witness + feedback "
                "prove send/attempt only, not a transfer; "
                "a repository gain in the window is the "
                "in-session hint and success stays "
                "unclaimed -- hard-confirm item + gold "
                "in the saved .bic after logout (no "
                "surface reads own gold), and pin any "
                "predicted feedback id only once "
                "observed live.")
        if res.get("major18_after") != res.get(
                "major18_before"):
            lines.append(
                "Major-18 traffic in window: "
                f"{res['major18_before']} -> "
                f"{res['major18_after']} "
                f"({res.get('major18_by_minor_new')}).")
        if res.get("witness_limit"):
            lines.append(
                f"Witness limit: {res['witness_limit']}.")
    return _text("\n".join(lines))


def tool_player_unlock(args):
    oid = _tail_oid(args, "player_unlock")
    timeout = _tail_timeout(args, "player_unlock")
    try:
        res = CTX.player.unlock_object_witnessed(
            oid, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _tail_report(
        "Unlock", "6/0C", oid, res, timeout,
        "Server queues AddUnlockObjectAction (key / "
        "Open Lock per the object lock settings).")


def tool_player_lock(args):
    oid = _tail_oid(args, "player_lock")
    timeout = _tail_timeout(args, "player_lock")
    try:
        res = CTX.player.lock_object_witnessed(
            oid, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _tail_report(
        "Lock", "6/0E", oid, res, timeout,
        "Server queues AddLockObjectAction when the "
        "target is lockable and unlocked.")


def tool_player_toggle_mode(args):
    mode = args.get("mode")
    if isinstance(mode, str):
        if mode not in _MODE_NAMES:
            raise ToolError(
                "'mode' must be one of "
                + " / ".join(sorted(_MODE_NAMES))
                + f" or its integer (got {mode!r})")
        mode = _MODE_NAMES[mode]
    if isinstance(mode, (bool, float)) \
            or not isinstance(mode, int) \
            or not 0 <= mode <= 12:
        raise ToolError("player_toggle_mode needs "
                        "'mode' (name or integer 0-12); "
                        f"got {mode!r} - a bool/float/"
                        "string/out-of-range mode would "
                        "silently toggle a different mode "
                        "(True is stealth)")
    oid = args.get("object_id")
    if oid is not None:
        oid = _tail_oid(args, "player_toggle_mode")
    # Counterspell is the only mode carrying an oid
    # (#460): refuse the pairing here, before the
    # session, instead of relying on the builder raise
    # arriving wrapped as a witness-shaped failure.
    if mode == 5 and oid is None:
        raise ToolError(
            "player_toggle_mode counterspell (mode 5) "
            "needs 'object_id' (the caster to counter)")
    if mode != 5 and oid is not None:
        raise ToolError(
            "player_toggle_mode only counterspell "
            "(mode 5) takes 'object_id'; other modes "
            "are the bare mode byte")
    # timeout=0 is a real request (check once, no
    # wait), not a missing value; a non-numeric,
    # negative, or over-cap (60 s, matching the
    # session cap) timeout is a ToolError, never a
    # bare float() raise outside the wrap below.
    raw_timeout = args.get("timeout")
    if raw_timeout is None:
        timeout = 6.0
    else:
        try:
            if isinstance(raw_timeout, bool):
                raise ValueError("bool is not a timeout")
            timeout = float(raw_timeout)
        except (TypeError, ValueError, OverflowError):
            raise ToolError(
                "player_toggle_mode timeout must be a "
                "number of seconds >= 0 and <= 60 (0 "
                "checks once without waiting)")
        if timeout < 0 or timeout > 60 \
                or timeout != timeout \
                or timeout == float("inf"):
            raise ToolError(
                "player_toggle_mode timeout must be a "
                "finite number of seconds >= 0 and "
                "<= 60 (0 checks once without "
                "waiting)")
    try:
        res = CTX.player.toggle_mode_witnessed(
            mode, oid, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    name = {v: k for k, v in _MODE_NAMES.items()}.get(
        mode, f"mode {mode}")
    extra = (f" on caster 0x{oid & 0xFFFFFFFF:08x}"
             if oid is not None else "")
    head = (f"Toggle {name}{extra} sent (wire message "
            "6/0A). Instant server-side mode flip, no "
            "queue record; toggling again turns it off. ")
    entry_label = ("target-entry" if oid is not None
                   else "own-entry")
    # Mode-state diff surface (#281): baseline vs after
    # record bytes, so the on/off diff is readable from
    # this one result instead of racing the next
    # movement update through perception.
    def _entry_s(entry):
        if not entry:
            return "absent"
        mask = entry.get("last_mask")
        return (f"mask "
                f"{f'0x{mask:04x}' if mask is not None else '?'} "
                f"opaque "
                f"{entry.get('position_opaque_hex') or '-'} "
                f"ff {entry.get('ff_group_hex') or '-'} "
                f"record "
                f"{entry.get('last_record_hex') or '-'}")
    diff = (f" {entry_label} before: "
            f"{_entry_s(res.get('entry_before'))}; after: "
            f"{_entry_s(res.get('entry_after'))}.")
    appeared = res.get("appeared_object_ids") or []
    disappeared = res.get("disappeared_object_ids") or []
    if appeared or disappeared:
        diff += (
            " Appeared oids: "
            + (", ".join(f"0x{o:08x}" for o in appeared)
               or "none")
            + "; disappeared oids: "
            + (", ".join(f"0x{o:08x}" for o in disappeared)
               or "none") + ".")
    if res["witnessed"]:
        return _text(
            head
            + f"Acceptance witness ({res['basis']}): "
            f"(5, 1) stream delta "
            f"{res['stream_delta']}, {entry_label} "
            f"updates delta "
            f"{res['target_updates_delta']} within "
            f"{res['elapsed_s']} s - the pattern accepted "
            "toggles showed live. Mode state itself is "
            "unparsed; this is not effect proof, so "
            "confirm the mode effect (combat delta, "
            "perception change, detection) before "
            "claiming the verb works." + diff)
    limit = (f" Witness limit: {res['witness_limit']}."
             if res.get("witness_limit") else "")
    return _text(
        head
        + f"No acceptance witness within {timeout:g} s "
        f"((5, 1) stream delta {res['stream_delta']}, "
        f"{entry_label} updates delta "
        f"{res['target_updates_delta']}). Flat is the "
        "pattern a feat/skill-gated refusal showed live "
        "(a mode the creature lacks refuses silently "
        "server-side); a stream delta without a "
        f"{entry_label} refresh is contamination, not "
        "acceptance. Not proof the send was dropped."
        + limit + diff)


def _named_id(args, key, names, tool):
    value = args.get(key)
    if isinstance(value, str):
        if value not in names:
            raise ToolError(
                f"'{key}' must be one of "
                + " / ".join(sorted(names))
                + f" or its integer id (got {value!r})")
        return names[value]
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{tool} needs '{key}' (name or integer "
            f"id), got {value!r} - a bool/float id "
            "would silently fire a different verb "
            "(True is id 1)")
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{tool} needs '{key}' (name "
                        "or integer id)")


def tool_player_use_skill(args):
    skill = _named_id(args, "skill", _SKILL_NAMES,
                      "player_use_skill")
    oid = _tail_oid(args, "player_use_skill")
    subskill = _tail_sub_id(args, "subskill", 0xFF,
                            "player_use_skill")
    pos = _tail_position(args, "player_use_skill")
    timeout = _tail_timeout(args, "player_use_skill")
    try:
        res = CTX.player.use_skill_witnessed(
            skill, oid, subskill, pos, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    note = (
        "Server runs UseSkill (search/taunt/pickpocket/"
        "open lock/disable trap/set trap by id). Waits "
        "the full timeout as the effect window and "
        "brackets it (target entry diff, feedback, "
        "major-18 traffic) per #282.")
    if skill == 13:
        note += (
            " Pick pocket additionally brackets the "
            "own-inventory R/I union (gained/lost by "
            "oid) and classifies feedback observed "
            "(57/150) vs predicted (4/5/46/47/48) vs "
            "other per #105; refresh inventory before "
            "firing or the delta reads unknown.")
    return _tail_report(
        f"Use skill {skill}", "6/07", oid, res, timeout,
        note)


def tool_player_use_feat(args):
    feat = _named_id(args, "feat", _FEAT_NAMES,
                     "player_use_feat")
    oid = _tail_oid(args, "player_use_feat")
    subfeat = _tail_sub_id(args, "subfeat", 0xFFFF,
                           "player_use_feat")
    timeout = _tail_timeout(args, "player_use_feat")
    try:
        res = CTX.player.use_feat_witnessed(
            feat, oid, subfeat, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _tail_report(
        f"Use feat {feat}", "6/06", oid, res, timeout,
        "Server runs UseFeat (knockdown/disarm by id); "
        "waits the full timeout as the effect window "
        "and brackets it (target entry diff, appeared "
        "oids, feedback, major-18 traffic) per #282.")


def tool_player_trade(args):
    action = args.get("action")
    timeout = _tail_timeout(args, "player_trade")
    player = CTX.player
    try:
        if action == "start":
            oid = _tail_oid(args, "player_trade")
            initiator = (
                _tail_oid(args, "player_trade",
                          key="initiator_id")
                if args.get("initiator_id") is not None
                else 0x7F000000)
            res = player.barter_start_witnessed(
                oid, initiator, timeout=timeout)
            verdict = res["witness"]
            if verdict and verdict["minor"] == 11:
                parsed = verdict["parsed"] or {}
                return _text(
                    f"Trade start REFUSED by server "
                    f"(35/11 reject: "
                    f"{parsed.get('reason_name')}) for "
                    f"recipient 0x{oid & 0xFFFFFFFF:08x}. "
                    "Fix the named cause (range, busy, "
                    "invalid target) and retry.")
            if res["witnessed"]:
                return _text(
                    f"Trade started with recipient "
                    f"0x{oid & 0xFFFFFFFF:08x}: server "
                    f"(35/2) start reply within "
                    f"{res['elapsed_s']} s. Offer items "
                    "with action=add, then lock, then "
                    "accept; the partner seat does the "
                    "same on its side.")
            return _text(
                f"Trade start sent to recipient "
                f"0x{oid & 0xFFFFFFFF:08x} (wire 35/01); "
                f"no (35/2) start or (35/11) reject "
                f"within {timeout:g} s. Not proof of "
                "failure - the partner may still need "
                "to answer, or the seats are out of "
                "barter range.")
        if action in ("add", "remove", "move"):
            oid = _tail_oid(args, "player_trade")
            x = _int_arg(args, "x", "player_trade",
                         default=0, lo=0, hi=0xFF)
            y = _int_arg(args, "y", "player_trade",
                         default=0, lo=0, hi=0xFF)
            getattr(player, f"barter_{action}_item")(
                oid, x, y)
            minor = {"add": "05", "remove": "06",
                     "move": "0D"}[action]
            return _text(
                f"Trade {action} queued for item "
                f"0x{oid & 0xFFFFFFFF:08x} at grid "
                f"({x}, {y}) (wire 35/{minor}). No "
                "dedicated reply exists; the offer "
                "lists ride the (5, 1) repository "
                "stream - confirm via inventory after "
                "lock + accept on both sides. Queued is "
                "not a flush witness.")
        if action == "lock":
            locked = _bool_arg(args, "locked",
                               "player_trade", True)
            res = player.barter_lock_witnessed(
                locked, timeout=timeout)
            if res.get("verdict") == "lock_mismatch":
                return _text(
                    f"Trade list "
                    f"{'lock' if locked else 'unlock'} "
                    "sent (wire 35/07); (35/8) lock reply "
                    "arrived but its BOOL does not match "
                    "the requested state - the list state "
                    "is NOT witnessed as requested; read "
                    "the offer lists before accepting.")
            return _text(
                f"Trade list {'lock' if locked else 'unlock'} "
                f"sent (wire 35/07); (35/8) lock reply "
                + (f"witnessed within "
                   f"{res['elapsed_s']} s."
                   if res["witnessed"] else
                   f"not seen within {timeout:g} s."))
        if action == "accept":
            accepted = _bool_arg(args, "accepted",
                                 "player_trade", True)
            res = player.barter_accept_witnessed(
                accepted, timeout=timeout)
            if res.get("verdict") == "closed":
                return _text(
                    f"Trade accept={accepted} sent "
                    "(wire 35/09); the trade CLOSED "
                    "(35/4) in the window - that is a "
                    "cancel/close, not an accept witness. "
                    "No transfer is witnessed.")
            return _text(
                f"Trade accept={accepted} sent "
                f"(wire 35/09); reply "
                + (f"(35/{res['witness']['minor']}) "
                   f"witnessed within "
                   f"{res['elapsed_s']} s. The transfer "
                   "fires when both sides locked and "
                   "accepted - witness it in both "
                   "inventories."
                   if res["witnessed"] else
                   f"not seen within {timeout:g} s; "
                   "the partner may not have locked/"
                   "accepted yet."))
        if action == "close":
            res = player.barter_close_witnessed(
                timeout=timeout)
            return _text(
                "Trade close sent (wire 35/03); "
                "(35/4) close reply "
                + (f"witnessed within "
                   f"{res['elapsed_s']} s."
                   if res["witnessed"] else
                   f"not seen within {timeout:g} s."))
        if action == "window":
            player.barter_window(
                _bool_arg(args, "open",
                          "player_trade", True))
            return _text(
                "Trade window notice queued (wire 35/0C); "
                "no reply exists, queued is not a flush "
                "witness.")
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    raise ToolError(
        "'action' must be one of start / add / remove / "
        "move / lock / accept / close / window "
        f"(got {action!r})")


def tool_player_use(args):
    oid = _tail_oid(args, "player_use")
    form_given = args.get("form") is not None
    # form=[] / "" / 0 / False silently defaulted
    # to left_click via `or`; only omission does.
    form = args.get("form") if form_given else "left_click"
    if not isinstance(form, str) \
            or form not in _USE_FORMS:
        raise ToolError("'form' must be one of left_click "
                        "/ radial / close_inventory "
                        f"(got {form!r})")
    bit_byte = _USE_FORMS[form]
    raw = args.get("bit_byte")
    if raw is not None:
        # float 168.0 int()ed to the left_click form.
        raw = _int_arg(args, "bit_byte", "player_use",
                       lo=-0x80000000, hi=0x7FFFFFFF)
        if raw not in _USE_FORMS.values():
            raise ToolError(
                f"bit_byte {raw!r} is refused: "
                "only the fragment forms 0xa0 (radial) / "
                "0xa8 (left_click) / 0xb0 "
                "(close_inventory) are named use forms; "
                "the pre-fragment bytes read "
                "both-BOOLs-false or bail on underflow "
                "(#11)")
        if form_given and raw != bit_byte:
            raise ToolError("'form' and 'bit_byte' "
                            "disagree; pass one or the "
                            "other")
        bit_byte = raw
    label = form if (raw is None or form_given) else {
        v: k for k, v in _USE_FORMS.items()}[bit_byte]
    timeout = _tail_timeout(args, "player_use",
                            default=4.0)
    try:
        res = CTX.player.use_object_witnessed(
            oid, bit_byte, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    lines = [
        f"Use queued on the player session (wire message "
        f"6/0B, target object 0x{oid:08x}, form "
        f"{label} / bit byte 0x{bit_byte:02x}, sent on the next "
        "hold-loop tick). The server queues "
        "AddUseObjectAction: the creature walks to the "
        "object and fires its used/open behaviour."]
    if res["witnessed"]:
        w = res["witness"]
        lines.append(
            f"Queue witness: a (5, 1) UpdateObject mask "
            f"0x{w['mask']:02x} for this creature naming "
            f"the target arrived within {res['elapsed_s']} "
            "s of the send - the server accepted the "
            "message, resolved the target, and queued the "
            "action (INTERACT.md pass 3).")
    else:
        lines.append(
            f"No queue witness within {timeout:g} s: no "
            "(5, 1) action-state record naming the target "
            "was observed. That is not proof of failure - "
            "queue acceptance is server-side, and the "
            "record is only broadcast for actions the "
            "stream carries. Witness the effect instead "
            "(the object's behaviour, dialog frames in "
            "player_chat, the object stream, the location "
            "record). player_use ships on queue-level "
            "proof; the walk/effect witness on a "
            "non-colocated or scripted target is still "
            "owed (INTERACT.md, path (b)).")
    return _text("\n".join(lines))


def _loot_oid(args, key, tool):
    # Same coercion trap as _tail_oid (#129/#162),
    # on the capstone loot/store legs (#107):
    # int(True) targeted oid 1, int(1.9) truncated,
    # 0/negative/over-32-bit masked to a different
    # object - each read back as the silent
    # container/store refusal pattern. Refuse
    # pre-send; numeric string and OBJECT_INVALID
    # 2130706432 stay legal.
    value = args.get(key)
    if isinstance(value, (bool, float)):
        raise ToolError(
            f"{tool} needs integer '{key}', got "
            f"{value!r} - a bool/float oid would "
            "silently target a different object")
    try:
        oid = _strict_int(value)
    except (TypeError, ValueError):
        raise ToolError(f"{tool} needs integer '{key}' - "
                        "the game object id (from "
                        "player_perception's object stream, "
                        "bridge inspect, or the roster)")
    if oid <= 0 or oid > 0xFFFFFFFF:
        raise ToolError(
            f"{tool} '{key}' must be a positive "
            f"32-bit object id, got {value!r} - "
            "0/negative/over-range oids mask to a "
            "different object on the wire")
    return oid


def _action_arg(args, default, actions, tool=None):
    # action=0/False/""/[] silently defaulted via
    # `or` (container opened, store BOUGHT, inventory
    # equipped) - the player_use form trap (#166) on
    # the three action-defaulting verbs. Only
    # omission (None) takes the default. default=None
    # means the action is REQUIRED (#365): omission
    # on store/inventory bought/equipped, the most
    # mutating verb, instead of refusing.
    action = args.get("action")
    if action is None:
        if default is None:
            raise ToolError(
                f"{tool or 'tool'} needs explicit "
                "'action' (" + " / ".join(actions)
                + "); omission does not default to a "
                "mutating verb")
        return default
    if action not in actions:
        raise ToolError(
            "'action' must be " + " / ".join(actions)
            + f" (got {action!r})")
    return action


def _check_action_args(args, tool, action, allowed):
    # Per-action argument discipline (#365): irrelevant
    # args used to vanish silently (equip +
    # repository_id, sell + grid, gui_panel owner_id
    # validated then discarded), and a typo key
    # defaulted instead of refusing on verbs whose
    # flat witness reads as silent refusal. Dispatch
    # already refuses unknown keys; this refuses
    # known-but-irrelevant ones at the handler too.
    extra = sorted(
        k for k, v in args.items()
        if v is not None and k not in allowed)
    if extra:
        where = f" for action {action!r}" if action \
            else ""
        raise ToolError(
            f"{tool}{where} does not take "
            f"argument(s) {extra}; allowed: "
            f"{sorted(allowed)}")


def _panel_string_texts(strings):
    # Defensive panel-string extraction (#365):
    # entries are assumed (offset, str) pairs; a
    # shape drift crashed rendering after a
    # successful verb. Returns (texts, malformed).
    texts = []
    malformed = 0
    if not isinstance(strings, (list, tuple)):
        return texts, 1 if strings is not None else 0
    for entry in strings:
        if isinstance(entry, (list, tuple)) \
                and len(entry) >= 2 \
                and isinstance(entry[1], str):
            if entry[1].strip():
                texts.append(entry[1])
        else:
            malformed += 1
    return texts, malformed


def tool_player_container(args):
    action = _action_arg(
        args, "open",
        ("open", "close", "next", "previous"))
    # object_id is open-only (#365): page turns ignored
    # it and close replaced it with OBJECT_INVALID, yet
    # the schema required it for all three.
    _check_action_args(
        args, "player_container", action,
        {"action", "timeout"}
        | ({"object_id"} if action == "open" else set()))
    oid = _loot_oid(args, "object_id", "player_container") \
        if action == "open" else None
    timeout = _tail_timeout(args, "player_container",
                            default=4.0)
    try:
        if action in ("next", "previous"):
            CTX.player.container_page(action == "next")
            return _text(
                f"Container page {action} sent (wire "
                f"25/{2 if action == 'next' else 3}). No "
                "direct reply is pinned for a page turn; "
                "contents ride the undecoded repository "
                "update in the (5, 1) stream (census #41).")
        target = oid if action == "open" else 0x7F000000
        res = CTX.player.container_open_witnessed(
            target, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [f"Container {action} sent (wire 25/1, "
             f"object 0x{target:08x}). Desk-pinned, not "
             "yet live-verified (census #41)."]
    if res["witnessed"]:
        lines.append(
            f"Status reply (25, 1) naming the object "
            f"arrived in {res['elapsed_s']} s: flag="
            f"{res['reply']['flag']} (fragment "
            f"0x{res['reply']['fragment']:02x}; the "
            "BOOL's meaning is unpinned). Contents are "
            "NOT in this reply - they ride the "
            "repository update in the (5, 1) stream, "
            "still undecoded.")
    else:
        lines.append(
            f"No (25, 1) status reply within {timeout:g} "
            "s. That is not proof of failure - the open "
            "is server-side GUI state; witness via a "
            "following player_pickup or the stream.")
    return _text("\n".join(lines))


def tool_player_pickup(args):
    _check_action_args(
        args, "player_pickup", None,
        {"item_id", "container_id", "x", "y", "timeout"})
    item = _loot_oid(args, "item_id", "player_pickup")
    container = _loot_oid(
        {"container_id": args.get("container_id")
         if args.get("container_id") is not None
         else 0x7F000000},
        "container_id", "player_pickup")
    # One story (#365): the schema invited container_id
    # for contained loot while the handler text says
    # ground items only and contained pickup fails
    # silently. Refuse pre-send; container take is
    # player_inventory repository_move.
    if container != 0x7F000000:
        raise ToolError(
            "player_pickup is ground items only: "
            f"container_id 0x{container:08x} would fail "
            "silently (possessor is the container); "
            "container take is player_inventory "
            "repository_move to OBJECT_INVALID at a "
            "free grid cell")
    # BYTE grid: 256/-1 passed the tool and died as
    # a bare builder ValueError (only SessionError
    # is wrapped here); refuse pre-send, like the
    # property_index bound (#163 wart).
    x = _int_arg(args, "x", "player_pickup",
                 default=0, lo=0, hi=0xFF)
    y = _int_arg(args, "y", "player_pickup",
                 default=0, lo=0, hi=0xFF)
    timeout = _tail_timeout(args, "player_pickup",
                            default=8.0)
    try:
        res = CTX.player.pickup_witnessed(
            item, container, x, y, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [f"Pickup sent (wire 12/5, item "
             f"0x{item:08x}, container "
             f"0x{container:08x}, grid {x},{y}): the "
             "server queues AddPickUpItemActions - the "
             "creature walks to the item and takes it. "
             "Desk-pinned, not yet live-verified "
             "(census #41). GROUND items only: an item "
             "inside a container fails silently here "
             "(possessor is the container); container "
             "take is player_inventory repository_move "
             "to OBJECT_INVALID at a free grid cell."]
    if args.get("x") is None or args.get("y") is None:
        lines.append(
            "WARNING: x/y omitted, destination grid "
            "defaulted to (0, 0); pass an explicit free "
            "cell from the [R] grids in player_perception "
            "if (0, 0) is occupied (issue #107).")
    if res["witnessed"]:
        lines.append(
            f"Pickup reply (12, 5) naming the item "
            f"arrived in {res['elapsed_s']} s: flag="
            f"{res['reply']['flag']} (fragment "
            f"0x{res['reply']['fragment']:02x}; meaning "
            "unpinned). Confirm the take in the "
            "inventory/.bic - the reply alone is not "
            "the loot witness.")
    else:
        lines.append(
            f"No (12, 5) reply within {timeout:g} s "
            "(the walk may still be running, or the "
            "reply form differs live). Not proof of "
            "failure - witness the inventory/.bic.")
    return _text("\n".join(lines))


def tool_player_store(args):
    action = _action_arg(
        args, None,
        ("buy", "sell", "close", "identify", "panel"),
        tool="player_store")
    _check_action_args(
        args, "player_store", action,
        {"action", "timeout"} | {
            "buy": {"item_id", "x", "y", "target_id"},
            "sell": {"item_id"},
            "close": set(),
            "identify": {"item_id"},
            "panel": {"minor", "value"},
        }[action])
    timeout = _tail_timeout(args, "player_store",
                            default=4.0)
    try:
        if action == "close":
            CTX.player.store_close()
            return _text("Store close sent (wire 7/6).")
        if action == "panel":
            # Panel minor is 4/5 only and value a
            # BYTE; both died bare in the builder.
            minor = _int_arg(args, "minor",
                             "player_store", default=4,
                             lo=4, hi=5)
            value = _int_arg(args, "value",
                             "player_store", default=0,
                             lo=0, hi=0xFF)
            CTX.player.store_panel(minor, value)
            return _text(
                f"Store panel selector sent (wire "
                f"7/{minor}, value {value}; semantics "
                "unpinned, census #40).")
        item = _loot_oid(args, "item_id", "player_store")
        if action == "identify":
            res = CTX.player.store_identify_witnessed(
                item, timeout=timeout)
            lines = [
                f"Store identify sent (wire 7/7, item "
                f"0x{item:08x}); watched the full "
                f"{timeout:g} s window (#105). The store "
                "is implicit - it must already be open "
                "server-side (script/dialog; no client "
                "open verb)."]
            # Escaped, defensive rendering (#365): raw
            # server/panel text could forge result lines,
            # and a shape drift KeyErrored the reply.
            for e in res.get("new_server_texts", []) or []:
                if not isinstance(e, dict):
                    lines.append(
                        "Server text <malformed entry: "
                        f"{_dialog_escape_text(repr(e))}>")
                    continue
                fid = e.get("feedback_id")
                lines.append(
                    "Server text"
                    + (f" feedback {fid}"
                       + (f" {_dialog_escape_text(e['feedback_name'])}"
                          if e.get("feedback_name")
                          else "")
                       if fid is not None else "")
                    + f": {_dialog_escape_text(e.get('text', ''))}")
            for e in res.get("new_store_replies", []) or []:
                if not isinstance(e, dict):
                    lines.append(
                        "Store reply <malformed entry: "
                        f"{_dialog_escape_text(repr(e))}>")
                    continue
                lines.append(
                    f"Store reply ({e.get('major')}, "
                    f"{e.get('minor')}): "
                    f"{_dialog_escape_text(repr(e.get('parsed')))}")
            for e in res.get(
                    "new_examine_replies", []) or []:
                if not isinstance(e, dict):
                    lines.append(
                        "Examine panel <malformed entry: "
                        f"{_dialog_escape_text(repr(e))}>")
                    continue
                texts, malformed = _panel_string_texts(
                    e.get("strings", []))
                target = e.get("target_oid")
                lines.append(
                    f"Examine panel "
                    f"{_dialog_escape_text(e.get('kind'))} "
                    f"for "
                    + (f"0x{target:08x}"
                       if isinstance(target, int)
                       and not isinstance(target, bool)
                       else "<missing/invalid target_oid>")
                    + ": " + " | ".join(
                        _dialog_escape_text(t)
                        for t in texts)
                    + (f" (+{malformed} malformed "
                       "string entries)"
                       if malformed else ""))
            lines.append(
                f"Item in streamed repository: before="
                f"{res.get('item_present_before')} after="
                f"{res.get('item_present_after')}.")
            if res.get("ambient_traffic_seen"):
                lines.append(
                    "Ambient traffic (server text / "
                    "unbound panels / non-store replies) "
                    "also landed in the window; it is not "
                    "bound to this item and does not count "
                    "as identify traffic.")
            if res.get("traffic_seen"):
                lines.append(
                    "Item-bound traffic in the window "
                    "(store reply / item panel / new kinds "
                    "/ repository delta) followed this "
                    "send, but it is NOT a success "
                    "witness: identified state and own "
                    "gold are not readable on this surface "
                    "- confirm Identified=1 and the gold "
                    "fee in the saved character after "
                    "logout (docs/identify-witness.md).")
            else:
                lines.append(
                    "No item-bound traffic in the window. "
                    "That is "
                    "not proof of failure (no store open, "
                    "insufficient gold, already "
                    "identified, or wrong oid are all "
                    "silent candidates) and not a success "
                    "witness either - check the saved "
                    "character after logout.")
            return _text("\n".join(lines))
        if action == "buy":
            x = _int_arg(args, "x", "player_store",
                         default=0, lo=0, hi=0xFF)
            y = _int_arg(args, "y", "player_store",
                         default=0, lo=0, hi=0xFF)
            target = _loot_oid(
                {"target_id": args.get("target_id")
                 if args.get("target_id") is not None
                 else 0x7F000000},
                "target_id", "player_store")
            res = CTX.player.store_buy_witnessed(
                item, x, y, target, timeout=timeout)
            wire = f"7/1, grid {x},{y}, target 0x{target:08x}"
        else:
            res = CTX.player.store_sell_witnessed(
                item, timeout=timeout)
            wire = "7/2"
    except SessionError as e:
        raise ToolError(str(e))
    lines = [f"Store {action} sent (wire {wire}, item "
             f"0x{item:08x}). The store is implicit - "
             "it must already be open server-side "
             "(script/dialog; no client open verb). "
             "Desk-pinned, not yet live-verified "
             "(census #40)."]
    if action == "buy" and (
            args.get("x") is None or args.get("y") is None):
        # Same occupied-(0,0) silent-cancel risk pickup
        # and repository_move already warn about (#365).
        lines.append(
            "WARNING: x/y omitted, destination grid "
            "defaulted to (0, 0); pass an explicit free "
            "cell from the [R] grids in player_perception "
            "if (0, 0) is occupied (issue #107).")
    if res["witnessed"]:
        direction = res.get("direction") or "unknown"
        lines.append(
            f"Confirm reply (7, 3) naming the item "
            f"arrived in {res['elapsed_s']} s: store "
            f"gold={res['reply']['store_gold']} (-1 = "
            f"unlimited), direction={direction} "
            "(judged against the pre-send store-gold "
            "baseline; unknown means no baseline was "
            "readable). The confirm carries no success "
            "flag - witness the gold/inventory delta "
            "before calling the transaction done.")
    else:
        lines.append(
            f"No (7, 3) confirm within {timeout:g} s. "
            "That is not proof of failure (no store "
            "open, refusal, or reply form differs "
            "live) - witness gold/inventory.")
    return _text("\n".join(lines))


def tool_player_inventory(args):
    actions = ("read", "equip", "drop", "unequip",
               "repository_move", "learn_scroll",
               "toggle", "itemuse", "use_item",
               "gui_open", "gui_close", "gui_panel")
    action = _action_arg(args, None, actions,
                         tool="player_inventory")
    _check_action_args(
        args, "player_inventory", action,
        {"action", "timeout"} | {
            "read": {"refresh"},
            "equip": {"item_id", "slot", "creature_id"},
            "drop": {"item_id", "x", "y", "z"},
            "unequip": {"item_id", "x", "y",
                        "creature_id"},
            "repository_move": {"item_id",
                                "repository_id",
                                "x", "y"},
            "learn_scroll": {"item_id"},
            "toggle": {"item_id", "swap_id"},
            "itemuse": {"item_id"},
            "use_item": {"item_id", "property_index",
                         "subproperty", "target_id",
                         "position"},
            "gui_open": {"owner_id"},
            "gui_close": {"owner_id"},
            "gui_panel": {"panel", "flag"},
        }[action])
    timeout = _tail_timeout(args, "player_inventory",
                            default=4.0)
    try:
        if action == "read":
            res = CTX.player.inventory_read(
                refresh=_bool_arg(
                    args, "refresh",
                    "player_inventory", False),
                timeout=timeout)
            if not res["seen"]:
                return _text(
                    "Inventory not streamed yet this "
                    "session (no R/I repository tag "
                    "seen) - that is not an empty "
                    "inventory. Retry with "
                    "refresh=true: gui_close -> "
                    "gui_open forces a full re-send.")
            lines = []
            if args.get("refresh"):
                tags = res.get("refreshed_tags") or {}
                partial = [t for t in ("R", "I")
                           if tags.get(t)]
                lines.append(
                    "Refresh gui_close -> gui_open: "
                    + (f"full R/I re-send landed in "
                       f"{res['waited_s']} s."
                       if res["refreshed"] else
                       f"only {partial or 'no'} tag(s) "
                       f"re-streamed within "
                       f"{timeout:g} s (per-tag "
                       f"refreshed={tags}) - the listing "
                       f"below is PARTIALLY CACHED, "
                       f"not a full refresh."))
            labels = {"R": "inventory",
                      "I": "equipped slots"}
            for tag in ("R", "I"):
                slot = res["tags"].get(tag)
                if slot is None:
                    lines.append(
                        f"[{tag} {labels[tag]}] not "
                        f"streamed yet.")
                    continue
                lines.append(
                    f"[{tag} {labels[tag]}] "
                    f"({len(slot['items'])} items, "
                    f"streamed {slot['age_s']} s ago):")
                for it in slot["items"]:
                    name = (f" {it['name']!r}"
                            if it.get("name") else "")
                    where = (
                        f"grid {tuple(it['grid'])}"
                        if it.get("grid") else
                        f"slot_mask "
                        f"{it.get('slot_mask')}")
                    base = (
                        f" base_item {it['base_item']}"
                        if it.get("base_item")
                        is not None else "")
                    lines.append(
                        f"- item {it['object_id']}"
                        f"{name} {where}{base}")
            lines.append(
                "Contents are diff-streamed (A/D/M "
                "applied); refresh=true forces a "
                "full re-send when freshness matters.")
            return _text("\n".join(lines))
        if action in ("gui_open", "gui_close", "gui_panel"):
            owner = _loot_oid(
                {"owner_id": args.get("owner_id")
                 if args.get("owner_id") is not None
                 else 0x7F000000},
                "owner_id", "player_inventory")
            if action == "gui_panel":
                panel = _int_arg(args, "panel",
                                 "player_inventory",
                                 default=0, lo=0,
                                 hi=0xFF)
                CTX.player.gui_inventory(
                    panel=panel,
                    flag=_bool_arg(
                        args, "flag",
                        "player_inventory", False))
                return _text(
                    "GuiInventory panel sent (wire 13/2, "
                    f"panel {panel}; "
                    "census #42, desk-pinned). Contents "
                    "ride the decoded (5, 1) repository "
                    "stream - action=read lists them.")
            CTX.player.gui_inventory(
                open_=action == "gui_open", owner_id=owner)
            return _text(
                f"GuiInventory {action[4:]} sent (wire "
                f"13/1, owner 0x{owner:08x}; census #42, "
                "desk-pinned). Contents ride the "
                "decoded (5, 1) repository stream - "
                "action=read lists them.")
        item = _loot_oid(args, "item_id",
                         "player_inventory")
        if action == "toggle":
            swap = args.get("swap_id")
            CTX.player.inventory_toggle(
                item, None if swap is None else
                _loot_oid(args, "swap_id",
                          "player_inventory"))
            return _text(
                f"Equip/unequip toggle sent (wire 12/11, "
                f"item 0x{item:08x}; census #42, "
                "desk-pinned, not yet live-verified). "
                "No direct reply is pinned - witness "
                "equip/unequip replies or the .bic.")
        if action == "itemuse":
            CTX.player.inventory_itemuse(item)
            return _text(
                f"Itemuse script sent (wire 12/12, item "
                f"0x{item:08x}: RunScript itemuse; "
                "census #42, desk-pinned). Witness the "
                "script effect.")
        if action == "use_item":
            target = args.get("target_id")
            # string position iterated per character
            # before ("123" -> (1.0, 2.0, 3.0)).
            pos = _position_arg(args,
                                "player_inventory")
            # BYTE on the wire: hi=0xFF refuses 256+
            # pre-send here instead of in the protocol
            # builder after the tool accepted it
            # (set_trap_call wart, 2026-12-16).
            prop = _int_arg(args, "property_index",
                            "player_inventory",
                            default=0, lo=0, hi=0xFF)
            sent = CTX.player.use_item(
                item,
                prop,
                _int_arg(args, "subproperty",
                         "player_inventory",
                         lo=0, hi=0xFF),
                None if target is None else
                _loot_oid(args, "target_id",
                          "player_inventory"),
                pos) or {}
            where = ""
            if sent.get("position") is not None:
                where = (f" Position {sent['position']} "
                         f"({sent.get('position_source')}).")
            warn = (" Target preserved: the handler "
                    "stores target_id as UseItem target "
                    "(correction 2026-12-15, #42) - a "
                    "healer kit (property type 0x50) "
                    "heals that target via UseSkill(Heal); "
                    "feedback 55+56 with the kit "
                    "unconsumed means the target was at "
                    "full HP." if target is not None
                    else "")
            warn += (" Targetless semantics (live "
                     "2026-12-11): own-feet position "
                     "executes the item cast, but the "
                     "ground/INVALID-target cast does not "
                     "heal the caster - a Cure Light "
                     "potion consumed this way left HP "
                     "flat, so pass target_id (own oid "
                     "for self-heal) instead of expecting "
                     "a self-heal from targetless use.")
            return _text(
                f"UseItem sent (wire 6/9, item "
                f"0x{item:08x}, property "
                f"{prop}; "
                "census #42). Targetless use always "
                "sends position: omitting it defaulted "
                "the handler Vector to (0, 0, 0) and "
                "queued the item cast behind a walk to "
                "the origin (root cause 2026-12-11); "
                "targeted use may go target-only."
                f"{where}{warn} Witness the effect "
                "(HP/charges/.bic), not a reply.")
        kw = {}
        for key in ("slot", "x", "y", "z", "creature_id",
                    "repository_id"):
            if args.get(key) is not None:
                if action == "drop" and \
                        key in ("x", "y", "z"):
                    kw[key] = _tail_position(
                        {key: args[key]},
                        "player_inventory")[
                            ("x", "y", "z").index(key)]
                elif key in ("creature_id",
                             "repository_id"):
                    kw[key] = _loot_oid(
                        args, key, "player_inventory")
                else:
                    # slot is a DWORD (masked in the
                    # builder: -1 / 2**32+4 equipped
                    # a different slot silently);
                    # x/y are BYTE grid cells on
                    # unequip/repository_move (bare
                    # builder ValueError past 255).
                    bounds = {"slot": (0, 0xFFFFFFFF),
                              "x": (0, 0xFF),
                              "y": (0, 0xFF)}
                    lo, hi = bounds.get(
                        key, (None, None))
                    kw[key] = _int_arg(
                        args, key, "player_inventory",
                        lo=lo, hi=hi)
        if action == "repository_move" \
                and "repository_id" not in kw:
            raise ToolError(
                "repository_move needs 'repository_id'")
        res = CTX.player.inventory_witnessed(
            action, item, timeout=timeout, **kw)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [f"Inventory {action} sent (item "
             f"0x{item:08x}; census #42, desk-pinned, "
             "not yet live-verified)."]
    if action == "repository_move" and (
            args.get("x") is None or args.get("y") is None):
        lines.append(
            "WARNING: x/y omitted, so the destination grid "
            "defaulted to (0, 0). If that cell is occupied "
            "the move can cancel or go silent with the item "
            "unmoved (issue #107 manual run: 8-item "
            "container, 8-item inventory, take silent). "
            "Read the [R] grids in player_perception and "
            "pass an explicit free x/y.")
    if action == "unequip" and (
            args.get("x") is None or args.get("y") is None):
        lines.append(
            "WARNING: x/y omitted, destination grid "
            "defaulted to (0, 0); pass an explicit free "
            "cell from the [R] grids in player_perception "
            "if (0, 0) is occupied (issue #107).")
    if action == "equip" and args.get("slot") is None:
        lines.append(
            "WARNING: slot omitted, equip defaulted to "
            "slot 0; pass an explicit slot if that is "
            "not the intended equipment slot.")
    if res["witnessed"]:
        lines.append(
            f"Reply (12, {res.get('minor')}) naming the "
            f"item arrived in {res['elapsed_s']} s "
            f"(verdict={res.get('verdict')}, "
            f"flag={res.get('flag')}): "
            f"{res['reply']}. A cancelled verdict is a "
            "witnessed refusal - confirm the state "
            "change in the inventory/.bic.")
    else:
        lines.append(
            f"No mirrored reply within {timeout:g} s. "
            "That is not proof of failure - witness "
            "the inventory/.bic.")
    return _text("\n".join(lines))


def tool_player_examine(args):
    _check_action_args(
        args, "player_examine", None,
        {"object_id", "timeout"})
    oid = _tail_oid(args, "player_examine")
    timeout = _tail_timeout(args, "player_examine",
                            default=4.0)
    try:
        res = CTX.player.examine_witnessed(
            oid, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    if not isinstance(res, dict):
        res = {"replied": False, "seen": 0}
    lines = [
        f"Examine sent on the player session (wire "
        f"message 6/05, target object 0x{oid:08x}). "
        "No action is queued and the creature does not "
        "walk; the reply is an ExamineGui frame "
        "(major 0x1B)."]
    if not res.get("replied"):
        seen = res.get("seen")
        if not isinstance(seen, int) \
                or isinstance(seen, bool):
            seen = 0
        lines.append(
            f"No matching examine reply within "
            f"{timeout:g} s ({seen} new examine "
            "repl"
            + ("y" if seen == 1 else "ies")
            + " seen in the window). That is not proof "
            "the send failed - it queues on the hold "
            "loop - but replies are immediate when they "
            "come (non-self examine 3/3 live 2026-12-07, "
            "INTERACT.md pass 14); check the object id "
            "is live in the stream and retry.")
        return _text("\n".join(lines))
    # Escaped, defensive rendering (#365, like
    # _dialog_frame_lines #349): panel/server text
    # cannot forge result lines, odd hex is named
    # invalid instead of floored, and a shape drift
    # names the missing field instead of KeyErroring
    # the whole reply after a successful verb.
    reply = res.get("reply")
    if not isinstance(reply, dict):
        lines.append(
            "Reply: <missing/malformed reply record> "
            f"arrived within {res.get('elapsed_s')} s.")
        return _text("\n".join(lines))
    kind = reply.get("kind")
    minor = reply.get("minor")
    target = reply.get("target_oid")
    lines.append(
        f"Reply: {_dialog_escape_text(kind)} panel "
        "(minor "
        + (f"0x{minor:02x}"
           if isinstance(minor, int)
           and not isinstance(minor, bool)
           else "<missing/invalid minor>")
        + ") for target "
        + (f"0x{target:08x}"
           if isinstance(target, int)
           and not isinstance(target, bool)
           else "<missing/invalid target_oid>")
        + f", arrived within {res.get('elapsed_s')} s.")
    panel = reply.get("panel")
    if not isinstance(panel, dict):
        panel = {}
    if panel.get("name"):
        lines.append(
            f"Name: {_dialog_escape_text(panel['name'])}")
    if panel.get("description"):
        lines.append(
            "Description: "
            f"{_dialog_escape_text(panel['description'])}")
    if panel.get("portrait"):
        marker = panel.get("marker")
        lines.append(
            f"Portrait: "
            f"{_dialog_escape_text(panel['portrait'])} "
            "(marker "
            + (f"0x{marker:04x}"
               if isinstance(marker, int)
               and not isinstance(marker, bool)
               else "<missing/invalid marker>")
            + f", tail "
            f"{_dialog_escape_text(panel.get('tail_hex', ""))} "
            "- tail semantics open, INTERACT.md "
            "pass 13)")
    if not panel.get("name"):
        texts, malformed = _panel_string_texts(
            reply.get("strings", []))
        if texts:
            lines.append(
                "Panel text: " + " | ".join(
                    _dialog_escape_text(t)
                    for t in texts))
        if malformed:
            lines.append(
                f"Panel strings: {malformed} malformed "
                "string entries named, not rendered.")
        raw = reply.get("raw")
        if isinstance(raw, str) and raw \
                and len(raw) % 2 == 0:
            try:
                byte_count = len(bytes.fromhex(raw))
            except ValueError:
                byte_count = None
        elif raw == "":
            byte_count = 0
        else:
            byte_count = None
        if byte_count is None:
            lines.append(
                "Raw body: <missing/invalid raw hex: "
                f"{_dialog_escape_text(repr(raw))}>")
        else:
            lines.append(
                f"Raw body ({byte_count} bytes): {raw}")
    if kind == "item":
        lines.append(
            "Identified state: undecoded (no ItemData "
            "flag offset pinned, #105) - the panel "
            "strings are the lore-identify witness.")
    changed = res.get("strings_changed")
    if changed is None:
        lines.append(
            "No previous panel for this target this "
            "session - this reply is the baseline.")
    elif changed:
        def _render_changed(value):
            if isinstance(value, (list, tuple)):
                return "[" + ", ".join(
                    "'" + _dialog_escape_text(v) + "'"
                    if isinstance(v, str) else
                    _dialog_escape_text(repr(v))
                    for v in value) + "]"
            return _dialog_escape_text(repr(value))
        lines.append(
            "Panel strings CHANGED vs previous reply "
            "for this target: added="
            f"{_render_changed(res.get('strings_added'))} removed="
            f"{_render_changed(res.get('strings_removed'))}.")
    else:
        lines.append(
            "Panel strings unchanged vs previous reply "
            "for this target.")
    return _text("\n".join(lines))


def _real_int(value):
    return isinstance(value, int) \
        and not isinstance(value, bool)


def _real_number(value):
    return (isinstance(value, (int, float))
            and not isinstance(value, bool)
            and value == value
            and abs(value) != float("inf"))


def _dialog_escape_text(value):
    """Server/dialog text as one tool-output line
    (#349, #367): backslash/CR/LF/tab, C0/C1 controls,
    DEL, and bidi/zero-width controls are escaped so
    entry/reply/echo/witness text cannot forge output
    lines or hide/reorder rendered text."""
    if value is None:
        return "<missing>"
    out = []
    for ch in str(value):
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ch == '"':
            out.append('\\"')
        elif o < 0x20 or 0x7F <= o <= 0x9F:
            out.append(f"\\x{o:02x}")
        elif o in (0x061C, 0x200E, 0x200F, 0x202A,
                   0x202B, 0x202C, 0x202D, 0x202E,
                   0x2066, 0x2067, 0x2068, 0x2069,
                   0xFEFF):
            out.append(f"\\u{o:04x}")
        else:
            out.append(ch)
    return "".join(out)


def _fmt_field(value, hexfmt=False):
    """Validated int field for post-send rendering
    (#367): bool/str/None shape drift renders named,
    never verbatim (True is not oid 1 / slot True)."""
    if value is None:
        return "<missing>"
    if not _real_int(value):
        return "<invalid>"
    return f"0x{value:08x}" if hexfmt else str(value)


_DIALOG_HEX_CAP = 512


def _dialog_frame_lines(f):
    """One dialog-watch frame as tool output lines
    (#349, #367). Defensive: shape drift names the
    missing/invalid field instead of KeyErroring the
    whole tool reply after a successful verb, all
    rendered text is control-escaped, header fields
    are type-checked before interpolation, body_bytes
    is validated, and rendered hex is capped."""
    if not isinstance(f, dict):
        return ["  <malformed frame record: "
                + _dialog_escape_text(repr(f)) + ">"]
    body_hex = f.get("body_hex")
    body_bytes = f.get("body_bytes")
    if isinstance(body_hex, str) and body_hex \
            and len(body_hex) % 2 == 0:
        try:
            byte_count = len(bytes.fromhex(body_hex))
        except ValueError:
            byte_count = None
    elif body_hex == "" and _real_int(body_bytes) \
            and body_bytes >= 0:
        byte_count = body_bytes
    else:
        byte_count = None
    if byte_count is None:
        size = "invalid body_hex/body_bytes"
    else:
        size = f"{byte_count} bytes"
        if f.get("body_truncated"):
            total = (str(body_bytes)
                     if _real_int(body_bytes)
                     and body_bytes >= 0 else "<invalid>")
            size += (f" shown of {total} total, "
                     "truncated")
    if isinstance(body_hex, str):
        shown_hex = body_hex[:_DIALOG_HEX_CAP]
        if len(body_hex) > _DIALOG_HEX_CAP:
            shown_hex += (
                f"...<truncated, {len(body_hex)} "
                "hex chars total>")
    else:
        shown_hex = "<missing>"
    at_s = f.get("at_s")
    at_txt = (f"{at_s:g}" if _real_number(at_s)
              else "<invalid>")
    lines = [
        f"  ({_fmt_field(f.get('major'))}, "
        f"{_fmt_field(f.get('minor'))}) at "
        f"+{at_txt} s, {size}: {shown_hex}"]
    if f.get("bound") is False:
        lines.append(
            "    unbound: identity does not match this "
            "dialog target/seat; not counted")
    parsed = f.get("parsed")
    if parsed is not None and not isinstance(parsed, dict):
        lines.append(
            "    parsed: <malformed parsed record>")
        parsed = {}
    parsed = parsed or {}
    if "entry_text" in parsed:
        lines.append(
            "    entry: "
            + _dialog_escape_text(parsed.get("entry_text")))
    if "replies" in parsed:
        lines.append(
            "    replies for entry "
            + _fmt_field(parsed.get("entry_index"))
            + " (slot_index = full-RepliesList index):")
        replies = parsed.get("replies")
        if not isinstance(replies, list):
            lines.append("      <missing replies list>")
        else:
            for r in replies:
                if not isinstance(r, dict):
                    lines.append(
                        "      <malformed reply record>")
                    continue
                lines.append(
                    "      ["
                    + _fmt_field(r.get("slot_index"))
                    + "] "
                    + _dialog_escape_text(r.get("text")))
    if (f.get("major"), f.get("minor")) == (9, 12) \
            and parsed:
        lines.append(
            "    echo: "
            + _dialog_escape_text(parsed.get("text"))
            + " (speaker "
            + _fmt_field(parsed.get("speaker_oid"),
                         hexfmt=True)
            + ", target "
            + _fmt_field(parsed.get("target_oid"),
                         hexfmt=True)
            + ")")
    if f.get("parse_error"):
        lines.append(
            "    parse_error: "
            + _dialog_escape_text(f.get("parse_error")))
    return lines


def _dialog_result_parts(res, verb):
    """Guarded (frames, missing-field lines) for a
    dialog result (#367): the verb already sent, so
    shape drift must render, never raise and invite a
    re-send that advances twice."""
    if not isinstance(res, dict):
        return [], [f"Result record malformed "
                    f"({type(res).__name__}); the {verb} "
                    "was already sent - do not retry "
                    "blindly, witness state first."]
    frames = res.get("frames")
    notes = []
    if frames is None:
        notes.append("Result missing 'frames' field; "
                     f"the {verb} was already sent - "
                     "do not retry blindly.")
        frames = []
    elif not isinstance(frames, list):
        notes.append("Result 'frames' field invalid "
                     f"({type(frames).__name__}); the "
                     f"{verb} was already sent - do not "
                     "retry blindly.")
        frames = []
    return frames, notes


def _dialog_kinds_txt(res):
    # Session kinds is a {kind: count} dict (#527):
    # rendering it as invalid hid the ambient-traffic
    # census on every honest no-open. Legacy list/tuple
    # shapes still render; anything else is named.
    kinds = res.get("kinds") if isinstance(res, dict) \
        else None
    if kinds is None:
        return "missing 'kinds' field"
    if isinstance(kinds, dict):
        parts = []
        for kind, count in kinds.items():
            if not _real_int(count) or count < 0:
                return "invalid 'kinds' field"
            parts.append(f"{kind} x{count}")
        return _dialog_escape_text(
            ", ".join(parts)) or "none"
    if not isinstance(kinds, (list, tuple)):
        return "invalid 'kinds' field"
    return _dialog_escape_text(
        ", ".join(str(k) for k in kinds)) or "none"


def _dialog_elapsed_txt(res):
    elapsed = res.get("elapsed_s") \
        if isinstance(res, dict) else None
    return (f"{elapsed:g}" if _real_number(elapsed)
            else "<missing/invalid elapsed_s>")


def _dialog_tail_lines(res, frames):
    lines = []
    if isinstance(res, dict) and res.get("partial"):
        lines.append(
            "Partial witness: a bound entry or "
            "replies frame arrived without its "
            "pair; that is not a complete open/advance.")
    for f in frames:
        lines.extend(_dialog_frame_lines(f))
    truncated = res.get("truncated_frames") \
        if isinstance(res, dict) else None
    if _real_int(truncated) and truncated > 0:
        lines.append(
            f"{truncated} further frame(s) truncated "
            "from this result.")
    return lines


def tool_player_dialog(args):
    oid = _tail_oid(args, "player_dialog")
    timeout = _tail_timeout(args, "player_dialog")
    try:
        res = CTX.player.dialog_witnessed(
            oid, timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    lines = [
        f"Dialog sent on the player session (wire "
        f"message 6/08, target object 0x{oid:08x}). "
        "Dialog is the creature-talk verb: Use on a "
        "creature completes silently and never opens its "
        "conversation (INTERACT.md pass 15; Celie probe "
        "2026-12-08)."]
    frames, notes = _dialog_result_parts(res, "dialog")
    opened = res.get("opened") \
        if isinstance(res, dict) else None
    if not isinstance(opened, bool):
        lines.append(
            "Result missing/invalid 'opened' field; "
            "the dialog was already sent - do not "
            "retry blindly, witness state first.")
        lines.extend(notes)
        lines.extend(_dialog_tail_lines(res, frames))
        return _text("\n".join(lines))
    if not opened:
        lines.append(
            f"No conversation opened within {timeout:g} s "
            f"(new message kinds: "
            f"{_dialog_kinds_txt(res)}). "
            "That is not proof the send failed - it queues "
            "on the hold loop; check the object id is a "
            "live, in-range, dialog-bearing creature and "
            "retry. (The verb itself is live-proven: "
            "Celie opened 0.06 s after the send, "
            "2026-12-08.)")
        lines.extend(notes)
        lines.extend(_dialog_tail_lines(res, frames))
        return _text("\n".join(lines))
    lines.append(
        f"Conversation traffic arrived within "
        f"{_dialog_elapsed_txt(res)} s: {len(frames)} "
        "non-baseline frame(s).")
    lines.extend(notes)
    lines.extend(_dialog_tail_lines(res, frames))
    lines.append(
        "Choose a reply with player_dialog_reply - "
        "reply_index is the index in the entry's FULL "
        "RepliesList, read straight from the (20,2) "
        "frame's per-reply x (its own slot index, "
        "pinned 2026-12-08), not the visible "
        "position (pass 18).")
    return _text("\n".join(lines))


def tool_player_dialog_reply(args):
    # reply/entry are DWORDs: True chose reply 1,
    # 1.9 truncated, over-32-bit masked - each
    # advances to a wrong entry instead of failing
    # (pass 18), the worst silent shape here.
    oid = _tail_oid(args, "player_dialog_reply")
    reply_index = _require_int(
        args, "reply_index", "player_dialog_reply",
        0, 0xFFFFFFFF)
    entry_index = _require_int(
        args, "entry_index", "player_dialog_reply",
        0, 0xFFFFFFFF)
    timeout = _tail_timeout(args,
                            "player_dialog_reply")
    try:
        res = CTX.player.dialog_reply_witnessed(
            oid, reply_index, entry_index,
            timeout=timeout)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    lines = [
        f"Dialog reply sent on the player session "
        f"(wire message 20/03, target object "
        f"0x{oid:08x}, reply full-index {reply_index} "
        f"of entry {entry_index})."]
    frames, notes = _dialog_result_parts(
        res, "dialog reply")
    advanced = res.get("advanced") \
        if isinstance(res, dict) else None
    if not isinstance(advanced, bool):
        lines.append(
            "Result missing/invalid 'advanced' field; "
            "the reply was already sent - do not "
            "retry blindly (a re-send advances twice), "
            "witness state first.")
        lines.extend(notes)
        lines.extend(_dialog_tail_lines(res, frames))
        return _text("\n".join(lines))
    if not advanced:
        lines.append(
            f"No dialog advance within {timeout:g} s "
            f"(new message kinds: "
            f"{_dialog_kinds_txt(res)}). That is not "
            "proof the send failed; check a conversation "
            "is open with this target and that the "
            "indices are the full-RepliesList index and "
            "current entry, then retry.")
        lines.extend(notes)
        lines.extend(_dialog_tail_lines(res, frames))
        return _text("\n".join(lines))
    entry_text = res.get("entry_text")
    replies = res.get("replies")
    # Empty entry + empty replies is an echo/close
    # shape, not a live dialog (#367).
    has_dialog = bool(
        isinstance(entry_text, str) and entry_text
        and isinstance(replies, list) and replies) or any(
            isinstance(f, dict)
            and (f.get("major"), f.get("minor"))
            in ((20, 1), (20, 2))
            and f.get("bound") is True
            and isinstance(f.get("parsed"), dict)
            and (bool(f["parsed"].get("entry_text"))
                 or bool(f["parsed"].get("replies")))
            for f in frames)
    if res.get("echo_witnessed") and not has_dialog:
        lines.append(
            f"Reply accepted within "
            f"{_dialog_elapsed_txt(res)} s: the (9,12) "
            "reply-accepted echo arrived with no "
            "(20,x) pair after it - the conversation "
            "likely closed (exit reply). "
            f"{len(frames)} non-baseline "
            "frame(s) follow.")
    else:
        lines.append(
            f"Conversation advanced within "
            f"{_dialog_elapsed_txt(res)} s: "
            f"{len(frames)} non-baseline "
            "frame(s)"
            + ("; the (9,12) reply-accepted echo "
               "is among them"
               if res.get("echo_witnessed") else "")
            + ". Read them before the next selection "
            "- a visible-position index advances to "
            "the wrong entry instead of failing "
            "(pass 18).")
    lines.extend(notes)
    lines.extend(_dialog_tail_lines(res, frames))
    return _text("\n".join(lines))


def _server_text_mark(texts):
    """Highest server-text seq in a snapshot (#360).
    Entries without a seq (stub sessions) fall back to
    list position, which is append-ordered. Bool seqs
    and malformed entries never mint a mark (#367)."""
    mark = 0
    if not isinstance(texts, list):
        return mark
    for i, t in enumerate(texts):
        if not isinstance(t, dict):
            continue
        seq = t.get("seq")
        mark = max(mark, seq if _real_int(seq)
                   else i + 1)
    return mark


def _snapshot_server_texts():
    """Validated server_texts list, or ValueError
    naming the drift (#367)."""
    snap = CTX.player.perception_snapshot()
    if not isinstance(snap, dict):
        raise ValueError(
            "perception_snapshot returned "
            f"{type(snap).__name__}, not a dict")
    texts = snap.get("server_texts")
    if not isinstance(texts, list):
        raise ValueError(
            "perception_snapshot missing/invalid "
            "'server_texts' list")
    return texts


def _fallback_text_mark(tool):
    """Pre-send baseline mark. A snapshot failure here
    refuses BEFORE the verb queues (#367) - the same
    failure after the send must instead report
    sent-but-unwitnessed, never raise into a retry."""
    try:
        return _server_text_mark(_snapshot_server_texts())
    except Exception as e:
        raise ToolError(
            f"{tool}: server-text snapshot failed "
            f"before send ({_dialog_escape_text(e)}); "
            "nothing was sent")


def _watch_server_texts(timeout, baseline, match=None):
    """(texts, error) for server texts with seq past
    `baseline` (#360 queue-time mark, #367): ALL
    matching texts present when the watch first sees
    any (identical repeats count by seq; later texts
    in the same snapshot are not dropped), escaped by
    the caller. Monotonic deadline - wall-clock steps
    cannot stretch/shrink the window. A snapshot
    failure returns ([], error) instead of raising:
    the verb already queued, and an escaping error
    invites a double-cast/re-rest retry. `match`
    optionally binds the text; without it the caller
    must name the result unbound."""
    deadline = time.monotonic() + timeout
    while True:
        try:
            texts = _snapshot_server_texts()
        except Exception as e:
            return [], str(e)
        seen = []
        for i, t in enumerate(texts):
            if not isinstance(t, dict):
                continue
            text = t.get("text")
            if not isinstance(text, str):
                continue
            seq = t.get("seq")
            if not _real_int(seq):
                seq = i + 1
            if seq > baseline and (
                    match is None or match(text)):
                seen.append(text)
        if seen:
            return seen, None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return [], None
        time.sleep(min(0.25, remaining))


def _receipt_mark(receipt, fallback):
    seq = (receipt or {}).get("server_text_seq") \
        if isinstance(receipt, dict) else None
    return seq if _real_int(seq) else fallback


def _unwitnessed_line(watch_err):
    return (
        "Sent but unwitnessed: the server-text "
        "snapshot failed during the watch ("
        + _dialog_escape_text(watch_err)
        + "); the verb already queued - do not retry "
        "blindly (a retry double-sends), witness "
        "state first.")


def tool_player_rest(args):
    # timeout was parsed AFTER the send: nan parked
    # the watch, garbage raised with rest already
    # queued. Validate first, like every verb here.
    timeout = _tail_timeout(args, "player_rest",
                            default=3.0)
    fallback = _fallback_text_mark("player_rest")
    try:
        receipt = CTX.player.rest()
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    # Pinned rest match (#360): the live-proven line,
    # not any substring lookalike (forest/arrested).
    seen, watch_err = _watch_server_texts(
        timeout, _receipt_mark(receipt, fallback),
        match=lambda text: text.strip().lower()
        == "you have begun to rest")
    lines = [
        "Rest sent on the player session (wire message "
        "6/0D, empty body). Live-proven 2026-12-06: the "
        "spike answered \"You have begun to rest\" "
        "(INTERACT.md)."]
    if watch_err:
        lines.append(_unwitnessed_line(watch_err))
    elif seen:
        for text in seen:
            lines.append(
                "Server witness: \""
                + _dialog_escape_text(text)
                + "\" arrived within the watch window.")
    else:
        lines.append(
            f"No rest server text within {timeout:g} s - "
            "the send is queued regardless. Rest is a "
            "timed process: completion (HP / spell uses "
            "restored) lands seconds later and is "
            "witnessed in the saved .bic after logout, "
            "not on the wire.")
    return _text("\n".join(lines))


# Pinned ChangeDoorState selectors (#324 builder,
# #367 tool): 21 opens; 0/1/2/3/204/205/206 are the
# live-probed close-or-nothing values. Every other
# WORD used to queue close, so a typo (22, 210)
# closed the door the operator meant to open.
_DOOR_ANIMATIONS = (0, 1, 2, 3, 21, 204, 205, 206)


def tool_player_door_state(args):
    oid = _tail_oid(args, "player_door_state")
    animation = _require_int(
        args, "animation", "player_door_state",
        0, 0xFFFF)
    if animation not in _DOOR_ANIMATIONS:
        raise ToolError(
            "player_door_state 'animation' must be a "
            "pinned door selector (21 open; "
            "0/1/2/3/204/205/206 close), got "
            f"{animation} - refusing pre-send rather "
            "than queueing close on a typo")
    try:
        CTX.player.change_door_state(oid, animation)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    action = ("AddOpenDoorAction" if animation == 21
              else "AddCloseDoorAction")
    return _text(
        "ChangeDoorState sent on the player session "
        f"(wire message 6/03, door object 0x{oid:08x}, "
        f"animation WORD {animation}). The handler "
        f"queues {action} for this pinned selector; "
        "there is no reply frame and no queue witness. "
        "Witness the door state server-side (bridge "
        "inspect open:/locked:) or in the object "
        "stream. Live evidence 2026-12-11: player_use "
        "on an already-open door walks to it but does "
        "not close it, so closing rides this verb.")


def _stream_ticks(snap):
    """Validated (54,2) tick count or None (#367)."""
    if not isinstance(snap, dict):
        return None
    stream = snap.get("stream")
    if not isinstance(stream, dict):
        return None
    ticks = stream.get("ticks_54_2")
    if not _real_int(ticks) or ticks < 0:
        return None
    return ticks


def tool_player_area_loaded_reanswer(args):
    timeout = _tail_timeout(
        args, "player_area_loaded_reanswer",
        default=10.0)
    try:
        snap = CTX.player.perception_snapshot()
    except Exception as e:
        raise ToolError(
            "player_area_loaded_reanswer: snapshot "
            "failed before fire ("
            + _dialog_escape_text(e)
            + "); nothing was sent")
    ticks_before = _stream_ticks(snap)
    if ticks_before is None:
        raise ToolError(
            "player_area_loaded_reanswer: snapshot "
            "missing/invalid 'ticks_54_2' before fire; "
            "nothing was sent (no baseline, no verdict)")
    answers_before = getattr(
        CTX.player, "area_loaded_answers", None)
    try:
        CTX.player.area_loaded_reanswer()
    except SessionError as e:
        raise ToolError(str(e))
    # Post-fire: guarded reads on a monotonic deadline.
    # Shape drift here reports sent-but-unwitnessed,
    # never raises into a re-fire (#367).
    ticks_after = ticks_before
    watch_err = None
    deadline = time.monotonic() + timeout
    while True:
        try:
            ticks = _stream_ticks(
                CTX.player.perception_snapshot())
        except Exception as e:
            watch_err = str(e)
            break
        if ticks is None:
            watch_err = ("snapshot missing/invalid "
                         "'ticks_54_2' during watch")
            break
        ticks_after = ticks
        if ticks_after > ticks_before:
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        time.sleep(min(0.25, remaining))
    answers_after = getattr(
        CTX.player, "area_loaded_answers", None)
    after_txt = ("<unwitnessed>" if watch_err
                 else str(ticks_after))
    lines = [
        "Manual AreaLoaded re-answer sent on the player "
        "session (wire message 4/03, bare form). "
        f"(54, 2) ticks {ticks_before} -> {after_txt} "
        f"within {timeout:g} s."]
    if answers_before is not None:
        lines.append(
            "area_loaded_answers "
            + _fmt_field(answers_before)
            + " -> " + _fmt_field(answers_after) + ".")
    if watch_err:
        lines.append(
            "Sent but unwitnessed: "
            + _dialog_escape_text(watch_err)
            + "; the (4, 3) already queued - do not "
            "re-fire blindly, witness state first.")
    elif ticks_before > 0:
        movement = (
            f"ticks advanced {ticks_before} -> "
            f"{ticks_after} during the watch"
            if ticks_after > ticks_before else
            f"no tick advance observed "
            f"({ticks_before} -> {ticks_after})")
        lines.append(
            "Ticks were already nonzero before the fire; "
            "seat was placed, not in entry limbo, so "
            "this fire is a harmless no-verdict (live "
            "2026-12-12 glimmer seat: answers 2 -> 3, "
            f"ticks kept climbing); {movement}.")
    elif ticks_after > ticks_before:
        lines.append(
            "Tick stream is moving: the server accepted "
            "the late (4, 3) and committed the area "
            "transition (entry limbo recovered without "
            "reconnect).")
    else:
        lines.append(
            "Ticks still 0: the server did not commit on "
            "a late (4, 3) alone - it needs a fresh "
            "(4, 1) ClientArea, or the repeating onenter "
            "resets the transition. Witness prc_onenter / "
            "LOCPERSIST server-side before reconnecting.")
    return _text("\n".join(lines))


def tool_player_cast(args):
    # DWORD spell, BYTE class/domain/meta/flags,
    # WORD target-type (builder layout): True cast
    # spell 1 / set flags bit 0, 1.9 truncated,
    # over-range masked or raised bare in the
    # builder after the snapshot. Refuse pre-send;
    # spell 0 and OBJECT_INVALID target stay legal.
    spell_id = _require_int(args, "spell_id",
                            "player_cast",
                            0, 0xFFFFFFFF)
    # Bounds match the builder caps (#367): wider
    # tool bounds only raised after the settle wait.
    multi_class = _int_arg(args, "multi_class",
                           "player_cast", default=0,
                           lo=0, hi=2)
    domain_level = _int_arg(args, "domain_level",
                            "player_cast", default=0,
                            lo=0, hi=9)
    meta_type = _int_arg(args, "meta_type",
                         "player_cast", default=0,
                         lo=0, hi=0x3F)
    flags = _int_arg(args, "flags", "player_cast",
                     default=0, lo=0, hi=0x07)
    spell_target_type = _int_arg(
        args, "spell_target_type", "player_cast",
        default=0, lo=0, hi=0xFFFF)
    target = None
    if args.get("target") is not None:
        target = _tail_oid(args, "player_cast",
                           key="target")
    position = _position_arg(args, "player_cast")
    timeout = _tail_timeout(args, "player_cast",
                            default=4.0)
    if flags & 0x01 and target is None:
        raise ToolError("player_cast flags HAS_TARGET (0x1) "
                        "needs 'target' - the target's "
                        "object id")
    if flags & 0x02 and position is None:
        raise ToolError("player_cast flags HAS_POSITION "
                        "(0x2) needs 'position' - [x, y, z]")
    # Reverse checks (#367): target/position without
    # their flag would be dropped off the wire; refuse
    # pre-send, not in the builder after the settle.
    if target is not None and not flags & 0x01:
        raise ToolError("player_cast 'target' needs "
                        "flags HAS_TARGET (0x1)")
    if position is not None and not flags & 0x02:
        raise ToolError("player_cast 'position' needs "
                        "flags HAS_POSITION (0x2)")
    fallback = _fallback_text_mark("player_cast")
    try:
        settle = CTX.player.cast_spell(
            spell_id, multi_class, domain_level, meta_type,
            flags, target, position, spell_target_type)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    settle = settle if isinstance(settle, dict) else {}
    waited = settle.get("waited_s")
    waited = waited if _real_number(waited) else 0.0
    age = settle.get("age_s")
    age = age if _real_number(age) else None
    seen, watch_err = _watch_server_texts(
        timeout, _receipt_mark(settle, fallback))
    lines = [
        f"Cast sent on the player session (wire message "
        f"6/12, spell {spell_id}, class index "
        f"{multi_class}, flags 0x{flags:02x}). Spec-pinned "
        f"(CAST_REST_RESEARCH.md); settled casts are "
        f"live-proven (aq5-20 / aq5-15 executed and spent "
        f"the slot) - this tool is the probe vehicle."]
    if waited > 0:
        age_txt = (f"{age:.1f} s after in-world entry"
                   if age is not None else "after entry")
        lines.append(
            f"Post-login settle: waited {waited:.1f} s "
            f"before sending, so the cast went out "
            f"{age_txt} (bisected threshold (12, 15] s; "
            f"20 s with margin, cast-only). The watch "
            f"window is {timeout:g} s after queue, so "
            f"total elapsed is settle plus watch.")
    if watch_err:
        lines.append(_unwitnessed_line(watch_err))
    elif seen:
        for text in seen:
            lines.append(
                "New server text within the watch "
                "window (unbound - not bound to this "
                "verb; any post-queue text reads this "
                "way): \""
                + _dialog_escape_text(text) + "\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "the send is queued regardless. Refusals on "
            "this path are silent or feedback messages; "
            "there is no deny frame, so no text is not "
            "proof of failure. The cast is witnessed in "
            "the saved .bic after logout (the memorized "
            "entry leaving the list), not on the wire.")
    return _text("\n".join(lines))


def tool_player_cast_spell_like(args):
    spell_id = _require_int(
        args, "spell_id", "player_cast_spell_like",
        0, 0xFFFFFFFF)
    caster_level = _int_arg(
        args, "caster_level",
        "player_cast_spell_like", default=1,
        lo=1, hi=60)
    flags = _int_arg(args, "flags",
                     "player_cast_spell_like",
                     default=0, lo=0, hi=0x03)
    target = None
    if args.get("target") is not None:
        target = _tail_oid(
            args, "player_cast_spell_like",
            key="target")
    position = _position_arg(
        args, "player_cast_spell_like")
    timeout = _tail_timeout(
        args, "player_cast_spell_like", default=4.0)
    if flags & 0x01 and target is None:
        raise ToolError("player_cast_spell_like flags "
                        "HAS_TARGET (0x1) needs 'target' - "
                        "the target's object id")
    if flags & 0x02 and position is None:
        raise ToolError("player_cast_spell_like flags "
                        "HAS_POSITION (0x2) needs "
                        "'position' - [x, y, z]")
    if target is not None and not flags & 0x01:
        raise ToolError("player_cast_spell_like "
                        "'target' needs flags "
                        "HAS_TARGET (0x1)")
    if position is not None and not flags & 0x02:
        raise ToolError("player_cast_spell_like "
                        "'position' needs flags "
                        "HAS_POSITION (0x2)")
    fallback = _fallback_text_mark(
        "player_cast_spell_like")
    try:
        settle = CTX.player.cast_spell_like_ability(
            spell_id, caster_level, flags, target,
            position)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    settle = settle if isinstance(settle, dict) else {}
    waited = settle.get("waited_s")
    waited = waited if _real_number(waited) else 0.0
    age = settle.get("age_s")
    age = age if _real_number(age) else None
    seen, watch_err = _watch_server_texts(
        timeout, _receipt_mark(settle, fallback))
    lines = [
        f"Spell-like cast sent on the player session "
        f"(wire message 6/23, spell {spell_id}, caster "
        f"level {caster_level}, flags 0x{flags:02x}). "
        f"True spell-like abilities only: the spell must "
        f"be in the creature's SpecAbilityList or the "
        f"server refuses pre-queue at "
        f"GetIsInSpellLikeAbilityList, silently. Item "
        f"casts and potions ride player_inventory "
        f"use_item (6/9); memorized spells ride "
        f"player_cast (6/12)."]
    if waited > 0:
        age_txt = (f"{age:.1f} s after in-world entry"
                   if age is not None else "after entry")
        lines.append(
            f"Post-login settle: waited {waited:.1f} s "
            f"before sending, so the cast went out "
            f"{age_txt} (cast-family threshold). The "
            f"watch window is {timeout:g} s after "
            f"queue, so total elapsed is settle plus "
            f"watch.")
    if watch_err:
        lines.append(_unwitnessed_line(watch_err))
    elif seen:
        for text in seen:
            lines.append(
                "New server text within the watch "
                "window (unbound - not bound to this "
                "verb; any post-queue text reads this "
                "way): \""
                + _dialog_escape_text(text) + "\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            f"the send is queued regardless. Refusals on "
            f"this path are silent; there is no deny "
            f"frame, so no text is not proof of failure. "
            f"Witness the effect server-side and the "
            f"SpecAbilityList ready flag in the saved "
            f".bic after logout.")
    return _text("\n".join(lines))


def tool_player_memorize(args):
    spell_id = _require_int(args, "spell_id",
                            "player_memorize",
                            0, 0xFFFFFFFF)
    spell_slot = _require_int(args, "spell_slot",
                              "player_memorize",
                              0, 63)
    multi_class = _int_arg(args, "multi_class",
                           "player_memorize",
                           default=0, lo=0, hi=2)
    domain_level = _int_arg(args, "domain_level",
                            "player_memorize",
                            default=0, lo=0, hi=9)
    meta_type = _int_arg(args, "meta_type",
                         "player_memorize",
                         default=0, lo=0, hi=0x3F)
    timeout = _tail_timeout(args, "player_memorize",
                            default=4.0)
    fallback = _fallback_text_mark("player_memorize")
    try:
        receipt = CTX.player.memorize_spell(
            spell_id, spell_slot, multi_class,
            domain_level, meta_type)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    seen, watch_err = _watch_server_texts(
        timeout, _receipt_mark(receipt, fallback))
    lines = [
        f"Memorize sent on the player session (wire "
        f"message 6/10, spell {spell_id} into slot "
        f"{spell_slot}, class index {multi_class}). "
        f"Spec-pinned (CAST_REST_RESEARCH.md); the "
        f"memorize is NOT yet live-proven - this tool "
        f"is the probe vehicle."]
    if watch_err:
        lines.append(_unwitnessed_line(watch_err))
    elif seen:
        for text in seen:
            lines.append(
                "New server text within the watch "
                "window (unbound - not bound to this "
                "verb; any post-queue text reads this "
                "way): \""
                + _dialog_escape_text(text) + "\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "the send is queued regardless. Refusals on "
            "this path are silent or feedback messages; "
            "there is no deny frame, so no text is not "
            "proof of failure. The memorize is witnessed "
            "in the saved .bic after logout (the "
            "memorized entry appearing in the list), not "
            "on the wire.")
    return _text("\n".join(lines))


def _party_object_id(args, tool):
    return _tail_oid(args, tool)


def tool_player_invite(args):
    oid = _party_object_id(args, "player_invite")
    try:
        CTX.player.party_invite(oid)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _text(
        f"Party invitation queued on the player session "
        f"(wire message 14/9 to object 0x{oid:08x}, sent on "
        "the next hold-loop tick). The character joins when "
        "it accepts (player_accept on its session) - the "
        "accept window is 30 seconds from the invite "
        "(server prunes InvitationsOffered older than "
        "30,000 ms; pinned 2026-12-11), so pre-arm the "
        "accept and fire it within seconds.")


def tool_player_accept(args):
    oid = _party_object_id(args, "player_accept")
    try:
        CTX.player.party_accept(oid)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _text(
        f"Party accept queued on the player session (wire "
        f"message 14/11, inviter object 0x{oid:08x}, sent on "
        "the next hold-loop tick).")


def tool_player_party_list(args):
    timeout = _tail_timeout(args,
                            "player_party_list",
                            default=4.0)
    # Seq cursor, not a length slice (#347): the party ring
    # is bounded, so once it rolls a length comparison can
    # never grow and the reply witness would read empty.
    before = CTX.player.party_messages_total
    try:
        CTX.player.party_list()
    except SessionError as e:
        raise ToolError(str(e))
    # Bound to the list reply minor (#361): the recorder
    # counts any major-14 or party-chat traffic, so
    # unrelated party traffic in the window used to read
    # as the list reply. Only (14, 3) - the
    # SendServerToPlayerParty_List answer - witnesses;
    # anything else is reported as unrelated.
    t0 = time.monotonic()
    new = []
    while True:
        new = CTX.player.party_snapshot(since_seq=before)
        if any(m["major"] == 0x0E and m["minor"] == 0x03
               for m in new):
            break
        if time.monotonic() - t0 >= timeout:
            break
        time.sleep(0.05)
    replies = [m for m in new if m["major"] == 0x0E
               and m["minor"] == 0x03]
    unrelated = [m for m in new if m not in replies]
    lines = ["Party-list request queued (wire message "
             "14/2, sent on the next hold-loop tick)."]
    if replies:
        for m in replies:
            lines.append(
                f"Party-list reply: major {m['major']} "
                f"minor {m['minor']} body {m['body']}")
    else:
        lines.append(
            f"No party-list reply recorded within "
            f"{timeout:g} s - the request is queued "
            "regardless; check party_snapshot via "
            "perception later.")
    for m in unrelated:
        lines.append(
            f"Unrelated party traffic in the window "
            f"(not the list reply): major {m['major']} "
            f"minor {m['minor']} body {m['body']}")
    return _text("\n".join(lines))


def _tool_party_remove(args, verb):
    oid = _party_object_id(
        args, f"player_party_{verb}")
    try:
        CTX.player.party_remove(oid)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _text(
        f"Party {verb} queued on the player session "
        f"(wire message 14/7 AttemptRemove on object "
        f"0x{oid:08x}, sent on the next hold-loop tick). "
        "Desk-pinned from the handler table, not yet "
        "live-fired; witness via player_party_list.")


def tool_player_party_leave(args):
    return _tool_party_remove(args, "leave")


def tool_player_party_kick(args):
    return _tool_party_remove(args, "kick")


def tool_player_party_say(args):
    text = (_str_arg(args, "text",
                     "player_party_say")
            or "").strip()
    if not text:
        raise ToolError(
            "player_party_say needs a non-empty 'text'")
    try:
        CTX.player.party_say(text)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _text(
        "Party chat queued on the player session (wire "
        "message 9/6, sent on the next hold-loop tick). "
        "Only party members receive it, cross-area "
        "included - a member hearing it (player_chat, "
        "channel 6) witnesses the formed party. "
        "player_say is talk-only (9/1); this is the "
        "party-channel send verb (tool gap closed "
        "2026-12-11, Eltharion/Tharivol witness).")


def tool_player_quickchat(args):
    try:
        voice_id = resolve_quickchat_voice_id(
            args.get("voice_id"), args.get("name"))
    except ValueError as e:
        raise ToolError(str(e))
    try:
        CTX.player.quickchat(voice_id)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "QuickChat queued on the player session (wire "
        "message 22/0, voice_id %d, sent on the next "
        "hold-loop tick). Live-verified 2026-12-16 "
        "(#129 Leg B): observer player_chat recorded "
        "quickchat bark entries naming the actor for "
        "voice_id 34 and 7, so the trailing-byte body "
        "form and WORD == VOICE_CHAT_* index hold for "
        "those ids; other ids stay table candidates "
        "until witnessed. Bark surface is server -> "
        "client (22, 0), not (9, 7), not talk text. "
        "No sit claim - sit is the "
        "player_use placeable leg (#278)." % voice_id)


def tool_player_follow(args):
    oid = _party_object_id(args, "player_follow")
    try:
        CTX.player.follow(oid)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Follow queued on the player session (wire "
        f"message 6/27 FollowMe on object 0x{oid:08x}, "
        "sent on the next hold-loop tick). Desk-pinned, "
        "not yet live-verified; witness is own position "
        "closing on the target.")


def tool_player_unmemorize(args):
    spell_level = _require_int(
        args, "spell_level", "player_unmemorize",
        0, 9)
    spell_slot = _require_int(
        args, "spell_slot", "player_unmemorize",
        0, 63)
    multi_class = _int_arg(
        args, "multi_class", "player_unmemorize",
        default=0, lo=0, hi=2)
    timeout = _tail_timeout(args, "player_unmemorize",
                            default=4.0)
    fallback = _fallback_text_mark("player_unmemorize")
    try:
        receipt = CTX.player.unmemorize_spell(
            spell_level, spell_slot, multi_class)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    seen, watch_err = _watch_server_texts(
        timeout, _receipt_mark(receipt, fallback))
    lines = [
        f"Unmemorize sent on the player session (wire "
        f"message 6/17, level {spell_level} slot "
        f"{spell_slot}, class index {multi_class}). "
        "Witness the saved .bic after logout (the entry "
        "leaving the list), not on the wire."]
    if watch_err:
        lines.append(_unwitnessed_line(watch_err))
    elif seen:
        for text in seen:
            lines.append(
                "New server text within the watch "
                "window (unbound - not bound to this "
                "verb; any post-queue text reads this "
                "way): \""
                + _dialog_escape_text(text) + "\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "the send is queued regardless; no text is "
            "not proof of failure.")
    return _text("\n".join(lines))


def tool_player_respawn(args):
    try:
        CTX.player.respawn()
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "DeathRespawn queued on the player session "
        "(wire message 37/1, empty body, sent on the "
        "next hold-loop tick). Live-proven 2026-12-10; "
        "witness is server-side (location row moves / "
        "reconnect alive), no seat-side confirmation.")


def tool_player_party_transfer(args):
    oid = _party_object_id(
        args, "player_party_transfer")
    try:
        CTX.player.party_transfer(oid)
    except (SessionError, ValueError) as e:
        raise ToolError(str(e))
    return _text(
        f"Party leadership transfer queued on the player "
        f"session (wire message 14/8 to object 0x{oid:08x}, "
        "sent on the next hold-loop tick). Sender must be "
        "the current leader; witness via player_party_list "
        "and party_say on both seats.")


def _bridge_enqueue_id(action, fields):
    """Enqueue one bridge row; returns its row id.

    Raises BridgeError when no bridge DB is configured or the
    insert fails. _bridge_enqueue is the text-returning wrapper
    the other DM bridge tools use.
    """
    db = _bridge_db()
    if not db:
        raise BridgeError(
            "No bridge DB configured: set NWN_BRIDGE_DB or pass "
            "bridge_db to dm_connect. Nothing was queued.")
    q = BridgeQueue(db)
    try:
        return q.enqueue(action, **fields)
    finally:
        q.close()


def _bridge_enqueue(action, fields):
    db = _bridge_db()
    if not db:
        return _text(
            "No bridge DB configured: set NWN_BRIDGE_DB or pass "
            "bridge_db to dm_connect. Nothing was queued.",
            is_error=True)
    try:
        row_id = _bridge_enqueue_id(action, fields)
    except BridgeError as e:
        return _text(str(e), is_error=True)
    return _text(
        f"Queued bridge action '{action}' as row #{row_id} "
        f"(status 'pending') in {db}. A server-side consumer "
        "executes or refuses it on its heartbeat; the row's "
        "status/result fields record the outcome.")


def _is_numeric_string(s):
    """Mirror of the consumer IsNumericString
    (rgx_bridge_inc.nss): optional leading '-', digits,
    at most one '.', at least one digit."""
    seen_digit = False
    seen_dot = False
    for i, c in enumerate(s):
        if c in "0123456789":
            seen_digit = True
        elif c == ".":
            if seen_dot:
                return False
            seen_dot = True
        elif c == "-" and i == 0:
            pass
        else:
            return False
    return seen_digit


def _check_location_arg(args, tool):
    """Refuse a location the bridge consumer hard-refuses,
    before enqueue. ParseBridgeLocation (rgx_bridge_inc.nss)
    requires exactly 'area_tag:x:y:z' - three ':' separators,
    a non-empty area tag, IsNumericString coordinates - and
    DoDmJump / DoDmSpawn refuse anything else as "bad
    location" before touching state, so queueing one only
    mints a row that can never land 'done' - and the
    dm_spawn reply would still promise an effective tag
    resolving once it does (#90). A non-string location is
    the same doomed row with a type error deferred to the
    consumer. Only None (omitted) or "" stays legal-empty:
    spawn anchors on the actor, jump falls back to
    target_tag. Any other falsy value (False, 0, []) is a
    non-string location, not an omission, and refuses like
    any other non-string. Whether the area tag itself
    exists is the consumer's call - only the format is
    refused here, like the resref check."""
    location = args.get("location")
    if location is None or location == "":
        return
    parts = location.split(":") \
        if isinstance(location, str) else []
    if len(parts) != 4 or not parts[0] or not all(
            _is_numeric_string(p) for p in parts[1:]):
        raise ToolError(
            f"{tool} 'location' must be 'area_tag:x:y:z' "
            f"with numeric coordinates (the consumer "
            f"refuses any other shape outright); "
            f"got {location!r}")
    _refuse_lone_surrogates(location, tool, "location")


def _tag_arg(args, key, tool):
    """Bridge tag fields (actor_tag / target_tag on
    dm_jump/spawn/give/freeze/inspect): the row columns
    are TEXT, so sqlite silently coerced a numeric tag
    to its decimal text (123 -> tag '123', True -> tag
    '1', 1.5 -> '1.5') and the consumer resolved - or
    refused - a tag the caller never named, while a
    list/dict deferred to a bridge-insert failure after
    the tool had accepted the call (#90). dm_spawn
    already refused a non-string target_tag; its
    siblings and every actor_tag did not. Refuse
    non-strings before enqueue. None/"" stays the
    legal omission (actor default / jump location
    fallback / caller required-check), returned as
    None - and so does a whitespace-only tag: " "
    rode verbatim and truthy, so on dm_jump it
    suppressed location validation while the
    consumer resolved no such tag and never read
    the location (Glimmer read pass, Dec 16). A
    real tag rides verbatim (PC names with spaces
    included - existence is the consumer call,
    like the resref/location checks)."""
    value = args.get(key)
    if value is None or value == "":
        return None
    if isinstance(value, str) and not value.strip():
        return None
    if not isinstance(value, str):
        raise ToolError(
            f"{tool} {key!r} must be a string tag, "
            f"got {value!r} - a non-string tag coerces "
            "in the TEXT row column to a tag the "
            "caller never named")
    _refuse_lone_surrogates(value, tool, key)
    return value


def tool_jump(args):
    target_tag = _tag_arg(args, "target_tag", "dm_jump")
    actor = _tag_arg(args, "actor_tag", "dm_jump") or ""
    if not target_tag and not args.get("location"):
        raise ToolError("dm_jump needs 'target_tag' (jump to an "
                        "object) or 'location' (area_tag:x:y:z)")
    # The consumer jumps to target_tag when one is given and
    # never parses location, so only validate the location
    # that will actually be consumed.
    if not target_tag:
        _check_location_arg(args, "dm_jump")
    db = _bridge_db()
    try:
        jump_id = _bridge_enqueue_id("jump", {
            "actor_tag": actor,
            "target_tag": target_tag,
            "location": args.get("location"),
        })
    except BridgeError as e:
        return _text(str(e), is_error=True)
    text = (f"Queued bridge action 'jump' as row #{jump_id} "
            f"(status 'pending') in {db}. A server-side consumer "
            "executes or refuses it on its heartbeat; the row's "
            "status/result fields record the outcome.")
    if actor:
        # #27: a jump row's 'done' means the consumer issued the
        # jump, not that the actor landed — bridge move/jump rows
        # reported done without relocating player PCs. Queue a
        # follow-up inspect for the actor tag (it runs on the
        # next heartbeat after the jump); its RESULT: payload
        # carries the actor's post-jump oid + location, which is
        # the landing verdict. inspect needs no actor.
        try:
            inspect_id = _bridge_enqueue_id("inspect", {
                "actor_tag": "",
                "target_tag": actor,
            })
        except BridgeError as e:
            return _text(text + " Landing check NOT queued: "
                         + str(e), is_error=True)
        text += (f" Landing check queued as inspect row "
                 f"#{inspect_id} for '{actor}' (next heartbeat "
                 "after the jump): read that row's result for "
                 "the landing verdict, not the jump row's "
                 "'done'.")
    else:
        text += (" No landing check queued: no actor_tag given, "
                 "so there is no tag to inspect — pass actor_tag "
                 "to get one.")
    if target_tag and args.get("location"):
        text += (" Note: both target_tag and location were "
                 "given; the consumer jumps to target_tag and "
                 "ignores location.")
    return _text(text)


def _check_resref_arg(args, tool, what):
    """Refuse a resref the bridge consumer hard-refuses,
    before enqueue. DoDmSpawn / DoDmGive both refuse an
    empty resref and any resref over 16 chars ("bad
    resref") before touching state, so queueing one only
    mints a row that can never land 'done' - and the
    dm_spawn reply would still promise an effective tag
    resolving once it does (#90). A non-string resref is
    the same doomed row with a type error deferred to
    the consumer. Refuse here instead, like the dm_give
    stack bound and the dm_spawn target_tag check."""
    resref = args.get("resref")
    if not resref:
        raise ToolError(f"{tool} needs 'resref' ({what})")
    if not isinstance(resref, str) or len(resref) > 16:
        raise ToolError(
            f"{tool} 'resref' must be a string of at most "
            f"16 characters (the consumer refuses longer "
            f"resrefs outright); got {resref!r}")
    _refuse_lone_surrogates(resref, tool, "resref")


def tool_spawn(args):
    _check_resref_arg(args, "dm_spawn",
                      "the template to spawn")
    target_tag = args.get("target_tag")
    # Whitespace-only refuses too (same wart as
    # _tag_arg): " " is a non-empty string, so it
    # became the spawned creature Tag verbatim.
    if target_tag is not None and (
            not isinstance(target_tag, str)
            or not target_tag.strip()):
        raise ToolError("dm_spawn 'target_tag' must be a "
                        "non-empty string when given (omit it "
                        "for the consumer default tag)")
    if target_tag is not None:
        _refuse_lone_surrogates(
            target_tag, "dm_spawn", "target_tag")
    _check_location_arg(args, "dm_spawn")
    actor = _tag_arg(args, "actor_tag", "dm_spawn") or ""
    db = _bridge_db()
    try:
        row_id = _bridge_enqueue_id("spawn", {
            "actor_tag": actor,
            "target_tag": args.get("target_tag"),
            "location": args.get("location"),
            "param": args["resref"],
        })
    except BridgeError as e:
        return _text(str(e), is_error=True)
    # #90 residual 3 (spawn-tag contract): the consumer creates
    # the creature with an explicit Tag (CreateObject sTag in
    # rgx_bridge_dm.nss DoDmSpawn) - the caller's target_tag, or
    # RGX_SPAWN_<rowid> when omitted. The resref is NOT the Tag:
    # inspecting/resolving by resref refuses "no such tag"
    # (witness-1 bridge row 627). Name the effective tag here, at
    # queue time, so the caller never has to guess it; it
    # resolves only once the consumer row lands 'done'.
    effective_tag = target_tag or f"RGX_SPAWN_{row_id}"
    return _text(
        f"Queued bridge action 'spawn' as row #{row_id} "
        f"(status 'pending') in {db}. A server-side consumer "
        "executes or refuses it on its heartbeat; the row's "
        "status/result fields record the outcome. "
        f"Effective spawn tag: '{effective_tag}'"
        + (" (consumer default for this row; no target_tag "
           "given)" if not target_tag else "")
        + f" - the creature carries that Tag, not its resref "
        f"'{args['resref']}'. Once the row is 'done', reach it "
        f"by tag with dm_inspect / player_resolve_tag "
        f"target_tag='{effective_tag}' (resolving by resref "
        "refuses); the oid from seat perception is the other "
        "handle.")


def tool_give(args):
    _check_resref_arg(
        args, "dm_give",
        "the item template to create on the recipient")
    target_tag = _tag_arg(args, "target_tag", "dm_give")
    actor = _tag_arg(args, "actor_tag", "dm_give") or ""
    if not target_tag:
        raise ToolError("dm_give needs 'target_tag' (recipient "
                        "creature tag, or PC name - PCs do not "
                        "resolve by tag server-side)")
    stack = args.get("stack", 1)
    # Upper bound matches the reconciled consumer (refuses >100):
    # refuse here too so an oversize give never queues.
    if not isinstance(stack, int) or isinstance(stack, bool) \
            or stack < 1 or stack > 100:
        raise ToolError("dm_give 'stack' must be an integer "
                        "between 1 and 100")
    return _bridge_enqueue("give", {
        "actor_tag": actor,
        "target_tag": target_tag,
        "message": str(stack),
        "param": args["resref"],
    })


def tool_freeze(args):
    target_tag = _tag_arg(args, "target_tag", "dm_freeze")
    actor = _tag_arg(args, "actor_tag", "dm_freeze") or ""
    if not target_tag:
        raise ToolError("dm_freeze needs 'target_tag'")
    # Param is the duration contract: empty/omitted = indefinite,
    # '0' = unfreeze, positive number = seconds. Anything else
    # the consumer hard-refuses as "bad duration" (DoDmFreeze,
    # rgx_bridge_dm.nss: IsNumericString + StringToFloat >= 0)
    # before touching state, so queueing one only mints a row
    # that can never land 'done' (#90). Refuse here instead,
    # like the dm_inspect nth check. A non-string param is the
    # same doomed row with a type error deferred to the
    # consumer; the schema declares param a string.
    param = args.get("param")
    if param is not None and param != "":
        if not isinstance(param, str) \
                or not _is_numeric_string(param) \
                or float(param) < 0:
            raise ToolError(
                "dm_freeze 'param' must be empty (indefinite), "
                "'0' (unfreeze), or a positive number of "
                "seconds (the consumer refuses any other "
                f"duration outright); got {param!r}")
    return _bridge_enqueue("freeze", {
        "actor_tag": actor,
        "target_tag": target_tag,
        "param": args.get("param"),
    })


def _check_nth_arg(args, tool):
    """Refuse an inspect nth the bridge consumer hard-refuses,
    before enqueue; returns the row param (None = first match).

    nth rides in the row param. DoDmInspect validates it with
    IsIntegerString (rgx_bridge_inc.nss), which caps the digit
    count at 9 so StringToInt stays in int range: a 10+-digit
    nth is refused as "bad nth" before any resolution, so
    queueing one only mints a row that can never land 'done'
    (#90) - and player_resolve_tag would poll that doomed row
    for its whole wait before reporting the tag unresolved.
    The exact consumer bound is therefore 0..999999999; an
    in-range nth that names no object stays the consumer's
    existence call, like the resref/location checks."""
    nth = args.get("nth")
    if nth is None:
        return None
    if not isinstance(nth, int) or isinstance(nth, bool) \
            or nth < 0 or nth > 999999999:
        raise ToolError(f"{tool} 'nth' must be an integer "
                        "between 0 and 999999999 (the consumer "
                        "refuses a longer nth outright)")
    return str(nth)


def tool_inspect(args):
    target_tag = _tag_arg(args, "target_tag", "dm_inspect")
    actor = _tag_arg(args, "actor_tag", "dm_inspect") or ""
    if not target_tag:
        raise ToolError("dm_inspect needs 'target_tag'")
    param = _check_nth_arg(args, "dm_inspect")
    return _bridge_enqueue("inspect", {
        "actor_tag": actor,
        "target_tag": target_tag,
        "param": param,
    })


def tool_area_objects(args):
    """Queue a bridge area_objects row: enumerate the live
    objects in one area (target_tag = area tag), optionally
    filtered by type, paged by offset (40 entries a row).
    The path to objects no tag resolution or wire stream
    names - a set trap streams no oid to setter/DM seats
    and its tag refuses (zomarr_blynorbb, Dec 27 2026);
    trapped entries carry trap=<base type> in the verdict.
    Filter/offset are validated here against the consumer
    contract (DoDmAreaObjects refuses anything else) so a
    doomed row never queues (#90). Parse the landed row
    with bridge.parse_area_objects_result."""
    target_tag = _tag_arg(args, "target_tag", "dm_area_objects")
    actor = _tag_arg(args, "actor_tag", "dm_area_objects") or ""
    if not target_tag:
        raise ToolError("dm_area_objects needs 'target_tag' "
                        "(the area tag)")
    type_filter = args.get("type_filter")
    if type_filter is not None and type_filter != "":
        if not isinstance(type_filter, str) or (
                type_filter != "all"
                and type_filter not in AREA_OBJECT_TYPES[:-1]):
            raise ToolError(
                "dm_area_objects 'type_filter' must be one of "
                "all/" + "/".join(AREA_OBJECT_TYPES[:-1])
                + f"; got {type_filter!r}")
    offset = args.get("offset")
    if offset is not None and (
            not isinstance(offset, int)
            or isinstance(offset, bool)
            or offset < 0 or offset > 999999999):
        raise ToolError("dm_area_objects 'offset' must be an "
                        "integer between 0 and 999999999 (the "
                        "consumer refuses a longer offset "
                        "outright)")
    return _bridge_enqueue("area_objects", {
        "actor_tag": actor,
        "target_tag": target_tag,
        "message": None if offset is None else str(offset),
        "param": type_filter or None,
    })


def tool_pcattack(args):
    """Queue a bridge pcattack row: script-forced ActionAttack
    on a non-DM PC actor (actor_tag required, target_tag =
    creature tag, optional nth among same-tag targets).

    Witness bypass, not a wire verb: the consumer resolves
    actor and target server-side by tag, so it proves
    discharge (ammo stack delta / target hp / combat chat)
    even when the target never streamed to the actor seat;
    it proves nothing about gui-less parity and flips no
    census row. Every record of it must say script-forced.
    Tags and nth are validated here against the consumer
    contract (DoDmPcAttack refuses anything else) so a doomed
    row never queues (#90). The reply says queued, never
    discharged: ActionAttack queues on the actor, discharge
    is witnessed externally. Not idempotent."""
    actor = _tag_arg(args, "actor_tag", "dm_pcattack")
    target_tag = _tag_arg(args, "target_tag", "dm_pcattack")
    if not actor:
        raise ToolError("dm_pcattack needs 'actor_tag' (the "
                        "non-DM PC who attacks; there is no "
                        "DM-avatar default for this verb)")
    if not target_tag:
        raise ToolError("dm_pcattack needs 'target_tag' "
                        "(the creature to attack)")
    param = _check_nth_arg(args, "dm_pcattack")
    db = _bridge_db()
    if not db:
        return _text(
            "No bridge DB configured: set NWN_BRIDGE_DB or pass "
            "bridge_db to dm_connect. Nothing was queued.",
            is_error=True)
    try:
        row_id = _bridge_enqueue_id("pcattack", {
            "actor_tag": actor,
            "target_tag": target_tag,
            "param": param,
        })
    except BridgeError as e:
        return _text(str(e), is_error=True)
    return _text(
        f"Queued bridge action 'pcattack' as row #{row_id} "
        f"(status 'pending') in {db}: script-forced "
        f"ActionAttack by '{actor}' on '{target_tag}'. "
        "Queued is not discharged - a server-side consumer "
        "executes or refuses it on its heartbeat, and "
        "discharge is witnessed externally (ammo stack "
        "delta / target hp / combat chat), never from this "
        "reply. Script-forced witness bypass: proves "
        "discharge only, not gui-less parity.")


def _static_tag_matches(tag, limit=8):
    """Authored instances of a tag in the static area
    directory (205 areas): [{area_resref, area_tag, kind,
    name, resref, position}]. STATIC state only - it
    carries no live object ids and proves nothing about
    what is in the world right now; it tells the caller
    where the module authored the tag (and how many
    instances share it, so nth means something)."""
    doc = _area_directory()
    if doc is None:
        return []
    out = []
    for resref, area in sorted(
            doc.get("areas", {}).items()):
        if area.get("tag") == tag:
            out.append({"area_resref": resref,
                        "area_tag": area.get("tag"),
                        "kind": "area",
                        "name": area.get("name"),
                        "resref": resref,
                        "position": None})
        for kind, objs in area.get("objects",
                                   {}).items():
            for o in objs:
                if o.get("tag") == tag:
                    out.append({
                        "area_resref": resref,
                        "area_tag": area.get("tag"),
                        "kind": kind[:-1]
                        if kind.endswith("s") else kind,
                        "name": o.get("name"),
                        "resref": o.get("resref"),
                        "position": o.get("position")})
                    if len(out) >= limit:
                        return out
    return out


def tool_player_resolve_tag(args):
    """Tag -> live object id, the census verb the target
    verbs (attack / use / cast / dialog) were missing:
    they all take an oid, and a bot thinks in tags.

    Live path: queue a bridge `inspect` row (the module
    consumer resolves PCs by tag iteration first, then
    GetObjectByTag(tag, nth)) and poll the row until it
    lands, then parse RESULT:oid:... - the oid is the
    server's own, current at the consumer heartbeat.
    Fallback, always reported alongside: the static
    area directory's authored instances of the tag
    (where the module put it, how many share the tag) -
    authored state, never a live oid. When no bridge DB
    is configured the static section is all there is
    and the tool says so instead of inventing an oid."""
    # _tag_arg, like the bridge tag fields (#90):
    # a whitespace-only tag is truthy, so the raw
    # or-chain let tag=" " shadow a real target_tag
    # alias and refuse instead of falling back
    # (Glimmer read pass, Dec 16). _tag_arg returns
    # None for None/""/whitespace (the omission
    # forms, so the alias gets its turn) and
    # refuses a non-string tag pre-enqueue instead
    # of coercing or silently falling through. A
    # real tag still wins over the alias verbatim,
    # spaces included.
    tag = (_tag_arg(args, "tag", "player_resolve_tag")
           or _tag_arg(args, "target_tag",
                       "player_resolve_tag"))
    if not tag:
        raise ToolError("player_resolve_tag needs 'tag' "
                        "(the object Tag to resolve)")
    nth = args.get("nth")
    nth_param = _check_nth_arg(args, "player_resolve_tag")
    # _finite_arg family (dm_roster wait_s, #165):
    # bare float() made wait_s=True a 1 s poll and
    # nan a 0 s no-wait via the clamp - both read
    # back as a flat still-pending false negative,
    # the silent pattern the target verbs track.
    # 0 stays a real no-wait, numeric strings stay,
    # the 120 s clamp for large finite waits stays.
    wait_s = min(_finite_arg(args, "wait_s",
                             "player_resolve_tag",
                             default=45.0, lo=0),
                 120.0)
    # bridge_db goes through _str_arg like every
    # other string field: the raw or-chain let a
    # falsy non-string ([], 0, False) slip past
    # the isinstance check below and silently
    # fall through to the next DB source, while
    # ["x"] refused (Glimmer read pass, Dec 16).
    # None/"" keeps the omission fallback chain.
    db = (_str_arg(args, "bridge_db",
                   "player_resolve_tag")
          or (CTX.player_world or {}).get("db")
          or _bridge_db()
          or _env("NWN_PLAYER_WORLD_DB"))
    if db and not isinstance(db, str):
        raise ToolError(
            "player_resolve_tag 'bridge_db' must be "
            f"a path string, got {db!r} - a non-string "
            "crashed bare in expanduser outside the "
            "tool wrap, before any row was queued")
    lines = []
    resolved = None
    if db:
        db = os.path.expanduser(db)
        try:
            q = BridgeQueue(db)
            try:
                row_id = q.enqueue(
                    "inspect", actor_tag="",
                    target_tag=tag,
                    param=nth_param)
                deadline = time.time() + wait_s
                row = q.row(row_id)
                while (row and row["status"] in
                       ("pending", "processing")
                       and time.time() < deadline):
                    time.sleep(0.5)
                    row = q.row(row_id)
            finally:
                q.close()
        except BridgeError as e:
            row_id, row = None, None
            lines.append(f"Bridge inspect unavailable: {e}")
        if row is not None:
            if row["status"] == "done":
                resolved = parse_inspect_result(
                    row["result"])
                if resolved is not None \
                        and resolved["oid"] is None:
                    lines.append(
                        f"Tag '{tag}' exists LIVE "
                        f"({resolved['type']}"
                        + (f" at {resolved['area_tag']}:"
                           f"{resolved['position'][0]:.2f}:"
                           f"{resolved['position'][1]:.2f}:"
                           f"{resolved['position'][2]:.2f}"
                           if resolved["position"]
                           else "")
                        + f", bridge inspect row "
                        f"#{row_id}) but the deployed "
                        f"consumer result carries NO oid "
                        f"- tag->oid cannot complete "
                        f"until the consumer reports it "
                        f"again (the oid: form). Raw: "
                        f"{row['result']}")
                    resolved = None
                elif resolved is not None:
                    lines.append(
                        f"Tag '{tag}'"
                        + (f" nth {nth}"
                           if nth is not None else "")
                        + f" resolves LIVE to object "
                        f"0x{resolved['oid']:08x} "
                        f"({resolved['oid']})"
                        + (f", type {resolved['type']}"
                           if resolved["type"] is not None
                           else "")
                        + (f", at {resolved['area_tag']}:"
                           f"{resolved['position'][0]:.2f}:"
                           f"{resolved['position'][1]:.2f}:"
                           f"{resolved['position'][2]:.2f}"
                           if resolved["position"]
                           else "")
                        + f" (bridge inspect row "
                        f"#{row_id}, server-side "
                        f"GetObjectByTag at the consumer "
                        f"heartbeat). Use this oid for "
                        f"player_attack / player_use / "
                        f"cast targets.")
                else:
                    lines.append(
                        f"Bridge inspect row #{row_id} "
                        f"finished but its result carries "
                        f"no oid: {row['result']!r}")
            elif row["status"] == "refused":
                lines.append(
                    f"Tag '{tag}' does not resolve live: "
                    f"bridge inspect row #{row_id} "
                    f"refused: {row['result']}")
            else:
                lines.append(
                    f"Bridge inspect row #{row_id} still "
                    f"'{row['status']}' after {wait_s:g} s "
                    f"- the consumer heartbeat has not "
                    f"landed it; read the row later or "
                    f"retry with a longer wait_s.")
    else:
        lines.append(
            "No bridge DB configured (pass bridge_db, "
            "connect the player seat with world_db, or "
            "set NWN_BRIDGE_DB): no live oid can be "
            "resolved from here.")
    matches = _static_tag_matches(tag)
    if matches:
        lines.append(
            f"Static area directory (authored state, "
            f"NOT live; first {len(matches)} instance(s) "
            f"of tag '{tag}'):")
        for m in matches:
            pos = (f" @ ({m['position'][0]}, "
                   f"{m['position'][1]}, "
                   f"{m['position'][2]})"
                   if m["position"] else "")
            lines.append(
                f"- {m['kind']} {m['name'] or m['resref']} "
                f"(resref {m['resref']}) in area "
                f"{m['area_tag']} ({m['area_resref']})"
                f"{pos}")
    elif resolved is None:
        lines.append(
            f"Static area directory has no authored "
            f"instance of tag '{tag}' either - check the "
            f"spelling, or the object is spawned at "
            f"runtime. A dm_spawn creature carries its "
            f"effective spawn tag (the target_tag given, "
            f"or RGX_SPAWN_<spawn row id> when omitted), "
            f"never its resref - resolve that tag, or use "
            f"the oid from seat perception (#90).")
    return _text("\n".join(lines),
                 is_error=resolved is None and not matches)


_STR = {"type": "string"}
TOOLS = [
    {
        "name": "dm_connect",
        "description": "Connect the DM session to a NWN:EE server "
                       "and log in (fresh BNCS/BNVS), replay the "
                       "settings flood, load the DM character "
                       "directly from the server vault (the "
                       "'character' argument or NWN_DM_CHARACTER "
                       "names the resref - REQUIRED, there is no "
                       "default: the DM vault list is empty by "
                       "construction on this build, so a session "
                       "with no configured character idles in the "
                       "lobby forever), send the entry request, "
                       "and hold the in-world session open. "
                       "Credentials come from arguments or "
                       "environment, never from the repo. "
                       "'bridge_db' resolves fresh each "
                       "connect: a path commits on success, "
                       "an empty string clears it, absent "
                       "reads NWN_BRIDGE_DB at use time.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
                "password_file": _STR, "cdkey_ini": _STR,
                "flood_file": _STR, "bridge_db": _STR,
                "character": _STR,
                "events_file": _STR, "seat_name": _STR,
                "own_names": _STR, "mention_names": _STR,
                "always_channels": _STR,
                "mention": {"type": "boolean"},
                "in_world_timeout": {"type": "number"},
            },
        },
        "handler": tool_connect,
    },
    {
        "name": "dm_disconnect",
        "description": "Disconnect the DM session. The server "
                       "reaps the vanished session after ~75-95 s.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_disconnect,
    },
    {
        "name": "dm_status",
        "description": "Report session state, uptime, server "
                       "name/module, frame counters, and bridge "
                       "configuration.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_status,
    },
    {
        "name": "dm_who",
        "description": "Who is on the server: a fresh cleartext "
                       "poll (server name, module, BNXR count "
                       "byte) plus this DM session's own presence. "
                       "For the named roster use dm_roster.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
            },
        },
        "handler": tool_who,
    },
    {
        "name": "dm_roster",
        "description": "Named roster of the characters in-world: "
                       "sends the PlayModule character-list "
                       "request (31, 01) on the DM session, waits "
                       "briefly for the (31, 03) replies, and "
                       "reports every character the server has "
                       "reported to this session - name, first "
                       "class, portrait, game object id, and how "
                       "fresh the report is. The message carries "
                       "no area or position. Requires the DM "
                       "session in-world. Departed characters "
                       "linger through the server's reap window "
                       "(~75-95 s); the ages show it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wait_s": {"type": "number"},
            },
        },
        "handler": tool_roster,
    },
    {
        "name": "dm_say",
        "description": "Send a DM chat message (wire message "
                       "9/14, per AUTH.md SS7). Delivery caveat "
                       "(2026-12-02 spike witness): in two-seat "
                       "tests no client chat reached any protocol "
                       "session (no major-9 frames on the "
                       "witnesses' wires); receipt by a GUI "
                       "client is untested. dm_chat reads what "
                       "this session has heard.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_say,
    },
    {
        "name": "dm_chat",
        "description": "Read the chat the DM session has "
                       "heard: the incoming chat parser's "
                       "record of server-delivered chat "
                       "messages (major 9 receive) - channel, "
                       "speaker (name form when the message "
                       "carries one, else the object id), "
                       "text, and age, oldest first. This is "
                       "the receiving half of chat and the "
                       "delivery witness for other seats' "
                       "sends. 'limit' caps the messages "
                       "returned (default 20, ring holds "
                       "200); 'since_seq' returns only "
                       "messages heard after that seq (each "
                       "entry shows its seq) for polling; "
                       "'raw' adds each message's raw hex. "
                       "Recorded chat stays readable after "
                       "a disconnect.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
                "since_seq": {"type": "integer"},
                "raw": {"type": "boolean"},
            },
        },
        "handler": tool_dm_chat,
    },
    {
        "name": "dm_jump",
        "description": "Queue a server-side bridge action: jump "
                       "the DM/actor to a target_tag or a "
                       "location 'area_tag:x:y:z'. Writes one "
                       "'pending' row to bridge_action_queue, plus "
                       "a follow-up inspect row for the actor_tag "
                       "(when given) whose result carries the "
                       "post-jump location: a jump row's 'done' "
                       "means issued, not landed (#27), so read "
                       "the inspect row for the landing verdict.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_tag": _STR, "location": _STR,
                "actor_tag": _STR,
            },
        },
        "handler": tool_jump,
    },
    {
        "name": "dm_spawn",
        "description": "Queue a server-side bridge action: spawn "
                       "a template resref (optionally at a "
                       "location, with a tag). The creature "
                       "carries target_tag as its Tag, or "
                       "RGX_SPAWN_<row id> when target_tag is "
                       "omitted - never its resref; the queued "
                       "reply names the effective tag, which "
                       "dm_inspect / player_resolve_tag reach "
                       "once the row is 'done' (#90). Writes "
                       "one 'pending' row to "
                       "bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "resref": _STR, "target_tag": _STR,
                "location": _STR, "actor_tag": _STR,
            },
            "required": ["resref"],
        },
        "handler": tool_spawn,
    },
    {
        "name": "dm_freeze",
        "description": "Queue a server-side bridge action: freeze "
                       "the creature with target_tag. Param "
                       "contract: empty = indefinite, '0' = "
                       "unfreeze, positive number = seconds, "
                       "anything else refuses. Writes one "
                       "'pending' row to bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_tag": _STR, "param": _STR,
                "actor_tag": _STR,
            },
            "required": ["target_tag"],
        },
        "handler": tool_freeze,
    },
    {
        "name": "dm_inspect",
        "description": "Queue a server-side bridge action: inspect "
                       "the object with target_tag; the consumer "
                       "records what it finds in the row's result. "
                       "Optional nth (non-negative integer, "
                       "default first match) selects among objects "
                       "sharing the tag. Writes one 'pending' row "
                       "to bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_tag": _STR, "actor_tag": _STR,
                "nth": {"type": "integer", "minimum": 0,
                        "maximum": 999999999},
            },
            "required": ["target_tag"],
        },
        "handler": tool_inspect,
    },
    {
        "name": "dm_area_objects",
        "description": "Queue a server-side bridge action: enumerate "
                       "the live objects in the area named by "
                       "target_tag (oid/type/tag/resref/position, "
                       "trap=<base type> on trapped objects), "
                       "optionally filtered by type_filter "
                       "(all/creature/item/trigger/door/aoe/"
                       "waypoint/placeable/store/encounter) "
                       "and paged by offset (40 entries per row; "
                       "the verdict next= field is the "
                       "continuation offset, -1 when complete). "
                       "Reaches objects tag resolution and the "
                       "wire stream do not name, e.g. a set trap. "
                       "Writes one 'pending' row to "
                       "bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_tag": _STR, "actor_tag": _STR,
                "type_filter": _STR,
                "offset": {"type": "integer", "minimum": 0,
                           "maximum": 999999999},
            },
            "required": ["target_tag"],
        },
        "handler": tool_area_objects,
    },
    {
        "name": "dm_give",
        "description": "Queue a server-side bridge action: create "
                       "an item (resref, stack 1-100, default 1) on a "
                       "recipient creature - target_tag is the "
                       "creature's tag, or a PC's name (PCs do "
                       "not resolve by tag; the consumer matches "
                       "PCs by name). The consumer records the "
                       "created item tag + recipient in the row's "
                       "result, or refuses with the reason. "
                       "Writes one 'pending' row to "
                       "bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "resref": _STR, "target_tag": _STR,
                "stack": {"type": "integer", "minimum": 1,
                          "maximum": 100},
                "actor_tag": _STR,
            },
            "required": ["resref", "target_tag"],
        },
        "handler": tool_give,
    },
    {
        "name": "dm_pcattack",
        "description": "Queue a server-side bridge action: "
                       "script-forced ActionAttack by the "
                       "non-DM PC named by actor_tag "
                       "(required, no DM-avatar default) on "
                       "the creature named by target_tag, "
                       "optional nth among same-tag "
                       "targets. Witness bypass, not a wire "
                       "verb: actor and target resolve "
                       "server-side by tag, so it proves "
                       "discharge (ammo stack delta / "
                       "target hp / combat chat) even when "
                       "the target never streamed to the "
                       "actor seat; it proves nothing about "
                       "gui-less parity and flips no census "
                       "row. Queued is not discharged. "
                       "Writes one 'pending' row to "
                       "bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "actor_tag": _STR, "target_tag": _STR,
                "nth": {"type": "integer", "minimum": 0,
                        "maximum": 999999999},
            },
            "required": ["actor_tag", "target_tag"],
        },
        "handler": tool_pcattack,
    },
    {
    "name": "dm_runscript",
    "description": "Run a module script from the DM seat "
                   "(wire message 15/0x08 Cheat_RunScript, "
                   "the dm_runscript console path, "
                   "COMMANDS.md §4). 'script' is a module "
                   "script resref; 'target' is the script's "
                   "OBJECT_SELF as an integer object id "
                   "(default 0, the module object). The "
                   "message is queued on the live DM "
                   "session and sent on the next hold-loop "
                   "tick. There is no reply frame: verify "
                   "by the script's effect (its DMVOICE "
                   "line, a DB row, a journal stage).",
    "inputSchema": {
        "type": "object",
        "properties": {"script": _STR,
                       "target": {"type": "integer"}},
        "required": ["script"],
    },
    "handler": tool_dm_runscript,
    },
    {
    "name": "dm_setvar",
    "description": "Set a local int on an object from the DM "
                   "seat (wire message 31/0x86 SetVar, INT "
                   "form, COMMANDS.md §2). 'target' is the "
                   "object id (default 0, the module object); "
                   "'name' is the local variable name; "
                   "'value' is the int to set. The message "
                   "is queued on the live DM session and "
                   "sent on the next hold-loop tick. There "
                   "is no reply frame: verify by the effect.",
    "inputSchema": {
        "type": "object",
        "properties": {"target": {"type": "integer"},
                       "name": _STR, "value": {"type": "integer"}},
        "required": ["name"],
    },
    "handler": tool_dm_setvar,
    },
    {
    "name": "dm_heal",
    "description": "DM Heal (wire message 31/0x20, "
                   "COMMANDS.md §2a targeted verbs) on "
                   "one object: 'target' is the integer "
                   "object id (from dm_roster / "
                   "dm_perception). Queued on the live "
                   "DM session; no reply frame, verify "
                   "by the target's HP report.",
    "inputSchema": {
        "type": "object",
        "properties": {"target": {"type": "integer"}},
        "required": ["target"],
    },
    "handler": tool_dm_heal,
    },
    {
    "name": "dm_kill",
    "description": "DM Kill (wire message 31/0x21, "
                   "COMMANDS.md §2a targeted verbs) on "
                   "one object: 'target' is the integer "
                   "object id. Queued on the live DM "
                   "session; no reply frame, verify by "
                   "the death line / journal stage.",
    "inputSchema": {
        "type": "object",
        "properties": {"target": {"type": "integer"}},
        "required": ["target"],
    },
    "handler": tool_dm_kill,
    },
    {
    "name": "dm_goto",
    "description": "DM Goto (wire message 31/0x22, "
                   "COMMANDS.md §2a targeted verbs): DM "
                   "avatar jumps to one object; 'target' "
                   "is the integer object id. Queued on "
                   "the live DM session; no reply frame, "
                   "verify by dm_perception filling with "
                   "the target area.",
    "inputSchema": {
        "type": "object",
        "properties": {"target": {"type": "integer"}},
        "required": ["target"],
    },
    "handler": tool_dm_goto,
    },
    {
    "name": "dm_select",
    "description": "DM Select object (wire message "
                   "31/0x28, COMMANDS.md §2a): chooser "
                   "selection before a targeted verb "
                   "(heal/kill/goto). 'target' is the "
                   "integer object id. No reply frame.",
    "inputSchema": {
        "type": "object",
        "properties": {"target": {"type": "integer"}},
        "required": ["target"],
    },
    "handler": tool_dm_select,
    },
    {
        "name": "dm_perception",
        "description": "What the DM session can currently "
                       "perceive: the in-world roster (names, "
                       "classes, object ids - no positions), "
                       "the live object stream ((5, 1) "
                       "game-object updates, elicited by "
                       "(3, 2) ModuleLoaded: other creatures' "
                       "positions as they change, with "
                       "movement targets, plus the area's "
                       "object ids), positions of speakers "
                       "heard (full-form chat carries the "
                       "speaker's true position), server text "
                       "messages (18, 0x0b), and the stream "
                       "state. The cast probe's DM-side "
                       "witness: dm_chat carries chat only, "
                       "not combat - a cast line, if the "
                       "server sends one, can only show in "
                       "the server texts here. The tool "
                       "reports exactly what the DM session "
                       "heard; it does not claim combat text "
                       "rides the (18, 0x0b) channel.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_dm_perception,
    },
    {
        "name": "player_connect",
        "description": "Connect a player session to a NWN:EE "
                       "server and log in as a player (BNCS class "
                       "byte 0x10, two-challenge BNVS; PLAYER.md), "
                       "replay the settings flood, receive the "
                       "vault character list, and select a "
                       "character + request world entry when one "
                       "is available. The player password may be "
                       "empty: pass 'password_file' or set "
                       "NWN_PLAYER_PASS_FILE only when the server "
                       "has one. 'character' names the vault "
                       "character resref to enter with (default: "
                       "the first in the list). The session is "
                       "kept even if world entry is not reached; "
                       "the reply reports the phase honestly. "
                       "Placement: with 'world_db' (or "
                       "NWN_PLAYER_WORLD_DB) naming the module "
                       "world DB, the connect ensures the "
                       "module has a location record for the "
                       "character (seeding the module entry "
                       "point - 'entry_area'/'entry_x'/'entry_y' "
                       "- when none exists) so the module "
                       "restore places the seat on entry; "
                       "'bridge_tag' (or NWN_PLAYER_BRIDGE_TAG) "
                       "names the Tag the seat's fixture .bic "
                       "carries, enabling bridge movement in "
                       "player_move.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
                "password_file": _STR, "cdkey_ini": _STR,
                "flood_file": _STR, "character": _STR,
                "events_file": _STR, "seat_name": _STR,
                "own_names": _STR, "mention_names": _STR,
                "always_channels": _STR,
                "mention": {"type": "boolean"},
                "world_db": _STR, "bridge_tag": _STR,
                "entry_area": _STR,
                "entry_x": {"type": "number"},
                "entry_y": {"type": "number"},
                "in_world_timeout": {"type": "number"},
            },
        },
        "handler": tool_player_connect,
    },
    {
        "name": "player_create",
        "description": "Create a character on the server "
                       "by uploading a .bic file (wire "
                       "(02, 0x13)): there is no chargen "
                       "protocol - the client builds the "
                       "character locally and uploads the "
                       "finished file, and the server's "
                       "ValidateCharacter (ELC) is the "
                       "judge. Runs on a throwaway session "
                       "(the standing player seat is not "
                       "touched): login, upload, entry on "
                       "the uploaded character, then a "
                       "clean disconnect so the server "
                       "saves it into the account's vault. "
                       "Connection arguments mirror "
                       "player_connect's; 'bic_file' is a "
                       "path on the driver host.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
                "password_file": _STR, "cdkey_ini": _STR,
                "flood_file": _STR, "bic_file": _STR,
                "in_world_timeout": {"type": "number"},
            },
            "required": ["bic_file"],
        },
        "handler": tool_player_create,
    },
    {
        "name": "player_disconnect",
        "description": "Disconnect the player session. The "
                       "server reaps the vanished session after "
                       "~75-95 s.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_player_disconnect,
    },
    {
        "name": "player_status",
        "description": "Report the player session state and "
                       "phase (lobby / character-list / "
                       "entry-requested / in-world), the vault "
                       "character list, the selected character, "
                       "uptime, and frame counters.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_player_status,
    },
    {
        "name": "player_say",
        "description": "Send a player talk chat message (wire "
                       "message 9/1). Requires the player session "
                       "to be in-world. Delivery status "
                       "(2026-12-03): talk dies pre-handler for "
                       "an UNPLACED seat, but a placed seat's "
                       "talk is delivered and logged by the "
                       "server (CHAT [ch 1]) - placement is "
                       "the difference (PLAYER.md, Placement "
                       "+ Chat). player_chat reads what this "
                       "session has heard.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_player_say,
    },
    {
        "name": "player_chat",
        "description": "Read the chat the player session has "
                       "heard: the incoming chat parser's "
                       "record of server-delivered chat "
                       "messages (major 9 receive) - channel, "
                       "speaker (name form when the message "
                       "carries one, else the object id), "
                       "text, and age, oldest first. This is "
                       "the receiving half of chat and the "
                       "delivery witness for other seats' "
                       "sends. 'limit' caps the messages "
                       "returned (default 20, ring holds "
                       "200); 'since_seq' returns only "
                       "messages heard after that seq (each "
                       "entry shows its seq) for polling; "
                       "'raw' adds each message's raw hex. "
                       "Recorded chat stays readable after "
                       "a disconnect.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
                "since_seq": {"type": "integer"},
                "raw": {"type": "boolean"},
            },
        },
        "handler": tool_player_chat,
    },
    {
        "name": "player_shout",
        "description": "Send a player shout (wire message "
                       "9/2). Requires the player session "
                       "in-world. Live-verified 2026-12-03: "
                       "delivered to protocol seats and GUI "
                       "clients, and echoed back to this seat "
                       "with the seat's own position in the "
                       "tail.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_player_shout,
    },
    {
        "name": "player_tell",
        "description": "Send a player tell (wire message "
                       "9/4) to the connection holding the "
                       "given server player id - the 0-based "
                       "slot the engine log prints one "
                       "higher ('Joined as Player N' is "
                       "wire id N-1). Requires the player "
                       "session in-world. Live-verified "
                       "2026-12-03 on the spike (target "
                       "seat's census + the server's CHAT "
                       "[ch 4] log line). By-name tells are "
                       "not supported: the server's "
                       "first-name resolver matched none of "
                       "the name forms offered (PLAYER.md, "
                       "Chat).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "player_id": {"type": "integer"},
                "text": _STR,
            },
            "required": ["player_id", "text"],
        },
        "handler": tool_player_tell,
    },
    {
        "name": "player_level_up",
        "description": "Level the player session's "
                       "in-world character up (wire major "
                       "0x1D): sends the Begin request "
                       "(1D, 04), then the submission "
                       "(1D, 00) with the caller's choices, "
                       "and reports the server's verdict - "
                       "(1D, 01) Confirmation or (1D, 02) "
                       "Deny. Field rules (PLAYER.md, "
                       "Level-up): 'ability_gain' is an "
                       "ability index, sent only when an "
                       "increase is due (null omits the "
                       "byte - the server reads it only "
                       "then); 'skill_changes' maps skill "
                       "2DA rows 0-31 to signed rank "
                       "changes; 'feats' is a list of feat "
                       "ids; 'spells_added'/'spells_removed' "
                       "map spell levels 0-9 to id lists; "
                       "'domains' is [d1, d2] for classes "
                       "that pick domains, else null; "
                       "'school' likewise. The server "
                       "validates everything (ELC): an "
                       "illegal submission is denied, not "
                       "corrected. No-verdict is not "
                       "failure (#19): proven level-ups "
                       "applied with no Confirmation on "
                       "the wire; applied state is never "
                       "read by this call - the persisted "
                       ".bic LvlStatList is ground truth, "
                       "check it before resubmitting.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "class_id": {"type": "integer"},
                "hit_die": {"type": "integer"},
                "ability_gain": {"type": ["integer", "null"]},
                "skill_changes": {"type": "object"},
                "skill_points_remaining": {"type": "integer"},
                "feats": {"type": "array",
                          "items": {"type": "integer"}},
                "spells_added": {"type": "object"},
                "spells_removed": {"type": "object"},
                "familiar_type": {"type": "integer"},
                "familiar_name": _STR,
                "companion_type": {"type": "integer"},
                "companion_name": _STR,
                "domains": {"type": ["array", "null"],
                            "items": {"type": "integer"}},
                "school": {"type": ["integer", "null"]},
                "timeout": {"type": "number"},
            },
            "required": ["class_id", "hit_die"],
        },
        "handler": tool_player_level_up,
    },
    {
        "name": "player_perception",
        "description": "What the player session can "
                       "currently perceive: the in-world "
                       "roster (names, classes, object ids - "
                       "no positions), the live object stream "
                       "((5, 1) game-object updates, elicited "
                       "by (3, 2) ModuleLoaded: other "
                       "creatures' positions as they change, "
                       "with movement targets, plus the "
                       "area's object ids), positions of "
                       "speakers heard (full-form chat "
                       "carries the speaker's true "
                       "position), server text messages, and "
                       "the stream state. Own "
                       "position is not streamed; it appears "
                       "in the heard positions after the seat "
                       "shouts (the echo). When a world DB "
                       "is configured and the static area "
                       "directory (data/area_directory.json) "
                       "is present, it also appends the "
                       "authored contents of the seat's "
                       "current area - clearly labeled "
                       "STATIC, distinct from the live "
                       "stream.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_player_perception,
    },
    {
        "name": "player_move",
        "description": "Move the player session's character "
                       "to a destination (destinations not "
                       "steering; the server pathfinds). With "
                       "a world DB + bridge tag configured "
                       "(player_connect), the move runs "
                       "through the module bridge and is "
                       "verified against the module's own "
                       "location record (arrived / refused / "
                       "stuck / timeout over ~150 s - the "
                       "record updates on the module's ~60 s "
                       "save cadence). Without that "
                       "configuration it sends the wire "
                       "WalkTo (6/1) and watches shout echoes "
                       "- but the walk verbs are accepted "
                       "and never answered for a protocol "
                       "seat, placed or not (PLAYER.md, "
                       "Movement), so expect 'stuck' there.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
                "timeout": {"type": "number"},
            },
            "required": ["x", "y"],
        },
        "handler": tool_player_move,
    },
    {
        "name": "player_attack",
        "description": "Attack an in-world object on the "
                       "player session (wire message 6/02, "
                       "Attack): OBJECTID only, the same "
                       "family shape as examine/dialog. "
                       "Requires the player session "
                       "in-world. 'object_id' is the "
                       "target's game object id (from "
                       "player_perception's object stream "
                       "or the roster; a spawn the seat "
                       "never streamed needs its oid from "
                       "a DM-side inspect first - the R6 "
                       "oak gibberlings). Desk-pinned "
                       "from the dispatcher decode + "
                       "registry (INTERACT.md pass 28), "
                       "NOT live-proven yet: the tool "
                       "watches briefly for the queue "
                       "witness - a (5, 1) UpdateObject "
                       "record naming the target - and "
                       "reports it when seen; no witness "
                       "is not proof of failure. The "
                       "combat witness proper is (18, x) "
                       "combat-chat traffic + target HP / "
                       "server log on the first live send.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
        },
        "handler": tool_player_attack,
    },
    {
        "name": "player_unlock",
        "description": "Unlock a door/placeable (wire "
                       "6/0C UnlockObject): server queues "
                       "AddUnlockObjectAction - walk to "
                       "it, key/Open Lock per its lock "
                       "settings. 'object_id' from the "
                       "stream/roster/DM inspect. Watches "
                       "for the (5, 1) queue witness; no "
                       "witness is not proof of failure "
                       "(already-unlocked/non-lockable "
                       "queues nothing silently). Confirm "
                       "locked state via bridge inspect.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
        },
        "handler": tool_player_unlock,
    },
    {
        "name": "player_lock",
        "description": "Lock a door/placeable (wire 6/0E "
                       "LockObject), the unlock twin: "
                       "AddLockObjectAction, gated on "
                       "lockable + currently unlocked. "
                       "Same witness rules as "
                       "player_unlock.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
        },
        "handler": tool_player_lock,
    },
    {
        "name": "player_toggle_mode",
        "description": "Toggle an action mode (wire 6/0A "
                       "ToggleMode): 'mode' name or int - "
                       "detect 0, stealth 1, parry 2, "
                       "power_attack 3, "
                       "improved_power_attack 4, "
                       "counterspell 5 (needs object_id = "
                       "caster to counter), flurry 6, "
                       "rapid_shot 7, expertise 8, "
                       "improved_expertise 9, "
                       "defensive_cast 10, "
                       "dirty_fighting 11. Instant "
                       "server-side flip; toggle again to "
                       "turn off. No queue record; watches "
                       "for the acceptance witness (the "
                       "toggle target (5, 1) entry "
                       "refresh - own entry, or the "
                       "object_id entry for counterspell; "
                       "flat stream is the feat/skill-"
                       "gated refusal pattern). Optional "
                       "timeout seconds (default 6, max "
                       "60; 0 checks once without "
                       "waiting). "
                       "Acceptance is not mode-state or "
                       "effect proof.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "mode": {},
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["mode"],
        },
        "handler": tool_player_toggle_mode,
    },
    {
        "name": "player_use_skill",
        "description": "Use a skill (wire 6/07 UseSkill): "
                       "'skill' name or id - search 14, "
                       "taunt 18, pickpocket 13, "
                       "open_lock 9, disable_trap 2, "
                       "set_trap 15 (NOT the set-trap "
                       "verb: the OBJECT_INVALID form "
                       "failed live 2026-12-16, kit "
                       "unconsumed -- set traps by "
                       "player_inventory use_item on "
                       "the kit at a ground position), "
                       "hide 5, "
                       "move_silently 8, heal 4 (the "
                       "targeted heal-kit route: skill "
                       "heal on self/ally consumes a "
                       "healer kit from inventory; "
                       "use_item 6/09 discards its "
                       "target and cannot heal). "
                       "'object_id' "
                       "target (OBJECT_INVALID "
                       "2130706432 for ground skills), "
                       "x/y/z ground point, optional "
                       "subskill. Waits the full timeout "
                       "as the effect window (#282): (5, 1) "
                       "queue witness plus target-entry "
                       "diff, feedback ids, and major-18 "
                       "traffic in the window; no witness "
                       "is not proof of failure.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "skill": {},
                "object_id": {"type": "integer"},
                "subskill": {"type": "integer"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
                "timeout": {"type": "number"},
            },
            "required": ["skill", "object_id"],
        },
        "handler": tool_player_use_skill,
    },
    {
        "name": "player_use_feat",
        "description": "Use a feat (wire 6/06 UseFeat): "
                       "'feat' name or id - knockdown "
                       "23, improved_knockdown 17, "
                       "disarm 9, improved_disarm 16 - "
                       "on 'object_id' creature target, "
                       "optional subfeat. Waits the full "
                       "timeout as the effect window "
                       "(#282): (5, 1) queue witness plus "
                       "target-entry diff, appeared oids, "
                       "feedback ids, and major-18 "
                       "traffic in the window. A feat the "
                       "creature lacks refuses silently.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "feat": {},
                "object_id": {"type": "integer"},
                "subfeat": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["feat", "object_id"],
        },
        "handler": tool_player_use_feat,
    },
    {
        "name": "player_trade",
        "description": "Player-to-player trade / barter "
                       "(wire major 35): action=start "
                       "with 'object_id' = recipient "
                       "creature oid (optional "
                       "'initiator_id' = own oid), "
                       "add/remove/move with "
                       "'object_id' = item oid and grid "
                       "x/y (3x10), lock ('locked'), "
                       "accept ('accepted'), close, "
                       "window. Start watches for the "
                       "(35/2) start reply or (35/11) "
                       "reject with its reason; lock/"
                       "accept/close watch their replies. "
                       "Both seats must lock then accept; "
                       "the witness is the item transfer "
                       "in both inventories. Desk-pinned "
                       "2026-12-15, live witness owed.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string"},
                "object_id": {"type": "integer"},
                "initiator_id": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "locked": {"type": "boolean"},
                "accepted": {"type": "boolean"},
                "open": {"type": "boolean"},
                "timeout": {"type": "number"},
            },
            "required": ["action"],
        },
        "handler": tool_player_trade,
    },
    {
        "name": "player_drive",
        "description": "Drive the player session's "
                       "character to (x, y) in the "
                       "current area via DriveControl "
                       "(wire 6/0x1D): queues action 51, "
                       "which the server executes itself "
                       "(SetPosition at walk/run rate) - "
                       "unlike wire WalkTo (player_move "
                       "wire=true), whose MoveToPoint "
                       "starves awaiting client "
                       "locomotion on a protocol seat. "
                       "The handler ClearAllActions on "
                       "pass, then queues action 51 - "
                       "so a drive-away is also the "
                       "flee composition (#279: no "
                       "distinct flee verb; QuickChat "
                       "voice_id 7 is a voice line). "
                       "The handler gate requires the "
                       "exact current area oid; by "
                       "default it resolves from the "
                       "latest (4, 1) ClientArea oid "
                       "masked (never a perception "
                       "area_object record, which is "
                       "not a wire oid) and refuses to "
                       "fire if none has been seen (a "
                       "wrong oid queues nothing, "
                       "silently). Pass 'area_oid' to "
                       "override. Live-proven form: "
                       "unit direction vector, 'word' "
                       "heading degrees x10, byte1 0 / "
                       "byte2 1 engages locomotion; "
                       "word/byte overrides are "
                       "discriminators only. Result "
                       "carries before/after action-"
                       "event and server-text witness "
                       "markers. Watches position "
                       "to arrived / stuck / timeout / "
                       "unverifiable like player_move. "
                       "Ported to main 2026-12-15 from "
                       "the deployed seat tree (#24), "
                       "where this wiring has been "
                       "running; handler pinned "
                       "2026-12-11 (INTERACT.md).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "area_oid": {"type": "integer"},
                "word": {"type": "integer"},
                "byte1": {"type": "integer"},
                "byte2": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["x", "y"],
        },
        "handler": tool_player_drive,
    },
    {
        "name": "player_drive_abort",
        "description": "Abort a DriveControl drive on "
                       "the player session (wire "
                       "6/0x21): removes the queued "
                       "action-51 Drive node. No reply "
                       "frame; witness is position "
                       "stopping.",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
        "handler": tool_player_drive_abort,
    },
    {
    "name": "player_follow_drive",
    "description": "Follow a perceived creature by "
                   "driving at its latest (5,1) "
                   "object-stream position in "
                   "DriveControl slices until within "
                   "'stop_radius' (default 2 m), the "
                   "target position goes stale, a "
                   "slice gets stuck, or 'timeout' "
                   "(default 120 s). There is no "
                   "server follow verb (associate-"
                   "command gate refuses non-"
                   "associates, desk pin 2026-12-11); "
                   "this is the client-side loop over "
                   "player_drive. 'object_id' is the "
                   "roster/object-stream id; "
                   "'area_oid' as in player_drive "
                   "(deployed seats resolve it from "
                   "the (4,1) header when omitted).",
    "inputSchema": {
        "type": "object",
        "properties": {
            "object_id": {"type": "integer"},
            "area_oid": {"type": "integer"},
            "timeout": {"type": "number"},
            "stop_radius": {"type": "number"},
        },
        "required": ["object_id"],
    },
    "handler": tool_player_follow_drive,
    },
    {
        "name": "player_use",
        "description": "Use an in-world object on the "
                       "player session (wire message 6/0B, "
                       "UseObject): the server queues "
                       "AddUseObjectAction - the creature "
                       "walks to the object and fires its "
                       "used/open behaviour (conversations, "
                       "placeable OnUsed, door open), the "
                       "same machinery a GUI click drives. "
                       "Requires the player session "
                       "in-world. 'object_id' is the "
                       "target's game object id (from "
                       "player_perception's object stream "
                       "or the roster). 'form' selects the "
                       "bit byte: left_click (0xa8, the "
                       "plain GUI click, default), radial "
                       "(0xa0), close_inventory (0xb0); "
                       "'bit_byte' may name the same three "
                       "fragment-byte values directly. "
                       "Every other byte is refused by "
                       "construction - the pre-fragment "
                       "forms read both-BOOLs-false or "
                       "bail on underflow (#11). The tool "
                       "watches briefly for the queue "
                       "witness - the (5, 1) UpdateObject "
                       "mask-0x42 record naming the target "
                       "- and reports it when seen; no "
                       "witness is not proof of failure "
                       "(acceptance is server-side). "
                       "Execution-proven in-range on "
                       "creature + placeable targets "
                       "(INTERACT.md pass 9); far Use is "
                       "blocked on client locomotion (the "
                       "native-walk gap). For reading an "
                       "object's panel without acting on "
                       "it, use player_examine.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "form": _STR,
                "bit_byte": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
        },
        "handler": tool_player_use,
    },
    {
        "name": "player_container",
        "description": "Open/close/page a container GUI "
                       "on the player session (wire "
                       "25/1 open-close by object_id, "
                       "25/2 next page, 25/3 previous; "
                       "census #41 loot lane, "
                       "desk-pinned, not yet "
                       "live-verified). 'action' is "
                       "open (default) / close / next / "
                       "previous; object_id is open-only "
                       "(close/next/previous refuse it). "
                       "Open watches for the "
                       "(25, 1) status reply naming the "
                       "object; contents are NOT in "
                       "that reply - they ride the "
                       "undecoded repository update in "
                       "the (5, 1) stream, so this "
                       "surfaces container state, not "
                       "items. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "action": _STR,
                "timeout": {"type": "number"},
            },
            "additionalProperties": False,
        },
        "handler": tool_player_container,
    },
    {
        "name": "player_examine",
        "description": "Examine an in-world object on the "
                       "player session (wire message "
                       "6/05): the server answers with an "
                       "ExamineGui panel (major 0x1B, "
                       "per-type minor - creature / "
                       "placeable / door / item / trap). "
                       "No action is queued and the "
                       "creature does not walk. "
                       "'object_id' is the target's game "
                       "object id (from "
                       "player_perception's object stream "
                       "or the roster). Creature replies "
                       "return the parsed panel - name, "
                       "description, portrait resref "
                       "(INTERACT.md pass 13); other kinds "
                       "return their panel text and raw "
                       "body. Live-proven: non-self "
                       "examine 3/3 with frames confirmed "
                       "at the socket, 2026-12-07 "
                       "(INTERACT.md pass 14). Requires "
                       "the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
            "additionalProperties": False,
        },
        "handler": tool_player_examine,
    },
    {
        "name": "player_pickup",
        "description": "Take/loot an item on the player "
                       "session (wire 12/5: item_id, "
                       "container_id, grid x/y; census "
                       "#41, desk-pinned, not yet "
                       "live-verified). Queues "
                       "AddPickUpItemActions - the "
                       "creature walks to the item and "
                       "takes it into inventory grid "
                       "(x, y). GROUND items only: "
                       "container_id must be omitted or "
                       "OBJECT_INVALID; contained loot "
                       "refuses pre-send (it would fail "
                       "silently) - container take is "
                       "player_inventory repository_move "
                       "to OBJECT_INVALID. "
                       "Watches for the (12, 5) reply "
                       "naming the item; confirm the "
                       "take in the inventory/.bic. "
                       "Requires the player session "
                       "in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer"},
                "container_id": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["item_id"],
            "additionalProperties": False,
        },
        "handler": tool_player_pickup,
    },
    {
        "name": "player_store",
        "description": "Buy/sell/close/identify at the "
                       "store open for the player "
                       "session (wire 7/1 buy item_id "
                       "+ grid x/y + target_id, 7/2 "
                       "sell item_id, 7/6 close, 7/7 "
                       "identify item_id, 7/4|7/5 "
                       "panel minor+value; census "
                       "#40, desk-pinned, not yet "
                       "live-verified). There is NO "
                       "client open verb - the store "
                       "must already be open "
                       "server-side via script/dialog, "
                       "which sends the (7, 4) panel. "
                       "Buy/sell watch for the (7, 3) "
                       "confirm (item + store gold, "
                       "no success flag - witness "
                       "gold/inventory). Identify "
                       "watches the full window and "
                       "brackets feedback/replies/"
                       "repository presence; traffic "
                       "is not a success witness "
                       "(#105). action is REQUIRED (no "
                       "default buy); irrelevant args "
                       "for the action refuse. Requires "
                       "the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": _STR,
                "item_id": {"type": "integer"},
                "target_id": {"type": "integer"},
                "x": {"type": "integer"},
                "y": {"type": "integer"},
                "minor": {"type": "integer"},
                "value": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "handler": tool_player_store,
    },
    {
        "name": "player_inventory",
        "description": "Inventory verbs on the player "
                       "session (census #42, desk-pinned, "
                       "not yet live-verified): 'action' "
                       "equip (12/1 item_id+slot, "
                       "creature_id default self) / "
                       "drop (12/3 item_id, x/y/z default "
                       "own perceived position, never "
                       "origin) / "
                       "unequip (12/7 item_id+grid x/y) / "
                       "repository_move (12/9 item_id+"
                       "repository_id+grid x/y) / "
                       "learn_scroll (12/13) - these "
                       "watch for the mirrored reply or "
                       "cancel naming the item; toggle "
                       "(12/11 item_id, optional swap_id) "
                       "equip/unequip toggle; itemuse "
                       "(12/12 RunScript itemuse); "
                       "use_item (6/9 item_id+"
                       "property_index, optional "
                       "subproperty; position [x,y,z] "
                       "own feet - defaults to own "
                       "perceived position and is "
                       "REQUIRED when none is perceived, "
                       "omitting it queued the cast "
                       "behind a walk to (0,0,0); "
                       "target_id is PRESERVED by the "
                       "handler (correction 2026-12-15, "
                       "#42): a healer kit heals the "
                       "named target, feedback 55+56 + "
                       "kit unconsumed = target at full "
                       "HP; targetless own-feet use "
                       "executed a Cure Light potion "
                       "(stack -1 per fire, live "
                       "2026-12-11) but HP stayed flat - "
                       "no self-heal from targetless "
                       "use, pass own oid as target_id); "
                       "gui_open/gui_close (13/1 owner_id) "
                       "/ gui_panel (13/2 panel); "
                       "read lists own inventory + "
                       "equipped slots from the decoded "
                       "(5, 1) repository stream (R/I "
                       "tags, diff-streamed; "
                       "refresh=true sends gui_close "
                       "-> gui_open to force a full "
                       "re-send and waits timeout for "
                       "it; no item_id needed). action "
                       "is REQUIRED (no default equip); "
                       "irrelevant args for the action "
                       "refuse. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": _STR,
                "item_id": {"type": "integer"},
                "creature_id": {"type": "integer"},
                "repository_id": {"type": "integer"},
                "swap_id": {"type": "integer"},
                "owner_id": {"type": "integer"},
                "target_id": {"type": "integer"},
                "slot": {"type": "integer"},
                "panel": {"type": "integer"},
                "property_index": {"type": "integer"},
                "subproperty": {"type": "integer"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
                "position": {"type": "array",
                             "items": {"type": "number"}},
                "flag": {"type": "boolean"},
                "refresh": {"type": "boolean"},
                "timeout": {"type": "number"},
            },
            "required": ["action"],
            "additionalProperties": False,
        },
        "handler": tool_player_inventory,
    },
    {
        "name": "player_dialog",
        "description": "Start a conversation with a "
                       "creature on the player session "
                       "(wire message 6/08, OBJECTID "
                       "only). Dialog is the creature-"
                       "talk verb: player_use on a "
                       "creature completes silently "
                       "server-side and never opens its "
                       "conversation (INTERACT.md pass "
                       "15; Celie probe 2026-12-08). "
                       "'object_id' is the target's game "
                       "object id. Live-proven "
                       "2026-12-08 (Celie opened 0.06 s "
                       "after the send). The tool "
                       "watches for the (20,1) entry + "
                       "(20,2) replies and returns the "
                       "raw frames. Choose a reply "
                       "with player_dialog_reply. "
                       "Requires the player session "
                       "in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id"],
        },
        "handler": tool_player_dialog,
    },
    {
        "name": "player_dialog_reply",
        "description": "Select a reply in an open "
                       "conversation on the player "
                       "session (wire message 20/03: "
                       "object id + reply-index DWORD "
                       "+ flag byte + entry-index "
                       "DWORD + trailing zero; the "
                       "trailing byte is load-bearing). "
                       "'reply_index' is the reply's "
                       "index in the entry's FULL "
                       "RepliesList - the (20,2) "
                       "frame's per-reply x, its own "
                       "slot index (pinned "
                       "2026-12-08) - NOT its visible "
                       "position: visible positions "
                       "land one slot early wherever "
                       "a gated reply precedes "
                       "(INTERACT.md passes 17-18; "
                       "Celie legs R2-R7 driven live "
                       "2026-12-08). 'entry_index' is "
                       "the entry the reply belongs "
                       "to. The tool watches for the "
                       "next (20,1) + (20,2) pair, or "
                       "the (9,12) reply-accepted echo "
                       "alone when an exit reply "
                       "closes the conversation, and "
                       "returns the raw "
                       "frames. Requires the player "
                       "session in-world with a "
                       "conversation open.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "object_id": {"type": "integer"},
                "reply_index": {"type": "integer"},
                "entry_index": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["object_id", "reply_index",
                         "entry_index"],
        },
        "handler": tool_player_dialog_reply,
    },
    {
        "name": "player_rest",
        "description": "Rest the player session's "
                       "in-world character (wire message "
                       "6/0D, empty body). Live-proven "
                       "2026-12-06 on the spike: the "
                       "server answered \"You have begun "
                       "to rest\"; the tool watches "
                       "briefly for that server text and "
                       "reports it when seen. Rest is a "
                       "timed process - completion (HP / "
                       "spell uses restored) lands "
                       "seconds later and is witnessed "
                       "in the saved .bic after logout, "
                       "not on the wire. Requires the "
                       "player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number"},
            },
        },
        "handler": tool_player_rest,
    },
    {
    "name": "player_door_state",
    "description": "Drive a door's state directly "
                   "from the player session (wire "
                   "message 6/03, ChangeDoorState: "
                   "OBJECTID + WORD animation "
                   "selector, queued server-side "
                   "as AddOpenDoorAction (WORD 21) or AddCloseDoorAction (pinned WORDs 0/1/2/3/204/205/206 only; any other WORD refuses pre-send, #367); issue "
                   "#12). 'object_id' is the "
                   "door's game object id; "
                   "'animation' is the pinned WORD "
                   "selector (open/close enum "
                   "probe-settled, INTERACT.md). "
                   "player_use on an already-open "
                   "door walks to it but does not "
                   "close it (live 2026-12-11), so "
                   "closing rides this verb. No "
                   "reply frame; witness door "
                   "state via bridge inspect "
                   "open:/locked:. Requires the "
                   "player session in-world.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "object_id": {"type": "integer"},
            "animation": {"type": "integer"},
        },
        "required": ["object_id", "animation"],
    },
    "handler": tool_player_door_state,
    },
    {
    "name": "player_area_loaded_reanswer",
    "description": "Send one manual (4, 3) "
                   "AreaLoaded answer from the "
                   "player session and watch the "
                   "(54, 2) tick stream. Entry-"
                   "limbo discriminator/recovery "
                   "(2026-12-12): the automatic "
                   "entry answer plus its 18 "
                   "retries end ~load+104 s, after "
                   "which a seat whose transition "
                   "never committed (ticks 0, "
                   "prc_onenter repeating) never "
                   "answers again. Ticks starting "
                   "after this fire = the server "
                   "accepted a late (4, 3); ticks "
                   "staying 0 = it needs a fresh "
                   "(4, 1) or the onenter repeat "
                   "resets the transition. "
                   "Optional 'timeout' seconds to "
                   "watch (default 10). Requires "
                   "the player session in-world.",
    "inputSchema": {
        "type": "object",
        "properties": {
            "timeout": {"type": "number"},
        },
    },
    "handler": tool_player_area_loaded_reanswer,
    },
    {
        "name": "player_cast",
        "description": "Cast a memorized spell from the "
                       "player session's in-world character "
                       "(wire message 6/12, CastSpell). "
                       "'spell_id' is the spell's rules id "
                       "(Mage Armor is 102); "
                       "'multi_class' is the class-list "
                       "index (0 for a single-class "
                       "character); 'domain_level' and "
                       "'meta_type' default 0; 'flags' "
                       "selects the target form (0 = "
                       "self-cast, the start point; 0x1 = "
                       "target object id in 'target'; 0x2 "
                       "= ground position in 'position'; "
                       "0x4 = spontaneous). The builder "
                       "and the session method are "
                       "spec-pinned against the Input "
                       "handler's read sequence "
                       "(CAST_REST_RESEARCH.md); settled "
                       "casts are live-proven (aq5-20 / "
                       "aq5-15 executed and spent the "
                       "slot). The session holds the cast "
                       "until 20 s after in-world entry "
                       "(bisected threshold (12, 15] s) "
                       "and reports the wait - cast-only, "
                       "use / rest / memorize do not wait. "
                       "Refusals are silent or feedback "
                       "messages - there is no deny frame, "
                       "so the tool watches briefly for "
                       "any new server text and reports "
                       "it; no text is not proof of "
                       "failure. The cast is witnessed in "
                       "the saved .bic after logout (the "
                       "memorized entry leaving the list), "
                       "not on the wire. Requires the "
                       "player session in-world. This is "
                       "the spell-cast verb: player_use "
                       "is the UseObject verb and cannot "
                       "cast.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spell_id": {"type": "integer"},
                "multi_class": {"type": "integer"},
                "domain_level": {"type": "integer"},
                "meta_type": {"type": "integer"},
                "flags": {"type": "integer"},
                "target": {"type": "integer"},
                "position": {"type": "array",
                             "items": {"type": "number"}},
                "spell_target_type": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["spell_id"],
        },
        "handler": tool_player_cast,
    },
    {
        "name": "player_cast_spell_like",
        "description": "Cast a TRUE spell-like ability "
                       "from the player session's "
                       "in-world character (wire message "
                       "6/23, CastSpellLikeAbility). "
                       "'spell_id' is the spell's rules "
                       "id; 'caster_level' defaults 1 (1..60); "
                       "'flags' selects the target form "
                       "(0x1 = target object id in "
                       "'target' - a self-cast needs "
                       "this with the seat's own oid; "
                       "0x2 = ground position in "
                       "'position'; neither = at-location "
                       "form at (0, 0, 0)). The spell "
                       "MUST be in the creature's "
                       "SpecAbilityList: the server "
                       "queues category 0xfe and "
                       "AddCastSpellActions refuses "
                       "pre-queue, silently, at "
                       "GetIsInSpellLikeAbilityList "
                       "otherwise. Item Cast Spell "
                       "properties are not spell-like "
                       "abilities - item casts and "
                       "potions ride player_inventory "
                       "use_item (6/9); memorized spells "
                       "ride player_cast (6/12). Same "
                       "20 s post-login settle as "
                       "player_cast. Refusals are silent "
                       "- no deny frame; witness the "
                       "effect server-side and the "
                       "SpecAbilityList ready flag in "
                       "the saved .bic after logout. "
                       "Requires the player session "
                       "in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spell_id": {"type": "integer"},
                "caster_level": {"type": "integer"},
                "flags": {"type": "integer"},
                "target": {"type": "integer"},
                "position": {"type": "array",
                             "items": {"type": "number"}},
                "timeout": {"type": "number"},
            },
            "required": ["spell_id"],
        },
        "handler": tool_player_cast_spell_like,
    },
    {
        "name": "player_memorize",
        "description": "Memorize a spell into a spellbook "
                       "slot from the player session's "
                       "in-world character (wire message "
                       "6/10, MemorizeSpell). 'spell_id' "
                       "is the spell's rules id (Mage "
                       "Armor is 102); 'spell_slot' is "
                       "the spellbook slot index (0-based "
                       "within the spell's level); "
                       "'multi_class' is the class-list "
                       "index (0 for a single-class "
                       "character); 'domain_level' and "
                       "'meta_type' default 0. The builder "
                       "and the session method are "
                       "spec-pinned against the Input "
                       "handler's read sequence "
                       "(CAST_REST_RESEARCH.md); the tool "
                       "itself is NOT yet live-proven. "
                       "Refusals are silent or feedback "
                       "messages - there is no deny frame, "
                       "so the tool watches briefly for "
                       "any new server text and reports "
                       "it; no text is not proof of "
                       "failure. The memorize is witnessed "
                       "in the saved .bic after logout "
                       "(the memorized entry appearing in "
                       "the list), not on the wire. "
                       "Requires the player session "
                       "in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spell_id": {"type": "integer"},
                "spell_slot": {"type": "integer"},
                "multi_class": {"type": "integer"},
                "domain_level": {"type": "integer"},
                "meta_type": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["spell_id", "spell_slot"],
        },
        "handler": tool_player_memorize,
    },
    {
        "name": "player_resolve_tag",
        "description": "Resolve an object Tag to its "
                       "LIVE object id - the oid the "
                       "target verbs (player_attack, "
                       "player_use, cast targets, "
                       "dialog) take. Queues a bridge "
                       "inspect row (module consumer: "
                       "PCs by tag iteration first, then "
                       "GetObjectByTag(tag, nth)) and "
                       "polls it up to 'wait_s' seconds "
                       "(default 45, consumer heartbeat "
                       "~6 s), then reports the oid, "
                       "object type, and live location. "
                       "'nth' picks the nth match for "
                       "tags shared by many authored "
                       "instances. Always also reports "
                       "the static area directory's "
                       "authored instances of the tag "
                       "(205 areas; authored state, NOT "
                       "live, carries no oid) so a "
                       "refusal still says where the "
                       "module put the tag. Bridge DB "
                       "from 'bridge_db', the player "
                       "seat's world_db, or NWN_BRIDGE_DB; "
                       "with none configured only the "
                       "static section answers.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tag": _STR,
                "nth": {"type": "integer", "minimum": 0,
                        "maximum": 999999999},
                "wait_s": {"type": "number"},
                "bridge_db": _STR,
            },
            "required": ["tag"],
        },
        "handler": tool_player_resolve_tag,
    },
    {
        "name": "player_invite",
        "description": "Invite an in-world character to the "
                       "player session's party (wire message "
                       "14/9 carrying the invitee's game object "
                       "id; object ids come from the roster). "
                       "The character joins when it accepts. "
                       "The accept window is 30 seconds from "
                       "the invite (server prunes offers older "
                       "than 30,000 ms; pinned 2026-12-11) - "
                       "pre-arm the accept before inviting. "
                       "Requires the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_invite,
    },
    {
        "name": "player_accept",
        "description": "Accept a party invitation on the "
                       "player session (wire message 14/11 "
                       "carrying the inviter's game object id). "
                       "Must land within 30 seconds of the "
                       "invite or the server has pruned the "
                       "offer and the accept silently does "
                       "nothing (pinned 2026-12-11). "
                       "Requires the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_accept,
    },
    {
        "name": "player_party_list",
        "description": "Request the party list on the "
                       "player session (wire message 14/2; "
                       "the server answers with the party "
                       "list, recorded in party_snapshot). "
                       "Waits up to 'timeout' seconds "
                       "(default 4) for the reply. WARNING: "
                       "the short-form reply is NOT a party-"
                       "state witness - its last byte varies "
                       "poll-to-poll with no state change "
                       "(61/63/73/7e/7a/7b in one 108 s loop, "
                       "2026-12-11), so never read it as "
                       "formed/not-formed. Witnesses are the "
                       "long form, player_party_say cross-"
                       "delivery, and the partyinspect "
                       "server read. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"timeout": {"type": "number"}},
        },
        "handler": tool_player_party_list,
    },
    {
        "name": "player_party_leave",
        "description": "Leave the party on the player "
                       "session (wire message 14/7 "
                       "AttemptRemove on your OWN object "
                       "id, from the roster). Desk-pinned, "
                       "not yet live-fired. Requires the "
                       "player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_party_leave,
    },
    {
        "name": "player_party_kick",
        "description": "Kick a member from the party on "
                       "the player session (wire message "
                       "14/7 AttemptRemove on the member's "
                       "object id; leader rules are the "
                       "server's). Desk-pinned, not yet "
                       "live-fired. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_party_kick,
    },
    {
        "name": "player_party_say",
        "description": "Send a party-channel chat message "
                       "on the player session (wire "
                       "message 9/6). Only party members "
                       "receive it, cross-area included - "
                       "a member hearing it witnesses "
                       "the formed party. player_say is "
                       "talk-only (9/1, channel argument "
                       "ignored, /p not parsed); this is "
                       "the party send verb. Requires "
                       "the player session in-world and "
                       "in a party.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_player_party_say,
    },
    {
        "name": "player_quickchat",
        "description": "Send a QuickChat voice line on "
                       "the player session (wire "
                       "message 22/0). Give voice_id "
                       "(int 0..48) or a menu name "
                       "(hello, yes, no, laugh, cheer, "
                       "thanks, goodbye, bored, rest, "
                       "stop, follow, group, flee, "
                       "attack, help, healme, hold, "
                       "guardme). Live-verified "
                       "2026-12-16 for voice_id 34 and 7 "
                       "(#129 Leg B observer bark); "
                       "other ids are table candidates. "
                       "No sit claim (#278). Requires "
                       "the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "voice_id": {"type": "integer"},
                "name": _STR,
            },
        },
        "handler": tool_player_quickchat,
    },
    {
        "name": "player_follow",
        "description": "Follow a character on the player "
                       "session (wire message 6/27 "
                       "FollowMe carrying the target's "
                       "object id). Desk-pinned, not yet "
                       "live-verified. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_follow,
    },
    {
        "name": "player_unmemorize",
        "description": "Clear a memorized spellbook slot "
                       "on the player session (wire "
                       "message 6/17; spell_level + "
                       "spell_slot, multi_class defaults "
                       "0). Witness the saved .bic after "
                       "logout. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spell_level": {"type": "integer"},
                "spell_slot": {"type": "integer"},
                "multi_class": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["spell_level", "spell_slot"],
        },
        "handler": tool_player_unmemorize,
    },
    {
        "name": "player_respawn",
        "description": "Respawn a dead player session "
                       "(wire message 37/1 DeathRespawn, "
                       "empty body; live-proven "
                       "2026-12-10 through HABD). Witness "
                       "is server-side; no seat-side "
                       "confirmation streams.",
        "inputSchema": {"type": "object", "properties": {}},
        "handler": tool_player_respawn,
    },
    {
    "name": "player_party_transfer",
    "description": "Transfer party leadership (wire 14/8) to party member object_id. Sender must be leader.",
    "inputSchema": {"type": "object", "properties": {"object_id": {"type": "integer"}}, "required": ["object_id"]},
    "handler": tool_player_party_transfer,
    },
]

_TOOL_MAP = {t["name"]: t for t in TOOLS}

# Handler-read argument aliases that are not in the
# advertised schema: player_resolve_tag accepts
# target_tag as a synonym for tag (the bridge verbs
# all spell it target_tag). Everything else a
# handler reads is a schema property (audited
# 2026-12-16), so dispatch can refuse unknown keys.
_ARG_ALIASES = {"player_resolve_tag": {"target_tag"}}

# The session and bridge context are singletons; serialize all
# request handling so concurrent HTTP requests cannot interleave
# tool calls against them.
_HANDLE_LOCK = threading.Lock()
import contextlib as _contextlib
_NULL_LOCK = _contextlib.nullcontext()

# Cap on an HTTP request body, matching seat_feed's /call cap
# (tools/seat_feed.py MAX_CALL_BODY_BYTES). A JSON-RPC request
# is one method plus arguments - a few KB at the outside; the
# cap exists so a declared length cannot park a handler thread
# (and buffer) on a body no legal request needs (#107).
MAX_HTTP_BODY_BYTES = 1024 * 1024

# Same cap for one stdio request line. The stdio loop
# iterated sys.stdin unbounded, so a peer streaming
# bytes without a newline grew the line buffer without
# limit and parked the server -- the one JSON-RPC
# ingress the HTTP (#178), seat_feed (#177), and
# dm_remote socket (#180) caps did not cover (#107).
MAX_STDIO_LINE_BYTES = 1024 * 1024

# Response bound mirroring the request caps (#351):
# generous (perception dumps are the large replies)
# but finite, so one result cannot stream unbounded.
MAX_RESPONSE_BYTES = 8 * 1024 * 1024

# Handler socket timeout + connection bound (#351):
# the body cap bounds bytes, not time; a slow-drip
# body parked a thread forever and threads piled
# unbounded behind the one dispatch lock.
HTTP_SOCKET_TIMEOUT = 30
MAX_HTTP_CONNECTIONS = 32


def _no_dup_object(pairs):
    # Duplicate JSON keys: plain json.loads keeps the
    # LAST value silently, so one request carried two
    # meanings - {"method": "ping", "method":
    # "tools/call", ...} or a params name spelled
    # twice, benign first and destructive second
    # (an escaped spelling, "\u0074ool", hides the
    # repeat from a text scan but decodes to the
    # same key). Anything upstream that read the
    # first value - a logger, an auditor, another
    # parser - saw a different request than the one
    # dispatched. Refuse as a parse error, the shape
    # malformed JSON already produces on both
    # transports (#107). Same key in sibling objects
    # is not a duplicate and parses as before.
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(
                f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _finite_json_float(text):
    # Non-finite JSON numbers: Python json.loads
    # accepts the non-standard constants NaN /
    # Infinity / -Infinity, and an overflowing
    # exponent (1e999) silently becomes inf. Neither
    # is legal JSON, and both poison downstream:
    # a NaN request id echoes back through
    # json.dumps as bare NaN, which a strict MCP
    # client cannot parse - the tool already ran
    # but its reply reads as lost, inviting a retry
    # of a destructive verb; in dm_remote a NaN
    # reply id never matches its response slot
    # (nan != nan), so the caller times out on a
    # call that executed; a NaN event field or
    # daemon reply re-dumps as invalid JSON for
    # every strict reader. Refuse at parse, as a
    # ValueError, landing in the parse-error shape
    # each site already produces (#107). The mirror
    # case underflows: 1e-999 silently becomes 0.0,
    # so a nonzero value reads back as exact zero
    # (a zero id, a zero argument) with no signal.
    # Refuse a nonzero mantissa that rounds to
    # zero; true zeros (0.0, -0.0, 0e-999) and
    # tiny-but-representable values (5e-324,
    # 1e-320) parse as before, as do finite floats
    # however large (1e308); per-verb validators
    # still bound them.
    out = float(text)
    if out != out or out in (float("inf"),
                             float("-inf")):
        raise ValueError(
            f"non-finite JSON number: {text!r}")
    if out == 0.0:
        mantissa = text.lower().split("e", 1)[0]
        if any(c in "123456789" for c in mantissa):
            raise ValueError(
                f"JSON number underflows to zero: "
                f"{text!r}")
    return out


def _refuse_json_constant(name):
    raise ValueError(
        f"non-finite JSON constant: {name!r}")


def _content_length(headers):
    # Content-Length framing: headers.get returns the
    # FIRST of duplicate headers, so a request
    # carrying two lengths was framed by whichever
    # came first here while any other reader of the
    # same bytes (a proxy, a logger, a second parser)
    # could frame it by the other - the classic
    # request-smuggling split, and the leftover bytes
    # then parse as the next request on a kept-alive
    # connection. int() also accepts spellings no
    # HTTP peer sends: "1_0", "+10", and non-ASCII
    # digits all parse as 10. Refuse
    # duplicates and anything but plain ASCII digits
    # as a ValueError, landing in the parse-error
    # shape the length cap already produces (#107).
    # A missing header stays 0 (the empty-body parse
    # error), leading zeros stay legal, and the cap
    # check at the call site is unchanged. Digit
    # count is bounded before int(): past the Python
    # 4300-digit conversion limit int() raised for
    # a legal length spelled with thousands of
    # leading zeros, and a huge length refused only
    # by that interpreter limit (gone if the limit
    # is raised, leaving a quadratic conversion).
    # Strip zeros, refuse >18 significant digits in
    # the same ValueError shape; every length the
    # 1 MiB cap could accept converts exactly.
    values = headers.get_all("Content-Length", [])
    if len(values) > 1:
        raise ValueError("duplicate content-length")
    if not values:
        return 0
    text = values[0].strip()
    if not text or not text.isascii() \
            or not text.isdigit():
        raise ValueError("content-length shape")
    digits = text.lstrip("0") or "0"
    if len(digits) > 18:
        raise ValueError("content-length shape")
    return int(digits)


def _declared_body(headers):
    # Unread-body keep-alive poisoning: routes that
    # never read a request body (GET, and seat_feed
    # early refusals) answered and kept the
    # connection, so a declared body was left in
    # the stream and parsed as the NEXT request -
    # on server.py the unauthenticated GET /health
    # was the entry, and the smuggled bytes ran as
    # a request the pooled connection never sent,
    # desyncing every later reply on it. The POST
    # refusal paths already close for exactly this
    # reason (#178/#189); the non-consuming routes
    # did not. Close whenever a body is declared:
    # any Transfer-Encoding header, or a
    # Content-Length that is not plain zero
    # (malformed and duplicate lengths count -
    # framing nobody here will consume). A bodyless
    # request keeps keep-alive exactly as before
    # (#107). Same helper in server.py/seat_feed.py.
    if headers.get_all("Transfer-Encoding", []):
        return True
    return any(v.strip().strip("0")
               for v in headers.get_all(
                   "Content-Length", []))


# ------------------------------------------------------------------ JSON-RPC


def _lone_surrogate(text):
    return any(0xD800 <= ord(c) <= 0xDFFF for c in text)


def _safe_echo(text):
    # Envelope echoes: _handle quoted client strings
    # back verbatim in four places (the initialize
    # protocolVersion, unknown tool, unknown
    # argument keys, method not found) - the same
    # lone-surrogate escape the id check below
    # refuses, still live on every other echo: the
    # response carried a surrogate escape no strict
    # UTF-8 / JSON reader can decode, so a strict
    # client failed the whole reply, not just the
    # field. Diagnostic echoes keep their text with
    # each unpaired surrogate replaced by U+FFFD;
    # valid Unicode, astral planes included (a JSON
    # surrogate pair decodes to one codepoint above
    # the range), echoes exactly as before (#107).
    if not _lone_surrogate(text):
        return text
    return "".join(
        "\ufffd" if 0xD800 <= ord(c) <= 0xDFFF else c
        for c in text)


def _valid_rpc_id(msg_id):
    # JSON-RPC id types: string, finite number, or
    # null. An unhashable id ([], {}) crashed
    # dm_remote Daemon._reader at responses.get(mid)
    # into its outer except - daemon dead, and
    # exiting while serving - and a bool id hashed
    # equal to response slot 1 (initialize), landing
    # in the wrong slot. On the server any id type
    # echoed back while tools/call executed under
    # an id no strict client can correlate. Bool is
    # not a JSON number; non-finite floats are
    # already refused at parse, refused here too
    # for direct callers. A lone-surrogate string
    # id (an unpaired JSON escape) echoed back as
    # a surrogate escape no strict UTF-8 reader can
    # decode, and crashed .encode() on the HTTP
    # transport; a surrogate PAIR decodes to one
    # codepoint above the range and stays legal.
    if msg_id is None:
        return True
    if isinstance(msg_id, str):
        return not _lone_surrogate(msg_id)
    return isinstance(msg_id, (int, float)) \
        and not isinstance(msg_id, bool) \
        and msg_id == msg_id \
        and msg_id not in (float("inf"),
                           float("-inf"))


def _handle(msg):
    """Returns a response dict, or None for notifications."""
    # Envelope validators (#107): the dispatch layer
    # assumed dict shapes the wire does not guarantee.
    # A valid-JSON non-object message ([], "x", 42)
    # crashed msg.get here AND in both transports'
    # recovery handlers (msg.get("id")), killing the
    # stdio server outright; params="x" crashed the
    # same way; an unhashable tool name ([]) crashed
    # the map lookup before the handler try; and
    # falsy non-dict arguments ([], False, 0, "")
    # coerced via `or {}` and EXECUTED the tool with
    # no args - the falsy-default trap (#166/#171)
    # one layer up, live for every no-arg/defaulting
    # verb (respawn, disconnect, inventory...).
    # Refuse malformed envelopes pre-dispatch; only
    # omission/None keeps the empty-params/args form.
    if not isinstance(msg, dict):
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600,
                          "message": "invalid request: "
                          "message must be an object"}}
    method = msg.get("method")
    msg_id = msg.get("id")
    if "id" not in msg:
        # Notification (presence-of-id is the test,
        # #351): no id member means NO response ever
        # and NO dispatch - a tools/call notification
        # previously EXECUTED the verb and answered
        # with id null, while explicit "id": null is
        # a request and keeps normal replies below.
        return None
    params = msg.get("params")
    if params is None:
        params = {}
    if not _valid_rpc_id(msg_id):
        if isinstance(method, str) and (
                method == "initialized"
                or method.startswith("notifications/")):
            # A notification gets no reply, not even
            # an error: a malformed id stapled to
            # one is dropped silently instead of
            # answering a peer that is not listening
            # for a response. Nothing dispatches.
            return None
        return {"jsonrpc": "2.0", "id": None,
                "error": {"code": -32600,
                          "message": "invalid request: "
                          "id must be a string, "
                          "number, or null"}}

    def result(value):
        return {"jsonrpc": "2.0", "id": msg_id, "result": value}

    def error(code, message):
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}

    if not isinstance(params, dict):
        return error(-32602, "invalid params: params "
                             "must be an object")
    if method == "initialize":
        version = params.get("protocolVersion")
        if not isinstance(version, str) or version not in KNOWN_PROTOCOL_VERSIONS:
            # Negotiate, do not echo (#351): any string
            # (unknown revision, control characters, a
            # 1 MiB blob, a surrogate escape) was
            # reflected as the agreed version. Unknown
            # answers with our own, per MCP. Repeat
            # initialize is idempotent and tools/call
            # is not gated on it: both transports are
            # shared/stateless across seats, so a
            # per-connection handshake gate would be
            # decorative in the other direction.
            version = PROTOCOL_VERSION
        return result({
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "nwn-dm-mcp",
                           "version": __version__},
        })
    if method in ("notifications/initialized", "initialized") \
            or (isinstance(method, str)
                and method.startswith("notifications/")):
        # Reached only WITH an id (no-id returned
        # above): a notification name stapled to a
        # request id is not a request method (#351).
        return error(-32601, "method not found: "
                             f"{_safe_echo(method)}")
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": [
            {k: t[k] for k in ("name", "description", "inputSchema")}
            for t in TOOLS]})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str):
            return error(-32602, "invalid params: tool "
                                 "name must be a string")
        tool = _TOOL_MAP.get(name)
        if tool is None:
            return error(-32602, "unknown tool: "
                                 f"{_safe_echo(name)}")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return error(-32602, "invalid params: "
                                 "arguments must be an "
                                 "object")
        # Unknown argument keys were silently ignored
        # and the defaults executed: a typoed
        # actionn="read" on player_inventory sent the
        # default equip, actionn="close" on
        # player_store sent the default buy, and a
        # dry_run flag on a no-arg verb (respawn,
        # disconnect) ran the verb anyway - the
        # falsy-default trap (#166/#171) spelled with
        # a typo instead of a falsy value. Refuse
        # keys outside the schema (plus the audited
        # aliases above) pre-dispatch.
        allowed = set(tool["inputSchema"].get(
            "properties", {}))
        allowed |= _ARG_ALIASES.get(name, set())
        unknown = sorted(set(arguments) - allowed)
        if unknown:
            return error(
                -32602,
                f"invalid params: unknown argument(s) "
                f"for {name}: "
                f"{', '.join(map(_safe_echo, unknown))} "
                f"(allowed: "
                f"{', '.join(sorted(allowed)) or '-'})")
        try:
            return result(tool["handler"](arguments))
        except ToolError as e:
            return result(_text(str(e), is_error=True))
        except Exception as e:  # never take the server down
            return result(_text(f"internal error: {type(e).__name__}"
                                f": {e}", is_error=True))
    if isinstance(method, str):
        return error(-32601, "method not found: "
                             f"{_safe_echo(method)}")
    # A non-string method repr-ed the whole client
    # value into the error (a dict carrying a
    # surrogate escape included); name the type.
    return error(-32601, "method not found: "
                         f"<{type(method).__name__}>")


# ------------------------------------------------------------------ HTTP


def run_http(bind: str, port: int) -> int:
    """Serve the same JSON-RPC surface over HTTP POST.

    Every request must carry the bearer token from NWN_MCP_TOKEN
    (Authorization: Bearer <token>, compared in constant time).
    No token configured, no service. GET /health is the only
    unauthenticated route and reveals nothing but liveness.
    """
    from http.server import BaseHTTPRequestHandler, \
        ThreadingHTTPServer

    token = os.environ.get("NWN_MCP_TOKEN") or ""
    if not token or not token.strip():
        # Whitespace-only passed the empty check and
        # minted a guessable bearer of spaces (#351).
        print("nwn-dm-mcp: NWN_MCP_TOKEN is not set; the HTTP "
              "transport requires a bearer token", file=sys.stderr)
        return 2
    token_bytes = token.encode()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        timeout = HTTP_SOCKET_TIMEOUT

        def log_message(self, fmt, *args):  # keep stderr clean
            print(f"nwn-dm-mcp http: {fmt % args}",
                  file=sys.stderr)

        def send_error(self, code, message=None,
                       explain=None):
            # Unimplemented methods (PUT, DELETE, ...)
            # land here via the stdlib 501 path, which
            # sends a Connection: close header but never
            # sets close_connection - so on HTTP/1.1 the
            # unread request body stayed in the stream
            # and parsed as the next request, the #191
            # poisoning one route over. Every send_error
            # reply is terminal for this connection
            # (#107).
            self.close_connection = True
            super().send_error(code, message, explain)

        def _authorized(self):
            values = self.headers.get_all(
                "Authorization", [])
            if len(values) != 1:
                # Duplicate Authorization framed by
                # first-only here while another reader
                # could read the other (#351); refuse
                # like duplicate Content-Length.
                return False
            scheme, _, presented = values[0].partition(" ")
            if scheme.lower() != "bearer" or not presented:
                return False
            return hmac.compare_digest(
                presented.encode(), token_bytes)

        def _send_json(self, code, obj):
            try:
                body = json.dumps(obj).encode()
                if len(body) > MAX_RESPONSE_BYTES:
                    raise ValueError("response too large")
            except (TypeError, ValueError, RecursionError):
                # Serialization sat outside every guard
                # (#351): a non-serializable/deep/huge
                # result dropped the handler after the
                # tool ran. Answer -32603 with the id.
                body = json.dumps({
                    "jsonrpc": "2.0",
                    "id": obj.get("id")
                    if isinstance(obj, dict) else None,
                    "error": {"code": -32603,
                              "message": "internal error: "
                                         "unserializable "
                                         "result"}}).encode()
                code = 200 if code == 200 else code
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            # GET never reads a body here; a declared
            # one would parse as the next request on
            # this kept-alive connection.
            if _declared_body(self.headers):
                self.close_connection = True
            if self.path == "/health":
                self._send_json(200, {"status": "ok"})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self):
            if self.path not in ("/", "/mcp"):
                # The body is never read on a refusal; close
                # so unread bytes cannot be parsed as the
                # next request on a kept-alive connection.
                self.close_connection = True
                self._send_json(404, {"error": "not found"})
                return
            if not self._authorized():
                self.close_connection = True
                self._send_json(401, {"error": "unauthorized"})
                return
            try:
                if self.headers.get_all(
                        "Transfer-Encoding", []):
                    # Any Transfer-Encoding header refuses,
                    # empty or duplicate included: get()
                    # returns the FIRST, so an empty first
                    # header hid a second "chunked" and the
                    # chunk framing was read as the body
                    # (#107). Chunked bodies are not read
                    # here; they already failed as parse
                    # errors, with
                    # the chunk bytes left to poison the
                    # kept-alive connection. Refuse up
                    # front instead.
                    raise ValueError("transfer encoding")
                length = _content_length(self.headers)
                if length < 0 or \
                        length > MAX_HTTP_BODY_BYTES:
                    # Refuse before any body read: an
                    # unbounded declared length made
                    # rfile.read(length) park the handler
                    # thread (and buffer) on a body no
                    # JSON-RPC request needs, and a
                    # negative/invalid length fell through
                    # to a parse error with the real body
                    # left unread on the connection. Same
                    # 400/-32700 shape those cases already
                    # produced; the connection closes so
                    # the unread body cannot poison the
                    # next request (seat_feed /call cap,
                    # PR #177, one layer in).
                    raise ValueError("body length")
            except ValueError:
                self.close_connection = True
                self._send_json(400, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}})
                return
            raw = self.rfile.read(length) if length > 0 else b""
            if len(raw) < length:
                # Short read at EOF: stream framing is
                # unproven; close like every sibling
                # refusal instead of keeping alive (#351).
                # Refuse rather than parse the prefix
                # (#485): a peer that declared 999 and
                # sent a complete ping then closed had
                # the ping EXECUTE on a body that never
                # arrived as framed - declared-vs-actual
                # disagreement is a parse error, same
                # 400/-32700 shape as the length refusals.
                self.close_connection = True
                self._send_json(400, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}})
                return
            try:
                msg = json.loads(
                    raw.decode("utf-8"),
                    object_pairs_hook=_no_dup_object,
                    parse_float=_finite_json_float,
                    parse_constant=_refuse_json_constant)
            except (ValueError, UnicodeDecodeError,
                    RecursionError):
                # Deeply nested JSON inside the body cap
                # (100k open brackets is 200 KB) raises
                # RecursionError from the C scanner, not
                # ValueError: it escaped the parse-error
                # shape and dropped the handler thread
                # with no JSON answer. Close too: a peer
                # that declared short and pipelined the
                # remainder had it parsed as the next
                # request on this connection (#351).
                self.close_connection = True
                self._send_json(400, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}})
                return
            # Cheap stateless methods skip the dispatch
            # lock (#351): one 45-120 s tool wait
            # head-of-line blocked even ping while
            # /health stayed green.
            cheap = isinstance(msg, dict) and msg.get(
                "method") in ("ping", "initialize",
                              "tools/list")
            lock = _NULL_LOCK if cheap else _HANDLE_LOCK
            with lock:
                try:
                    resp = _handle(msg)
                except Exception as e:  # last-resort guard
                    resp = {"jsonrpc": "2.0",
                            "id": msg.get("id")
                            if isinstance(msg, dict)
                            else None,
                            "error": {"code": -32603,
                                      "message":
                                          "internal error: "
                                          f"{_safe_echo(str(e))}"}}
            if resp is None:  # notification: accepted, no body
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(200, resp)

    class BoundedHTTPServer(ThreadingHTTPServer):
        daemon_threads = True
        _slots = threading.BoundedSemaphore(
            MAX_HTTP_CONNECTIONS)

        def process_request(self, request, address):
            if not self._slots.acquire(blocking=False):
                request.close()
                return
            super().process_request(request, address)

        def process_request_thread(self, request, address):
            try:
                super().process_request_thread(
                    request, address)
            finally:
                self._slots.release()

    try:
        httpd = BoundedHTTPServer((bind, port), Handler)
    except OSError as e:
        print(f"nwn-dm-mcp: cannot bind {bind}:{port}: {e}",
              file=sys.stderr)
        return 2
    if bind in ("0.0.0.0", "::", ""):
        print("nwn-dm-mcp: WARNING binding all interfaces; "
              "the bearer <redacted> is the only gate",
              file=sys.stderr)
    print(f"nwn-dm-mcp server ready (http, {bind}:{port})",
          file=sys.stderr)
    import signal as _signal

    def _term(signum, frame):
        raise KeyboardInterrupt

    try:
        _signal.signal(_signal.SIGTERM, _term)
    except (ValueError, OSError):
        pass
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
        try:
            CTX.session.disconnect()
            CTX.player.disconnect()
        except Exception:
            pass
    return 0


# ------------------------------------------------------------------ stdio


def _read_stdio_line(stream, cap, drain_cap=None):
    """One newline-terminated line, at most cap content
    bytes, or None at EOF. An over-cap line is drained
    toward its newline in bounded chunks and refused
    with ValueError, so the stream stays in sync for
    the next request instead of buffering without
    bound. The drain is itself byte-bounded (at most
    drain_cap further bytes, default cap; the Glimmer
    wart on dm_remote #194, same shape here): the
    unbounded drain bounded memory but not work, and a
    peer streaming without a newline parked the stdio
    loop inside one call forever. Past the bound the
    line is abandoned mid-stream and refused; the
    remainder is re-read as further over-cap or
    malformed lines until the newline segment, after
    which the next request resyncs and answers."""
    if drain_cap is None:
        drain_cap = cap
    line = stream.readline(cap + 2)
    if not line:
        return None
    content = line[:-1] if line.endswith(b"\n") else line
    if content.endswith(b"\r"):
        content = content[:-1]
    if len(content) <= cap:
        return line
    if not line.endswith(b"\n"):
        drained = 0
        while drained <= drain_cap:
            chunk = stream.readline(
                min(65536, drain_cap - drained + 1))
            if not chunk:
                break
            drained += len(chunk)
            if chunk.endswith(b"\n"):
                break
    raise ValueError(f"stdio line exceeds {cap} bytes")


def _stdio_loop(out, stream) -> None:
    while True:
        try:
            raw = _read_stdio_line(
                stream, MAX_STDIO_LINE_BYTES)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}}
            out.write(json.dumps(resp) + "\n")
            out.flush()
            continue
        if raw is None:
            break
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(
                line,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
        except (ValueError, UnicodeDecodeError,
                RecursionError):
            # ValueError, not just JSONDecodeError: the
            # duplicate-key hook raises plain ValueError.
            # Same nested-JSON RecursionError as the HTTP
            # transport, worse here: uncaught it killed
            # the whole stdio server loop, not one
            # handler thread.
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}}
            out.write(json.dumps(resp) + "\n")
            out.flush()
            continue
        try:
            resp = _handle(msg)
        except Exception as e:  # last-resort guard
            resp = {"jsonrpc": "2.0",
                            "id": msg.get("id")
                            if isinstance(msg, dict)
                            else None,
                    "error": {"code": -32603,
                              "message": "internal error: "
                              f"{_safe_echo(str(e))}"}}
        if resp is not None:
            try:
                line_out = json.dumps(resp)
                if len(line_out) > MAX_RESPONSE_BYTES:
                    raise ValueError("response too large")
            except (TypeError, ValueError, RecursionError):
                # Unguarded dumps killed the stdio loop
                # after the tool ran (#351).
                line_out = json.dumps({
                    "jsonrpc": "2.0",
                    "id": resp.get("id")
                    if isinstance(resp, dict) else None,
                    "error": {"code": -32603,
                              "message": "internal error: "
                                         "unserializable "
                                         "result"}})
            out.write(line_out + "\n")
            out.flush()


def run_stdio() -> int:
    """Stdio transport. Exit contract (#704): EOF, SIGTERM/SIGINT,
    and a broken stdout pipe are all clean closes returning 0,
    symmetric with run_http; sessions are disconnected on every
    path, each disconnect attempted even if the other raises, and
    a teardown failure does not change the exit code."""
    print("nwn-dm-mcp server ready (stdio)", file=sys.stderr)
    import signal as _signal

    def _term(signum, frame):
        raise KeyboardInterrupt

    saved = {}
    for sig in (_signal.SIGTERM, _signal.SIGINT):
        try:
            saved[sig] = _signal.signal(sig, _term)
        except (ValueError, OSError):
            # Not the main thread (in-process test drivers):
            # no handler, EOF still closes cleanly.
            pass
    try:
        _stdio_loop(sys.stdout, sys.stdin.buffer)
    except KeyboardInterrupt:
        pass
    except BrokenPipeError:
        # Client vanished mid-reply: point stdout at devnull so
        # interpreter-shutdown flush stays quiet, then close.
        try:
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except (OSError, ValueError, AttributeError):
            pass
    finally:
        for sig, handler in saved.items():
            try:
                _signal.signal(sig, handler)
            except (ValueError, OSError):
                pass
        for sess in (CTX.session, CTX.player):
            try:
                sess.disconnect()
            except Exception:
                pass
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="nwn-dm-mcp",
        description="NWN:EE DM MCP server (stdio by default)")
    ap.add_argument("--http", action="store_true",
                    help="serve over HTTP POST instead of stdio "
                         "(requires NWN_MCP_TOKEN)")
    # Defaults stay None so explicit --bind/--http-port without --http
    # can be rejected instead of silently starting stdio, and so a
    # malformed NWN_MCP_PORT cannot traceback --help or stdio runs:
    # the environment is only consulted on the HTTP path.
    ap.add_argument("--bind", default=None,
                    help="HTTP bind address (default 127.0.0.1 or "
                         "NWN_MCP_BIND; bind a private-network "
                         "interface only)")
    ap.add_argument("--http-port", type=int, default=None,
                    help="HTTP port (default 8765 or NWN_MCP_PORT)")
    args = ap.parse_args(argv)
    if not args.http:
        if args.bind is not None or args.http_port is not None:
            ap.error("--bind/--http-port require --http")
        return run_stdio()
    bind = args.bind
    if bind is None:
        bind = os.environ.get("NWN_MCP_BIND", "127.0.0.1")
    if not bind or not bind.strip() \
            or bind != bind.strip():
        ap.error("bind address must not be empty or "
                 "whitespace-padded")
    port = args.http_port
    if port is None:
        raw_port = os.environ.get("NWN_MCP_PORT", "8765")
        if not raw_port.isascii() or not raw_port.isdigit() \
                or len(raw_port) > 5:
            # Bare int() accepted 8_765, +8765, padded
            # and non-ASCII-digit spellings the wire
            # validators refuse (#351).
            ap.error("NWN_MCP_PORT must be plain ASCII "
                     "digits, got %r" % raw_port)
        port = int(raw_port)
    if not 1 <= port <= 65535:
        ap.error("HTTP port must be in 1..65535, got %d" % port)
    return run_http(bind, port)


if __name__ == "__main__":
    sys.exit(main())
