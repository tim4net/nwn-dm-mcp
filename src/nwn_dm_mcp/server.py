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
                            dm_who, dm_say, dm_chat_tail
  bridge-side (SQLite):     dm_jump, dm_spawn, dm_freeze,
                            dm_inspect
  player (session core):    player_connect, player_disconnect,
                            player_status, player_say,
                            player_chat_tail

Configuration is by tool argument or environment variable, never
hardcoded: NWN_DM_HOST, NWN_DM_PORT, NWN_ACCOUNT, NWN_PUBLIC_ID,
NWN_DM_PASS_FILE, NWN_PLAYER_PASS_FILE, NWN_CDKEY_INI,
NWN_FLOOD_FILE, NWN_BRIDGE_DB,
plus HYDROGEN_LIB for the pre-overhaul LibHydrogen build.
"""
import argparse
import hmac
import json
import os
import sys
import threading

from . import __version__, hydrogen
from .bridge import BridgeError, BridgeQueue
from .poll import poll_server
from .protocol import load_cdkey_token
from .session import DMSession, PlayerSession, SessionError

PROTOCOL_VERSION = "2025-03-26"


class ToolError(Exception):
    """A tool failure whose message is shown to the caller."""


class Context:
    def __init__(self):
        self.session = DMSession()
        self.player = PlayerSession()
        self.bridge_db = os.environ.get("NWN_BRIDGE_DB")


CTX = Context()


def _env(name):
    v = os.environ.get(name)
    return v if v else None


def _text(s, is_error=False):
    return {"content": [{"type": "text", "text": s}],
            "isError": is_error}


# ------------------------------------------------------------------ tools

def tool_connect(args):
    host = args.get("host") or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' argument "
                        "or set NWN_DM_HOST")
    port = int(args.get("port") or _env("NWN_DM_PORT") or 5122)
    account = args.get("account") or _env("NWN_ACCOUNT") or "dm"
    public_id = args.get("public_id") or _env("NWN_PUBLIC_ID")
    if not public_id:
        raise ToolError("no public CD key id: pass 'public_id' or "
                        "set NWN_PUBLIC_ID (it is public "
                        "information, broadcast in cleartext polls)")
    pass_file = os.path.expanduser(
        args.get("password_file") or _env("NWN_DM_PASS_FILE")
        or "~/.nwn-dm-pass")
    try:
        with open(pass_file) as f:
            password = f.read().strip()
    except OSError as e:
        raise ToolError(f"cannot read DM password file "
                        f"{pass_file}: {e.strerror or e}")
    if not password:
        raise ToolError(f"DM password file {pass_file} is empty; "
                        "the server silently drops passwordless "
                        "logins")
    cdkey_ini = os.path.expanduser(
        args.get("cdkey_ini") or _env("NWN_CDKEY_INI")
        or "~/.local/share/Neverwinter Nights/cdkey.ini")
    try:
        cdkey = load_cdkey_token(cdkey_ini)
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot load CD key from {cdkey_ini}: {e}")
    flood_file = args.get("flood_file") or _env("NWN_FLOOD_FILE")
    if not flood_file:
        raise ToolError(
            "no settings-flood file: pass 'flood_file' or set "
            "NWN_FLOOD_FILE. The flood replay is required - "
            "without it the server never sends the character "
            "message and the session never reaches in-world state "
            "(AUTH.md SS6)")
    try:
        with open(os.path.expanduser(flood_file)) as f:
            flood_frames = [bytes.fromhex(ln.strip()) for ln in f
                            if ln.strip()]
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot read flood file {flood_file}: {e}")
    bridge_db = args.get("bridge_db") or _env("NWN_BRIDGE_DB")
    if bridge_db:
        CTX.bridge_db = bridge_db
    try:
        in_world_timeout = float(
            args.get("in_world_timeout")
            or _env("NWN_IN_WORLD_TIMEOUT") or 25.0)
    except (TypeError, ValueError):
        raise ToolError("in_world_timeout must be a number of "
                        "seconds")
    try:
        hydrogen.load()
    except Exception as e:
        raise ToolError(f"libhydrogen unavailable ({e}); set "
                        "HYDROGEN_LIB to a pre-overhaul build "
                        "(see hydrogen.py)")
    try:
        st = CTX.session.connect(
            host, port, account, public_id,
            password, cdkey, flood_frames,
            in_world_timeout=in_world_timeout,
            character=args.get("character")
            or _env("NWN_DM_CHARACTER"))
    except SessionError as e:
        raise ToolError(str(e))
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
    if CTX.bridge_db:
        lines.append(f"Bridge DB: {CTX.bridge_db}")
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
    lines.append(f"Frames in/out: {st['frames_in']}/"
                 f"{st['frames_out']}; chats sent: "
                 f"{st['chats_sent']}, received: "
                 f"{st['chats_received']} "
                 f"({st['chats_refused']} refused)")
    lines.append(f"Bridge DB: "
                 f"{CTX.bridge_db or 'not configured'}")
    if st["last_error"]:
        lines.append(f"Last error: {st['last_error']}")
    return _text("\n".join(lines))


def tool_who(args):
    st = CTX.session.status()
    host = args.get("host") or st["host"] or _env("NWN_DM_HOST")
    port = int(args.get("port") or st["port"]
               or _env("NWN_DM_PORT") or 5122)
    account = args.get("account") or st["account"] \
        or _env("NWN_ACCOUNT") or "dm"
    public_id = args.get("public_id") or _env("NWN_PUBLIC_ID") or ""
    lines = []
    polled = None
    if host:
        try:
            polled = poll_server(host, port, account, public_id,
                                 timeout=3.0)
        except Exception:
            polled = None
    if polled:
        lines.append(f"Server: {polled.get('server_name', '?')} "
                     f"(module: {polled.get('module', '?')}, "
                     f"build: {polled.get('version', '?')})")
        lines.append(
            f"BNXR poll count byte: {polled.get('count_byte')} "
            "(raw value from the extended poll reply; verified "
            "against controlled joins: 1 on an idle server, 2 "
            "with one session in-world - an approximate "
            "connection count, not a roster)")
    elif host:
        lines.append(f"No cleartext poll answer from "
                     f"{host}:{port}.")
    else:
        lines.append("No server known (not connected, no host "
                     "given).")
    if st["state"] == "in-world":
        lines.append(f"Present as DM: '{st['account']}' "
                     f"(in-world for {st['in_world_for_s']} s)")
    lines.append("Note: a named player roster is not exposed by "
                 "the protocol surface reversed so far; only the "
                 "poll count above and this session's own "
                 "presence are known.")
    return _text("\n".join(lines))


def tool_say(args):
    text = (args.get("text") or "").strip()
    if not text:
        raise ToolError("dm_say needs a non-empty 'text'")
    try:
        CTX.session.say(text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "DM chat queued on the session (sent on the next hold-loop "
        "tick). Witness delivery with dm_chat_tail on this seat "
        "or player_chat_tail on the paired player seat - the "
        "server logs no client chat (AUTH.md SS7).")


def _chat_tail_text(session, label, args):
    try:
        limit = int(args.get("limit") or 20)
    except (TypeError, ValueError):
        raise ToolError("'limit' must be an integer")
    since_seq = args.get("since_seq")
    if since_seq is not None:
        try:
            since_seq = int(since_seq)
        except (TypeError, ValueError):
            raise ToolError("'since_seq' must be an integer")
    entries = session.chat_tail(limit=limit, since_seq=since_seq)
    st = session.status()
    lines = [
        f"Chat witnessed by the {label} session "
        f"({st['chats_received']} received, "
        f"{st['chats_refused']} refused; showing "
        f"{len(entries)}):"]
    if not entries:
        lines.append(
            "No chat witnessed yet. Incoming chat is parsed "
            "while the session is connected; NPC barks and "
            "player talk appear here as they arrive.")
        return _text("\n".join(lines))
    saw_uncertain_tail = False
    for e in entries:
        if e["speaker_id"] is None:
            who = "server"
        elif e["speaker_name"]:
            who = (f"{e['speaker_name']} "
                   f"(0x{e['speaker_id']:08x})")
        else:
            who = f"0x{e['speaker_id']:08x}"
        line = f"#{e['seq']} [{e['channel']}] {who}: {e['text']}"
        if e["position"] is not None:
            x, y, z = e["position"]
            line += f" @ ({x}, {y}, {z})"
        if e["form"] == "full" and not e["tail_parsed"]:
            line += " (tail unparsed)"
        if e["tail_uncertain"]:
            saw_uncertain_tail = True
        lines.append(line)
    if saw_uncertain_tail:
        lines.append(
            "Note: speaker names and positions come from the "
            "full-form chat tail, decoded under stated "
            "assumptions pending spike-capture confirmation "
            "(speaker id, channel, and text are exact).")
    return _text("\n".join(lines))


def tool_chat_tail(args):
    return _chat_tail_text(CTX.session, "DM", args)


def tool_player_chat_tail(args):
    return _chat_tail_text(CTX.player, "player", args)


def _load_cdkey_and_flood(args):
    """Shared cdkey.ini + settings-flood loading for connect
    tools (same sources and errors as tool_connect)."""
    cdkey_ini = os.path.expanduser(
        args.get("cdkey_ini") or _env("NWN_CDKEY_INI")
        or "~/.local/share/Neverwinter Nights/cdkey.ini")
    try:
        cdkey = load_cdkey_token(cdkey_ini)
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot load CD key from {cdkey_ini}: {e}")
    flood_file = args.get("flood_file") or _env("NWN_FLOOD_FILE")
    if not flood_file:
        raise ToolError(
            "no settings-flood file: pass 'flood_file' or set "
            "NWN_FLOOD_FILE. The flood replay is required - "
            "without it the server never sends the character "
            "list and the session never progresses (PLAYER.md)")
    try:
        with open(os.path.expanduser(flood_file)) as f:
            flood_frames = [bytes.fromhex(ln.strip()) for ln in f
                            if ln.strip()]
    except (OSError, ValueError) as e:
        raise ToolError(f"cannot read flood file {flood_file}: {e}")
    return cdkey, flood_frames


def tool_player_connect(args):
    host = args.get("host") or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' argument "
                        "or set NWN_DM_HOST")
    port = int(args.get("port") or _env("NWN_DM_PORT") or 5122)
    account = args.get("account") or _env("NWN_ACCOUNT") or "player"
    public_id = args.get("public_id") or _env("NWN_PUBLIC_ID")
    if not public_id:
        raise ToolError("no public CD key id: pass 'public_id' or "
                        "set NWN_PUBLIC_ID (it is public "
                        "information, broadcast in cleartext polls)")
    # A player password may legitimately be empty (a server with
    # no player password set): no file is required, unlike the
    # DM login. A file is read only when one is named.
    password = ""
    pass_file = args.get("password_file") \
        or _env("NWN_PLAYER_PASS_FILE")
    if pass_file:
        pass_file = os.path.expanduser(pass_file)
        try:
            with open(pass_file) as f:
                password = f.read().strip()
        except OSError as e:
            raise ToolError(f"cannot read player password file "
                            f"{pass_file}: {e.strerror or e}")
    cdkey, flood_frames = _load_cdkey_and_flood(args)
    try:
        in_world_timeout = float(
            args.get("in_world_timeout")
            or _env("NWN_IN_WORLD_TIMEOUT") or 25.0)
    except (TypeError, ValueError):
        raise ToolError("in_world_timeout must be a number of "
                        "seconds")
    try:
        hydrogen.load()
    except Exception as e:
        raise ToolError(f"libhydrogen unavailable ({e}); set "
                        "HYDROGEN_LIB to a pre-overhaul build "
                        "(see hydrogen.py)")
    try:
        st = CTX.player.connect(
            host, port, account, public_id, password, cdkey,
            flood_frames, in_world_timeout=in_world_timeout,
            character=args.get("character"))
    except SessionError as e:
        raise ToolError(str(e))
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
    return _text("\n".join(lines))


def tool_player_disconnect(args):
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
                 f"{st['chats_sent']}, received: "
                 f"{st['chats_received']} "
                 f"({st['chats_refused']} refused)")
    if st["last_error"]:
        lines.append(f"Last error: {st['last_error']}")
    return _text("\n".join(lines))


def tool_player_say(args):
    text = (args.get("text") or "").strip()
    if not text:
        raise ToolError("player_say needs a non-empty 'text'")
    try:
        CTX.player.say(text)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "Player chat queued on the session (wire message 9/1, "
        "sent on the next hold-loop tick). Witness delivery "
        "with player_chat_tail on this seat or dm_chat_tail "
        "on the paired DM seat - the server logs no client "
        "chat.")


def _bridge_enqueue(action, fields):
    db = CTX.bridge_db or _env("NWN_BRIDGE_DB")
    if not db:
        return _text(
            "No bridge DB configured: set NWN_BRIDGE_DB or pass "
            "bridge_db to dm_connect. Nothing was queued.",
            is_error=True)
    try:
        q = BridgeQueue(db)
        try:
            row_id = q.enqueue(action, **fields)
        finally:
            q.close()
    except BridgeError as e:
        return _text(str(e), is_error=True)
    return _text(
        f"Queued bridge action '{action}' as row #{row_id} "
        f"(status 'pending') in {db}. A server-side consumer "
        "executes or refuses it on its heartbeat; the row's "
        "status/result fields record the outcome.")


def tool_jump(args):
    if not args.get("target_tag") and not args.get("location"):
        raise ToolError("dm_jump needs 'target_tag' (jump to an "
                        "object) or 'location' (area_tag:x:y:z)")
    return _bridge_enqueue("jump", {
        "actor_tag": args.get("actor_tag", ""),
        "target_tag": args.get("target_tag"),
        "location": args.get("location"),
    })


def tool_spawn(args):
    if not args.get("resref"):
        raise ToolError("dm_spawn needs 'resref' (the template to "
                        "spawn)")
    return _bridge_enqueue("spawn", {
        "actor_tag": args.get("actor_tag", ""),
        "target_tag": args.get("target_tag"),
        "location": args.get("location"),
        "param": args["resref"],
    })


def tool_freeze(args):
    if not args.get("target_tag"):
        raise ToolError("dm_freeze needs 'target_tag'")
    return _bridge_enqueue("freeze", {
        "actor_tag": args.get("actor_tag", ""),
        "target_tag": args["target_tag"],
        "param": args.get("param"),
    })


def tool_inspect(args):
    if not args.get("target_tag"):
        raise ToolError("dm_inspect needs 'target_tag'")
    return _bridge_enqueue("inspect", {
        "actor_tag": args.get("actor_tag", ""),
        "target_tag": args["target_tag"],
    })


_STR = {"type": "string"}
TOOLS = [
    {
        "name": "dm_connect",
        "description": "Connect the DM session to a NWN:EE server "
                       "and log in (fresh BNCS/BNVS), replay the "
                       "settings flood, select the DM vault "
                       "character from the server's list (the "
                       "'character' argument or NWN_DM_CHARACTER "
                       "names the resref; default is the first "
                       "listed), send the entry request, and hold "
                       "the in-world session open. Credentials "
                       "come from arguments or environment, never "
                       "from the repo.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
                "password_file": _STR, "cdkey_ini": _STR,
                "flood_file": _STR, "bridge_db": _STR,
                "character": _STR,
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
                       "A named player roster is not yet exposed "
                       "by the reversed protocol surface.",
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
        "name": "dm_say",
        "description": "Send a DM chat message (wire message "
                       "9/14, per AUTH.md SS7). Witness delivery "
                       "with dm_chat_tail / player_chat_tail - "
                       "the server logs no client chat.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_say,
    },
    {
        "name": "dm_chat_tail",
        "description": "Read chat witnessed by the DM session: "
                       "incoming major-9 messages (talk, shout, "
                       "whisper, tell, party, DM channels, "
                       "server tells) parsed as they arrive, "
                       "with speaker OBJECTID, channel, and "
                       "text. 'limit' caps the entries returned "
                       "(default 20, max 200); 'since_seq' "
                       "returns only entries after that "
                       "sequence number. Speaker names and "
                       "positions from full-form tails are "
                       "decoded under stated assumptions pending "
                       "spike-capture confirmation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
                "since_seq": {"type": "integer"},
            },
        },
        "handler": tool_chat_tail,
    },
    {
        "name": "dm_jump",
        "description": "Queue a server-side bridge action: jump "
                       "the DM/actor to a target_tag or a "
                       "location 'area_tag:x:y:z'. Writes one "
                       "'pending' row to bridge_action_queue.",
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
                       "location, with a tag). Writes one "
                       "'pending' row to bridge_action_queue.",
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
                       "the creature with target_tag (param may "
                       "carry a duration). Writes one 'pending' "
                       "row to bridge_action_queue.",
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
                       "Writes one 'pending' row to "
                       "bridge_action_queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "target_tag": _STR, "actor_tag": _STR,
            },
            "required": ["target_tag"],
        },
        "handler": tool_inspect,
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
                       "the reply reports the phase honestly.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "host": _STR, "port": {"type": "integer"},
                "account": _STR, "public_id": _STR,
                "password_file": _STR, "cdkey_ini": _STR,
                "flood_file": _STR, "character": _STR,
                "in_world_timeout": {"type": "number"},
            },
        },
        "handler": tool_player_connect,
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
                       "to be in-world. Witness delivery with "
                       "player_chat_tail / dm_chat_tail - the "
                       "server logs no client chat.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": _STR},
            "required": ["text"],
        },
        "handler": tool_player_say,
    },
    {
        "name": "player_chat_tail",
        "description": "Read chat witnessed by the player "
                       "session: incoming major-9 messages "
                       "(talk, shout, whisper, tell, party, DM "
                       "channels, server tells) parsed as they "
                       "arrive, with speaker OBJECTID, channel, "
                       "and text. This is the witness layer for "
                       "NPC barks and paired-seat chat checks. "
                       "'limit' caps the entries returned "
                       "(default 20, max 200); 'since_seq' "
                       "returns only entries after that "
                       "sequence number. Speaker names and "
                       "positions from full-form tails are "
                       "decoded under stated assumptions pending "
                       "spike-capture confirmation.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
                "since_seq": {"type": "integer"},
            },
        },
        "handler": tool_player_chat_tail,
    },
]

_TOOL_MAP = {t["name"]: t for t in TOOLS}

# The session and bridge context are singletons; serialize all
# request handling so concurrent HTTP requests cannot interleave
# tool calls against them.
_HANDLE_LOCK = threading.Lock()


# ------------------------------------------------------------------ JSON-RPC

def _handle(msg):
    """Returns a response dict, or None for notifications."""
    method = msg.get("method")
    msg_id = msg.get("id")
    params = msg.get("params") or {}

    def result(value):
        return {"jsonrpc": "2.0", "id": msg_id, "result": value}

    def error(code, message):
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": message}}

    if method == "initialize":
        version = params.get("protocolVersion") or PROTOCOL_VERSION
        return result({
            "protocolVersion": version,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": "nwn-dm-mcp",
                           "version": __version__},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return result({})
    if method == "tools/list":
        return result({"tools": [
            {k: t[k] for k in ("name", "description", "inputSchema")}
            for t in TOOLS]})
    if method == "tools/call":
        name = params.get("name")
        tool = _TOOL_MAP.get(name)
        if tool is None:
            return error(-32602, f"unknown tool: {name}")
        try:
            return result(tool["handler"](params.get("arguments")
                                          or {}))
        except ToolError as e:
            return result(_text(str(e), is_error=True))
        except Exception as e:  # never take the server down
            return result(_text(f"internal error: {type(e).__name__}"
                                f": {e}", is_error=True))
    if msg_id is None:
        return None  # unknown notification: ignore
    return error(-32601, f"method not found: {method}")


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
    if not token:
        print("nwn-dm-mcp: NWN_MCP_TOKEN is not set; the HTTP "
              "transport requires a bearer token", file=sys.stderr)
        return 2
    token_bytes = token.encode()

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):  # keep stderr clean
            print(f"nwn-dm-mcp http: {fmt % args}",
                  file=sys.stderr)

        def _authorized(self):
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Bearer "):
                return False
            return hmac.compare_digest(auth[7:].encode(),
                                       token_bytes)

        def _send_json(self, code, obj):
            body = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if self.path == "/health":
                self._send_json(200, {"status": "ok"})
            else:
                self._send_json(404, {"error": "not found"})

        def do_POST(self):
            if self.path not in ("/", "/mcp"):
                self._send_json(404, {"error": "not found"})
                return
            if not self._authorized():
                self._send_json(401, {"error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length")
                             or 0)
            except ValueError:
                length = 0
            raw = self.rfile.read(length) if length > 0 else b""
            try:
                msg = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {
                    "jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}})
                return
            with _HANDLE_LOCK:
                try:
                    resp = _handle(msg)
                except Exception as e:  # last-resort guard
                    resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                            "error": {"code": -32603,
                                      "message":
                                          f"internal error: {e}"}}
            if resp is None:  # notification: accepted, no body
                self.send_response(202)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self._send_json(200, resp)

    httpd = ThreadingHTTPServer((bind, port), Handler)
    print(f"nwn-dm-mcp server ready (http, {bind}:{port})",
          file=sys.stderr)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        try:
            CTX.session.disconnect()
            CTX.player.disconnect()
        except Exception:
            pass
    return 0


# ------------------------------------------------------------------ stdio

def run_stdio() -> int:
    print("nwn-dm-mcp server ready (stdio)", file=sys.stderr)
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32700,
                              "message": "parse error"}}
            out.write(json.dumps(resp) + "\n")
            out.flush()
            continue
        try:
            resp = _handle(msg)
        except Exception as e:  # last-resort guard
            resp = {"jsonrpc": "2.0", "id": msg.get("id"),
                    "error": {"code": -32603,
                              "message": f"internal error: {e}"}}
        if resp is not None:
            out.write(json.dumps(resp) + "\n")
            out.flush()
    # stdin closed: drop the sessions cleanly
    try:
        CTX.session.disconnect()
        CTX.player.disconnect()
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
    ap.add_argument("--bind",
                    default=os.environ.get("NWN_MCP_BIND",
                                           "127.0.0.1"),
                    help="HTTP bind address (default 127.0.0.1; "
                         "bind a private-network interface only)")
    ap.add_argument("--http-port", type=int,
                    default=int(os.environ.get("NWN_MCP_PORT",
                                               "8765")),
                    help="HTTP port (default 8765)")
    args = ap.parse_args(argv)
    if args.http:
        return run_http(args.bind, args.http_port)
    return run_stdio()


if __name__ == "__main__":
    sys.exit(main())
