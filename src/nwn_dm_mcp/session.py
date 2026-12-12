"""Session core: raw transport (NWNSession) plus a managed,
thread-held DM session (DMSession) for the MCP server.

The login + hold behaviour mirrors the gate-verified prototype
flow (prototype/dm_client.py run_gate):

  handshake (BNK1..BNK4, NULL PSK) -> fresh BNCS -> BNCR -> BNVS
  -> BNVR -> settings-flood replay -> vault character list
  (P 11 02) -> character select (p 11 03) + entry request
  (p 02 0f) -> in-world on P 31 03, held by control-frame
  ping-pong (~1.5 s) plus DATA acks. See INWORLD.md for what
  is proven about the entry leg and what still blocks it
  server-side.

The client connects to whatever host and port the operator
configures; there is no port-based refusal.
"""
import os
import queue
import socket
import struct
import threading
import time
import zlib
from collections import deque

from . import hydrogen
from .events import join_event, party_event, qualify_chat
from .hydrogen import XXClient, secretbox_decrypt, secretbox_encrypt
from .poll import poll_server
from .protocol import (BNCS_CONN_BYTE_PLAYER, BNVR_CODES,
                       CHAT_CHANNELS, OBJECT_INVALID,
                       PLAYER_CTX, PLAY_MODULE_LIST_REQUEST,
                       build_bncs, build_bnvs,
                       build_character_select, build_chat_shout,
                       build_chat_tell, build_cheat_runscript,
                       build_dm_chat, build_dm_goto,
                       build_dm_select,
                       build_dm_heal, build_dm_kill,
                       build_dm_setvar_int,
                       build_frame,
                       build_frame_multi,
                       build_input_abort_drive_control,
                       build_input_cast_spell,
                       build_input_cast_spell_like_ability,
                       build_input_drive_control,
                       build_input_change_door_state,
                       build_dialog_reply,
                       build_input_dialog,
                       build_input_examine,
                       build_input_memorize_spell,
                       build_input_unmemorize_spell,
                       build_death_respawn,
                       build_input_rest,
                       build_input_use_object,
                       build_input_walk_to, build_levelup_begin,
                       build_levelup_submission, build_login_ifo,
                       build_login_load_character,
                       build_login_new_character,
                       build_party_accept, build_party_chat,
                       build_party_invite, build_party_transfer,
                       build_player_bnvs, build_player_chat,
                       bnvs_strings, bnvs_strings_player,
                       frame_checksum,
                       parse_bncr, parse_bnvr,
                       parse_character_list, parse_chat_message,
                       parse_examine_reply,
                       parse_feedback_message, parse_frame,
                       parse_object_update, parse_party_list,
                       parse_play_module_character)

# Post-login settle before casting (CAST_REST_RESEARCH.md):
# the 2026-12-07 bisect pinned the threshold at (12, 15] s
# after in-world entry - a cast sent earlier dies inside
# AddCastSpellActions at TGTNULL (GetGameObject returns NULL
# for the seat's own oid); casts at 15 s and 20 s queue and
# execute, spending the slot. 20 s carries margin over the
# 15 s minimum. Cast-only: the settled Use probes (Dec 7)
# showed Use queues but never executes, so there is no
# general post-login settle - use / rest / memorize send
# immediately.
CAST_SETTLE_SECONDS = 20.0


class SessionError(Exception):
    """A session operation failed; message is safe to show."""


def iter_message_kinds(payload: bytes):
    """Yield (dir, major, minor) for each message in a frame
    payload. Messages are [dir][major][minor][u32 LE length] +
    body, the length counting everything after the dir byte, so
    a message spans 1 + length bytes. Walking matters: a server
    frame can bundle several messages, and the character message
    is not always the first one - checking only the first message
    misses in-world transitions."""
    pos, n = 0, len(payload)
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        yield payload[pos], payload[pos + 1], payload[pos + 2]
        pos += 1 + mlen


def _buffer_frame_ids(buf: bytes):
    """Yield the frame id of every frame in a received
    buffer. A datagram can batch several frames (later
    headers carry zeroed id fields, read as 0); the walk
    steps by the [10:12] length, with fragment frames
    (the compressed forms) running to the end of the
    buffer when their length field is 0."""
    pos, n = 0, len(buf)
    while pos + 12 <= n and buf[0] == 0x4D:
        ftype = buf[pos + 7]
        lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
        if (ftype & 0x3F) in (0x0F, 0x08) and lenf == 0:
            plen = n - (pos + 12)
        else:
            plen = lenf
        if plen < 0 or pos + 12 + plen > n:
            return
        yield int.from_bytes(buf[pos + 3:pos + 5], "big")
        pos += 12 + plen


class NWNSession:
    """Raw encrypted transport to one server (one kx session)."""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(timeout)
        self.kx = None
        self.session_id = None
        # Net-layer compression (INTERACT.md pass 9): the
        # server compresses large server->client messages
        # with one zlib stream per connection (the
        # CNetLayerWindow deflate/inflate pair, reset only
        # when the window is initialized). A compressed
        # message arrives as a frame of type 0x0F - payload
        # [u32 LE uncompressed size] + deflate bytes - plus
        # type 0x08 continuation fragments when the
        # compressed form spans several frames ([8:10]
        # counts the message's frames). The stream is
        # persistent: later messages back-reference earlier
        # plaintext, so a repeated 342-byte ExamineGui panel
        # arrives as an 11-byte fragment. Type 0x0E is the
        # standalone form: a complete fresh zlib stream in
        # one frame. The 0x40 bit on any of these (0x4F /
        # 0x48 / 0x4E) marks the reliable-window copy: the
        # server retransmits unacknowledged frames with it
        # set, so expansions are deduplicated by frame id -
        # a retransmitted persistent segment fed twice
        # would desync the stream. recv_plaintext expands
        # compressed messages back into plain data frames
        # carrying the inflated bundle, in receive order,
        # so every consumer sees the traffic the GUI
        # client sees.
        self._zobj = zlib.decompressobj()
        self._zseg = None    # open segment's deflate bytes
        self._zsize = 0      # announced uncompressed size
        self._zfrags = 0     # continuation fragments owed
        self._zhdr = None    # the start frame's header
        self._zfid = 0       # the start frame's id
        self._znext = 0      # next continuation id expected
        self._zseen = set()  # expanded frame ids (dedup)
        self._zseen_order = deque()
        self.z_messages = 0  # compressed messages expanded
        self.z_errors = 0    # segments that failed to inflate

    @property
    def local_port(self) -> int:
        return self.sock.getsockname()[1]

    def _send(self, data: bytes):
        self.sock.sendto(data, self.addr)

    def _recv(self) -> bytes:
        data, _ = self.sock.recvfrom(65535)
        return data

    def handshake(self):
        """BNK1..BNK4 with a fresh random static keypair, NULL PSK."""
        pk, sk = hydrogen.keygen()
        self.kx = XXClient(pk, sk, psk=None)
        self._send(b"BNK1" + self.kx.packet1())
        resp = self._recv()
        assert resp[:4] == b"BNK2" and len(resp) == 84, resp[:8]
        packet3 = self.kx.finish(resp[4:])
        self._send(b"BNK3" + packet3)
        resp = self._recv()
        assert resp[:4] == b"BNK4" and len(resp) == 8, resp[:8]
        self.session_id = resp[4:8]
        return self.kx.session

    def send_plaintext(self, plain: bytes):
        tx = self.kx.session[1]
        cipher = secretbox_encrypt(plain, 0, PLAYER_CTX, tx)
        self._send(b"\x49" + self.session_id + cipher)

    def recv_plaintext(self, timeout: float = None) -> bytes:
        if timeout is not None:
            self.sock.settimeout(timeout)
        data = self._recv()
        assert data[0] == 0x49 and data[1:5] == self.session_id
        rx = self.kx.session[0]
        plain = secretbox_decrypt(data[5:], 0, PLAYER_CTX, rx)
        return self._expand_compressed(plain)

    def _expand_compressed(self, buf: bytes) -> bytes:
        """Expand net-layer compressed frames in a received
        buffer (see __init__): 0x0F start frames and their
        0x08 continuations are replaced, in place, by one
        plain data frame carrying the inflated message
        bundle; 0x0E standalone frames inflate through a
        fresh stream the same way. The 0x40 bit (0x4F /
        0x48 / 0x4E) is the reliable-window copy of a
        frame: expansions are deduplicated by frame id,
        and a continuation is only accepted with the next
        sequential id of the open segment, so a
        retransmission can neither re-dispatch a message
        nor corrupt the persistent stream. A datagram can
        batch several frames; the walk steps frame to
        frame by the [10:12] length (fragment frames carry
        length 0 and run to the end of the buffer).
        Buffers with no compressed frames are returned
        unchanged, and on any framing surprise the
        un-walked remainder passes through verbatim -
        receive never does worse than the pre-fix client,
        which silently dropped every compressed frame
        (the ExamineGui death, INTERACT.md passes 1-8)."""
        if len(buf) < 12 or buf[0] != 0x4D:
            return buf
        out = None
        pos = 0
        n = len(buf)
        while pos + 12 <= n:
            fid = int.from_bytes(buf[pos + 3:pos + 5], "big")
            ftype = buf[pos + 7]
            base = ftype & 0x3F
            total = int.from_bytes(buf[pos + 8:pos + 10], "big")
            lenf = int.from_bytes(buf[pos + 10:pos + 12], "big")
            if base in (0x0F, 0x08) and lenf == 0:
                plen = n - (pos + 12)
            else:
                plen = lenf
            if plen < 0 or pos + 12 + plen > n:
                break
            payload = buf[pos + 12:pos + 12 + plen]
            if base == 0x0F and len(payload) >= 4:
                if out is None:
                    out = bytearray(buf[:pos])
                if fid and fid in self._zseen:
                    # Reliable-window retransmission of a
                    # segment already expanded: drop it and
                    # leave no segment open for its
                    # continuations.
                    self._zseg = None
                else:
                    self._zhdr = bytes(buf[pos:pos + 12])
                    self._zfid = fid
                    self._zsize = int.from_bytes(
                        payload[:4], "little")
                    self._zseg = bytearray(payload[4:])
                    self._zfrags = max(0, total - 1)
                    self._znext = (fid + 1) & 0xFFFF
                    if self._zfrags == 0:
                        self._emit_segment(out)
            elif base == 0x08 and self._zseg is not None \
                    and fid == self._znext:
                if out is None:
                    out = bytearray(buf[:pos])
                self._zseg += payload
                self._zfrags -= 1
                self._znext = (fid + 1) & 0xFFFF
                if self._zfrags <= 0:
                    self._emit_segment(out)
            elif base == 0x0E and len(payload) >= 4:
                if out is None:
                    out = bytearray(buf[:pos])
                if not fid or fid not in self._zseen:
                    self._emit_standalone(out, buf[pos:pos + 12],
                                          fid, payload)
            elif out is not None:
                out += buf[pos:pos + 12 + plen]
            pos += 12 + plen
        if out is None:
            return buf
        out += buf[pos:]
        return bytes(out)

    def _note_expanded(self, fid):
        if not fid:
            return
        self._zseen.add(fid)
        self._zseen_order.append(fid)
        while len(self._zseen_order) > 1024:
            self._zseen.discard(self._zseen_order.popleft())

    def _emit_bundle(self, out: bytearray, hdr_src: bytes,
                     bundle: bytes):
        """Append a plain data frame carrying an inflated
        bundle. The frame keeps the compressed frame's
        id/ack (and its 0x40 in-world bit as 0x4A), so the
        hold loop's dispatch and ack bookkeeping see the
        frame the GUI client would have seen."""
        hdr = bytearray(hdr_src)
        hdr[7] = 0x4A if hdr[7] & 0x40 else 0x0A
        hdr[8:10] = (1).to_bytes(2, "big")
        hdr[10:12] = (len(bundle) & 0xFFFF).to_bytes(2, "big")
        frame = bytes(hdr) + bundle
        csum = frame_checksum(frame)
        out += frame[:1] + csum.to_bytes(2, "big") + frame[3:]

    def _emit_segment(self, out: bytearray):
        """Inflate the completed segment through the
        connection's persistent zlib stream."""
        seg = bytes(self._zseg)
        self._zseg = None
        try:
            bundle = self._zobj.decompress(seg)
        except zlib.error:
            # A lost fragment desyncs the stream for good;
            # count it and keep receiving rather than kill
            # the session's hold loop.
            self.z_errors += 1
            return
        if len(bundle) != self._zsize:
            self.z_errors += 1
        self.z_messages += 1
        self._note_expanded(self._zfid)
        self._emit_bundle(out, self._zhdr, bundle)

    def _emit_standalone(self, out: bytearray, hdr: bytes,
                         fid: int, payload: bytes):
        """Inflate a standalone (0x0E) compressed frame:
        [u32 size] + a complete fresh zlib stream."""
        size = int.from_bytes(payload[:4], "little")
        try:
            bundle = zlib.decompressobj().decompress(payload[4:])
        except zlib.error:
            self.z_errors += 1
            return
        if len(bundle) != size:
            self.z_errors += 1
        self.z_messages += 1
        self._note_expanded(fid)
        self._emit_bundle(out, hdr, bundle)

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class DMSession:
    """One managed DM session: connect() blocks until in-world,
    then a background thread holds the session until disconnect().
    All post-login sends happen on the hold thread, so frame-id
    allocation stays single-threaded (chat goes through a queue).
    """

    # Subclass hooks: the player session enters the world by a
    # different route and may legitimately stay connected in
    # the character-list lobby (PLAYER.md).
    _require_in_world = True
    # The DM fail-fast in connect() (a configured character
    # is required) applies to the DM session only: a player
    # session legitimately defaults to the first listed
    # character.
    _character_required = True
    # Delay between the character load going out and the
    # (3, 2) ModuleLoaded message that follows it (see
    # _tick). The live probes that established the message
    # sent it seconds after the load; one second keeps the
    # load itself fully dispatched first.
    MODULE_LOADED_DELAY_S = 1.0

    def __init__(self):
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._in_world_evt = threading.Event()
        self._chat_queue = queue.Queue()
        self._raw_queue = queue.Queue()
        self._thread = None
        self._sess = None
        # public-ish state, read via status()
        self.state = "disconnected"
        self.host = None
        self.port = None
        self.account = None
        self.server_name = None
        self.module = None
        self.connected_at = None
        self.in_world_at = None
        self.server_status_at = None
        self.last_error = None
        self.frames_in = 0
        self.frames_out = 0
        self.chats_sent = 0
        # character-list / entry state (INWORLD.md): after the
        # flood the server sends the DM vault character list
        # (P 11 02); when it names a character the session
        # selects it (p 11 03) and asks to enter the world
        # with the staged character (p 02 0f,
        # Login_LoginIFOCharacter, empty body).
        self.characters = []
        # PlayModule roster (31, 03): object_id -> entry dict
        # with a seen_at stamp. Filled from the join-time push
        # and from dm_roster pulls; see _record_roster.
        self.roster = {}
        # Incoming party traffic (major 14 messages and party
        # chat (9, 6)), recorded as (major, minor, body) by
        # _record_party: the witness that grouping happened.
        self.party_messages = []
        # Incoming chat (major 9), parsed by _record_chat into
        # a bounded ring, newest last: what this session has
        # heard. This is the receiving half of chat - the
        # witness that another seat's sent chat was delivered
        # (AUTH.md SS7).
        self.chat_log = deque(maxlen=200)
        self._chat_seq = 0
        # Server text messages (18, 0x0b): module/server
        # texts pushed to the seat (on-enter notices,
        # feedback strings), recorded by
        # _record_server_messages. Part of the perception
        # record: the module layer can reach a protocol
        # seat with text even though no object stream
        # follows (2026-12-03 census).
        self.server_messages = deque(maxlen=50)
        # The game-object stream (5, 1), decoded by
        # _record_object_stream into a per-object table:
        # object_id -> {kind, wire_oid, position, target,
        # seen_at, updates}. The stream is elicited by
        # (3, 2) ModuleLoaded after the load (see _tick);
        # its records are event-driven - an entry sync for
        # the area's objects, then an update per change -
        # so an entry here is where the object was when it
        # last changed, not a live feed (PLAYER.md,
        # Perception).
        self.object_stream = {}
        self.object_stream_messages = 0
        # Recent (5, 1) UpdateObject records carrying a
        # mask-0x40 group, kept as witness events for the
        # interaction verbs: {received_at, object_id, mask,
        # oids}, where oids is every DWORD in the message
        # body masked to roster form. The use action-state
        # record (mask 0x42) embeds its target's oid in the
        # undecoded 0x40 group (INTERACT.md pass 3), so
        # membership in oids is how a queued use names its
        # target on the wire.
        self.object_update_events = deque(maxlen=100)
        # Post-AreaLoaded housekeeping ticks (54, 2),
        # counted by _record_server_messages. The stream
        # starts only after the client answers (4, 3); the
        # 5-byte body carries no object or position data.
        self.stream_ticks = 0
        self._area_loaded_sent = False
        # Seat event emission (events.py): when configured,
        # the recorders below hand qualifying items to the
        # sink the moment they are parsed - the frame-time
        # event stream a wake hook long-polls. Unconfigured
        # (the default) the session records exactly as before.
        # Set via configure_events(); survives reconnects.
        self.event_config = None
        self.event_sink = None
        self.selected_character = None
        # Own game object id, pinned at in-world entry (see
        # _pin_own_object_id): name-matching the roster is
        # ambiguous when two seats share a character name
        # (2026-12-11: rig taptest3 and Tharivol both
        # "Tharivol Ironhelm" -- the rig advertised
        # Tharivol's oid as its own and the party accept
        # died at the +0x7d0 inviter gate).
        self._pinned_own_oid = None
        self._want_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._ifo_confirmed = False
        self._direct_load_sent = False
        # In-world detection evidence (see _maybe_mark_in_world):
        # latched sightings, re-evaluated whenever entry is
        # requested or new evidence lands, so a (31, 03) that
        # arrives before the entry request cannot strand the
        # session (2026-12-02 race: the DM joined server-side
        # twice while the client timed out waiting).
        self._3103_seen_at = None
        self._entry_requested_at = None
        self._world_traffic_at = None
        self._module_loaded_sent = False
        self._module_loaded_due_at = None
        self._list_received = False
        # hold-thread-owned frame bookkeeping
        self._next_id = 0
        self._last_ack = 0xFFFF
        self._seen_server_ids = set()

    # ------------------------------------------------------------ connect

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None):
        if not character and self._character_required:
            # Fail fast: the DM vault list is empty by
            # construction on this build, so without a
            # configured character the direct load is never
            # sent and the session idles in the lobby until
            # the in-world timeout (Dec 3, 2026: two
            # dm_connect attempts burned 120 s each this way).
            raise SessionError(
                "DM entry needs a character resref: pass "
                "'character' or set NWN_DM_CHARACTER - the DM "
                "vault list is empty by construction, so there "
                "is no default to fall back to")
        with self._state_lock:
            if self.state not in ("disconnected",):
                raise SessionError(
                    f"already {self.state}; disconnect first")
            self.state = "connecting"
            self.last_error = None
        self.host, self.port, self.account = host, port, account
        self._want_character = character
        self.characters = []
        self.roster = {}
        self.party_messages = []
        self.chat_log = deque(maxlen=200)
        self._chat_seq = 0
        self.server_messages = deque(maxlen=50)
        self.object_stream = {}
        self.object_stream_messages = 0
        self.object_update_events = deque(maxlen=100)
        self.stream_ticks = 0
        self._area_loaded_sent = False
        self.selected_character = None
        self._pinned_own_oid = None
        self._select_sent = False
        self._ifo_sent = False
        self._ifo_confirmed = False
        self._direct_load_sent = False
        self._3103_seen_at = None
        self._entry_requested_at = None
        self._world_traffic_at = None
        self._module_loaded_sent = False
        self._module_loaded_due_at = None
        self._list_received = False
        try:
            # A cleartext poll first: names the server for status,
            # and fails fast if the target does not answer at all.
            try:
                info = poll_server(host, port, account, public_id,
                                   timeout=3.0)
                self.server_name = info.get("server_name")
                self.module = info.get("module")
            except (socket.timeout, OSError):
                pass  # login itself is the real reachability test

            sess = NWNSession(host, port)
            self._sess = sess
            sess.handshake()
            self._login(sess, account, public_id, cdkey, password)
            self.connected_at = time.time()
            with self._state_lock:
                self.state = "connected"
            # Settings flood: without it the server never sends the
            # character message (AUTH.md SS6). Replayed verbatim;
            # our DATA frame ids continue after the flood's.
            for fr_bytes in flood_frames:
                sess.send_plaintext(fr_bytes)
                self.frames_out += 1
                time.sleep(0.01)
            self._next_id = len(flood_frames)
        except Exception as e:
            with self._state_lock:
                self.state = "disconnected"
                self.last_error = f"{type(e).__name__}: {e}"
            if self._sess is not None:
                self._sess.close()
                self._sess = None
            if isinstance(e, SessionError):
                raise
            raise SessionError(self.last_error) from e

        self._stop.clear()
        self._in_world_evt.clear()
        self._thread = threading.Thread(target=self._hold_loop,
                                        name="nwn-dm-hold",
                                        daemon=True)
        self._thread.start()
        if not self._in_world_evt.wait(timeout=in_world_timeout):
            # Last re-check against latched evidence before
            # calling it: a (31, 03) that raced ahead of the
            # entry request must not strand a session the
            # server already has in-world.
            self._maybe_mark_in_world()
        if not self._in_world_evt.is_set():
            err = ("logged in but did not reach in-world state "
                   f"within {in_world_timeout:.0f}s (no P 31 03 "
                   "character message)")
            if self._require_in_world:
                self.disconnect()
                raise SessionError(err)
            with self._state_lock:
                self.last_error = err
        return self.status()

    def _login(self, sess, account, public_id, cdkey, password):
        client_random = int.from_bytes(os.urandom(4), "little")
        sess.send_plaintext(build_bncs(account, public_id,
                                       sess.local_port,
                                       client_random))
        reply = sess.recv_plaintext()
        if reply[:4] == b"BNCS" and len(reply) == 8:
            raise SessionError(
                "server refused the login: a previous session for "
                "this CD key is still being reaped (the server "
                "reaps a vanished client after ~75-95 s; wait and "
                "retry)")
        if reply[:4] != b"BNCR" or len(reply) < 40:
            raise SessionError(
                f"unexpected login reply ({len(reply)} B)")
        challenges = parse_bncr(reply)
        if len(challenges) != 3:
            raise SessionError(
                f"expected 3 BNCR challenges, got "
                f"{len(challenges)}")
        s1, s2, s3 = bnvs_strings(cdkey, public_id, password,
                                  challenges)
        sess.send_plaintext(build_bnvs(s1, s2, s3))
        bnvr = sess.recv_plaintext()
        if bnvr[:4] != b"BNVR":
            raise SessionError("no BNVR verdict from server (a "
                               "missing password is dropped "
                               "silently this way)")
        verdict, code = parse_bnvr(bnvr)
        if verdict != "success":
            meaning = BNVR_CODES.get(code, "unknown reason")
            raise SessionError(
                f"login rejected by server (BNVR code {code}: "
                f"{meaning})")

    # ------------------------------------------------------------ hold loop

    # Net-layer fragmentation (INWORLD.md Door 1, traced
    # from the real client): a frame carries at most 948
    # payload bytes (960-byte frame cap minus the 12-byte
    # header); a longer message rides as N frames whose
    # headers carry the total count and each frame's own
    # payload length (protocol.build_frame_multi). The
    # server's receive window is 16 frames, so a burst is
    # paced: a short pause between frames and a longer
    # one every FRAGMENT_BATCH frames keeps an unacked
    # burst inside the window while the server drains it.
    FRAGMENT_CHUNK = 948
    FRAGMENT_BATCH = 12
    FRAGMENT_FRAME_PAUSE_S = 0.015
    FRAGMENT_BATCH_PAUSE_S = 0.4

    def _note_server_frame(self, fid):
        """Register a received server frame id and advance
        the cumulative ack our frames carry. The ack is
        the highest id received this connection; the seen
        set restarts if the id wraps past 0xFFFF."""
        if not fid:
            return
        if self._last_ack != 0xFFFF \
                and fid < self._last_ack - 32768:
            self._seen_server_ids.clear()
            self._last_ack = fid
        elif self._last_ack == 0xFFFF or fid > self._last_ack:
            self._last_ack = fid
        self._seen_server_ids.add(fid)

    def _send_data(self, ftype, payload):
        if len(payload) > self.FRAGMENT_CHUNK:
            return self._send_data_fragmented(ftype, payload)
        frame = build_frame(self._next_id, self._last_ack, ftype,
                            payload)
        self._sess.send_plaintext(frame)
        self._next_id = (self._next_id + 1) & 0xFFFF
        self.frames_out += 1
        return time.time()

    def _send_data_fragmented(self, ftype, payload):
        """Send one message as a multi-frame burst. Until
        2026-12-04 _send_data emitted ANY payload as a
        single frame (build_frame hardcodes a frame count
        of 1 and caps the length byte at 255), so every
        message over the 960-byte frame cap - in practice
        only the (02, 0x13) character upload - went out as
        one oversized frame and died in the server's net
        layer before dispatch (CHARGEN_RESEARCH.md SS5
        L3). Small messages keep the established
        single-frame form byte-for-byte."""
        chunks = [payload[i:i + self.FRAGMENT_CHUNK]
                  for i in range(0, len(payload),
                                 self.FRAGMENT_CHUNK)]
        total = len(chunks)
        for idx, chunk in enumerate(chunks):
            frame = build_frame_multi(self._next_id,
                                      self._last_ack, ftype,
                                      chunk, total)
            self._sess.send_plaintext(frame)
            self._next_id = (self._next_id + 1) & 0xFFFF
            self.frames_out += 1
            if idx + 1 < total:
                if (idx + 1) % self.FRAGMENT_BATCH == 0:
                    time.sleep(self.FRAGMENT_BATCH_PAUSE_S)
                else:
                    time.sleep(self.FRAGMENT_FRAME_PAUSE_S)
        return time.time()

    def _send_control(self):
        self._sess.send_plaintext(
            build_frame(0, self._last_ack, 0x10))
        self.frames_out += 1
        return time.time()

    def _hold_loop(self):
        sess = self._sess
        sess.sock.settimeout(0.5)
        last_send = time.time()
        try:
            while not self._stop.is_set():
                now = time.time()
                # Outbound chat queued by say()
                try:
                    text = self._chat_queue.get_nowait()
                except queue.Empty:
                    text = None
                if text is not None:
                    last_send = self._send_data(
                        0x4A, self._build_chat(text))
                    self.chats_sent += 1
                # Outbound raw messages queued by request_roster()
                try:
                    raw = self._raw_queue.get_nowait()
                except queue.Empty:
                    raw = None
                if raw is not None:
                    last_send = self._send_data(0x4A, raw)
                self._tick(now)
                if now - last_send >= 1.5:
                    last_send = self._send_control()
                try:
                    plain = sess.recv_plaintext(timeout=0.5)
                except socket.timeout:
                    continue
                except (AssertionError, OSError):
                    if self._stop.is_set():
                        break
                    continue
                if not plain or plain[0] != 0x4D:
                    continue
                self.frames_in += 1
                fr = parse_frame(plain)
                # Cumulative ack bookkeeping: register
                # every frame id in the buffer (datagrams
                # batch frames; compressed traffic arrives
                # as fragments) and advance the ack to the
                # highest id received. The exact-sequence
                # rule this replaces only ever inspected the
                # buffer-leading frame and deadlocked on the
                # first gap: the ack starved, the server's
                # reliable window jammed retransmitting the
                # entry set, and new reliable deliveries -
                # ExamineGui replies among them - were never
                # sent (INTERACT.md pass 9).
                for bf in _buffer_frame_ids(plain):
                    self._note_server_frame(bf)
                payload = fr["payload"]
                if fr["type"] in (0x0A, 0x4A) \
                        and payload[:1] == b"P":
                    kinds = {(maj, mino) for d, maj, mino
                             in iter_message_kinds(payload)
                             if d == 0x50}
                    if not kinds:
                        # The walk desynced (a schema-less
                        # message in the bundle): fall back to
                        # scanning for the two signatures we
                        # act on.
                        if b"P\x31\x03" in payload:
                            kinds.add((0x31, 0x03))
                        if b"P\x01\x03" in payload:
                            kinds.add((0x01, 0x03))
                    # A (31, 03) only confirms THIS session's
                    # entry when the session actually asked to
                    # enter (select/IFO or a direct load). The
                    # server also pushes (31, 03) for OTHER
                    # characters to sessions still sitting in
                    # the character-list lobby; flipping on
                    # those masked a real entry failure during
                    # the 2026-12-02 party test (lobby sessions
                    # reported in-world with no character
                    # loaded, so their party messages went
                    # nowhere). But the push can also race
                    # AHEAD of the entry request - same bundle
                    # as the character list, or before the
                    # select is sent - and filtering it out
                    # then strands the session: the server has
                    # the character in-world, no second push
                    # comes, and connect() times out (spike
                    # log 2026-12-02 14:55/14:59 CT). So the
                    # sighting is latched and re-evaluated by
                    # _maybe_mark_in_world whenever entry is
                    # requested or new evidence lands; the
                    # roster (which names the pushed
                    # characters) tells our own push from a
                    # lobby neighbour's.
                    self._note_kinds(kinds)
                    if (0x01, 0x03) in kinds:
                        self.server_status_at = time.time()
                    self._handle_data_payload(payload)
                if fr["type"] == 0x10:
                    last_send = self._send_control()
        finally:
            with self._state_lock:
                if self.state != "disconnecting":
                    self.state = "disconnected"
            sess.close()

    # ---------------------------------------------------- subclass hooks

    def _tick(self, now):
        """Per-iteration hold-loop hook (called roughly every
        half second while connected). The base session sends
        the (3, 2) ModuleLoaded message once, shortly after
        the character load: the real client sends it when it
        has loaded the module, and live probes (2026-12-04,
        PLAYER.md Perception) show the server's major-5
        object-update stream to a seat stays shut until it
        arrives - the entry (5, 1) burst and later
        other-creature updates appear only in sessions that
        sent it after the load (the same message sent in the
        character-list lobby, before any load, changed
        nothing). Subclasses drive their own timers on top
        (the player session's delayed entry request)."""
        if not self._module_loaded_sent \
                and self._module_loaded_due_at is not None \
                and now >= self._module_loaded_due_at:
            self._send_data(0x4A, MODULE_LOADED)
            self._module_loaded_sent = True

    def _build_chat(self, text: str) -> bytes:
        return build_dm_chat(text)

    # ------------------------------------------- in-world detection

    def _entry_requested(self) -> bool:
        return (self._ifo_sent or self._direct_load_sent
                or self._select_sent)

    def _mark_entry_requested(self):
        """Stamp the first entry request and re-evaluate the
        latched detection evidence against it."""
        if self._entry_requested_at is None:
            self._entry_requested_at = time.time()
        self._maybe_mark_in_world()

    def _note_kinds(self, kinds):
        """Latch in-world detection evidence from one DATA
        payload's message kinds, then re-evaluate. Called on
        the hold thread before _handle_data_payload records
        the payload's contents."""
        now = time.time()
        if (0x31, 0x03) in kinds and self._3103_seen_at is None:
            self._3103_seen_at = now
        # World traffic: kinds the pre-world phase never
        # produces (the area/object stream, proximity chat,
        # script traffic). (31, 03) is judged by its own
        # rules below, and a bare server tell can reach a
        # lobby session, so neither counts here.
        if self._world_traffic_at is None and any(
                k not in _PRE_WORLD_KINDS
                and k not in ((0x31, 0x03), (0x09, 0x05))
                for k in kinds):
            self._world_traffic_at = now
        self._maybe_mark_in_world()

    def _roster_has_self(self) -> bool:
        """True when the roster names this session's selected
        character: proof that a (31, 03) push was ours, not
        a lobby neighbour's. Needs the character list's
        name for the selected resref; a direct-loaded
        character with no list entry cannot be matched this
        way and relies on the other evidence rules."""
        if not self.selected_character:
            return False
        names = {name for name, resref in self.characters
                 if resref.lower()
                 == self.selected_character.lower()}
        if not names:
            return False
        with self._state_lock:
            return any(e.get("name") in names
                       for e in self.roster.values())

    def _maybe_mark_in_world(self):
        """Fire the in-world event when the latched evidence
        confirms THIS session's entry. Entry must have been
        requested; then any of these confirms it:

        - a (31, 03) sighted at/after the entry request
          (the original guard's path);
        - the roster naming our selected character (an
          early (31, 03) was ours - the race case);
        - world traffic at/after the entry request (the
          area/object stream only flows once loaded).

        A pre-entry (31, 03) for another character satisfies
        none of these, so lobby sessions still cannot flip
        in-world on a neighbour's push. Chat buffering does
        not wait on any of this: _record_chat runs from
        session start, so the witness survives detection
        lag either way."""
        if self._in_world_evt.is_set() \
                or not self._entry_requested():
            return
        req = self._entry_requested_at
        confirmed = (
            (self._3103_seen_at is not None
             and req is not None
             and self._3103_seen_at >= req)
            or self._roster_has_self()
            or (self._world_traffic_at is not None
                and req is not None
                and self._world_traffic_at >= req))
        if not confirmed:
            return
        self._pin_own_object_id()
        self.in_world_at = time.time()
        with self._state_lock:
            self.state = "in-world"
        self._in_world_evt.set()

    # ---------------------------------------------------- seat events

    def configure_events(self, config, sink):
        """Attach (or, with None, detach) this seat's event
        emission: a SeatEventConfig saying what qualifies and
        the EventSink that streams it (events.py). Called by
        the server layer at connect time from configuration;
        rigs may call it directly. Emission happens in the
        recorders, on the hold thread, at frame-parse time."""
        self.event_config = config
        self.event_sink = sink

    def _emit(self, event, ts=None):
        """Hand one built event to the sink. Never raises:
        the sink already swallows write errors, and a bug in
        qualification must not kill the hold loop either."""
        if event is None or self.event_sink is None:
            return
        try:
            self.event_sink.emit(event, ts=ts)
        except Exception:
            pass

    # ------------------------------------------------------------ roster

    def _record_roster(self, payload: bytes):
        """Record every PlayModule character message (31, 03)
        in a DATA payload into self.roster. The server pushes
        these unsolicited - the joining session is sent the
        existing in-world characters plus its own, existing
        sessions are sent the new arrival - and answers a
        (31, 01) pull with a single entry, the most recently
        joined character's (probed live, 2026-12-02, from
        both seats). Entries are keyed by game object id and
        stamped; nothing expires them client-side, because
        the protocol has no leave message - a departed
        character lingers in the server's list through its
        reap window (~75-95 s), and roster_snapshot ages say
        how fresh each entry is."""
        known = set(self.roster)
        fresh = []
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x31, 0x03):
                continue
            entry = parse_play_module_character(
                payload[off:off + total])
            if entry is None:
                continue
            entry = dict(entry)
            if entry["object_id"] not in known:
                fresh.append(entry)
            entry["seen_at"] = time.time()
            with self._state_lock:
                self.roster[entry["object_id"]] = entry
        # Entry may have been confirmed by world traffic
        # before the roster push landed; pin on the first
        # push after entry (no-op once pinned).
        if self.state == "in-world":
            self._pin_own_object_id()
        # A push for a character this seat had not recorded
        # is a join, emitted at frame time (events.py). The
        # join-time full set therefore reports everyone who
        # was already in-world, the seat itself included
        # (tagged "self"); a refresh of a known entry is not
        # news. There is no leave event - the wire has none.
        for entry in fresh:
            self._emit(join_event(self.event_config, entry),
                       ts=entry["seen_at"])

    def request_roster(self):
        """Ask the server for the PlayModule character list
        (bare (31, 01), PLAY_MODULE_LIST_REQUEST). The reply
        is a single (31, 03) - the most recently joined
        character's - arriving on the hold thread and
        recorded by _record_roster; give it a moment before
        reading roster_snapshot()."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot request the roster while session "
                    f"is {self.state}")
        self._raw_queue.put(PLAY_MODULE_LIST_REQUEST)

    def _record_party(self, payload: bytes):
        """Record incoming party traffic in a DATA payload:
        every server party message (major 14) and every party
        chat message, as (major, minor, body bytes). Party
        chat is SENT as (9, 6) but RECEIVED as (18, 6) -
        server-to-player chat rides major 18 (live-proven
        2026-12-02 from the loot system message's framing);
        both are recorded. The party list message carries the
        member object ids, and party chat is only delivered
        to party members, so these records witness a formed
        party from the wire."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if maj == 0x0E or (maj, mino) in ((0x09, 0x06),
                                             (0x12, 0x06)):
                body = payload[off + 7:off + total]
                with self._state_lock:
                    self.party_messages.append((maj, mino, body))
                self._emit(party_event(self.event_config,
                                       maj, mino, body))

    def party_snapshot(self) -> list:
        """The recorded incoming party traffic: one dict per
        message with major, minor and the body as hex."""
        with self._state_lock:
            msgs = list(self.party_messages)
        out = []
        for maj, mino, body in msgs:
            entry = {"major": maj, "minor": mino,
                     "body": body.hex()}
            if (maj, mino) == (0x0E, 0x01):
                # (14, 1) list reply: other-member oids,
                # mask bit cleared (protocol.parse_party_list).
                # Membership witness only -- the message
                # carries no leader field.
                entry["members"] = parse_party_list(body)
            out.append(entry)
        return out

    def _record_chat(self, payload: bytes):
        """Record every incoming chat message (major 9) in a
        DATA payload into self.chat_log. Parsed entries carry
        channel, speaker and text (protocol.parse_chat_message);
        a message on a known chat minor whose body does not
        parse is still recorded - channel, raw bytes, no text -
        because a delivery witness that silently drops its
        failures is worth nothing.

        Recording runs from session start, independent of
        in-world detection: a session whose entry confirmation
        raced or lagged still holds every message it heard,
        and chat_snapshot serves the ring in any state."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x09 \
                    or mino not in CHAT_CHANNELS:
                continue
            raw = payload[off:off + total]
            entry = parse_chat_message(raw)
            if entry is None:
                entry = {"channel": CHAT_CHANNELS[mino],
                         "minor": mino, "speaker_id": None,
                         "speaker_name": None, "text": None,
                         "unparsed": True}
            entry = dict(entry)
            entry["received_at"] = time.time()
            entry["raw"] = raw.hex()
            with self._state_lock:
                self._chat_seq += 1
                entry["seq"] = self._chat_seq
                self.chat_log.append(entry)
            # Frame-time emission for the seat's wake feed
            # (events.py): qualifying chat - addressed to
            # the seat, or naming it - leaves the session
            # the moment it is parsed, not on a later poll.
            self._emit(qualify_chat(self.event_config, entry),
                       ts=entry["received_at"])

    def chat_snapshot(self, limit: int = 20,
                      since_seq: int = None) -> list:
        """The chat this session has heard: one dict per
        message, oldest first, at most `limit` of the most
        recent, each with age_s (seconds since it arrived)
        and seq (this session's monotonic hearing order).
        With since_seq, only entries heard after that seq
        are returned - the polling form of the witness.
        The ring is bounded (200); older messages are gone,
        not archived. Works in any session state: what was
        heard stays readable after a disconnect."""
        now = time.time()
        with self._state_lock:
            entries = [dict(e) for e in self.chat_log]
        if since_seq is not None:
            entries = [e for e in entries
                       if e.get("seq", 0) > since_seq]
        if limit and len(entries) > limit:
            entries = entries[-limit:]
        for e in entries:
            e["age_s"] = round(now - e.pop("received_at"), 1)
            if isinstance(e.get("position"), tuple):
                e["position"] = [round(v, 2)
                                 for v in e["position"]]
        return entries

    def _record_server_messages(self, payload: bytes):
        """Record server text messages (18, 0x0b) - the
        module/server text channel (on-enter notices,
        script feedback) - and count the post-AreaLoaded
        housekeeping ticks (54, 2). Both ride DATA payloads
        the chat and roster recorders ignore; together they
        complete the census of what reaches a protocol seat
        (2026-12-03: these, roster pushes, chat, and the
        small status ticks are the whole list)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x12, 0x0B):
                raw = payload[off:off + total]
                entry = {"received_at": time.time(),
                         "text": _printable_text(raw[7:]),
                         "raw": raw.hex()}
                with self._state_lock:
                    self.server_messages.append(entry)
            elif (maj, mino) == (0x36, 0x02):
                with self._state_lock:
                    self.stream_ticks += 1

    def _record_object_stream(self, payload: bytes):
        """Record every game-object update (5, 1) in a DATA
        payload into self.object_stream, decoded by
        protocol.parse_object_update: area-object ids from
        the entry sync, and per-creature records carrying
        the creature's position (and movement target while
        it has one). A record with a position replaces the
        stored position AND target (a positioned update
        with no target group is an arrival - the target is
        spent); a record without one only refreshes the
        object's seen stamp. Records the parser cannot
        decode are counted in the message total but add no
        entries - the census and the table never invent
        objects."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x05, 0x01):
                continue
            raw = payload[off:off + total]
            records = parse_object_update(raw)
            now = time.time()
            with self._state_lock:
                self.object_stream_messages += 1
                if not records:
                    continue
                for rec in records:
                    if rec["kind"] == "area_object":
                        oid = rec["object_id"]
                        entry = self.object_stream.get(oid)
                        if entry is None:
                            entry = {"object_id": oid,
                                     "wire_oid": oid,
                                     "kind": "area",
                                     "position": None,
                                     "target": None,
                                     "updates": 0}
                            self.object_stream[oid] = entry
                    else:
                        oid = rec["object_id"]
                        entry = self.object_stream.get(oid)
                        if entry is None:
                            entry = {"object_id": oid,
                                     "wire_oid": rec["wire_oid"],
                                     "kind": "creature",
                                     "position": None,
                                     "target": None,
                                     "updates": 0}
                            self.object_stream[oid] = entry
                        if rec["kind"] == "update_object" \
                                and rec["position"] is not None:
                            entry["position"] = \
                                list(rec["position"])
                            entry["target"] = (
                                list(rec["target"])
                                if rec["target"] is not None
                                else None)
                    entry["seen_at"] = now
                    entry["updates"] += 1
                # Witness events for the interaction verbs:
                # an UpdateObject record with a mask-0x40
                # group (the use action-state record is the
                # mask-0x42 case) - keep the message's DWORD
                # census so a queued use can check whether
                # the record named its target (the oid rides
                # inside the undecoded group; INTERACT.md
                # pass 3).
                for rec in records:
                    if rec["kind"] == "update_object" \
                            and rec["mask"] & 0x40:
                        oids = set()
                        for i in range(7, len(raw) - 3):
                            (v,) = struct.unpack_from(
                                "<I", raw, i)
                            oids.add(v & 0x7FFFFFFF)
                        self.object_update_events.append({
                            "received_at": now,
                            "object_id": rec["object_id"],
                            "mask": rec["mask"],
                            "oids": oids})

    def object_stream_snapshot(self) -> list:
        """The decoded object stream: one dict per object
        the stream has reported, freshest last-writer-wins,
        each with age_s (seconds since its last update).
        Sorted by object id descending, like the roster."""
        now = time.time()
        with self._state_lock:
            entries = [dict(e)
                       for e in self.object_stream.values()]
        for e in entries:
            e["age_s"] = round(now - e.pop("seen_at"), 1)
        entries.sort(key=lambda e: -e["object_id"])
        return entries

    def _own_name(self):
        for name, resref in self.characters:
            if self.selected_character \
                    and resref.lower() \
                    == self.selected_character.lower():
                return name
        return None

    def _pin_own_object_id(self):
        """Pin this seat's own oid at in-world entry.

        PC object ids are assigned downward from
        0x7fffffff in join order, so at OUR entry the
        lowest roster oid carrying our character name is
        us -- a same-named seat already in-world holds a
        higher oid, and one joining later (lower still)
        must not steal the pin. Name-only matching after
        the fact is ambiguous both ways (first-match gave
        the 2026-12-11 rig Tharivol's oid; last-match
        gave Tharivol's seat the rig's).

        Live catch 2026-12-11 17:44 CT: entry can confirm
        before our own roster entry lands, so the first
        pin saw only the same-named seat already in-world
        and locked onto ITS oid. The pin may therefore
        move DOWN to a lower same-name oid for 60 s after
        entry (our entry arriving late in the push), then
        locks for good."""
        if self._pinned_own_oid is not None \
                and self.in_world_at \
                and time.time() - self.in_world_at > 60:
            return
        own_name = self._own_name()
        if not own_name:
            return
        with self._state_lock:
            matches = [e["object_id"]
                       for e in self.roster.values()
                       if e.get("name") == own_name]
        if matches and (self._pinned_own_oid is None
                        or min(matches)
                        < self._pinned_own_oid):
            self._pinned_own_oid = min(matches)

    def _same_name_object_ids(self):
        """Every roster oid carrying our character name,
        sorted. More than one means a same-name duplicate
        is in-world and the pinned own oid is a guess,
        not a fact: live catch 2026-12-11 21:10 CT, a
        rejoin reused the top oid 0x7fffffff above a
        lower duplicate 0x7ffffffc, both seats claimed
        own 0x7ffffffc, and the fresh seat could not
        separate the entries (the join push stamps both
        seen_at together). Callers advertising an own
        oid (party accept/invite) must say ambiguous
        instead of presenting the pin as settled."""
        own_name = self._own_name()
        if not own_name:
            return []
        with self._state_lock:
            return sorted(e["object_id"]
                          for e in self.roster.values()
                          if e.get("name") == own_name)

    def _own_object_id(self):
        """This seat's own game object id: the oid pinned
        at entry, else the lowest same-name roster oid
        (the join-order rule above), else None. With a
        same-name duplicate in-world this can be the
        duplicate's oid -- see _same_name_object_ids."""
        self._pin_own_object_id()
        if self._pinned_own_oid is not None:
            return self._pinned_own_oid
        matches = self._same_name_object_ids()
        return min(matches) if matches else None

    def perception_snapshot(self) -> dict:
        """What this session can currently perceive of the
        world, assembled from everything the wire actually
        delivers to a protocol seat (spike census,
        2026-12-03; PLAYER.md, Perception):

        - the PlayModule roster: who is in-world (name,
          first class, portrait, object id) - no area, no
          position;
        - heard chat: full-form deliveries carry the
          speaker's true position (cross-checked against
          the server's own location record), so a speaker
          is perceivable, positioned, at the moment they
          speak. (A seat's own shout echo is NOT a
          position source: its tail read (0, 0, 0) while
          the server held the creature at (40, 40) -
          own position comes from the module's location
          record, see PLAYER.md, Placement);
        - server text messages (18, 0x0b);
        - the (54, 2) tick stream state;
        - the game-object stream (5, 1), once elicited by
          (3, 2) ModuleLoaded: the area's object ids on
          entry, and other creatures' positions as they
          change (decoded by _record_object_stream -
          event-driven, so a position is where the
          creature was when it last changed).

        NOT delivered on this build: (3, 1) ModuleInfo or
        (4, 1) ClientArea (the real client's module-load
        phase owns those), a continuous position feed, and
        any own-position stream."""
        now = time.time()
        own_name = self._own_name()
        own_oid = self._own_object_id()
        heard = []
        with self._state_lock:
            chat_entries = [dict(e) for e in self.chat_log]
            server_texts = [dict(e) for e in self.server_messages]
            ticks = self.stream_ticks
            area_loaded = self._area_loaded_sent
        for e in chat_entries:
            if e.get("position"):
                heard.append({
                    "speaker_name": e.get("speaker_name"),
                    "speaker_id": e.get("speaker_id"),
                    "position": [round(v, 2)
                                 for v in e["position"]],
                    "text": e.get("text"),
                    "channel": e.get("channel"),
                    "age_s": round(now - e["received_at"], 1),
                })
        texts = []
        for e in server_texts:
            entry = {"text": e["text"],
                     "age_s": round(now - e["received_at"], 1)}
            # The (18, 0x0B) body starts after the 7-byte
            # frame header; its first WORD is the feedback
            # id. Casts #1-7 were judged on printable text
            # alone, so a bare feedback id (no string) was
            # invisible to the probes - the (6, 0x12)
            # refusal path sends feedback 22 with no text,
            # and only the id distinguishes it from a
            # silent early death. Keep the raw parse
            # defensive: entries without a raw frame (older
            # captures) simply carry no id.
            raw = e.get("raw")
            if raw:
                try:
                    fb = parse_feedback_message(
                        bytes.fromhex(raw)[7:])
                except Exception:
                    fb = None
                if fb is not None:
                    entry["feedback_id"] = fb["id"]
                    if fb.get("name"):
                        entry["feedback_name"] = fb["name"]
            texts.append(entry)
        with self._state_lock:
            stream_messages = self.object_stream_messages
        return {
            "state": self.state,
            "server_name": self.server_name,
            "module": self.module,
            "own": {"name": own_name,
                    "resref": self.selected_character,
                    "object_id": own_oid,
                    "object_id_ambiguous":
                        len(self._same_name_object_ids()) > 1,
                    "same_name_object_ids":
                        self._same_name_object_ids()},
            "characters": self.roster_snapshot(),
            "objects": self.object_stream_snapshot(),
            "heard_positions": heard,
            "server_texts": texts,
            "stream": {"area_loaded_sent": area_loaded,
                       "ticks_54_2": ticks,
                       "object_messages_5_1": stream_messages,
                       "module_loaded_sent":
                           self._module_loaded_sent},
        }

    def roster_snapshot(self) -> list:
        """The recorded roster: one dict per character the
        server has reported, freshest data last-writer-wins,
        each with age_s (seconds since the server last
        reported it). Sorted by object id descending - the
        server assigns PC object ids downward from
        0x7fffffff, so this is roughly join order."""
        now = time.time()
        with self._state_lock:
            entries = [dict(e) for e in self.roster.values()]
        for e in entries:
            e["age_s"] = round(now - e.pop("seen_at"), 1)
        entries.sort(key=lambda e: -e["object_id"])
        return entries

    def _handle_data_payload(self, payload: bytes):
        """Called on the hold thread for each DATA frame whose
        payload starts with a 'P' message. The DM session
        watches for the vault character list (P 11 02) and
        answers it with the select + entry request
        (_maybe_select), and records the server's entry
        confirmation (P 02 10) when it arrives (INWORLD.md)."""
        self._record_roster(payload)
        self._record_party(payload)
        self._record_chat(payload)
        self._record_server_messages(payload)
        self._record_object_stream(payload)
        # The entry confirmation is a bare 3-byte message
        # (no length field), which the message walker cannot
        # frame; match its signature directly.
        if self._ifo_sent and b"P\x02\x10" in payload:
            self._ifo_confirmed = True
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
                self._list_received = True
                chars = parse_character_list(
                    payload[off:off + total])
                if chars:
                    self.characters = chars
                    self._maybe_select()
                if not self._ifo_sent \
                        and not self._direct_load_sent \
                        and self._want_character:
                    # The DM list is empty by construction on
                    # this build (INWORLD.md), so a configured
                    # DM character is never listed - load it
                    # directly from the server vault instead.
                    self._send_direct_load(self._want_character)
        # Roster/chat recording and any entry request above
        # may have completed the evidence picture (e.g. a
        # (31, 03) in this same bundle, latched before the
        # select was sent): re-evaluate before returning.
        self._maybe_mark_in_world()

    def _maybe_select(self):
        """Select a listed vault character and send the
        entry request. Mirrors the player session's step
        (PLAYER.md): (11, 03) select with flag 0, then the
        empty-body (02, 0f) Login_LoginIFOCharacter
        (DM_LOGIN_IFO, the bare wire form - see its note).
        With no configured preference the first listed
        character is used - a DM vault normally holds the
        DM's own character. Does nothing while the list is
        empty."""
        if self._select_sent or not self.characters:
            return
        want = self._want_character
        pick = None
        for name, resref in self.characters:
            if want and resref.lower() == want.lower():
                pick = (name, resref)
                break
        if pick is None and want is None:
            pick = self.characters[0]
        if pick is None:
            return
        self.selected_character = pick[1]
        self._send_data(0x4A, build_character_select(0, pick[1]))
        self._select_sent = True
        self._send_data(0x4A, DM_LOGIN_IFO)
        self._ifo_sent = True
        self._mark_entry_requested()

    def _send_direct_load(self, resref):
        """Load a server-vault character directly with
        (02, 11) (build_login_load_character): the server
        registers the connection's vault directory itself
        and loads the named .bic - no list entry and no
        staged character required (INWORLD.md). This is
        the only DM entry path that works on this build,
        whose DM character list is empty by construction."""
        self.selected_character = resref
        self._send_data(0x4A, build_login_load_character(resref))
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._module_loaded_due_at = (time.time()
                                      + self.MODULE_LOADED_DELAY_S)

    # ------------------------------------------------------------ actions

    def say(self, text: str):
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot send chat while session is "
                    f"{self.state}")
        self._chat_queue.put(text)

    def run_script(self, script: str, target_object_id: int = 0):
        """Run a module script from the DM seat (wire (15, 0x08)
        Cheat_RunScript — the dm_runscript console path,
        COMMANDS.md §4). The message rides the raw queue like
        every other outbound wire message, so frame-id
        sequencing stays single-threaded in the hold loop.
        There is no reply frame: verify by the script's effect
        (its own DMVOICE line, a DB row, a journal stage)."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot run a script while session is "
                    f"{self.state}")
        self._raw_queue.put(
            build_cheat_runscript(script, target_object_id))

    def set_var_int(self, target_object_id: int, name: str,
                    value: int):
        """Set a local int on an object from the DM seat (wire
        (31, 0x86) SetVar, INT form — COMMANDS.md §2). Same
        raw-queue send path as run_script; no reply frame."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot set a variable while session is "
                    f"{self.state}")
        self._raw_queue.put(
            build_dm_setvar_int(target_object_id, name, value))

    def heal(self, target_object_id: int):
        """DM Heal (31, 0x20) on one object — COMMANDS.md
        §2a targeted verbs, OBJECTID-only payload. Same
        raw-queue send path as set_var_int; no reply frame,
        verify by the target's HP report."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot heal while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_heal(target_object_id))

    def kill(self, target_object_id: int):
        """DM Kill (31, 0x21) on one object — COMMANDS.md
        §2a targeted verbs, OBJECTID-only payload. Same
        raw-queue send path as set_var_int; no reply frame,
        verify by the death line / journal stage."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot kill while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_kill(target_object_id))

    def goto(self, target_object_id: int):
        """DM Goto (31, 0x22) — DM avatar jumps to the object
        (COMMANDS.md §2a targeted verbs, OBJECTID-only
        payload). Same raw-queue send path as kill; no reply
        frame, verify by dm_perception filling with the
        target area."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot goto while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_goto(target_object_id))

    def select(self, target_object_id: int):
        """DM Select object (31, 0x28) — chooser selection
        before a targeted verb (COMMANDS.md §2a). Same
        raw-queue send path as goto; no reply frame."""
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot select while session is "
                    f"{self.state}")
        self._raw_queue.put(build_dm_select(target_object_id))

    def disconnect(self):
        with self._state_lock:
            if self.state == "disconnected":
                return False
            self.state = "disconnecting"
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._sess is not None:
            self._sess.close()
            self._sess = None
        with self._state_lock:
            self.state = "disconnected"
        return True

    def status(self) -> dict:
        now = time.time()
        with self._state_lock:
            st = {
                "state": self.state,
                "host": self.host,
                "port": self.port,
                "account": self.account,
                "server_name": self.server_name,
                "module": self.module,
                "frames_in": self.frames_in,
                "frames_out": self.frames_out,
                "chats_sent": self.chats_sent,
                "chats_heard": len(self.chat_log),
                "last_error": self.last_error,
            }
        st["connected_for_s"] = (
            round(now - self.connected_at, 1)
            if self.connected_at and self.state != "disconnected"
            else None)
        st["in_world_for_s"] = (
            round(now - self.in_world_at, 1)
            if self.in_world_at and self.state == "in-world"
            else None)
        st["characters"] = [
            {"name": n, "resref": r} for n, r in self.characters]
        st["selected_character"] = self.selected_character
        st["ifo_confirmed"] = self._ifo_confirmed
        # Entry diagnosability (Dec 3, 2026): a lobby stall is
        # diagnosable from dm_status alone - was the list
        # received, was a direct load sent, and was a
        # character even configured?
        st["want_character"] = self._want_character
        st["character_list_received"] = self._list_received
        st["direct_load_sent"] = self._direct_load_sent
        st["module_loaded_sent"] = self._module_loaded_sent
        st["seat_events"] = (self.event_sink.stats()
                             if self.event_sink is not None
                             else None)
        if self.state == "in-world":
            st["phase"] = "in-world"
        elif self._ifo_sent or self._direct_load_sent:
            st["phase"] = "entry-requested"
        elif self.characters:
            st["phase"] = "character-list"
        elif self.state in ("connected", "connecting"):
            st["phase"] = "lobby"
        else:
            st["phase"] = self.state
        return st


def _dist2d(a, b) -> float:
    """Planar distance between two (x, y, ...) points."""
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5


def _printable_text(body: bytes) -> str:
    """Best-effort text of a server text message body: the
    longest run of printable ASCII (the wire form carries a
    small binary header - strref and friends - ahead of the
    text, which may itself carry <c...> colour tags)."""
    best = ""
    run = []
    for b in body:
        if 0x20 <= b < 0x7F:
            run.append(chr(b))
        else:
            if len(run) > len(best):
                best = "".join(run)
            run = []
    if len(run) > len(best):
        best = "".join(run)
    return best.strip()


def _walk_messages(payload: bytes):
    """Yield (offset, dir, major, minor, total_len) per message
    in a frame payload (same framing rule as
    iter_message_kinds, with offsets)."""
    pos, n = 0, len(payload)
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            break
        yield pos, payload[pos], payload[pos + 1], payload[pos + 2], \
            1 + mlen
        pos += 1 + mlen


# Message kinds a player session can see before entering the
# world: server status, the character list, the small status
# ticks (3, 3) and (10, 3), and the module heartbeat ticks
# (44, 2) an active module broadcasts to connected sessions.
_PRE_WORLD_KINDS = {(0x01, 0x03), (0x11, 0x02), (0x03, 0x03),
                    (0x0A, 0x03), (0x2C, 0x02)}


class PlayerSession(DMSession):
    """One managed player session (PLAYER.md).

    Login differs from the DM's: BNCS connection-record byte
    0x10, a two-challenge BNCR answered by the two-string
    player BNVS, and an empty password is legitimate (a server
    with no player password). After the settings flood the
    server sends the vault character list (P 11 02); the
    session selects a character (p 11 03) and loads it
    directly from the server vault (p 02 11), then sends the
    entry request (p 02 0f, Login_LoginIFOCharacter) AFTER
    the load, on a delay (IFO_DELAY_S).

    The order is load-bearing (live probes, 2026-12-03,
    PLAYER.md "Placement"): with the IFO sent before or
    back-to-back with the load, the creature loads un-placed
    (no area; the module's location-restore jump lands
    nowhere and its saves no-op). With the IFO following the
    load, the module entry chain runs against the loaded
    creature: a saved location is restored by script jump,
    the creature takes its area, and the module's heartbeat
    and exit saves record it. The IFO's own answer on this
    build is NeedCharacter (P 02 10) - nothing is ever
    staged, and the answer never reaches the player client -
    but the request's arrival after the load is what the
    entry chain keys on (INWORLD.md). The (4, 3) AreaLoaded
    answer is likewise scheduled, for after the module's
    entry-restore jump (~8 s post-load): it is the answer
    that commits the jump's area transition, and a session
    that answers early or never stays un-placed even though
    the restore fired.

    A player session may legitimately remain in the
    character-list lobby (no character in the vault, or the
    entry step not answered), so connect() does not tear the
    session down when in-world is not reached; status()
    reports the phase honestly.
    """

    _require_in_world = False
    _character_required = False

    # Seconds between the direct vault load (02, 11) and the
    # entry request (02, 0f). The probes that pinned the
    # placement behaviour used 8 s (the module's entry chain
    # has its own delays of the same order); the exact value
    # is not critical, the order is.
    IFO_DELAY_S = 8.0

    # Seconds between the direct load and the (4, 3)
    # AreaLoaded answer. The module's entry restore jump
    # fires ~8 s after the load; the answer must land AFTER
    # it to commit the area transition (see the note in
    # _handle_data_payload). 14 s leaves margin on both
    # sides.
    AREA_LOADED_DELAY_S = 14.0

    def __init__(self):
        super().__init__()
        self.characters = []
        self.selected_character = None
        self._want_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._load_sent_at = None
        self._area_loaded_due_at = None
        # Character creation (PLAYER.md, Creation): when an
        # upload is configured, the vault-list message triggers
        # a (02, 0x13) .bic upload instead of a select/load,
        # and the entry timers key off the upload the way they
        # key off the direct load on the normal path.
        self._want_upload = None
        self._upload_sent = False
        # Server login-family replies seen this connection:
        # (minor, body, time) for (02, 05) Confirm, (02, 06)
        # Deny and (02, 12) CharacterFail.
        self.login_replies = []
        # Server level-up family messages (major 0x1D) seen
        # this connection: dicts {minor, body, at}. (1D, 04)
        # is the Begin reply, (1D, 01) Confirmation,
        # (1D, 02) Deny, (1D, 03) LevelUpButtonOn.
        self.levelup_events = []
        # Server ExamineGui replies (major 0x1B) seen this
        # connection: dicts {minor, body, at}. The minor is
        # the per-type sender constant (protocol.py,
        # EXAMINE_REPLY_KINDS); the body is the fixture
        # source for the reply layouts (INTERACT.md).
        self.examine_replies = []
        # Census of server->client messages this connection:
        # dicts {major, minor, body, at}, capped. The dialog
        # family's wire form was never recorded (INTERACT.md
        # pass 15), so dialog_witnessed judges by new
        # non-baseline kinds in this census rather than a
        # pinned reply major.
        self.message_events = deque(maxlen=1000)

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None, upload_bic: bytes = None):
        self._want_character = character
        self._want_upload = upload_bic
        self.characters = []
        self.selected_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._load_sent_at = None
        self._area_loaded_due_at = None
        self._upload_sent = False
        self.login_replies = []
        self.levelup_events = []
        self.examine_replies = []
        # Census of server->client messages this connection:
        # dicts {major, minor, body, at}, capped. The dialog
        # family's wire form was never recorded (INTERACT.md
        # pass 15), so dialog_witnessed judges by new
        # non-baseline kinds in this census rather than a
        # pinned reply major.
        self.message_events = deque(maxlen=1000)
        return super().connect(host, port, account, public_id,
                               password, cdkey, flood_frames,
                               in_world_timeout, character=character)

    def _login(self, sess, account, public_id, cdkey, password):
        client_random = int.from_bytes(os.urandom(4), "little")
        sess.send_plaintext(build_bncs(
            account, public_id, sess.local_port, client_random,
            conn_byte=BNCS_CONN_BYTE_PLAYER))
        reply = sess.recv_plaintext()
        if len(reply) == 8:
            raise SessionError(
                "server refused the login at the BNCS stage "
                f"(reply {reply.hex()}): a previous session for "
                "this CD key may still be reaped, or the login "
                "class was rejected")
        if reply[:4] != b"BNCR":
            raise SessionError(
                f"unexpected login reply ({len(reply)} B)")
        challenges = parse_bncr(reply)
        if len(challenges) != 2:
            raise SessionError(
                f"expected 2 player BNCR challenges, got "
                f"{len(challenges)}")
        s1, s3 = bnvs_strings_player(cdkey, public_id, password,
                                     challenges)
        sess.send_plaintext(build_player_bnvs(s1, s3))
        bnvr = sess.recv_plaintext()
        if bnvr[:4] != b"BNVR":
            raise SessionError("no BNVR verdict from server (a "
                               "missing password is dropped "
                               "silently this way)")
        verdict, code = parse_bnvr(bnvr)
        if verdict != "success":
            meaning = BNVR_CODES.get(code, "unknown reason")
            raise SessionError(
                f"login rejected by server (BNVR code {code}: "
                f"{meaning})")

    def _build_chat(self, text: str) -> bytes:
        return build_player_chat(text)

    # ------------------------------------------------------------ party

    def _check_in_world(self, what: str):
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot {what} while session is {self.state}")

    def party_invite(self, object_id: int):
        """Invite the in-world character with this game object
        id to your party (wire (14, 9); protocol.py). The
        server records the invitation; the character joins
        when it accepts. Object ids come from the roster
        (roster_snapshot)."""
        self._check_in_world("invite to a party")
        self._raw_queue.put(build_party_invite(object_id))

    def party_accept(self, object_id: int):
        """Accept a party invitation from the character with
        this game object id (wire (14, 11) - the accept minor
        is 11, not 12; 12 is decline. Live-pinned 2026-12-02,
        see protocol.py's party notes)."""
        self._check_in_world("accept a party invitation")
        self._raw_queue.put(build_party_accept(object_id))

    def party_transfer(self, object_id: int):
        """Transfer party leadership to the party member with
        this game object id (wire (14, 8); minor desk-pinned
        2026-12-11, protocol.py). Sender must be the current
        leader; witness via party_list / party_say on both
        seats after the fire."""
        self._check_in_world("transfer party leadership")
        self._raw_queue.put(build_party_transfer(object_id))

    def party_say(self, text: str):
        """Send party chat (wire (9, 6)). Only party members
        receive it - a member's session recording the message
        (party_snapshot) witnesses the formed party."""
        self._check_in_world("send party chat")
        self._raw_queue.put(build_party_chat(text))

    def shout(self, text: str):
        """Send a shout (wire (9, 2)). The server delivers
        it to the area's seats (on this module, evidently
        further) AND echoes it back to the sender with the
        full-form tail - the echo is the seat's only wire
        source of its own position (perception_snapshot)."""
        self._check_in_world("shout")
        self._raw_queue.put(build_chat_shout(text))

    def tell(self, player_id: int, text: str):
        """Send a tell (wire (9, 4)) to the connection
        holding server player id `player_id` - the 0-based
        slot the engine log prints one higher ("Joined as
        Player N" is wire id N-1; protocol.build_chat_tell
        has the full wire story). Live-verified 2026-12-03
        on the spike: the target seat's census records the
        tell and the server logs CHAT [ch 4]."""
        self._check_in_world("send a tell")
        self._raw_queue.put(build_chat_tell(player_id, text))

    # ------------------------------------------------------------ interaction

    def examine(self, object_id: int):
        """Examine a world object (wire (6, 5); INTERACT.md).
        The reply is immediate: an ExamineGui frame on major
        0x1B with a per-type minor, recorded in
        self.examine_replies (parse with
        protocol.parse_examine_reply). No action is queued
        and the creature does not walk. Object ids come
        from the (5, 1) stream (object_stream_snapshot)."""
        self._check_in_world("examine an object")
        self._raw_queue.put(build_input_examine(object_id))

    def examine_witnessed(self, object_id: int,
                          timeout: float = 4.0) -> dict:
        """Examine an object and wait for its ExamineGui
        reply (major 0x1B). Returns {"replied": bool,
        "reply": parsed reply dict or None, "elapsed_s",
        "seen": new replies observed in the window}.

        A reply matches when its target oid equals the
        requested id modulo the wire high bit (the stream
        carries 0x7FFFFFF5-style ids, reply bodies the
        0xFFFFFFF5 form). Creature replies carry the
        parsed "panel" (protocol.parse_examine_reply);
        other kinds carry their extracted strings and raw
        hex. No reply in the window is reported honestly
        as replied=False - it is not proof the send
        failed (the frame queues on the hold loop), but
        examine replies are immediate when they come:
        non-self examine proved 3/3 live 2026-12-07
        (INTERACT.md pass 14)."""
        self._check_in_world("examine an object")
        mark = len(self.examine_replies)
        want = object_id & 0x7FFFFFFF
        t0 = time.time()
        self.examine(object_id)
        deadline = t0 + max(0.0, timeout)
        while True:
            fresh = list(self.examine_replies[mark:])
            for rec in fresh:
                payload = (b"P\x1b" + bytes([rec["minor"]])
                           + b"\x00\x00\x00\x00"
                           + rec["body"])
                parsed = parse_examine_reply(payload)
                if parsed is None:
                    continue
                if parsed.get("target_oid", 0) \
                        & 0x7FFFFFFF == want:
                    return {
                        "replied": True, "reply": parsed,
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "seen": len(fresh)}
            if time.time() >= deadline:
                return {"replied": False, "reply": None,
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "seen": len(fresh)}
            time.sleep(0.05)

    #: Kinds that arrive on their own cadence in-world and
    #: never mean a conversation opened: the object stream,
    #: the periodic (54, 2) tick, and the ambient (22, 0)
    #: creature traffic the Celie probe recorded (07da12c).
    DIALOG_BASELINE_KINDS = frozenset({(5, 1), (54, 2), (22, 0)})

    def _dialog_watch(self, t0: float, timeout: float,
                      accept_reply_echo: bool = False) -> dict:
        """Watch the census from t0 for dialog-family
        traffic: major 20 ((20,1) entry, (20,2) replies;
        pinned live 2026-12-08, passes 16-18). With
        accept_reply_echo, a (9,12) frame also counts:
        it is the PC's chosen reply spoken as chat, sent
        after every accepted reply and never after the
        open (Saskia, 2026-12-08 05:05/05:35 CT, passes
        20-21 on main), so it witnesses acceptance even
        when an exit reply closes the conversation and
        no (20,x) pair follows. The echo body is returned
        raw here; Saskia's parse_dialog_reply_echo_frame
        (02af725, main) rides the fixture pull. Returns
        {"seen", "dialog_seen", "echo_seen", "frames",
        "kinds", "elapsed_s"} - frames are every
        non-baseline message, raw bodies included. After
        the first witness frame, a short grace window
        collects paired traffic before returning."""
        deadline = t0 + max(0.0, timeout)
        grace_until = None
        while True:
            fresh = [e for e in self.message_events
                     if e["at"] >= t0]
            kinds = {}
            for e in fresh:
                k = f"{e['major']},{e['minor']}"
                kinds[k] = kinds.get(k, 0) + 1
            frames = [{
                "major": e["major"], "minor": e["minor"],
                "body_hex": e["body"].hex(),
                "at_s": round(e["at"] - t0, 2)}
                for e in fresh
                if (e["major"], e["minor"])
                not in self.DIALOG_BASELINE_KINDS]
            dialog_seen = any(f["major"] == 20
                              for f in frames)
            echo_seen = any(
                (f["major"], f["minor"]) == (9, 12)
                for f in frames)
            seen = dialog_seen or (
                accept_reply_echo and echo_seen)
            now = time.time()
            if seen and grace_until is None:
                grace_until = min(deadline, now + 0.75)
            if (grace_until is not None
                    and now >= grace_until) \
                    or now >= deadline:
                return {"seen": seen,
                        "dialog_seen": dialog_seen,
                        "echo_seen": echo_seen,
                        "frames": frames,
                        "kinds": kinds,
                        "elapsed_s": round(now - t0, 1)}
            time.sleep(0.05)

    def dialog(self, object_id: int):
        """Start a conversation (wire (6, 0x08); INTERACT.md
        pass 15). Dialog is the creature-talk verb: Use on
        a creature completes silently server-side (the
        AIActionUseObject DELAYSET branch) and never opens
        its conversation - proven live on Celie 2026-12-08
        (opened 0.06 s after the send). Object ids come
        from the (5, 1) stream or a bridge inspect."""
        self._check_in_world("start a dialog")
        self._raw_queue.put(build_input_dialog(object_id))

    def dialog_witnessed(self, object_id: int,
                         timeout: float = 6.0) -> dict:
        """Send Dialog and watch for the conversation to
        open: a (20,x) frame ((20,1) entry + (20,2)
        replies, pinned live 2026-12-08). Returns
        {"opened": bool, "frames": [{major, minor,
        body_hex, at_s}], "kinds": {"maj,min": count},
        "elapsed_s"}. opened=False is an honest no-open
        in the window, not proof the send failed."""
        self._check_in_world("start a dialog")
        t0 = time.time()
        self.dialog(object_id)
        res = self._dialog_watch(t0, timeout)
        return {"opened": res["seen"],
                "frames": res["frames"],
                "kinds": res["kinds"],
                "elapsed_s": res["elapsed_s"]}

    def dialog_reply(self, object_id: int,
                     reply_index: int, entry_index: int):
        """Select a dialog reply (wire (20, 3); passes
        17-18). reply_index is the reply's index in the
        entry's FULL RepliesList, not its visible
        position - visible positions land one slot early
        wherever a gated reply precedes. The (20,2)
        frame carries the full index itself: its
        per-reply x IS the reply's own slot index
        (pinned 2026-12-08), so read it straight from
        the frame; the .dlg is only a cross-check.
        entry_index is the
        entry the reply belongs to."""
        self._check_in_world("select a dialog reply")
        self._raw_queue.put(build_dialog_reply(
            object_id, reply_index, entry_index))

    def dialog_reply_witnessed(self, object_id: int,
                               reply_index: int,
                               entry_index: int,
                               timeout: float = 6.0) -> dict:
        """Send a reply selection and watch for the
        conversation to advance: a new (20,1) + (20,2)
        pair, or the (9,12) reply-accepted echo alone
        (an exit reply can close the conversation with
        no (20,x) pair after it). Returns {"advanced":
        bool, "echo_witnessed": bool, "frames": [...],
        "kinds": {...}, "elapsed_s"}. advanced=False is
        an honest no-advance in the window - check the
        full-RepliesList index and entry first; a wrong
        visible-position index advances to the WRONG
        entry rather than failing, so read the frames."""
        self._check_in_world("select a dialog reply")
        t0 = time.time()
        self.dialog_reply(object_id, reply_index,
                          entry_index)
        res = self._dialog_watch(
            t0, timeout, accept_reply_echo=True)
        return {"advanced": res["seen"],
                "echo_witnessed": res["echo_seen"],
                "frames": res["frames"],
                "kinds": res["kinds"],
                "elapsed_s": res["elapsed_s"]}

    def use_object(self, object_id: int, bit_byte: int = 0x40):
        """Use a world object (wire (6, 0x0B); INTERACT.md).
        The server queues AddUseObjectAction: the creature
        walks to the object and fires its used/open
        behaviour (placeable OnUsed, door open - NOT
        creature conversations; that is dialog(),
        pass 15). bit_byte carries the two ReadBOOLs -
        close_inventory at mask 0x80, left_click at mask
        0x40; the default 0x40 is the plain GUI left-click.
        There is no direct reply frame; witness the effect
        (dialog frames, the object stream, the location
        record)."""
        self._check_in_world("use an object")
        self._raw_queue.put(
            build_input_use_object(object_id, bit_byte))

    def use_object_witnessed(self, object_id: int,
                             bit_byte: int = 0x40,
                             timeout: float = 4.0) -> dict:
        """Use a world object and watch for the queue
        witness (INTERACT.md pass 3): an accepted
        (6, 0x0B) draws a (5, 1) UpdateObject for the
        acting creature, mask 0x42, whose 0x40 group
        embeds the target's oid. Returns {"witnessed":
        bool, "witness": {"actor_oid", "mask", "age_s"}
        or None, "elapsed_s", "bit_byte"}.

        bit_byte is restricted to the three forms the
        probes proved queue the action - 0x40 (plain
        left-click, the default), 0x00 (radial-style),
        0x80 (close_inventory only). 0xC0 (both bits) is
        refused outright: it takes the handler's
        close-inventory branch and queues nothing
        (INTERACT.md pass 3), so no caller of this
        method can produce it.

        No witness is NOT proof of failure: queue
        acceptance is server-side, and the action-state
        record is only broadcast for actions the stream
        carries - a use that queues against an object
        the stream does not track may land silently.
        Witness the effect instead (the object's
        behaviour, dialog frames, the location record)."""
        if bit_byte not in (0x00, 0x40, 0x80):
            raise ValueError(
                f"bit_byte 0x{bit_byte & 0xFF:02x} is not a "
                "proven use form (0x00 / 0x40 / 0x80); "
                "0xC0 in particular queues nothing - see "
                "INTERACT.md pass 3")
        self._check_in_world("use an object")
        own = self._own_object_id()
        target = object_id & 0x7FFFFFFF
        t0 = time.time()
        self.use_object(object_id, bit_byte)
        deadline = t0 + max(0.0, timeout)
        while True:
            with self._state_lock:
                events = [e for e in self.object_update_events
                          if e["received_at"] >= t0]
            for e in events:
                if target in e["oids"] \
                        and (own is None
                             or e["object_id"] == own):
                    return {
                        "witnessed": True,
                        "witness": {
                            "actor_oid": e["object_id"],
                            "mask": e["mask"],
                            "age_s": round(
                                time.time()
                                - e["received_at"], 1)},
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "bit_byte": bit_byte}
            if time.time() >= deadline:
                return {"witnessed": False, "witness": None,
                        "elapsed_s": round(
                            time.time() - t0, 1),
                        "bit_byte": bit_byte}
            time.sleep(0.1)

    def change_door_state(self, object_id: int, animation: int):
        """Drive a door's state directly (wire (6, 3);
        INTERACT.md): OBJECTID + WORD animation selector,
        queued as AddCloseDoorAction. The selector enum is
        probe-settled, not documented - prefer use_object
        on the door unless the caller specifically needs
        the use-semantics-free path."""
        self._check_in_world("change a door state")
        self._raw_queue.put(
            build_input_change_door_state(object_id, animation))

    # ------------------------------------------------------------ cast + rest

    def rest(self):
        """Rest (wire (6, 0x0D); CAST_REST_RESEARCH.md).
        Empty body. Live-proven 2026-12-06: the spike
        answered "You have begun to rest". Completion
        lands seconds later - witness HP / spell uses
        restored in the .bic after logout, not here."""
        self._check_in_world("rest")
        self._raw_queue.put(build_input_rest())

    def respawn(self):
        """Respawn after death (wire (0x25, 0x01)
        DeathRespawn; issue #43). Empty body - the death
        panel Respawn button. Only meaningful while dead:
        the server fires OnPlayerRespawn (HABD: XP/GP
        penalty, teleport to the respawn point). Witness
        the location record moving / HP restored / the
        (0x24, 0x02) panel teardown, not a reply frame -
        there is none."""
        self._check_in_world("respawn")
        self._raw_queue.put(build_death_respawn())

    def area_loaded_reanswer(self):
        """Send one manual (4, 3) AreaLoaded answer.

        Entry-limbo discriminator / recovery (2026-12-12):
        the automatic entry answer fires at load+14 s and,
        on the deployed tree, retries 18 times every 5 s;
        after that cap a seat whose transition never
        committed (ticks_54_2 stays 0, prc_onenter repeats,
        LOCPERSIST saves skipped no-area) never answers
        again on its own. One manual answer minutes into
        limbo separates the two remaining reads: ticks
        start = the server was still waiting for a (4, 3)
        it would accept; nothing changes = the server
        ignores (4, 3) without a fresh (4, 1) ClientArea,
        or the repeat onenter resets the transition.
        Harmless on a placed seat: it is the same bare
        frame the entry path and every post-entry (4, 1)
        re-answer already send."""
        self._check_in_world("re-answer AreaLoaded")
        self._area_loaded_sent = True
        if hasattr(self, "area_loaded_answers"):
            self.area_loaded_answers += 1
        self._raw_queue.put(AREA_LOADED)

    def cast_spell(self, spell_id: int, multi_class: int,
                   domain_level: int = 0, meta_type: int = 0,
                   flags: int = 0, target: int = None,
                   position: tuple = None,
                   spell_target_type: int = 0) -> dict:
        """Cast a memorized spell (wire (6, 0x12);
        CAST_REST_RESEARCH.md). Start with a flags=0
        self-cast on a placed spellcasting seat; witness
        the engine log plus the .bic uses-left delta
        after logout. Refusals are silent or feedback
        messages - there is no deny frame.

        Post-login settle (CAST_SETTLE_SECONDS): the
        cast is held until the seat has been in-world
        that long, anchored on in_world_at (the bisect
        measured its delays from in-world entry) and
        falling back to connected_at when the entry
        stamp is missing. A session with neither stamp
        (bare test sessions) sends immediately. Returns
        {"waited_s": seconds held, "age_s": seconds
        since the settle anchor when the frame went
        out (None with no anchor)} - the tool reports
        both, so an operator can see the fix working.
        Cast-only: rest / use / memorize do not wait."""
        self._check_in_world("cast a spell")
        anchor = self.in_world_at or self.connected_at
        waited = 0.0
        age = None
        if anchor is not None:
            now = time.time()
            age = now - anchor
            remaining = CAST_SETTLE_SECONDS - age
            if remaining > 0:
                waited = remaining
                deadline = anchor + CAST_SETTLE_SECONDS
                while time.time() < deadline:
                    time.sleep(0.25)
                age = time.time() - anchor
        self._raw_queue.put(build_input_cast_spell(
            spell_id, multi_class, domain_level, meta_type,
            flags, target, position, spell_target_type))
        return {"waited_s": round(waited, 1),
                "age_s": round(age, 1) if age is not None
                else None}

    def cast_spell_like_ability(self, spell_id: int,
                                caster_level: int,
                                flags: int = 0,
                                target: int = None,
                                position: tuple = None) -> dict:
        """Cast a spell-like ability (wire (6, 0x23);
        CAST_REST_RESEARCH.md). The item "Cast Spell"
        property / talent path, not the memorized-cast
        path: DWORD spell_id, BYTE caster_level, BYTE
        flags (0x1 HAS_TARGET + OBJECTID, 0x2
        HAS_POSITION + Vector). Same post-login settle
        as cast_spell (the threshold was bisected on
        the cast family; an SLA fired inside it would
        confound the first live probe). Returns the
        same {"waited_s", "age_s"} report. Refusals
        are silent or feedback messages - no deny
        frame; witness the effect / item charges /
        talent uses server-side or in the .bic."""
        self._check_in_world("cast a spell-like ability")
        anchor = self.in_world_at or self.connected_at
        waited = 0.0
        age = None
        if anchor is not None:
            now = time.time()
            age = now - anchor
            remaining = CAST_SETTLE_SECONDS - age
            if remaining > 0:
                waited = remaining
                deadline = anchor + CAST_SETTLE_SECONDS
                while time.time() < deadline:
                    time.sleep(0.25)
                age = time.time() - anchor
        self._raw_queue.put(
            build_input_cast_spell_like_ability(
                spell_id, caster_level, flags, target,
                position))
        return {"waited_s": round(waited, 1),
                "age_s": round(age, 1) if age is not None
                else None}

    def memorize_spell(self, spell_id: int, spell_slot: int,
                       multi_class: int = 0,
                       domain_level: int = 0,
                       meta_type: int = 0):
        """Memorize a spell into a spellbook slot (wire
        (6, 0x10); CAST_REST_RESEARCH.md). A GUI wizard
        edits the spellbook over the wire, so post-rest
        re-memorization rides this verb. Lands in
        CNWSCreatureStats::SetMemorizedSpellSlot. Witness
        the saved .bic after logout (the memorized entry
        appearing in the list), not on the wire. Refusals
        are silent or feedback messages - there is no
        deny frame."""
        self._check_in_world("memorize a spell")
        self._raw_queue.put(build_input_memorize_spell(
            multi_class, spell_id, spell_slot, domain_level,
            meta_type))

    def unmemorize_spell(self, spell_level: int,
                         spell_slot: int,
                         multi_class: int = 0):
        """Clear a memorized spellbook slot (wire
        (6, 0x11); CAST_REST_RESEARCH.md). The inverse
        of memorize_spell: a GUI wizard edits the
        spellbook over the wire, so swapping a
        memorized spell rides this verb plus
        memorize_spell. Lands in
        CNWSCreatureStats::ClearMemorizedSpellSlot.
        Witness the saved .bic after logout (the
        memorized entry gone from the list), not on
        the wire. Refusals are silent or feedback
        messages - there is no deny frame."""
        self._check_in_world("unmemorize a spell")
        self._raw_queue.put(build_input_unmemorize_spell(
            multi_class, spell_level, spell_slot))

    # ------------------------------------------------------------ movement

    def _echo_position(self, marker: str, wait_s: float = 8.0):
        """Own position from a shout echo (see shout()):
        send the marker, wait for the server's echo of it
        in the heard-chat ring, return its (x, y, z) or
        None."""
        self.shout(marker)
        t0 = time.time()
        while time.time() - t0 < wait_s:
            for e in self.chat_snapshot(50):
                if e.get("text") == marker \
                        and e.get("position") is not None:
                    return tuple(e["position"])
            time.sleep(0.5)
        return None

    def move_to(self, x, y, z=0.0, timeout=30.0,
                arrive_radius=1.0, area_oid=OBJECT_INVALID,
                position_provider=None, poll_s=2.0,
                stuck_after=6.0):
        """pc_move_to (docs/movement-design.md SS5): send
        WalkToWayPoint (6, 1) for a destination, then watch
        own position until arrival, stuck, or timeout -
        blocking-with-timeout, the approved v1 shape (walk
        only: the run option lives in the body's unpinned
        flag group).

        Position comes from `position_provider` (a callable
        returning (x, y, z) or None) when given - tests and
        rigs with a ground-truth feed inject one - and
        otherwise from shout echoes, one short probe shout
        per sample (visible in other clients' chat logs on
        a populated server; prefer a provider there).

        Returns {outcome, from, destination, end,
        elapsed_s, samples}; outcome is arrived / stuck
        (no movement for 6 s while still outside the
        radius) / timeout / unverifiable (no position
        sample could be read at all).

        LIVE STATUS (spike, 2026-12-03): the send is
        accepted silently and the creature does not move -
        even once the creature is verifiably placed (the
        placement fix in the class docstring), WalkTo and
        FollowMe draw no movement, while TurnOnSpot does
        rotate the creature, so the Input family is
        dispatched but the walk verbs specifically go
        unanswered (PLAYER.md, Movement). The MCP layer's
        player_move therefore drives movement through the
        module bridge when one is configured, and this wire
        verb remains for the day the walk answers."""
        self._check_in_world("move")
        dest = (float(x), float(y), float(z))

        def sample():
            if position_provider is not None:
                p = position_provider()
                return tuple(p) if p is not None else None
            return self._echo_position(
                f"pcpos-{int(time.time() * 1000) % 100000000}")

        start = sample()
        self._raw_queue.put(build_input_walk_to(
            area_oid, dest[0], dest[1], dest[2]))
        t0 = time.time()
        last_pos = start
        last_move_at = time.time()
        samples = 0
        got_any = start is not None
        outcome = None
        while time.time() - t0 < timeout:
            time.sleep(poll_s)
            pos = sample()
            if pos is None:
                continue
            got_any = True
            samples += 1
            if last_pos is None \
                    or _dist2d(pos, last_pos) > 0.05:
                last_pos = pos
                last_move_at = time.time()
            if _dist2d(pos, dest) <= arrive_radius:
                outcome = "arrived"
                break
            if time.time() - last_move_at >= stuck_after:
                outcome = "stuck"
                break
        if outcome is None:
            outcome = "timeout" if got_any else "unverifiable"
        return {"outcome": outcome, "from": start,
                "destination": dest, "end": last_pos,
                "elapsed_s": round(time.time() - t0, 1),
                "samples": samples}

    def drive_abort(self):
        """AbortDriveControl (6, 0x21): remove the queued
        action-51 Drive node. No reply frame; the witness
        is position stopping."""
        self._check_in_world("abort drive")
        self._raw_queue.put(
            build_input_abort_drive_control())
        return {"sent": True}

    def drive_to(self, x, y, area_oid=None, timeout=60.0,
                 arrive_radius=0.6, position_provider=None,
                 poll_s=1.0, stuck_after=8.0,
                 resend_s=0.25):
        """DriveControl (6, 0x1D) locomotion to (x, y) in
        the current area - LIVE-PROVEN 2026-12-12 on the
        spike rig seat (Hall (52.93, 32.0) -> (51.45,
        32.72) under tap; INTERACT.md DriveControl pin).

        Wire semantics (client RE + tap): the FLOAT pair
        is a DIRECTION vector, not a destination; the
        WORD(12) is heading in degrees x10; byte2=1 is
        the drive-engaged flag (byte2=0 queues and
        executes action 51 but does not locomote;
        byte1=1 adds a strafe/turn component - keep 0).
        The handler gate requires the OBJECTID to equal
        the creature's current area oid exactly
        (area+0x140, a small server oid - the perception
        stream's area records are NOT wire oids), plus
        creature+0x8a4 == 0 and +0xec == 1. A wrong oid
        queues NOTHING, silently, so area_oid is
        required until the parser learns the real area
        oid from the entry sync; never guess one.

        Sends stream at ~4 Hz (the real client's
        UpdateDriveMode cadence) with direction/heading
        recomputed from the latest sampled position,
        until arrival, stuck, or timeout; AbortDrive
        Control is always sent at the end. Returns the
        move_to result shape plus area_oid / sends."""
        self._check_in_world("drive")
        if area_oid is None:
            raise SessionError(
                "drive: area_oid is required - the "
                "DriveControl gate needs the exact current "
                "area oid (small server oid, area+0x140); "
                "perception area records are not wire oids "
                "and a wrong oid queues nothing silently")
        import math
        dest = (float(x), float(y), 0.0)

        def sample():
            if position_provider is not None:
                p = position_provider()
                return tuple(p) if p is not None else None
            return self._echo_position(
                f"pcpos-{int(time.time() * 1000) % 100000000}")

        start = sample()
        state = {"pos": start, "stop": False, "sends": 0}

        def sender():
            while not state["stop"]:
                pos = state["pos"] or start or (0.0, 0.0, 0.0)
                dx = dest[0] - pos[0]
                dy = dest[1] - pos[1]
                norm = math.hypot(dx, dy)
                if norm > 1e-6:
                    heading = int(round(
                        math.degrees(math.atan2(dy, dx))
                        * 10)) % 3600
                    self._raw_queue.put(
                        build_input_drive_control(
                            dx / norm, dy / norm, area_oid,
                            word=heading, byte1=0, byte2=1))
                    state["sends"] += 1
                time.sleep(resend_s)

        thread = threading.Thread(target=sender, daemon=True)
        thread.start()
        t0 = time.time()
        last_pos = start
        last_move_at = time.time()
        samples = 0
        got_any = start is not None
        outcome = None
        try:
            while time.time() - t0 < timeout:
                time.sleep(poll_s)
                pos = sample()
                if pos is None:
                    continue
                got_any = True
                samples += 1
                state["pos"] = pos
                if last_pos is None \
                        or _dist2d(pos, last_pos) > 0.05:
                    last_pos = pos
                    last_move_at = time.time()
                if _dist2d(pos, dest) <= arrive_radius:
                    outcome = "arrived"
                    break
                if time.time() - last_move_at >= stuck_after:
                    outcome = "stuck"
                    break
        finally:
            state["stop"] = True
            thread.join(timeout=2.0)
            self._raw_queue.put(
                build_input_abort_drive_control())
        if outcome is None:
            outcome = "timeout" if got_any else "unverifiable"
        return {"outcome": outcome, "from": start,
                "destination": dest, "end": last_pos,
                "elapsed_s": round(time.time() - t0, 1),
                "samples": samples, "area_oid": area_oid,
                "sends": state["sends"]}

    def follow_drive(self, object_id, area_oid=None,
               timeout=120.0, stop_radius=2.0,
               slice_s=10.0, max_target_age_s=30.0):
        """Follow a perceived creature by driving at its
        latest perceived position in slices.

        There is no server follow-a-party-member verb
        (desk pin 2026-12-11: the (6, 0x1B) associate
        command gate refuses non-associates, so the
        queued-action stall reading was wrong - nothing
        ever queued). Follow therefore rides DriveControl:
        read the target position from the (5, 1) object
        stream, drive_to it, re-read, repeat until within
        stop_radius of the freshest perceived position,
        the target goes stale/lost, a drive slice gets
        stuck, or timeout. The stream is event-driven, so
        a stationary target position can be old yet true;
        max_target_age_s bounds how old a position may be
        before follow reports target-lost instead of
        driving at a ghost. Returns outcome one of
        arrived / stuck / target-lost / timeout /
        unverifiable, plus slices and last positions."""
        self._check_in_world("follow")
        t0 = time.time()
        slices = 0
        last_target = None
        last_end = None
        while time.time() - t0 < timeout:
            entry = None
            for e in self.object_stream_snapshot():
                if e.get("object_id") == object_id \
                        and e.get("position"):
                    entry = e
                    break
            if entry is None \
                    or entry.get("age_s", 0) \
                    > max_target_age_s:
                return {"outcome": "target-lost",
                        "object_id": object_id,
                        "target": last_target,
                        "end": last_end, "slices": slices,
                        "elapsed_s":
                            round(time.time() - t0, 1)}
            tx, ty = entry["position"][0], \
                entry["position"][1]
            last_target = (tx, ty)
            remaining = timeout - (time.time() - t0)
            res = self.drive_to(
                tx, ty, area_oid=area_oid,
                timeout=min(slice_s, remaining),
                arrive_radius=stop_radius)
            slices += 1
            last_end = res.get("end")
            if res["outcome"] == "arrived":
                # Arrived at the perceived spot; one fresh
                # read decides whether the target is still
                # there (arrived) or moved on (keep going).
                fresh = None
                for e in self.object_stream_snapshot():
                    if e.get("object_id") == object_id \
                            and e.get("position"):
                        fresh = e
                        break
                if fresh is None or last_end is None \
                        or _dist2d(
                            last_end,
                            (fresh["position"][0],
                             fresh["position"][1],
                             0.0)) <= stop_radius:
                    return {"outcome": "arrived",
                            "object_id": object_id,
                            "target": last_target,
                            "end": last_end,
                            "slices": slices,
                            "elapsed_s":
                                round(time.time() - t0, 1)}
                continue
            if res["outcome"] in ("stuck",
                                  "unverifiable"):
                return {"outcome": res["outcome"],
                        "object_id": object_id,
                        "target": last_target,
                        "end": last_end, "slices": slices,
                        "elapsed_s":
                            round(time.time() - t0, 1)}
            # slice timeout: target may have moved; loop
            # re-reads its position and drives again.
        return {"outcome": "timeout",
                "object_id": object_id,
                "target": last_target, "end": last_end,
                "slices": slices,
                "elapsed_s": round(time.time() - t0, 1)}

    def _record_levelup(self, payload: bytes):
        """Record the server's level-up family messages
        (major 0x1D): the Begin reply (04), Confirmation
        (01), Deny (02) and LevelUpButtonOn (03), with their
        raw bodies, for level_up() to judge the outcome."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x1D:
                continue
            self.levelup_events.append({
                "minor": mino,
                "body": payload[off + 7:off + total],
                "at": time.time()})

    def _record_examine_replies(self, payload: bytes):
        """Record the server's ExamineGui replies (major
        0x1B, minors 0x02-0x06) with their raw bodies, for
        examine() callers to judge and for the reply
        fixtures to be built from (INTERACT.md)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x1B:
                continue
            if mino in (0x02, 0x03, 0x04, 0x05, 0x06):
                self.examine_replies.append({
                    "minor": mino,
                    "body": payload[off + 7:off + total],
                    "at": time.time()})

    def _record_message_census(self, payload: bytes):
        """Census every server->client message (major, minor,
        body capped at 8 KiB) for dialog_witnessed; the
        dialog reply family is unrecorded, so the census is
        how its first live open gets captured."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            self.message_events.append({
                "major": maj, "minor": mino,
                "body": payload[off + 7:off + total][:8192],
                "at": time.time()})

    def _record_login_replies(self, payload: bytes):
        """Record the login family's verdict messages:
        (02, 05) Confirm, (02, 06) Deny, (02, 12)
        CharacterFail (body carries a DWORD reason). These
        are the creation upload's verdicts (PLAYER.md,
        Creation)."""
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or maj != 0x02:
                continue
            if mino in (0x05, 0x06, 0x12):
                self.login_replies.append(
                    (mino, payload[off + 7:off + total],
                     time.time()))

    def _handle_data_payload(self, payload: bytes):
        self._record_roster(payload)
        self._record_party(payload)
        self._record_chat(payload)
        self._record_server_messages(payload)
        self._record_object_stream(payload)
        self._record_levelup(payload)
        self._record_examine_replies(payload)
        self._record_message_census(payload)
        self._record_login_replies(payload)
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
                chars = parse_character_list(
                    payload[off:off + total])
                if chars:
                    self.characters = chars
                if self._want_upload is not None \
                        and not self._upload_sent:
                    # Creation: the list message (empty or
                    # not) is the cue to upload the new
                    # character's .bic instead of selecting.
                    self._send_upload()
                elif chars:
                    self._maybe_select()
            elif self._ifo_sent \
                    and (maj, mino) not in _PRE_WORLD_KINDS \
                    and not self._in_world_evt.is_set():
                # World data the pre-world phase never produces:
                # the area/object stream after entering.
                self.in_world_at = time.time()
                with self._state_lock:
                    self.state = "in-world"
                self._in_world_evt.set()
                # The (4, 3) AreaLoaded answer is NOT sent
                # here: it is scheduled from _tick, after the
                # module's entry-restore jump has fired. An
                # answer that arrives before the jump (or
                # never) leaves the creature un-placed - the
                # server treats the area transition as
                # uncommitted and the jump's effect evaporates
                # (live probes, 2026-12-03: PLACE1 vs PLACE6;
                # PLAYER.md, Placement).
        # Same-bundle race guard as the DM session: evidence
        # recorded above (roster, latched (31, 03)) is
        # re-evaluated now that any entry request is sent.
        self._maybe_mark_in_world()

    def _maybe_select(self):
        if self._want_upload is not None:
            # Creation session: never select an existing
            # character; the upload is the entry path.
            return
        if self._select_sent or not self.characters:
            return
        want = self._want_character
        pick = None
        for name, resref in self.characters:
            if want and resref.lower() == want.lower():
                pick = (name, resref)
                break
        if pick is None and want is None:
            pick = self.characters[0]
        if pick is None:
            return
        self.selected_character = pick[1]
        self._send_data(0x4A, build_character_select(0, pick[1]))
        self._select_sent = True
        # The direct server-vault load (02, 11) is the door
        # that enters (the IFO request alone cannot: nothing
        # stages a character for it on this build). Send the
        # load now and the IFO request after it, from _tick -
        # the order is what places the creature (see the
        # class docstring).
        self._send_data(0x4A, build_login_load_character(pick[1]))
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._load_sent_at = time.time()
        self._area_loaded_due_at = (self._load_sent_at
                                    + self.AREA_LOADED_DELAY_S)
        self._module_loaded_due_at = (self._load_sent_at
                                      + self.MODULE_LOADED_DELAY_S)

    def _send_upload(self):
        """Upload a new character's .bic with (02, 0x13)
        (build_login_new_character). The server's
        LoadCharacterStart loads the uploaded character the
        way the direct load loads a vault one, so the entry
        timers key off the upload exactly as off the load:
        _tick sends the entry request at +IFO_DELAY_S and
        the AreaLoaded answer at +AREA_LOADED_DELAY_S, and
        the hold loop's in-world flip accepts the upload as
        an entry request (_direct_load_sent). The server's
        verdict lands in login_replies ((02, 05) Confirm /
        (02, 06) Deny / (02, 12) CharacterFail)."""
        self._send_data(0x4A, build_login_new_character(
            self._want_upload))
        self._upload_sent = True
        self._direct_load_sent = True
        self._mark_entry_requested()
        self._load_sent_at = time.time()
        self._area_loaded_due_at = (self._load_sent_at
                                    + self.AREA_LOADED_DELAY_S)

    # ------------------------------------------------------------ level-up

    def level_up(self, class_id, hit_die, skill_changes=None,
                 skill_points_remaining=0, feats=None,
                 spells_added=None, spells_removed=None,
                 ability_gain=None, familiar_type=0,
                 familiar_name="", companion_type=0,
                 companion_name="", domains=None, school=None,
                 timeout=20.0):
        """Level the in-world character up (wire major
        0x1D; PLAYER.md, Level-up). Sends the Begin request
        (1D, 04) in its bare form, waits for the server's
        Begin reply (the valid-class list), and - ONLY if
        that reply arrived - sends the submission (1D, 00)
        built by protocol.build_levelup_submission, then
        waits for the verdict. The verdict IS the
        Confirmation: SendServerToPlayerLevelUp_
        Confirmation(player, flag) sends minor 0x01 for
        success and minor 0x02 for failure, both with an
        EMPTY body (disasm @0x5bdb50) - the minor is the
        flag, there is no body byte to read. Returns a
        dict: outcome ("confirmed" / "denied" /
        "no-verdict" / "no-begin-reply"), confirmation
        ("success" / "failure" / None, from the verdict
        minor), the Begin reply body (bytes, or None),
        and the level-up events recorded during the
        call.

        Caveat, live-proven 2026-12-04T22:53Z: in the
        proof runs (legalplayer3, Druid 1->2 and 2->3,
        both applied - the saved .bic gained both
        LvlStatList entries) NO Confirmation arrived on
        the protocol seat's wire inside the wait, so a
        "no-verdict" outcome does NOT mean the level-up
        failed; it means the wire gave no verdict. The
        applied level in the character's persisted
        state is the ground truth.

        The Begin-reply gate is a crash guard, not a
        courtesy. The handler validates an order-correct
        submission and then dereferences the player's
        LastUpdateObject (player+0xa8), which exists
        only because this session sent (3, 2)
        ModuleLoaded at entry and the update cycle ran
        (see build_levelup_submission's docstring). A
        submission that reaches the handler from a seat
        whose state was never armed segfaults the
        server - proven twice (2026-12-04T05:57Z,
        21:52:01Z). The Begin reply is the wire witness
        that the server considers the character
        level-up-able (a CanLevelUp()-false Begin is
        answered with a failure Confirmation instead),
        so no reply means no submission, ever. The
        verdict wait is strict: no verdict inside
        `timeout` seconds is reported, never guessed."""
        self._check_in_world("level up")
        t0 = time.time()
        mark = len(self.levelup_events)
        self._raw_queue.put(build_levelup_begin())
        # Wait briefly for the Begin reply (minor 04).
        begin_body = None
        deadline = min(t0 + 6.0, t0 + timeout)
        while time.time() < deadline:
            for ev in self.levelup_events[mark:]:
                if ev["minor"] == 0x04:
                    begin_body = ev["body"]
                    break
            if begin_body is not None:
                break
            time.sleep(0.1)
        if begin_body is None:
            return {"outcome": "no-begin-reply",
                    "confirmation": None,
                    "begin_reply": None,
                    "events": self.levelup_events[mark:],
                    "elapsed_s": round(time.time() - t0, 1)}
        self._raw_queue.put(build_levelup_submission(
            class_id, hit_die, skill_changes=skill_changes,
            skill_points_remaining=skill_points_remaining,
            feats=feats, spells_added=spells_added,
            spells_removed=spells_removed,
            ability_gain=ability_gain,
            familiar_type=familiar_type,
            familiar_name=familiar_name,
            companion_type=companion_type,
            companion_name=companion_name,
            domains=domains, school=school))
        outcome = "no-verdict"
        confirmation = None
        while time.time() - t0 < timeout:
            for ev in self.levelup_events[mark:]:
                if ev["minor"] == 0x01:
                    outcome = "confirmed"
                    confirmation = "success"
                elif ev["minor"] == 0x02:
                    outcome = "denied"
                    confirmation = "failure"
            if outcome != "no-verdict":
                break
            time.sleep(0.1)
        return {"outcome": outcome,
                "confirmation": confirmation,
                "begin_reply": begin_body,
                "events": self.levelup_events[mark:],
                "elapsed_s": round(time.time() - t0, 1)}

    def _tick(self, now):
        super()._tick(now)
        if self._load_sent_at is not None \
                and not self._ifo_sent \
                and now - self._load_sent_at >= self.IFO_DELAY_S:
            self._load_sent_at = None
            try:
                self._send_data(0x4A, build_login_ifo())
            except Exception:
                return
            self._ifo_sent = True
        if self._area_loaded_due_at is not None \
                and not self._area_loaded_sent \
                and now >= self._area_loaded_due_at:
            self._area_loaded_due_at = None
            self._area_loaded_sent = True
            self._raw_queue.put(AREA_LOADED)

    def status(self) -> dict:
        st = super().status()
        st["characters"] = [
            {"name": n, "resref": r} for n, r in self.characters]
        st["selected_character"] = self.selected_character
        st["upload_sent"] = self._upload_sent
        st["login_replies"] = [
            {"minor": m, "body": b.hex()}
            for m, b, _t in self.login_replies]
        if self.state == "in-world":
            st["phase"] = "in-world"
        elif self._ifo_sent:
            st["phase"] = "entry-requested"
        elif self.characters:
            st["phase"] = "character-list"
        elif self.state in ("connected", "connecting"):
            st["phase"] = "lobby"
        else:
            st["phase"] = self.state
        return st


# The DM entry request on the wire. NOTE: this is the bare
# 3-byte form, not build_login_ifo()'s length-fielded form -
# traced live (INWORLD.md), the server answers the bare form
# with the P 02 10 entry confirmation and silently drops
# the length-fielded one in the (02, 0f) handler's read-
# underflow check. The player session keeps its own form
# (PLAYER.md); the two were verified separately.
DM_LOGIN_IFO = b"p\x02\x0f"

# The AreaLoaded answer (4, 3), bare form: the client sends
# it once it has the area; live census (2026-12-03) shows the
# server's (54, 2) housekeeping stream to a seat starts only
# after this answer. The length-fielded form was also sent
# in the same probe window; the bare form alone was later
# shown sufficient (the stream began the same second).
AREA_LOADED = b"p\x04\x03"

# The ModuleLoaded message (3, 2), bare form: the client
# sends it once it has loaded the module. The flood capture
# predates module load, so the replay never contained it,
# and no seat sent it until the 2026-12-04 perception
# probes: sent after the character load it unlocks the
# server's major-5 object-update stream to the seat (the
# entry (5, 1) burst plus event-driven updates for other
# creatures); sent in the character-list lobby it changed
# nothing. It does NOT unlock (3, 1) ModuleInfo or
# (4, 1) ClientArea - those remain ungated only for the
# real client's module-load phase (PLAYER.md, Perception).
MODULE_LOADED = b"p\x03\x02"
