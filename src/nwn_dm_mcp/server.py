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
                            dm_inspect
  player (session core):    player_connect, player_disconnect,
                            player_status, player_say,
                            player_chat, player_invite,
                            player_accept, player_use,
                            player_examine, player_dialog,
                            player_dialog_reply,
                            player_rest, player_cast,
                            player_cast_spell_like,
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
from .bridge import BridgeError, BridgeQueue
from .events import (DM_ALWAYS_CHANNELS, PLAYER_ALWAYS_CHANNELS,
                     EventSink, SeatEventConfig, config_from_env)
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
        # Player-seat world state, resolved at player_connect
        # (see _player_world_config): account/character plus
        # the module world-DB placement + bridge movement
        # configuration for the connected seat.
        self.player_world = None


CTX = Context()


def _env(name):
    v = os.environ.get(name)
    return v if v else None


def _configure_seat_events(session, prefix, args, seat_default,
                           dm):
    """Attach a seat's frame-time event emission (events.py)
    from connect arguments or environment, before connect:

        events_file    arg or <prefix>_EVENTS_FILE - the
                       switch; unset means emission off
        seat_name      arg or <prefix>_SEAT_NAME
        own_names      arg (comma list) or <prefix>_OWN_NAMES
        mention_names  arg (comma list) or
                       <prefix>_MENTION_NAMES

    Reconfigures on every connect, so a reconnect picks up
    the current configuration; with no events file the
    session is explicitly detached."""
    path = args.get("events_file") or _env(f"{prefix}_EVENTS_FILE")
    if not path:
        session.configure_events(None, None)
        return None
    config, _env_sink = config_from_env(prefix, seat_default, dm)
    if config is None:
        # The file came from the arguments alone: build the
        # config from arguments + the kind's defaults.
        config = SeatEventConfig(
            seat=seat_default,
            always_channels=(DM_ALWAYS_CHANNELS if dm
                             else PLAYER_ALWAYS_CHANNELS))
    own = tuple(n.strip() for n in
                (args.get("own_names")
                 or _env(f"{prefix}_OWN_NAMES") or "")
                .split(",") if n.strip()) or config.own_names
    mentions = tuple(
        n.strip() for n in
        (args.get("mention_names")
         or _env(f"{prefix}_MENTION_NAMES") or "")
        .split(",") if n.strip()) or config.mention_names \
        or own
    config = SeatEventConfig(
        seat=args.get("seat_name") or config.seat,
        own_names=own, mention_names=mentions,
        always_channels=config.always_channels,
        mention=config.mention,
        emit_joins=config.emit_joins,
        emit_party=config.emit_party)
    sink = EventSink(path)
    session.configure_events(config, sink)
    return sink


def _seat_events_line(se):
    dropped = f", {se['dropped']} dropped" if se["dropped"] \
        else ""
    return (f"Seat events: {se['file']} "
            f"(last seq {se['last_seq']}, "
            f"{se['emitted']} emitted{dropped})")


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
    character = args.get("character") or _env("NWN_DM_CHARACTER")
    if not character:
        # Fail fast, before the login: the DM vault list is
        # empty by construction on this build, so without a
        # configured character the direct load is never sent
        # and the session idles in the lobby until the
        # in-world timeout (Dec 3, 2026).
        raise ToolError(
            "DM entry needs a character resref: pass "
            "'character' or set NWN_DM_CHARACTER - the DM "
            "vault list is empty by construction, so there "
            "is no default to fall back to")
    _configure_seat_events(CTX.session, "NWN_DM", args,
                           f"{account}-dm", dm=True)
    try:
        st = CTX.session.connect(
            host, port, account, public_id,
            password, cdkey, flood_frames,
            in_world_timeout=in_world_timeout,
            character=character)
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
    try:
        wait = float(args.get("wait_s") or 2.0)
    except (TypeError, ValueError):
        raise ToolError("wait_s must be a number of seconds")
    wait = min(max(wait, 0.0), 10.0)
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
    text = (args.get("text") or "").strip()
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
    script = (args.get("script") or "").strip()
    if not script:
        raise ToolError("dm_runscript needs a non-empty 'script' "
                        "(a module script resref, e.g. "
                        "rgx_a1_clrarc)")
    try:
        target = int(args.get("target") or 0)
    except (TypeError, ValueError):
        raise ToolError("dm_runscript 'target' must be an integer "
                        "object id (default 0, the module object)")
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
    name = (args.get("name") or "").strip()
    if not name:
        raise ToolError("dm_setvar needs a non-empty 'name' "
                        "(the local variable name)")
    try:
        target = int(args.get("target") or 0)
        value = int(args.get("value") or 0)
    except (TypeError, ValueError):
        raise ToolError("dm_setvar 'target' and 'value' must be "
                        "integers (target defaults to 0, the "
                        "module object)")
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
    try:
        target = int(args.get("target"))
    except (TypeError, ValueError):
        raise ToolError(f"{tool} needs 'target' as an integer "
                        f"object id (from dm_roster / "
                        f"dm_perception)")
    return target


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
    try:
        limit = int(args.get("limit") or 20)
    except (TypeError, ValueError):
        raise ToolError("limit must be a number of messages")
    limit = min(max(limit, 1), 200)
    since_seq = args.get("since_seq")
    if since_seq is not None:
        try:
            since_seq = int(since_seq)
        except (TypeError, ValueError):
            raise ToolError("since_seq must be a number")
    show_raw = bool(args.get("raw"))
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
        if e.get("text") is None:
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
        if show_raw or e.get("text") is None:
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


def tool_dm_chat(args):
    return _tool_chat(CTX.session, "DM", args)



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
            label = names.get(o["object_id"])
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
        lines.append("Server texts heard:")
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
        f"module_loaded_sent="
        f"{snap['stream'].get('module_loaded_sent')}.")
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
    db = args.get("world_db") or _env("NWN_PLAYER_WORLD_DB")
    if not db:
        return None
    try:
        entry_x = float(args.get("entry_x")
                        or _env("NWN_PLAYER_ENTRY_X") or 54.0)
        entry_y = float(args.get("entry_y")
                        or _env("NWN_PLAYER_ENTRY_Y") or 34.0)
    except (TypeError, ValueError):
        raise ToolError("entry_x / entry_y must be numbers")
    return {
        "db": os.path.expanduser(db),
        "account": account,
        "charname": charname,
        "bridge_tag": args.get("bridge_tag")
        or _env("NWN_PLAYER_BRIDGE_TAG"),
        "entry_area": args.get("entry_area")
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
    _configure_seat_events(CTX.player, "NWN_PLAYER", args,
                           f"{account}-player", dm=False)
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
    bic_file = args.get("bic_file")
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
    host = args.get("host") or _env("NWN_DM_HOST")
    if not host:
        raise ToolError("no server host: pass the 'host' "
                        "argument or set NWN_DM_HOST")
    port = int(args.get("port") or _env("NWN_DM_PORT")
               or 5122)
    account = args.get("account") or _env("NWN_ACCOUNT") \
        or "player"
    public_id = args.get("public_id") or _env("NWN_PUBLIC_ID")
    if not public_id:
        raise ToolError("no public CD key id: pass "
                        "'public_id' or set NWN_PUBLIC_ID")
    password = ""
    pass_file = args.get("password_file") \
        or _env("NWN_PLAYER_PASS_FILE")
    if pass_file:
        pass_file = os.path.expanduser(pass_file)
        try:
            with open(pass_file) as f:
                password = f.read().strip()
        except OSError as e:
            raise ToolError(f"cannot read player password "
                            f"file {pass_file}: "
                            f"{e.strerror or e}")
    cdkey, flood_frames = _load_cdkey_and_flood(args)
    try:
        in_world_timeout = float(
            args.get("in_world_timeout")
            or _env("NWN_IN_WORLD_TIMEOUT") or 60.0)
    except (TypeError, ValueError):
        raise ToolError("in_world_timeout must be a number "
                        "of seconds")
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
    if st.get("seat_events"):
        lines.append(_seat_events_line(st["seat_events"]))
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
        "sent on the next hold-loop tick). Delivery status "
        "(2026-12-03 spike tests): talk dies pre-handler for "
        "an UNPLACED seat, but a placed seat's talk is "
        "delivered and logged by the server (CHAT [ch 1]) - "
        "placement is the difference (PLAYER.md, Placement). "
        "Receiving works: player_chat hears tells, shouts "
        "and party chat delivered to this seat (PLAYER.md, "
        "Chat).")


def tool_player_shout(args):
    text = (args.get("text") or "").strip()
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
    text = (args.get("text") or "").strip()
    if not text:
        raise ToolError("player_tell needs a non-empty 'text'")
    player_id = args.get("player_id")
    if not isinstance(player_id, int) or player_id < 0:
        raise ToolError(
            "player_tell needs a non-negative integer "
            "'player_id' - the target connection's server "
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
        try:
            out[int(k)] = int(v)
        except (TypeError, ValueError):
            raise ToolError(f"{what} keys and values must be "
                            f"numbers (got {k!r}: {v!r})")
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
        try:
            out[int(k)] = [int(x) for x in v]
        except (TypeError, ValueError):
            raise ToolError(f"{what} keys must be numbers and "
                            f"values lists of numbers "
                            f"(got {k!r}: {v!r})")
    return out


def tool_player_level_up(args):
    try:
        class_id = int(args.get("class_id"))
        hit_die = int(args.get("hit_die"))
    except (TypeError, ValueError):
        raise ToolError("player_level_up needs integer "
                        "'class_id' and 'hit_die'")
    ability_gain = args.get("ability_gain")
    if ability_gain is not None:
        try:
            ability_gain = int(ability_gain)
        except (TypeError, ValueError):
            raise ToolError("'ability_gain' must be an "
                            "ability index or null (null = no "
                            "ability increase due; the byte "
                            "is then omitted, as the server "
                            "only reads it when one is due)")
    domains = args.get("domains")
    if domains is not None:
        try:
            domains = [int(d) for d in domains]
        except (TypeError, ValueError):
            raise ToolError("'domains' must be [domain1, "
                            "domain2] or null")
        if len(domains) != 2:
            raise ToolError("'domains' must have exactly two "
                            "entries or be null")
    school = args.get("school")
    if school is not None:
        try:
            school = int(school)
        except (TypeError, ValueError):
            raise ToolError("'school' must be an integer or "
                            "null")
    timeout = float(args.get("timeout") or 20.0)
    try:
        res = CTX.player.level_up(
            class_id, hit_die,
            skill_changes=_int_map(args.get("skill_changes"),
                                   "skill_changes"),
            skill_points_remaining=int(
                args.get("skill_points_remaining") or 0),
            feats=[int(f) for f in (args.get("feats") or [])],
            spells_added=_int_list_map(
                args.get("spells_added"), "spells_added"),
            spells_removed=_int_list_map(
                args.get("spells_removed"), "spells_removed"),
            ability_gain=ability_gain,
            familiar_type=int(args.get("familiar_type") or 0),
            familiar_name=args.get("familiar_name") or "",
            companion_type=int(args.get("companion_type") or 0),
            companion_name=args.get("companion_name") or "",
            domains=domains, school=school, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(f"invalid level-up submission: {e}")
    lines = [f"Level-up verdict: {res['outcome']} "
             f"({res['elapsed_s']} s)."]
    if res["begin_reply"] is not None:
        body = res["begin_reply"]
        lines.append(
            f"Begin reply (1D, 04): {len(body)} bytes, "
            f"valid-class count byte "
            f"{body[0] if body else '?'}, raw {body.hex()}")
    else:
        lines.append("Begin reply (1D, 04): none arrived "
                     "before the submission went out.")
    minors = ", ".join(
        f"0x{ev['minor']:02x}" for ev in res["events"])
    lines.append(f"Level-up family messages seen: "
                 f"{minors or 'none'}.")
    lines.append("Wire flow: (1D, 04) Begin -> server Begin "
                 "reply -> (1D, 00) submission -> (1D, 01) "
                 "Confirmation / (1D, 02) Deny. See PLAYER.md, "
                 "Level-up.")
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
    ambiguous = ""
    if own.get("object_id_ambiguous"):
        cands = ", ".join(
            hex(o) for o in own["same_name_object_ids"])
        ambiguous = (
            f" AMBIGUOUS: a same-name duplicate is "
            f"in-world (candidates {cands}); the object "
            f"id above is the entry pin, a guess that "
            f"can name the duplicate -- do not advertise "
            f"it as fact for party accept/invite.")
    lines.append(
        f"Own character: {own['name'] or '(unknown)'} "
        f"(resref {own['resref'] or '?'}, object "
        f"{own['object_id'] and hex(own['object_id']) or '?'})."
        f"{ambiguous} "
        "Own position is not streamed, and the shout "
        "echo's tail is not a valid own-position witness "
        "for a protocol seat (PLAYER.md, Placement); it "
        "is read from the module location record when a "
        "world DB is configured.")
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
            label = names.get(o["object_id"])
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
        lines.append("Server texts heard:")
        for t in snap["server_texts"]:
            lines.append(_server_text_line(t))
    lines.append(
        f"Stream: area_loaded_sent="
        f"{snap['stream']['area_loaded_sent']}, "
        f"(54, 2) ticks={snap['stream']['ticks_54_2']}, "
        f"(5, 1) object messages="
        f"{snap['stream'].get('object_messages_5_1', 0)}, "
        f"module_loaded_sent="
        f"{snap['stream'].get('module_loaded_sent')}.")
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
    try:
        x = float(args.get("x"))
        y = float(args.get("y"))
        z = float(args.get("z") or 0.0)
    except (TypeError, ValueError):
        raise ToolError("player_move needs numeric 'x' and "
                        "'y' (and optional 'z')")
    cfg = CTX.player_world
    if (cfg is not None and cfg.get("bridge_tag")
            and not args.get("wire")):
        timeout = float(args.get("timeout") or 150.0)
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
            "server-side via the bridge; pass wire=true "
            "to force the wire WalkTo instead "
            "(PLAYER.md, Movement).")
    timeout = float(args.get("timeout") or 30.0)
    try:
        res = CTX.player.move_to(x, y, z, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Move outcome: {res['outcome']} "
        f"(from {res['from']}, destination "
        f"{res['destination']}, end {res['end']}, "
        f"{res['elapsed_s']} s, {res['samples']} position "
        "samples) via the wire WalkTo (23-byte body, "
        "handler-pinned 2026-12-11; INTERACT.md).")


def tool_player_drive(args):
    try:
        x = float(args.get("x"))
        y = float(args.get("y"))
    except (TypeError, ValueError):
        raise ToolError("player_drive needs numeric 'x' "
                        "and 'y' (destination in the "
                        "current area)")
    kwargs = {}
    if args.get("area_oid") is not None:
        try:
            kwargs["area_oid"] = int(args["area_oid"])
        except (TypeError, ValueError):
            raise ToolError("player_drive 'area_oid' must "
                            "be an integer")
    if args.get("timeout") is not None:
        kwargs["timeout"] = float(args["timeout"])
    try:
        res = CTX.player.drive_to(x, y, **kwargs)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Drive outcome: {res['outcome']} "
        f"(from {res['from']}, destination "
        f"{res['destination']}, end {res['end']}, "
        f"{res['elapsed_s']} s, {res['samples']} position "
        f"samples, {res['sends']} DriveControl sends) via "
        f"DriveControl (6/0x1D, action 51 executes "
        f"server-side, area_oid 0x{res['area_oid']:x}; "
        "live-proven 2026-12-12, INTERACT.md).")


def tool_player_follow_drive(args):
    try:
        object_id = int(args.get("object_id"))
    except (TypeError, ValueError):
        raise ToolError("player_follow_drive needs integer "
                        "'object_id' (the roster/object "
                        "stream id to follow)")
    kwargs = {}
    if args.get("area_oid") is not None:
        try:
            kwargs["area_oid"] = int(args["area_oid"])
        except (TypeError, ValueError):
            raise ToolError("player_follow_drive area_oid "
                            "must be an integer")
    for key in ("timeout", "stop_radius"):
        if args.get(key) is not None:
            kwargs[key] = float(args[key])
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
#: (close_inventory at mask 0x80, left_click at mask
#: 0x40) in the combinations the 2026-12-06 probes
#: proved queue AddUseObjectAction. The both-bits form
#: 0xC0 is deliberately absent: it takes the handler's
#: close-inventory branch and queues nothing
#: (INTERACT.md pass 3), and no argument to the tool
#: can produce it.
_USE_FORMS = {"left_click": 0x40, "radial": 0x00,
              "close_inventory": 0x80}


def tool_player_use(args):
    try:
        oid = int(args.get("object_id"))
    except (TypeError, ValueError):
        raise ToolError("player_use needs integer "
                        "'object_id' - the target's game "
                        "object id (from player_perception's "
                        "object stream or the roster)")
    form_given = args.get("form") is not None
    form = args.get("form") or "left_click"
    if form not in _USE_FORMS:
        raise ToolError("'form' must be one of left_click "
                        "/ radial / close_inventory "
                        f"(got {form!r})")
    bit_byte = _USE_FORMS[form]
    raw = args.get("bit_byte")
    if raw is not None:
        try:
            raw = int(raw)
        except (TypeError, ValueError):
            raise ToolError("'bit_byte' must be an integer")
        if raw not in (0x00, 0x40, 0x80):
            raise ToolError(
                f"bit_byte 0x{raw & 0xFF:02x} is refused: "
                "only 0x00 / 0x40 / 0x80 queue the use "
                "action; 0xC0 (both bits set) takes the "
                "close-inventory branch and queues "
                "nothing (INTERACT.md pass 3)")
        if form_given and raw != bit_byte:
            raise ToolError("'form' and 'bit_byte' "
                            "disagree; pass one or the "
                            "other")
        bit_byte = raw
    label = form if (raw is None or form_given) else {
        v: k for k, v in _USE_FORMS.items()}[bit_byte]
    timeout = float(args.get("timeout") or 4.0)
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


def tool_player_examine(args):
    try:
        oid = int(args.get("object_id"))
    except (TypeError, ValueError):
        raise ToolError("player_examine needs integer "
                        "'object_id' - the target's game "
                        "object id (from player_perception's "
                        "object stream or the roster)")
    timeout = float(args.get("timeout") or 4.0)
    try:
        res = CTX.player.examine_witnessed(
            oid, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [
        f"Examine sent on the player session (wire "
        f"message 6/05, target object 0x{oid:08x}). "
        "No action is queued and the creature does not "
        "walk; the reply is an ExamineGui frame "
        "(major 0x1B)."]
    if not res["replied"]:
        lines.append(
            f"No matching examine reply within "
            f"{timeout:g} s ({res['seen']} new examine "
            "repl"
            + ("y" if res["seen"] == 1 else "ies")
            + " seen in the window). That is not proof "
            "the send failed - it queues on the hold "
            "loop - but replies are immediate when they "
            "come (non-self examine 3/3 live 2026-12-07, "
            "INTERACT.md pass 14); check the object id "
            "is live in the stream and retry.")
        return _text("\n".join(lines))
    reply = res["reply"]
    lines.append(
        f"Reply: {reply['kind']} panel (minor "
        f"0x{reply['minor']:02x}) for target "
        f"0x{reply.get('target_oid', 0):08x}, arrived "
        f"within {res['elapsed_s']} s.")
    panel = reply.get("panel")
    if panel:
        if panel.get("name"):
            lines.append(f"Name: {panel['name']}")
        if panel.get("description"):
            lines.append(
                f"Description: {panel['description']}")
        if panel.get("portrait"):
            lines.append(
                f"Portrait: {panel['portrait']} "
                f"(marker 0x{panel['marker']:04x}, tail "
                f"{panel.get('tail_hex', '')} - tail "
                "semantics open, INTERACT.md pass 13)")
    else:
        strings = [t for _off, t in reply.get("strings", [])
                   if t.strip()]
        if strings:
            lines.append("Panel text: "
                         + " | ".join(strings))
        lines.append(
            f"Raw body ({len(reply['raw']) // 2} bytes): "
            f"{reply['raw']}")
    return _text("\n".join(lines))


def tool_player_dialog(args):
    try:
        oid = int(args.get("object_id"))
    except (TypeError, ValueError):
        raise ToolError("player_dialog needs integer "
                        "'object_id' - the target creature's "
                        "game object id (from "
                        "player_perception's object stream, "
                        "the roster, or a bridge inspect)")
    timeout = float(args.get("timeout") or 6.0)
    try:
        res = CTX.player.dialog_witnessed(
            oid, timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [
        f"Dialog sent on the player session (wire "
        f"message 6/08, target object 0x{oid:08x}). "
        "Dialog is the creature-talk verb: Use on a "
        "creature completes silently and never opens its "
        "conversation (INTERACT.md pass 15; Celie probe "
        "2026-12-08)."]
    if not res["opened"]:
        lines.append(
            f"No conversation opened within {timeout:g} s "
            f"(new message kinds: {res['kinds'] or 'none'}). "
            "That is not proof the send failed - it queues "
            "on the hold loop; check the object id is a "
            "live, in-range, dialog-bearing creature and "
            "retry. (The verb itself is live-proven: "
            "Celie opened 0.06 s after the send, "
            "2026-12-08.)")
        return _text("\n".join(lines))
    lines.append(
        f"Conversation traffic arrived within "
        f"{res['elapsed_s']} s: {len(res['frames'])} "
        "non-baseline frame(s).")
    for f in res["frames"]:
        lines.append(
            f"  ({f['major']}, {f['minor']}) at "
            f"+{f['at_s']} s, {len(f['body_hex']) // 2} "
            f"bytes: {f['body_hex']}")
    lines.append(
        "Choose a reply with player_dialog_reply - "
        "reply_index is the index in the entry's FULL "
        "RepliesList, read straight from the (20,2) "
        "frame's per-reply x (its own slot index, "
        "pinned 2026-12-08), not the visible "
        "position (pass 18).")
    return _text("\n".join(lines))


def tool_player_dialog_reply(args):
    try:
        oid = int(args.get("object_id"))
        reply_index = int(args.get("reply_index"))
        entry_index = int(args.get("entry_index"))
    except (TypeError, ValueError):
        raise ToolError(
            "player_dialog_reply needs integer "
            "'object_id' (the conversation target), "
            "'reply_index' (the reply's index in the "
            "entry's FULL RepliesList - the (20,2) "
            "frame's per-reply x, NOT its visible "
            "position; pass 18) and "
            "'entry_index' (the entry the reply "
            "belongs to)")
    if reply_index < 0 or entry_index < 0:
        raise ToolError(
            "player_dialog_reply indices must be >= 0")
    timeout = float(args.get("timeout") or 6.0)
    try:
        res = CTX.player.dialog_reply_witnessed(
            oid, reply_index, entry_index,
            timeout=timeout)
    except SessionError as e:
        raise ToolError(str(e))
    lines = [
        f"Dialog reply sent on the player session "
        f"(wire message 20/03, target object "
        f"0x{oid:08x}, reply full-index {reply_index} "
        f"of entry {entry_index})."]
    if not res["advanced"]:
        lines.append(
            f"No dialog advance within {timeout:g} s "
            f"(new message kinds: "
            f"{res['kinds'] or 'none'}). That is not "
            "proof the send failed; check a conversation "
            "is open with this target and that the "
            "indices are the full-RepliesList index and "
            "current entry, then retry.")
        return _text("\n".join(lines))
    has_dialog = any(f["major"] == 20
                     for f in res["frames"])
    if res.get("echo_witnessed") and not has_dialog:
        lines.append(
            f"Reply accepted within "
            f"{res['elapsed_s']} s: the (9,12) "
            "reply-accepted echo arrived with no "
            "(20,x) pair after it - the conversation "
            "likely closed (exit reply). "
            f"{len(res['frames'])} non-baseline "
            "frame(s) follow.")
    else:
        lines.append(
            f"Conversation advanced within "
            f"{res['elapsed_s']} s: "
            f"{len(res['frames'])} non-baseline "
            "frame(s)"
            + ("; the (9,12) reply-accepted echo "
               "is among them"
               if res.get("echo_witnessed") else "")
            + ". Read them before the next selection "
            "- a visible-position index advances to "
            "the wrong entry instead of failing "
            "(pass 18).")
    for f in res["frames"]:
        lines.append(
            f"  ({f['major']}, {f['minor']}) at "
            f"+{f['at_s']} s, {len(f['body_hex']) // 2} "
            f"bytes: {f['body_hex']}")
    return _text("\n".join(lines))

def tool_player_rest(args):
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        CTX.player.rest()
    except SessionError as e:
        raise ToolError(str(e))
    timeout = float(args.get("timeout") or 3.0)
    t0 = time.time()
    seen = None
    while time.time() - t0 < timeout:
        for t in CTX.player.perception_snapshot() \
                ["server_texts"]:
            if t["text"] not in before \
                    and "rest" in t["text"].lower():
                seen = t["text"]
                break
        if seen:
            break
        time.sleep(0.25)
    lines = [
        "Rest sent on the player session (wire message "
        "6/0D, empty body). Live-proven 2026-12-06: the "
        "spike answered \"You have begun to rest\" "
        "(INTERACT.md)."]
    if seen:
        lines.append(f"Server witness: \"{seen}\" "
                     "arrived within the watch window.")
    else:
        lines.append(
            f"No rest server text within {timeout:g} s - "
            "the send is queued regardless. Rest is a "
            "timed process: completion (HP / spell uses "
            "restored) lands seconds later and is "
            "witnessed in the saved .bic after logout, "
            "not on the wire.")
    return _text("\n".join(lines))


def tool_player_respawn(args):
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        CTX.player.respawn()
    except SessionError as e:
        raise ToolError(str(e))
    timeout = float(args.get("timeout") or 5.0)
    t0 = time.time()
    fresh = []
    while time.time() - t0 < timeout:
        fresh = [t["text"] for t in
                 CTX.player.perception_snapshot()
                 ["server_texts"]
                 if t["text"] not in before]
        if fresh:
            break
        time.sleep(0.25)
    lines = [
        "Respawn sent on the player session (wire "
        "message 25/01, DeathRespawn, empty body - the "
        "death panel Respawn button). Only meaningful "
        "while dead: the server fires OnPlayerRespawn "
        "(HABD penalty + teleport to the respawn "
        "point)."]
    if fresh:
        lines.append("New server text within the watch "
                     "window:")
        lines.extend(f"  {t}" for t in fresh[-5:])
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "not proof of failure (there is no reply "
            "frame). Witness the location record / HP "
            "instead.")
    return _text("\n".join(lines))


def tool_player_door_state(args):
    try:
        oid = int(args.get("object_id"))
        animation = int(args.get("animation"))
    except (TypeError, ValueError):
        raise ToolError("player_door_state needs integer "
                        "'object_id' (the door's game "
                        "object id) and integer "
                        "'animation' (the WORD selector; "
                        "the open/close enum is "
                        "probe-settled, INTERACT.md)")
    if not 0 <= animation <= 0xFFFF:
        raise ToolError("'animation' must fit a WORD "
                        "(0..65535)")
    try:
        CTX.player.change_door_state(oid, animation)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        "ChangeDoorState sent on the player session "
        f"(wire message 6/03, door object 0x{oid:08x}, "
        f"animation WORD {animation}). The handler "
        "queues AddCloseDoorAction with that selector; "
        "there is no reply frame and no queue witness. "
        "Witness the door state server-side (bridge "
        "inspect open:/locked:) or in the object "
        "stream. Live evidence 2026-12-11: player_use "
        "on an already-open door walks to it but does "
        "not close it, so closing rides this verb.")


def tool_player_area_loaded_reanswer(args):
    snap = CTX.player.perception_snapshot()["stream"]
    ticks_before = snap["ticks_54_2"]
    answers_before = getattr(
        CTX.player, "area_loaded_answers", None)
    try:
        CTX.player.area_loaded_reanswer()
    except SessionError as e:
        raise ToolError(str(e))
    timeout = float(args.get("timeout") or 10.0)
    t0 = time.time()
    ticks_after = ticks_before
    while time.time() - t0 < timeout:
        ticks_after = CTX.player.perception_snapshot(
            )["stream"]["ticks_54_2"]
        if ticks_after > ticks_before:
            break
        time.sleep(0.25)
    answers_after = getattr(
        CTX.player, "area_loaded_answers", None)
    lines = [
        "Manual AreaLoaded re-answer sent on the player "
        "session (wire message 4/03, bare form). "
        f"(54, 2) ticks {ticks_before} -> {ticks_after} "
        f"within {timeout:g} s."]
    if answers_before is not None:
        lines.append(
            f"area_loaded_answers {answers_before} -> "
            f"{answers_after}.")
    if ticks_before > 0:
        lines.append(
            "Ticks were already nonzero before the fire; "
            "seat was placed, not in entry limbo, so "
            "this fire is a harmless no-verdict (live "
            "2026-12-12 glimmer seat: answers 2 -> 3, "
            "ticks kept climbing).")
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
    try:
        spell_id = int(args.get("spell_id"))
    except (TypeError, ValueError):
        raise ToolError("player_cast needs integer "
                        "'spell_id' - the spell's rules id "
                        "(Mage Armor is 102)")
    try:
        multi_class = int(args.get("multi_class") or 0)
        domain_level = int(args.get("domain_level") or 0)
        meta_type = int(args.get("meta_type") or 0)
        flags = int(args.get("flags") or 0)
        spell_target_type = int(
            args.get("spell_target_type") or 0)
    except (TypeError, ValueError):
        raise ToolError("player_cast numeric arguments must "
                        "be integers: multi_class, "
                        "domain_level, meta_type, flags, "
                        "spell_target_type")
    target = args.get("target")
    if target is not None:
        try:
            target = int(target)
        except (TypeError, ValueError):
            raise ToolError("player_cast 'target' must be an "
                            "integer object id")
    position = args.get("position")
    if position is not None:
        try:
            position = tuple(float(v) for v in position)
            if len(position) != 3:
                raise ValueError
        except (TypeError, ValueError):
            raise ToolError("player_cast 'position' must be "
                            "[x, y, z] numbers")
    if flags & 0x01 and target is None:
        raise ToolError("player_cast flags HAS_TARGET (0x1) "
                        "needs 'target' - the target's "
                        "object id")
    if flags & 0x02 and position is None:
        raise ToolError("player_cast flags HAS_POSITION "
                        "(0x2) needs 'position' - [x, y, z]")
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        settle = CTX.player.cast_spell(
            spell_id, multi_class, domain_level, meta_type,
            flags, target, position, spell_target_type)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    waited = (settle or {}).get("waited_s") or 0.0
    age = (settle or {}).get("age_s")
    timeout = float(args.get("timeout") or 4.0)
    t0 = time.time()
    seen = None
    while time.time() - t0 < timeout:
        for t in CTX.player.perception_snapshot() \
                ["server_texts"]:
            if t["text"] not in before:
                seen = t["text"]
                break
        if seen:
            break
        time.sleep(0.25)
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
            f"20 s with margin, cast-only).")
    if seen:
        lines.append(f"New server text within the watch "
                     f"window: \"{seen}\".")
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
    try:
        spell_id = int(args.get("spell_id"))
    except (TypeError, ValueError):
        raise ToolError("player_cast_spell_like needs "
                        "integer 'spell_id' - the spell's "
                        "rules id")
    try:
        caster_level = int(args.get("caster_level") or 0)
        flags = int(args.get("flags") or 0)
    except (TypeError, ValueError):
        raise ToolError("player_cast_spell_like numeric "
                        "arguments must be integers: "
                        "caster_level, flags")
    target = args.get("target")
    if target is not None:
        try:
            target = int(target)
        except (TypeError, ValueError):
            raise ToolError("player_cast_spell_like "
                            "'target' must be an integer "
                            "object id")
    position = args.get("position")
    if position is not None:
        try:
            position = tuple(float(v) for v in position)
            if len(position) != 3:
                raise ValueError
        except (TypeError, ValueError):
            raise ToolError("player_cast_spell_like "
                            "'position' must be [x, y, z] "
                            "numbers")
    if flags & 0x01 and target is None:
        raise ToolError("player_cast_spell_like flags "
                        "HAS_TARGET (0x1) needs 'target' - "
                        "the target's object id")
    if flags & 0x02 and position is None:
        raise ToolError("player_cast_spell_like flags "
                        "HAS_POSITION (0x2) needs "
                        "'position' - [x, y, z]")
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        settle = CTX.player.cast_spell_like_ability(
            spell_id, caster_level, flags, target,
            position)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    waited = (settle or {}).get("waited_s") or 0.0
    age = (settle or {}).get("age_s")
    timeout = float(args.get("timeout") or 4.0)
    t0 = time.time()
    seen = None
    while time.time() - t0 < timeout:
        for t in CTX.player.perception_snapshot() \
                ["server_texts"]:
            if t["text"] not in before:
                seen = t["text"]
                break
        if seen:
            break
        time.sleep(0.25)
    lines = [
        f"Spell-like cast sent on the player session "
        f"(wire message 6/23, spell {spell_id}, caster "
        f"level {caster_level}, flags 0x{flags:02x}). "
        f"Spec-pinned (CAST_REST_RESEARCH.md), NOT yet "
        f"live-proven - this tool is the probe vehicle. "
        f"This is the item/talent cast path; memorized "
        f"spells ride player_cast (6/12)."]
    if waited > 0:
        age_txt = (f"{age:.1f} s after in-world entry"
                   if age is not None else "after entry")
        lines.append(
            f"Post-login settle: waited {waited:.1f} s "
            f"before sending, so the cast went out "
            f"{age_txt} (same cast-family settle as "
            f"player_cast).")
    if seen:
        lines.append(f"New server text within the watch "
                     f"window: \"{seen}\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "the send is queued regardless. Refusals on "
            "this path are silent or feedback messages; "
            "there is no deny frame, so no text is not "
            "proof of failure. Witness the effect / "
            "item charges / talent uses server-side or "
            "in the saved .bic after logout.")
    return _text("\n".join(lines))


def tool_player_memorize(args):
    try:
        spell_id = int(args.get("spell_id"))
    except (TypeError, ValueError):
        raise ToolError("player_memorize needs integer "
                        "'spell_id' - the spell's rules id "
                        "(Mage Armor is 102)")
    try:
        spell_slot = int(args.get("spell_slot"))
    except (TypeError, ValueError):
        raise ToolError("player_memorize needs integer "
                        "'spell_slot' - the spellbook slot "
                        "index (0-based within the spell's "
                        "level)")
    try:
        multi_class = int(args.get("multi_class") or 0)
        domain_level = int(args.get("domain_level") or 0)
        meta_type = int(args.get("meta_type") or 0)
    except (TypeError, ValueError):
        raise ToolError("player_memorize numeric arguments "
                        "must be integers: multi_class, "
                        "domain_level, meta_type")
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        CTX.player.memorize_spell(
            spell_id, spell_slot, multi_class,
            domain_level, meta_type)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    timeout = float(args.get("timeout") or 4.0)
    t0 = time.time()
    seen = None
    while time.time() - t0 < timeout:
        for t in CTX.player.perception_snapshot() \
                ["server_texts"]:
            if t["text"] not in before:
                seen = t["text"]
                break
        if seen:
            break
        time.sleep(0.25)
    lines = [
        f"Memorize sent on the player session (wire "
        f"message 6/10, spell {spell_id} into slot "
        f"{spell_slot}, class index {multi_class}). "
        f"Spec-pinned (CAST_REST_RESEARCH.md); the "
        f"memorize is NOT yet live-proven - this tool "
        f"is the probe vehicle."]
    if seen:
        lines.append(f"New server text within the watch "
                     f"window: \"{seen}\".")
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


def tool_player_unmemorize(args):
    try:
        spell_level = int(args.get("spell_level"))
    except (TypeError, ValueError):
        raise ToolError("player_unmemorize needs integer "
                        "'spell_level' - the spell level "
                        "of the slot to clear (0-based; "
                        "Mage Armor is level 1)")
    try:
        spell_slot = int(args.get("spell_slot"))
    except (TypeError, ValueError):
        raise ToolError("player_unmemorize needs integer "
                        "'spell_slot' - the spellbook slot "
                        "index (0-based within the spell "
                        "level)")
    try:
        multi_class = int(args.get("multi_class") or 0)
    except (TypeError, ValueError):
        raise ToolError("player_unmemorize numeric "
                        "arguments must be integers: "
                        "multi_class")
    before = {t["text"] for t in
              CTX.player.perception_snapshot()
              ["server_texts"]}
    try:
        CTX.player.unmemorize_spell(
            spell_level, spell_slot, multi_class)
    except SessionError as e:
        raise ToolError(str(e))
    except ValueError as e:
        raise ToolError(str(e))
    timeout = float(args.get("timeout") or 4.0)
    t0 = time.time()
    seen = None
    while time.time() - t0 < timeout:
        for t in CTX.player.perception_snapshot() \
                ["server_texts"]:
            if t["text"] not in before:
                seen = t["text"]
                break
        if seen:
            break
        time.sleep(0.25)
    lines = [
        f"Unmemorize sent on the player session (wire "
        f"message 6/11, level {spell_level} slot "
        f"{spell_slot}, class index {multi_class}). "
        f"Spec-pinned (CAST_REST_RESEARCH.md); the "
        f"unmemorize is NOT yet live-proven - this "
        f"tool is the probe vehicle."]
    if seen:
        lines.append(f"New server text within the watch "
                     f"window: \"{seen}\".")
    else:
        lines.append(
            f"No new server text within {timeout:g} s - "
            "the send is queued regardless. Refusals on "
            "this path are silent or feedback messages; "
            "there is no deny frame, so no text is not "
            "proof of failure. The unmemorize is "
            "witnessed in the saved .bic after logout "
            "(the memorized entry gone from the list), "
            "not on the wire.")
    return _text("\n".join(lines))


def _party_object_id(args):
    try:
        return int(args.get("object_id"))
    except (TypeError, ValueError):
        raise ToolError("needs 'object_id': the other "
                        "character's game object id (from "
                        "the roster)")


def tool_player_invite(args):
    oid = _party_object_id(args)
    try:
        CTX.player.party_invite(oid)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Party invitation queued on the player session "
        f"(wire message 14/9 to object 0x{oid:08x}, sent on "
        "the next hold-loop tick). The character joins when "
        "it accepts (player_accept on its session).")


def tool_player_accept(args):
    oid = _party_object_id(args)
    try:
        CTX.player.party_accept(oid)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Party accept queued on the player session (wire "
        f"message 14/12, inviter object 0x{oid:08x}, sent on "
        "the next hold-loop tick).")


def tool_player_party_transfer(args):
    oid = _party_object_id(args)
    try:
        CTX.player.party_transfer(oid)
    except SessionError as e:
        raise ToolError(str(e))
    return _text(
        f"Party leadership transfer queued on the player "
        f"session (wire message 14/8 to object 0x{oid:08x}, "
        "sent on the next hold-loop tick). Sender must be "
        "the current leader; witness via player_party_list "
        "and party_say on both seats.")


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
                       "environment, never from the repo.",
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
                       "200); 'raw' adds each message's raw "
                       "hex.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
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
                       "200); 'raw' adds each message's raw "
                       "hex.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {"type": "integer"},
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
                       "corrected.",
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
                       "configuration, or with wire=true, "
                       "it sends the wire WalkTo (6/1, "
                       "23-byte handler-pinned body) and "
                       "watches shout echoes (PLAYER.md, "
                       "Movement).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number"},
                "timeout": {"type": "number"},
                "wire": {"type": "boolean"},
            },
            "required": ["x", "y"],
        },
        "handler": tool_player_move,
    },
    {
        "name": "player_drive",
        "description": "Drive the player session's "
                       "character to (x, y) in the "
                       "current area via DriveControl "
                       "(wire 6/0x1D, WASD drive mode): "
                       "streams direction+heading sends "
                       "at ~4 Hz, action 51 executes "
                       "server-side (SetPosition), abort "
                       "sent on finish. Live-proven "
                       "2026-12-12 (INTERACT.md). "
                       "'area_oid' is REQUIRED: the "
                       "exact current area server oid "
                       "(small oid; perception area "
                       "records are not wire oids, a "
                       "wrong oid queues nothing "
                       "silently).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "x": {"type": "number"},
                "y": {"type": "number"},
                "area_oid": {"type": "integer"},
                "timeout": {"type": "number"},
            },
            "required": ["x", "y", "area_oid"],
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
        "name": "player_invite",
        "description": "Invite an in-world character to the "
                       "player session's party (wire message "
                       "14/9 carrying the invitee's game object "
                       "id; object ids come from the roster). "
                       "The character joins when it accepts. "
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
                       "player session (wire message 14/12 "
                       "carrying the inviter's game object id). "
                       "Requires the player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_accept,
    },
    {
        "name": "player_party_transfer",
        "description": "Transfer party leadership on the "
                       "player session to the party member "
                       "with the given game object id (wire "
                       "message 14/8; minor desk-pinned "
                       "2026-12-11 from the party handler "
                       "jump table). Sender must be the "
                       "current leader. Requires the player "
                       "session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {"object_id": {"type": "integer"}},
            "required": ["object_id"],
        },
        "handler": tool_player_party_transfer,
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
                       "bit byte: left_click (0x40, the "
                       "plain GUI click, default), radial "
                       "(0x00), close_inventory (0x80); "
                       "'bit_byte' may name the same three "
                       "values directly. The both-bits form "
                       "0xC0 is refused by construction - it "
                       "takes the handler's close-inventory "
                       "branch and queues nothing "
                       "(INTERACT.md pass 3). The tool "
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
        },
        "handler": tool_player_examine,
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
        "name": "player_respawn",
        "description": "Respawn the player session's "
                       "dead character (wire message "
                       "25/01, DeathRespawn, empty body "
                       "- the death panel Respawn "
                       "button; issue #43). Only "
                       "meaningful while dead: the "
                       "server fires OnPlayerRespawn "
                       "(HABD: 5% XP / 10% GP penalty, "
                       "teleport to the respawn point). "
                       "There is no reply frame; the "
                       "tool watches briefly for new "
                       "server text and reports it, and "
                       "no text is not proof of "
                       "failure - witness the location "
                       "record / HP. Requires the "
                       "player session in-world.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout": {"type": "number"},
            },
        },
        "handler": tool_player_respawn,
    },
    {
        "name": "player_door_state",
        "description": "Drive a door's state directly "
                       "from the player session (wire "
                       "message 6/03, ChangeDoorState: "
                       "OBJECTID + WORD animation "
                       "selector, queued server-side "
                       "as AddCloseDoorAction; issue "
                       "#12). 'object_id' is the "
                       "door's game object id; "
                       "'animation' is the raw WORD "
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
        "description": "Cast a spell-like ability from "
                       "the player session's in-world "
                       "character (wire message 6/23, "
                       "CastSpellLikeAbility) - the item "
                       "\"Cast Spell\" property / talent "
                       "path, NOT the memorized-cast path "
                       "(that is player_cast, 6/12). "
                       "'spell_id' is the spell's rules "
                       "id; 'caster_level' is the BYTE "
                       "caster level the GUI sends for "
                       "the talent/item; 'flags' selects "
                       "the target form (0 = self, 0x1 = "
                       "target object id in 'target', "
                       "0x2 = ground position in "
                       "'position'). Builder spec-pinned "
                       "against the Input handler's read "
                       "sequence (CAST_REST_RESEARCH.md); "
                       "NOT yet live-proven - this tool "
                       "is the probe vehicle. Same "
                       "post-login settle as player_cast. "
                       "Refusals are silent or feedback "
                       "messages - no deny frame; witness "
                       "the effect / item charges / "
                       "talent uses server-side or in "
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
            "required": ["spell_id", "caster_level"],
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
        "name": "player_unmemorize",
        "description": "Clear a memorized spellbook "
                       "slot from the player session's "
                       "in-world character (wire message "
                       "6/11, UnMemorizeSpell), the "
                       "inverse of player_memorize. "
                       "'spell_level' is the spell level "
                       "of the slot (0-based; Mage Armor "
                       "is level 1); 'spell_slot' is the "
                       "spellbook slot index (0-based "
                       "within the level); 'multi_class' "
                       "is the class-list index (0 for a "
                       "single-class character). The "
                       "builder is spec-pinned against "
                       "the Input handler's read "
                       "sequence (CAST_REST_RESEARCH.md); "
                       "the tool itself is NOT yet "
                       "live-proven. Refusals are silent "
                       "or feedback messages - there is "
                       "no deny frame, so the tool "
                       "watches briefly for any new "
                       "server text and reports it; no "
                       "text is not proof of failure. "
                       "The unmemorize is witnessed in "
                       "the saved .bic after logout (the "
                       "memorized entry gone from the "
                       "list), not on the wire. Requires "
                       "the player session in-world.",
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
