"""Session core: raw transport (NWNSession) plus a managed,
thread-held DM session (DMSession) for the MCP server.

The login + hold behaviour mirrors the gate-verified prototype
flow (prototype/dm_client.py run_gate):

  handshake (BNK1..BNK4, NULL PSK) -> fresh BNCS -> BNCR -> BNVS
  -> BNVR -> settings-flood replay -> in-world on P 31 03, held by
  control-frame ping-pong (~1.5 s) plus DATA acks.

The client connects to whatever host and port the operator
configures; there is no port-based refusal.
"""
import os
import queue
import socket
import threading
import time

from . import hydrogen
from .hydrogen import XXClient, secretbox_decrypt, secretbox_encrypt
from .poll import poll_server
from .protocol import (BNVR_CODES, PLAYER_CTX, build_bncs,
                       build_bnvs, build_dm_chat, build_frame,
                       bnvs_strings, parse_bncr, parse_bnvr,
                       parse_frame)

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

    def __init__(self):
        self._state_lock = threading.Lock()
        self._stop = threading.Event()
        self._in_world_evt = threading.Event()
        self._chat_queue = queue.Queue()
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
        # hold-thread-owned frame bookkeeping
        self._next_id = 0
        self._last_ack = 0xFFFF
        self._seen_server_ids = set()

    # ------------------------------------------------------------ connect

    def connect(self, host: str, port: int, account: str,
                public_id: str, password: str, cdkey: str,
                flood_frames: list, in_world_timeout: float = 25.0):
        with self._state_lock:
            if self.state not in ("disconnected",):
                raise SessionError(
                    f"already {self.state}; disconnect first")
            self.state = "connecting"
            self.last_error = None
        self.host, self.port, self.account = host, port, account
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
            err = ("logged in but did not reach in-world state "
                   f"within {in_world_timeout:.0f}s (no P 31 03 "
                   "character message)")
            self.disconnect()
            raise SessionError(err)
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
                        0x4A, build_dm_chat(text))
                    self.chats_sent += 1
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
                    if (0x31, 0x03) in kinds \
                            and not self._in_world_evt.is_set():
                        self.in_world_at = time.time()
                        with self._state_lock:
                            self.state = "in-world"
                        self._in_world_evt.set()
                    if (0x01, 0x03) in kinds:
                        self.server_status_at = time.time()
                if fr["type"] == 0x10:
                    last_send = self._send_control()
        finally:
            with self._state_lock:
                if self.state != "disconnecting":
                    self.state = "disconnected"
            sess.close()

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
        return st
