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
import threading
import time
from collections import deque

from . import hydrogen
from .hydrogen import XXClient, secretbox_decrypt, secretbox_encrypt
from .poll import poll_server
from .protocol import (BNCS_CONN_BYTE_PLAYER, BNVR_CODES,
                       CHAT_CHANNELS,
                       PLAYER_CTX, PLAY_MODULE_LIST_REQUEST,
                       build_bncs, build_bnvs,
                       build_character_select,
                       build_dm_chat, build_frame, build_login_ifo,
                       build_login_load_character,
                       build_party_accept, build_party_chat,
                       build_party_invite,
                       build_player_bnvs, build_player_chat,
                       bnvs_strings, bnvs_strings_player,
                       parse_bncr, parse_bnvr,
                       parse_character_list, parse_chat_message,
                       parse_frame,
                       parse_play_module_character)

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


class NWNSession:
    """Raw encrypted transport to one server (one kx session)."""

    def __init__(self, host: str, port: int, timeout: float = 5.0):
        self.addr = (host, port)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("0.0.0.0", 0))
        self.sock.settimeout(timeout)
        self.kx = None
        self.session_id = None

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
        return secretbox_decrypt(data[5:], 0, PLAYER_CTX, rx)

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
        self.selected_character = None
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
        # hold-thread-owned frame bookkeeping
        self._next_id = 0
        self._last_ack = 0xFFFF
        self._seen_server_ids = set()

    # ------------------------------------------------------------ connect

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None):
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
        self.selected_character = None
        self._select_sent = False
        self._ifo_sent = False
        self._ifo_confirmed = False
        self._direct_load_sent = False
        self._3103_seen_at = None
        self._entry_requested_at = None
        self._world_traffic_at = None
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

    def _send_data(self, ftype, payload):
        frame = build_frame(self._next_id, self._last_ack, ftype,
                            payload)
        self._sess.send_plaintext(frame)
        self._next_id = (self._next_id + 1) & 0xFFFF
        self.frames_out += 1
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
                fid = fr["frame_id"]
                if fid not in self._seen_server_ids:
                    self._seen_server_ids.add(fid)
                    expect = 0 if self._last_ack == 0xFFFF else \
                        (self._last_ack + 1) & 0xFFFF
                    if fid == expect:
                        self._last_ack = fid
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
        self.in_world_at = time.time()
        with self._state_lock:
            self.state = "in-world"
        self._in_world_evt.set()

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
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50 or (maj, mino) != (0x31, 0x03):
                continue
            entry = parse_play_module_character(
                payload[off:off + total])
            if entry is None:
                continue
            entry = dict(entry)
            entry["seen_at"] = time.time()
            with self._state_lock:
                self.roster[entry["object_id"]] = entry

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

    def party_snapshot(self) -> list:
        """The recorded incoming party traffic: one dict per
        message with major, minor and the body as hex."""
        with self._state_lock:
            msgs = list(self.party_messages)
        return [{"major": maj, "minor": mino, "body": body.hex()}
                for maj, mino, body in msgs]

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
        # The entry confirmation is a bare 3-byte message
        # (no length field), which the message walker cannot
        # frame; match its signature directly.
        if self._ifo_sent and b"P\x02\x10" in payload:
            self._ifo_confirmed = True
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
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

    # ------------------------------------------------------------ actions

    def say(self, text: str):
        with self._state_lock:
            if self.state != "in-world":
                raise SessionError(
                    f"cannot send chat while session is "
                    f"{self.state}")
        self._chat_queue.put(text)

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
    session selects a character (p 11 03) and asks to enter
    the world with it (p 02 0f, Login_LoginIFOCharacter).
    The IFO answer on this build is NeedCharacter (P 02 10)
    - nothing is ever staged, and the answer never reaches
    the player client - so the session follows the select
    and IFO with the direct server-vault load (02, 11)
    itself, the door that actually enters the world
    (INWORLD.md).

    A player session may legitimately remain in the
    character-list lobby (no character in the vault, or the
    entry step not answered), so connect() does not tear the
    session down when in-world is not reached; status()
    reports the phase honestly.
    """

    _require_in_world = False

    def __init__(self):
        super().__init__()
        self.characters = []
        self.selected_character = None
        self._want_character = None
        self._select_sent = False
        self._ifo_sent = False

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0,
                character: str = None):
        self._want_character = character
        self.characters = []
        self.selected_character = None
        self._select_sent = False
        self._ifo_sent = False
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

    def party_say(self, text: str):
        """Send party chat (wire (9, 6)). Only party members
        receive it - a member's session recording the message
        (party_snapshot) witnesses the formed party."""
        self._check_in_world("send party chat")
        self._raw_queue.put(build_party_chat(text))

    def _handle_data_payload(self, payload: bytes):
        self._record_roster(payload)
        self._record_party(payload)
        self._record_chat(payload)
        for off, d, maj, mino, total in _walk_messages(payload):
            if d != 0x50:
                continue
            if (maj, mino) == (0x11, 0x02) and not self._ifo_sent:
                chars = parse_character_list(
                    payload[off:off + total])
                if chars:
                    self.characters = chars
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
        # Same-bundle race guard as the DM session: evidence
        # recorded above (roster, latched (31, 03)) is
        # re-evaluated now that any entry request is sent.
        self._maybe_mark_in_world()

    def _maybe_select(self):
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
        self._send_data(0x4A, build_login_ifo())
        self._ifo_sent = True
        # The IFO request cannot enter on this build: nothing
        # stages the character for it, and its NeedCharacter
        # answer (P 02 10) never reaches the player client
        # (observed live - INWORLD.md, PLAYER.md). The direct
        # server-vault load (02, 11) is the door that enters,
        # so send it right behind the IFO request.
        self._send_data(0x4A, build_login_load_character(pick[1]))
        self._direct_load_sent = True
        self._mark_entry_requested()

    def status(self) -> dict:
        st = super().status()
        st["characters"] = [
            {"name": n, "resref": r} for n, r in self.characters]
        st["selected_character"] = self.selected_character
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
