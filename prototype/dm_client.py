#!/usr/bin/env python3
"""Minimal NWN:EE session-layer client (spike prototype).

Implements the full EE direct-connect DM login, reversed across
the 2026-12-01 spike and the follow-up auth session (see
../SPIKE.md and ../AUTH.md):

  * cleartext server polling (BNES),
  * the BNK1..BNK4 key exchange (LibHydrogen hydro_kx_XX,
    pre-overhaul wire format, NULL PSK),
  * hydro_secretbox session transport (ctx "player", msg_id 0),
  * a FRESH BNCS: layout from CNetLayerInternal::SendBNCSMessage;
    the trailing identifier field is the "platform specific
    identifier" = hex(hydro_secretbox_encrypt("", msg_id =
    platform id 11, ctx "psid", key = 32 zero bytes)) - the key
    global in the client is an unprovisioned .bss buffer,
  * BNVS responses (verified against the real client in-process):
        s1 = public_id + md5hex(cdkey_as_stored + ch2)
        s2 = md5hex(md5hex("") + ch3)     (community-name response
                                           with an empty stored
                                           community string)
        s3 = md5hex(password + ch1)
  * the 0x4D frame layer, both directions: checksum = low 16 bits
    of the raw reflected CRC-32 recurrence (poly 0xEDB88320,
    init 0, no final XOR) over frame bytes [3:], stored BE -
    CNetLayerInternal::CRCEncodeFrame/CRCBlock in the binary,
  * post-BNVR flow: the three tiny requests, session hold by
    control-frame ping-pong + DATA acks, and DM chat
    (message major 9, minor 14 = SendPlayerToServerChat_
    DungeonMaster; player talk is 9/1).

Modes:
  --gate           full login + 60 s hold + one chat message
  --replay-bncs F  legacy spike mode (handshake + replayed BNCS)

Connects to whatever host and port the operator passes.
Run from a host with direct UDP reachability to the server.
Requires HYDROGEN_LIB pointing at a libhydrogen built from the
pre-overhaul API (see hydrogen.py).

Credentials are read at runtime from the same places the real
client rigs use and are never printed: the DM password from
~/.nwn-dm-pass, the CD key (as stored) from the client's
cdkey.ini. The public CD key id is public information (it is
broadcast in cleartext polls); it is taken from --public-id /
NWN_PUBLIC_ID.
"""
import argparse
import configparser
import hashlib
import math
import os
import re
import socket
import struct
import sys
import time

import hydrogen
from hydrogen import XXClient, secretbox_decrypt, secretbox_encrypt

PLAYER_CTX = b"player\x00\x00"
PSI_CTX = b"psid\x00\x00\x00\x00"
PSI_KEY = b"\x00" * 32
PLATFORM_ID = 11
BUILD_NUMBER = 8193
BUILD_REVISION = 37
BUILD_POSTFIX = 17
BUILD_GITHASH = b"26c6e573"
BNCS_CONN_BYTE = 0x20  # connection-record byte at BNCS[6] (DM)


class ProtocolRefusal(ValueError):
    """Named, value-free refusal for malformed/unbound input."""


def _require(cond, reason):
    if not cond:
        raise ProtocolRefusal(reason)


def _byte_len_field(value, name):
    raw = value.encode() if isinstance(value, str) else bytes(value)
    _require(0 < len(raw) <= 255, name + " length out of range")
    return bytes([len(raw)]) + raw


def validate_public_id(public_id):
    _require(isinstance(public_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", public_id or "") is not None,
             "public_id charset invalid")
    return public_id


def _require_int(value, lo, hi, name):
    _require(isinstance(value, int) and not isinstance(value, bool)
             and lo <= value <= hi, name + " out of range")
    return value


class AckTracker:
    """Contiguous ack for data frames only, wrap-safe, bounded seen.

    Buffered future ids are never silently pruned: exceeding the
    window is a named refusal, so a gap cannot stall acks invisibly.
    A first data frame whose id is not 0 is recorded as
    ``nonzero_start`` and does not mint an ack for unseen ids."""
    def __init__(self, window=4096):
        _require_int(window, 1, 32768, "ack window")
        self.last_ack = 0xFFFF
        self.seen = set()
        self.window = window
        self.pruned = 0
        self.nonzero_start = None
        self._started = False
    def observe(self, frame_id, ftype):
        _require_int(frame_id, 0, 0xFFFF, "frame_id")
        _require_int(ftype, 0, 255, "ftype")
        if ftype not in (0x0A, 0x4A):
            return self.last_ack
        fid = frame_id
        if not self._started:
            self._started = True
            if fid != 0:
                self.nonzero_start = fid
        # Drop only ids already covered by last_ack (accounted);
        # future ids stay buffered or the window refusal fires.
        if self.last_ack != 0xFFFF:
            covered = {x for x in self.seen
                       if ((self.last_ack - x) & 0xFFFF) < 32768}
            self.pruned += len(covered)
            self.seen -= covered
        if fid in self.seen:
            return self.last_ack
        expect = 0 if self.last_ack == 0xFFFF else (self.last_ack + 1) & 0xFFFF
        if fid != expect and len(self.seen) >= self.window:
            raise ProtocolRefusal("ack window exceeded; buffered ids would be lost")
        self.seen.add(fid)
        while expect in self.seen:
            self.last_ack = expect
            self.seen.discard(expect)
            expect = (self.last_ack + 1) & 0xFFFF
        return self.last_ack


class ControlRateLimiter:
    """Bounds control-frame replies so a fast sender cannot drive
    unbounded ping-pong (class 7)."""
    def __init__(self, min_interval=0.25):
        self.min_interval = min_interval
        self.last_reply = 0.0
        self.suppressed = 0
    def allow(self, now=None):
        now = time.time() if now is None else now
        if now - self.last_reply >= self.min_interval:
            self.last_reply = now
            return True
        self.suppressed += 1
        return False



def md5hex(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()


# ---------------------------------------------------------------- auth

def platform_specific_identifier() -> str:
    """BNCS trailing identifier: hex of a secretbox encryption of
    the empty message (randomized AEAD; the server validates by
    decryption - CConnectionLib::GetPlatformSpecificIdentifier /
    ValidatePlatformSpec in the binary)."""
    return secretbox_encrypt(b"", PLATFORM_ID, PSI_CTX,
                             PSI_KEY).hex()


def community_name_response(in1: str, challenge: str) -> str:
    """CMstNetLayer::GenerateCommunityNameResponse =
    md5hex(md5hex(in1) + challenge). For direct-connect the stored
    community string in1 is empty."""
    return md5hex(md5hex(in1) + challenge)


def bnvs_strings(cdkey: str, public_id: str, password: str,
                 challenges: list) -> tuple:
    """The three BNVS strings for a 'P' BNCR (see AUTH.md):
    s1 = public_id + md5hex(cdkey + ch2)
    s2 = GCNR("", ch3)
    s3 = md5hex(password + ch1)"""
    validate_public_id(public_id)
    _require(isinstance(challenges, (list, tuple)) and len(challenges) == 3,
             "BNCR challenge count invalid")
    for ch in challenges:
        _require(isinstance(ch, str) and re.fullmatch(r"[0-9a-f]{32}", ch) is not None,
                 "BNCR challenge shape invalid")
    ch1, ch2, ch3 = challenges
    s1 = public_id + md5hex(cdkey + ch2)
    s2 = community_name_response("", ch3)
    s3 = md5hex(password + ch1)
    return s1, s2, s3


def load_cdkey_token(ini_path: str) -> str:
    """Extract [CDKEY] Key1 (41-char stored form); never printed."""
    parser = configparser.ConfigParser(interpolation=None, strict=True)
    try:
        with open(ini_path, encoding="utf-8-sig") as f:
            parser.read_file(f)
    except Exception:
        raise ProtocolRefusal("cdkey.ini unreadable or malformed") from None
    candidates = []
    for section in parser.sections():
        if section.strip().lower() != "cdkey":
            continue
        for key, value in parser.items(section):
            if key.strip().lower() == "key1":
                candidates.append(value.strip())
    _require(len(candidates) == 1, "cdkey.ini [CDKEY] Key1 missing or ambiguous")
    token = candidates[0]
    _require(re.fullmatch(r"[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){6}", token) is not None,
             "cdkey token shape invalid")
    return token


# ---------------------------------------------------------------- BN messages

def build_bncs(account: str, public_id: str, udp_port: int,
               client_random: int) -> bytes:
    """Assemble a fresh BNCS (layout per SendBNCSMessage)."""
    validate_public_id(public_id)
    _require(isinstance(udp_port, int) and 0 <= udp_port <= 65535, "udp_port out of range")
    _require(isinstance(client_random, int) and 0 <= client_random <= 0xFFFFFFFF, "client_random out of range")
    psi = platform_specific_identifier()
    out = bytearray()
    out += b"BNCS"
    out += struct.pack("<H", udp_port)          # [4:6] client UDP port
    out += bytes([BNCS_CONN_BYTE])              # [6]
    out += struct.pack("<I", BUILD_NUMBER)      # [7:11]
    out += struct.pack("<H", 3)                 # [11:13]
    out += b"\x00"                              # [13]
    out += struct.pack("<I", client_random)     # [14:18]
    out += _byte_len_field(account, "account")
    out += _byte_len_field(public_id, "public_id")
    out += b"\x00"                              # DM string (empty)
    out += bytes([PLATFORM_ID])
    out += _byte_len_field(psi, "psi")
    out += struct.pack("<I", BUILD_REVISION)
    out += _byte_len_field(BUILD_GITHASH, "githash")
    out += struct.pack("<I", BUILD_POSTFIX)
    return bytes(out)


def parse_bncr(packet: bytes) -> list:
    """BNCR challenges: exactly three standalone 32-char lowercase hex
    tokens (not substrings of longer hex runs). Refuse otherwise."""
    _require(isinstance(packet, (bytes, bytearray)) and packet[:4] == b"BNCR", "BNCR header invalid")
    found = [m.decode() for m in re.findall(rb"(?<![0-9a-fA-F])[0-9a-f]{32}(?![0-9a-fA-F])", bytes(packet))]
    _require(len(found) == 3, "BNCR challenge count invalid")
    return found


def build_bnvs(s1: str, s2: str, s3: str) -> bytes:
    for v in (s1, s2, s3):
        _require(isinstance(v, str) and v and " " not in v and all(33 <= ord(c) <= 126 for c in v),
                 "BNVS field invalid")
    return (b"BNVS" + b"\x50\x01\x28" + s1.encode() + b" "
            + s2.encode() + b" " + s3.encode())


def parse_bnvr(packet: bytes):
    """BNVR success is a 21-byte packet (byte 4 == 0x41); rejection
    is 'BNVR' + 'R' (0x52) + a code byte (0x03 = bad password)."""
    if len(packet) >= 6 and packet[4] == 0x52:
        return ("rejected", packet[5])
    if len(packet) == 21 and packet[4] == 0x41:
        return ("success", None)
    return ("unknown", None)


# ---------------------------------------------------------------- frame layer

_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def crc_block(data: bytes) -> int:
    """CNetLayerInternal::CRCBlock: reflected CRC-32 recurrence,
    init 0, no final XOR."""
    crc = 0
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc


def frame_checksum(frame: bytes) -> int:
    return crc_block(frame[3:]) & 0xFFFF


def build_frame(frame_id: int, ack: int, ftype: int,
                payload: bytes = b"") -> bytes:
    """Build one 0x4D frame. DATA frames (0x0A login phase, 0x4A
    in-world) carry [8:10]=00 01, [10]=0, [11]=first message
    length; control frames (0x10) are 12 bytes, all-zero tail."""
    _require_int(frame_id, 0, 0xFFFF, "frame_id")
    _require_int(ack, 0, 0xFFFF, "ack")
    _require_int(ftype, 0, 255, "ftype")
    _require(ftype in (0x0A, 0x4A, 0x10), "ftype not a known frame type")
    _require(isinstance(payload, (bytes, bytearray)), "payload type invalid")
    if ftype == 0x10:
        _require(len(payload) == 0, "control frame payload refused")
    else:
        _require(len(payload) <= 255, "frame payload too large; split required")
    out = bytearray(b"\x4d\x00\x00")
    out += struct.pack(">H", frame_id & 0xFFFF)
    out += struct.pack(">H", ack & 0xFFFF)
    out += bytes([ftype])
    if ftype == 0x10:
        out += b"\x00\x00\x00\x00"
    else:
        out += b"\x00\x01\x00"
        out += bytes([len(payload)])
        out += payload
    cks = frame_checksum(bytes(out))
    out[1] = (cks >> 8) & 0xFF
    out[2] = cks & 0xFF
    return bytes(out)


def parse_frame(buf: bytes) -> dict:
    _require(isinstance(buf, (bytes, bytearray)) and len(buf) >= 12,
             "frame too short")
    _require(buf[0] == 0x4D, "frame magic invalid")
    _require(frame_checksum(bytes(buf))
             == int.from_bytes(buf[1:3], "big"),
             "frame checksum invalid")
    ftype = buf[7]
    _require(ftype in (0x0A, 0x4A, 0x10), "frame type invalid")
    if ftype == 0x10:
        _require(len(buf) == 12 and bytes(buf[8:12]) == b"\x00\x00\x00\x00",
                 "control frame shape invalid")
    else:
        _require(bytes(buf[8:11]) == b"\x00\x01\x00",
                 "data frame header bytes invalid")
        _require(buf[11] == len(buf) - 12,
                 "declared first-message length disagrees with payload")
    return {
        "checksum_ok": True,
        "frame_id": int.from_bytes(buf[3:5], "big"),
        "ack": int.from_bytes(buf[5:7], "big"),
        "type": buf[7],
        "payload": bytes(buf[12:]),
    }


def build_message(major: int, minor: int, body: bytes) -> bytes:
    """A 'p' message with the u32 length field:
    [dir][major][minor][u32 LE length of everything after the dir
    byte] + body. (Settings-sync and server messages use this
    form; CNWCMessage::SendPlayerToServerMessage products do NOT -
    see build_chat.)"""
    _require_int(major, 0, 255, "message major")
    _require_int(minor, 0, 255, "message minor")
    _require(isinstance(body, (bytes, bytearray)), "message body type invalid")
    return (b"p" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def build_chat(major: int, minor: int, text: str,
               inner_len: bool = True) -> bytes:
    """A SendPlayerToServerMessage product: [dir][major][minor]
    written over the headroom of the CreateWriteMessage buffer,
    then the body as written by WriteCExoString (u32 LE length +
    text). NO total-length field - the receiver parses by the
    (major, minor) schema. Verified against the buffer arithmetic
    in SendPlayerToServerChat_* (buffer = textlen + 4 of body)."""
    _require_int(major, 0, 255, "chat major")
    _require_int(minor, 0, 255, "chat minor")
    _require(isinstance(text, str), "chat text type invalid")
    t = text.encode()
    body = (struct.pack("<I", len(t)) + t) if inner_len else t
    return b"p" + bytes([major, minor]) + body


def build_dm_chat(text: str) -> bytes:
    """DM chat message (9, 14)
    (CNWCMessage::SendPlayerToServerChat_DungeonMaster)."""
    return build_chat(9, 14, text)


# ---------------------------------------------------------------- client

class NWNSession:
    def __init__(self, host: str, port: int, timeout: float = 5.0):
        _require(isinstance(host, str) and host.strip() == host and bool(host),
                 "host invalid")
        _require_int(port, 1, 65535, "port")
        _require(isinstance(timeout, (int, float))
                 and not isinstance(timeout, bool)
                 and math.isfinite(timeout) and 0 < timeout <= 120,
                 "timeout invalid")
        # Resolve exactly once, at construction: sends and the
        # expected reply source can never split across DNS records.
        try:
            resolved = socket.gethostbyname(host)
        except Exception:
            raise ProtocolRefusal("host resolution failed") from None
        self.addr = (resolved, port)
        self.stray_datagrams = 0
        self.wrong_session_datagrams = 0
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
        # Source-mismatched datagrams are ignored and counted until
        # the deadline; one stray LAN packet must not kill login.
        timeout = self.sock.gettimeout()
        deadline = None if timeout is None else time.time() + timeout
        while True:
            if deadline is not None:
                remaining = deadline - time.time()
                if remaining <= 0:
                    raise socket.timeout("recv deadline exceeded")
                self.sock.settimeout(remaining)
            data, addr = self.sock.recvfrom(65535)
            if addr == self.addr:
                return data
            self.stray_datagrams += 1
    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass

    def probe_bnes(self) -> bytes:
        self._send(b"BNES\xca\xa0" + b"\x00" * 12)
        return self._recv()

    def handshake(self):
        """BNK1..BNK4 with a fresh random static keypair, NULL PSK."""
        _require(self.kx is None and self.session_id is None, "handshake already done")
        try:
            pk, sk = hydrogen.keygen()
            kx = XXClient(pk, sk, psk=None)
            self._send(b"BNK1" + kx.packet1())
            resp = self._recv()
            _require(resp[:4] == b"BNK2" and len(resp) == 84, "BNK2 shape invalid")
            packet3 = kx.finish(resp[4:])
            self._send(b"BNK3" + packet3)
            resp = self._recv()
            _require(resp[:4] == b"BNK4" and len(resp) == 8, "BNK4 shape invalid")
        except Exception:
            # No partial state: a failed handshake is retryable.
            self.kx = None
            self.session_id = None
            raise
        self.kx = kx
        self.session_id = resp[4:8]
        return self.kx.session

    def send_plaintext(self, plain: bytes):
        _require(self.kx is not None and self.session_id is not None, "session not established")
        tx = self.kx.session[1]
        cipher = secretbox_encrypt(plain, 0, PLAYER_CTX, tx)
        self._send(b"\x49" + self.session_id + cipher)

    def recv_plaintext(self, timeout: float = None) -> bytes:
        _require(self.kx is not None and self.session_id is not None, "session not established")
        old = self.sock.gettimeout()
        if timeout is not None:
            self.sock.settimeout(timeout)
        effective = timeout if timeout is not None else old
        deadline = None if effective is None else time.time() + effective
        try:
            while True:
                if deadline is not None:
                    remaining = deadline - time.time()
                    if remaining <= 0:
                        raise socket.timeout("recv deadline exceeded")
                    self.sock.settimeout(remaining)
                data = self._recv()
                if len(data) >= 5 and data[0] == 0x49 \
                        and data[1:5] == self.session_id:
                    break
                self.wrong_session_datagrams += 1
        finally:
            if timeout is not None:
                self.sock.settimeout(old)
        rx = self.kx.session[0]
        return secretbox_decrypt(data[5:], 0, PLAYER_CTX, rx)



MAX_HOLD_SECONDS = 3600.0
MAX_FLOOD_FRAMES = 10000
MAX_FLOOD_BYTES = 8 * 1024 * 1024


def validate_hold(hold):
    _require(isinstance(hold, (int, float))
             and not isinstance(hold, bool)
             and math.isfinite(hold) and 0 <= hold <= MAX_HOLD_SECONDS,
             "hold invalid")
    return float(hold)


def validate_account(account):
    _require(isinstance(account, str)
             and re.fullmatch(r"[!-~]{1,64}", account or "") is not None,
             "account charset invalid")
    return account


def validate_password(password):
    _require(isinstance(password, str) and bool(password),
             "password empty")
    return password


def validate_chat_text(text):
    _require(isinstance(text, str) and bool(text), "chat text empty")
    # DM chat frame payload is 3 header + 4 length + text, cap 255.
    _require(len(text.encode()) <= 248, "chat text too long for one frame")
    return text


def validate_modes(args):
    modes = [bool(getattr(args, "gate", False)),
             bool(getattr(args, "pair_test", False)),
             bool(getattr(args, "replay_bncs", None))]
    _require(sum(modes) <= 1, "mode flags are mutually exclusive")
    _require(not (getattr(args, "chat_sweep", False)
                  and getattr(args, "chat_f", False)),
             "chat variant flags are mutually exclusive")
    if getattr(args, "chat_sweep", False) or getattr(args, "chat_f", False):
        _require(bool(getattr(args, "gate", False)),
                 "chat variants require --gate")
    if getattr(args, "flood", None):
        _require(bool(getattr(args, "gate", False))
                 or bool(getattr(args, "pair_test", False)),
                 "flood requires --gate or --pair-test")
    validate_hold(args.hold)
    _require_int(args.port, 1, 65535, "port")
    _require(isinstance(args.host, str) and bool(args.host.strip()),
             "host invalid")
    validate_account(args.account)
    validate_chat_text(args.chat_text)
    if getattr(args, "gate", False) or getattr(args, "pair_test", False):
        validate_public_id(args.public_id)

def load_flood_frames(path):
    _require(os.path.getsize(path) <= MAX_FLOOD_BYTES, "flood file too large")
    frames = []
    with open(path) as f:
        for ln in f:
            ln = ln.strip()
            if not ln:
                continue
            _require(len(frames) < MAX_FLOOD_FRAMES, "flood frame count too large")
            _require(re.fullmatch(r"[0-9a-fA-F]+", ln) is not None
                     and len(ln) % 2 == 0 and len(ln) <= 2 * 267,
                     "flood frame hex invalid")
            fr = bytes.fromhex(ln)
            parse_frame(fr)  # structural gate
            frames.append(fr)
    _require(frames, "flood file empty")
    ids = [parse_frame(fr)["frame_id"] for fr in frames]
    _require(len(set(ids)) == len(ids), "flood frame ids duplicate")
    _require(sorted(ids) == list(range(min(ids), max(ids) + 1)),
             "flood frame ids not contiguous")
    return frames


def flood_next_id(frames):
    """Next id derives from the actual flood ids, never len()."""
    ids = [parse_frame(fr)["frame_id"] for fr in frames]
    _require(ids and len(set(ids)) == len(ids), "flood frame ids duplicate")
    nxt = (max(ids) + 1) & 0xFFFF
    _require(nxt not in ids, "flood next id collides with a flood frame")
    return nxt

def is_chat_witness(payload, text):
    """Bound echo witness: server P chat message (major 9, minor
    1 talk or 14 DM) carrying the exact text as a u32-LE
    length-prefixed field. Substring-anywhere does not mint."""
    if not isinstance(payload, (bytes, bytearray)) or not isinstance(text, str):
        return False
    payload = bytes(payload)
    if len(payload) < 3 or payload[0:1] != b"P" or payload[1] != 9 \
            or payload[2] not in (1, 14):
        return False
    raw = text.encode()
    field = struct.pack("<I", len(raw)) + raw
    return field in payload[3:]


def is_ack_witness(frame, chat_frame_ids, highest_sent_id):
    """Bound ack witness: a DATA frame whose ack covers a sent chat
    id and reaches no further than the highest id actually sent.
    Control frames and acks beyond anything sent do not mint."""
    if not isinstance(frame, dict) or frame.get("type") not in (0x0A, 0x4A):
        return False
    ack = frame.get("ack")
    if not isinstance(ack, int) or isinstance(ack, bool) \
            or not chat_frame_ids or highest_sent_id is None:
        return False
    for cid in chat_frame_ids:
        if ((ack - cid) & 0xFFFF) <= ((highest_sent_id - cid) & 0xFFFF) \
                and ((highest_sent_id - cid) & 0xFFFF) < 32768:
            return True
    return False

# ---------------------------------------------------------------- gate run

def run_gate(args) -> int:
    try:
        return _run_gate_body(args)
    except Exception as exc:
        print("gate FAIL: " + type(exc).__name__, file=sys.stderr)
        return 1


def _run_gate_body(args) -> int:
    validate_modes(args)
    flood_frames = load_flood_frames(args.flood) if args.flood else None
    with open(os.path.expanduser(args.pass_file)) as f:
        password = validate_password(f.read().strip())
    cdkey = load_cdkey_token(os.path.expanduser(args.cdkey_ini))
    print(f"cdkey token loaded (length {len(cdkey)}; value not "
          f"printed); public id {args.public_id}")
    sess = NWNSession(args.host, args.port)
    try:
        sess.handshake()
        print("handshake OK (BNK1-4, session id assigned)")

        client_random = int.from_bytes(os.urandom(4), "little")
        bncs = build_bncs(args.account, args.public_id,
                          sess.local_port, client_random)
        print(f"BNCS built fresh ({len(bncs)} B) with computed PSI; "
              f"sending")
        sess.send_plaintext(bncs)
        bncr = sess.recv_plaintext()
        if bncr[:4] != b"BNCR" or len(bncr) < 40:
            print(f"unexpected login reply ({len(bncr)} B); values not printed")
            sess.close(); return 1
        challenges = parse_bncr(bncr)
        print(f"BNCR received ({len(bncr)} B), {len(challenges)} "
              f"challenges (values not printed)")
        s1, s2, s3 = bnvs_strings(cdkey, args.public_id, password,
                                  challenges)
        sess.send_plaintext(build_bnvs(s1, s2, s3))
        print("BNVS sent (responses computed locally)")

        bnvr = sess.recv_plaintext()
        _require(bnvr[:4] == b"BNVR", "BNVR header invalid")
        verdict, code = parse_bnvr(bnvr)
        print(f"BNVR: {verdict}" + (f" code {code}" if code else ""))
        if verdict != "success":
            sess.close(); return 1

        # ---- framed phase ----
        next_id = 0
        tracker = AckTracker()
        last_ack = tracker.last_ack
        chat_frame_ids = []
        expected_echoes = [args.chat_text]
        refusal_count = 0
        control_limiter = ControlRateLimiter()
        delivery_witness = None
        in_world_at = None
        chat_sent_at = None
        start = time.time()
        last_send = 0.0

        def send_data(ftype, payload, first_len=None):
            nonlocal next_id, last_send
            fid = next_id
            frame = build_frame(fid, tracker.last_ack, ftype, payload)
            sess.send_plaintext(frame)
            next_id = (next_id + 1) & 0xFFFF
            last_send = time.time()
            return fid

        def send_control():
            nonlocal last_send
            sess.send_plaintext(build_frame(0, tracker.last_ack, 0x10))
            last_send = time.time()

        if flood_frames is not None:
            for fr_bytes in flood_frames:
                sess.send_plaintext(fr_bytes)
                time.sleep(0.01)
            next_id = flood_next_id(flood_frames)
            print(f"replayed {len(flood_frames)} validated captured frames")
        else:
            for tiny in (b"p\x01\x00", b"p\x11\x01", b"p\x31\x01"):
                send_data(0x0A, tiny)
            print("tiny requests sent (p 01 00 / p 11 01 / p 31 01); "
                  "settings flood omitted on purpose")

        sess.sock.settimeout(0.5)
        while time.time() - start < args.hold + 25:
            now = time.time()
            if in_world_at and not chat_sent_at \
                    and now - in_world_at >= args.hold:
                if args.chat_sweep:
                    variants = [
                        ("A dm 9/14 len", build_chat(9, 14,
                                                     "gateA dm test")),
                        ("B dm 14/9 len", build_chat(14, 9,
                                                     "gateB dm test")),
                        ("C talk 9/1 len", build_chat(9, 1,
                                                      "gateC talk test")),
                        ("D dm 9/14 raw", build_chat(9, 14,
                                                     "gateD dm test",
                                                     inner_len=False)),
                    ]
                    expected_echoes = ["gateA dm test", "gateB dm test",
                                       "gateC talk test", "gateD dm test"]
                    for name, msg in variants:
                        chat_frame_ids.append(send_data(0x4A, msg))
                        print(f"chat variant sent: {name}")
                        time.sleep(3)
                    chat_sent_at = time.time()
                elif args.chat_f:
                    expected_echoes = ["gateF dm test", "gateF talk test"]
                    body = struct.pack("<I", 13) + b"gateF dm test"
                    msg = (b"p\x09\x0e"
                           + struct.pack("<I", len(body)) + body)
                    chat_frame_ids.append(send_data(0x4A, msg))
                    print("chat variant sent: F dm len=bodylen")
                    time.sleep(3)
                    body = struct.pack("<I", 15) + b"gateF talk test"
                    msg = (b"p\x09\x01"
                           + struct.pack("<I", len(body)) + body)
                    chat_frame_ids.append(send_data(0x4A, msg))
                    print("chat variant sent: F talk len=bodylen")
                    chat_sent_at = time.time()
                else:
                    chat_frame_ids.append(send_data(0x4A, build_dm_chat(args.chat_text)))
                    chat_sent_at = now
                    print(f"chat sent at +{now - start:.1f}s: "
                          f"{args.chat_text!r}")
            if chat_sent_at and delivery_witness:
                print(f"gate complete: held {now - in_world_at:.1f}s in-world, delivery witness {delivery_witness}")
                sess.close(); return 0
            if chat_sent_at and now - chat_sent_at >= 15:
                print("gate FAIL: no delivery witness for chat frame", file=sys.stderr)
                sess.close(); return 1
            if now - last_send >= 1.5:
                send_control()
            try:
                plain = sess.recv_plaintext(timeout=0.5)
            except socket.timeout:
                continue
            except ProtocolRefusal:
                refusal_count += 1
                continue
            if not plain or plain[0] != 0x4D:
                continue
            try:
                fr = parse_frame(plain)
            except ProtocolRefusal:
                continue
            fid = fr["frame_id"]
            tracker.observe(fid, fr["type"])
            highest_sent = (next_id - 1) & 0xFFFF if chat_frame_ids else None
            if is_ack_witness(fr, chat_frame_ids, highest_sent):
                delivery_witness = "server ack of chat frame"
            if chat_sent_at and any(is_chat_witness(fr["payload"], t)
                                    for t in expected_echoes):
                delivery_witness = "server echo of chat text"
            payload = fr["payload"]
            if fr["type"] in (0x0A, 0x4A) and payload[:1] == b"P":
                if payload[1:3] == b"\x31\x03" and not in_world_at:
                    in_world_at = time.time()
                    print(f"in-world at +{in_world_at - start:.1f}s "
                          f"(P 31 03 character message, DM avatar)")
                elif payload[1:3] == b"\x01\x03":
                    print("ServerStatus received (P 01 03)")
            if fr["type"] == 0x10 and control_limiter.allow():
                send_control()
        print(f"gate timed out before completion (refusals {refusal_count}, "
              f"stray {sess.stray_datagrams}, wrong-session "
              f"{sess.wrong_session_datagrams}, suppressed control "
              f"{control_limiter.suppressed})", file=sys.stderr)
        sess.close(); return 1
    finally:
        sess.close()

# ---------------------------------------------------------------- pair test

def _login(sess, account, public_id, cdkey, password):
    """BNCS -> BNCR -> BNVS -> BNVR on an established kx session.
    Returns True on BNVR success."""
    sess.handshake()
    client_random = int.from_bytes(os.urandom(4), "little")
    sess.send_plaintext(build_bncs(account, public_id,
                                   sess.local_port, client_random))
    bncr = sess.recv_plaintext()
    if bncr[:4] != b"BNCR" or len(bncr) < 40:
        print(f"[{account}] unexpected BNCR reply ({len(bncr)} B); values not printed")
        return False
    challenges = parse_bncr(bncr)
    s1, s2, s3 = bnvs_strings(cdkey, public_id, password, challenges)
    sess.send_plaintext(build_bnvs(s1, s2, s3))
    bnvr = sess.recv_plaintext()
    if bnvr[:4] != b"BNVR":
        return False
    verdict, code = parse_bnvr(bnvr)
    print(f"[{account}] BNVR: {verdict}"
          + (f" code {code}" if code else ""))
    return verdict == "success"


def _flood(sess, flood_frames):
    for fr_bytes in flood_frames:
        sess.send_plaintext(fr_bytes)
        time.sleep(0.01)


PAIR_HOLD_SECONDS = 55


def run_pair_test(args) -> int:
    """Talker + witness DM sessions in one process. The witness
    uses a fabricated CD-key token / public id (the DM password is
    the real one) - if the server accepts it, its frame log is an
    independent witness for the talker chat delivery."""
    import threading

    validate_modes(args)
    with open(os.path.expanduser(args.pass_file)) as f:
        password = validate_password(f.read().strip())
    real_key = load_cdkey_token(os.path.expanduser(args.cdkey_ini))
    flood_frames = load_flood_frames(args.flood)
    fake_key = "WITNESSKEY" + "X" * 31  # 41 chars, fabricated
    state = {"witness_in_world": threading.Event(),
             "talker_in_world": threading.Event(),
             "done": False, "chat_seen": None, "errors": []}

    def hold_loop(sess, tag, in_world_evt, on_payload=None):
        tracker = AckTracker(); errors = 0
        limiter = ControlRateLimiter()
        sess.sock.settimeout(0.5)
        last_send = 0.0
        start = time.time()
        while time.time() - start < PAIR_HOLD_SECONDS and not state["done"]:
            now = time.time()
            if now - last_send >= 1.5:
                sess.send_plaintext(build_frame(0, tracker.last_ack, 0x10))
                last_send = now
            try:
                plain = sess.recv_plaintext(timeout=0.5)
            except socket.timeout:
                continue
            except Exception:
                errors += 1
                if errors > 20:
                    print(f"[{tag}] too many receive errors; stopping")
                    break
                continue
            if not plain or plain[0] != 0x4D:
                continue
            try:
                fr = parse_frame(plain)
            except ProtocolRefusal:
                errors += 1
                if errors > 20:
                    print(f"[{tag}] too many parse errors; stopping")
                    break
                continue
            tracker.observe(fr["frame_id"], fr["type"])
            if fr["type"] == 0x10 and limiter.allow():
                sess.send_plaintext(build_frame(0, tracker.last_ack, 0x10))
                last_send = time.time()
            payload = fr["payload"]
            if fr["type"] in (0x0A, 0x4A) and payload:
                if payload[:3] == b"P\x31\x03":
                    in_world_evt.set()
                    print(f"[{tag}] in-world")
                if on_payload:
                    on_payload(payload)

    def witness_payload(payload):
        if is_chat_witness(payload, "gatewitness dm chat check"):
            state["chat_seen"] = True
            print("[witness] CHAT DELIVERED (bound P-frame exact-text witness)")

    def witness():
        sess = None
        try:
            sess = NWNSession(args.host, args.port)
            if not _login(sess, "witness", "WITNESS1", fake_key,
                          password):
                print("[witness] login failed (key auth is real)")
                return
            _flood(sess, flood_frames)
            hold_loop(sess, "witness", state["witness_in_world"],
                      witness_payload)
        except Exception as exc:
            state["errors"].append("witness " + type(exc).__name__)
        finally:
            if sess is not None:
                sess.close()
            state["done"] = True
        print("[witness] exiting")

    def talker():
        sess = None
        try:
            sess = NWNSession(args.host, args.port)
            if not _login(sess, args.account, args.public_id, real_key,
                          password):
                return
            _flood(sess, flood_frames)
            sess.sock.settimeout(0.5)
            tracker = AckTracker(); errors = 0
            limiter = ControlRateLimiter()
            last_send = 0.0
            start = time.time()
            sent = False
            while time.time() - start < PAIR_HOLD_SECONDS:
                now = time.time()
                if not sent and state["witness_in_world"].is_set() \
                        and state["talker_in_world"].is_set():
                    sess.send_plaintext(build_frame(
                        flood_next_id(flood_frames), tracker.last_ack,
                        0x4A, build_dm_chat("gatewitness dm chat check")))
                    print("[talker] DM chat sent")
                    sent = True
                    time.sleep(6)
                    break
                if now - last_send >= 1.5:
                    sess.send_plaintext(build_frame(0, tracker.last_ack, 0x10))
                    last_send = now
                try:
                    plain = sess.recv_plaintext(timeout=0.5)
                except socket.timeout:
                    continue
                except Exception:
                    errors += 1
                    if errors > 20: break
                    continue
                if not plain or plain[0] != 0x4D:
                    continue
                try:
                    fr = parse_frame(plain)
                except ProtocolRefusal:
                    errors += 1
                    if errors > 20:
                        print("[talker] too many parse errors; stopping")
                        break
                    continue
                tracker.observe(fr["frame_id"], fr["type"])
                if fr["type"] == 0x10 and limiter.allow():
                    sess.send_plaintext(build_frame(0, tracker.last_ack, 0x10))
                    last_send = time.time()
                if fr["type"] in (0x0A, 0x4A) \
                        and fr["payload"][:3] == b"P\x31\x03":
                    state["talker_in_world"].set()
                    print("[talker] in-world")
        except Exception as exc:
            state["errors"].append("talker " + type(exc).__name__)
        finally:
            if sess is not None:
                sess.close()
            state["done"] = True

    wt = threading.Thread(target=witness, daemon=True)
    wt.start()
    time.sleep(2)
    talker()
    state["done"] = True
    # Join budget derives from the hold budget plus login slack;
    # the verdict itself is chat_seen first (class 7).
    wt.join(timeout=PAIR_HOLD_SECONDS + 30)
    if state["chat_seen"]:
        print("PAIR TEST PASS: witness received the DM chat")
        return 0
    if wt.is_alive():
        print("PAIR TEST FAIL: witness thread did not exit")
        return 1
    print("PAIR TEST FAIL: chat not observed by witness")
    if state["errors"]:
        print("PAIR TEST errors: " + ", ".join(state["errors"]))
    return 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=5122)
    ap.add_argument("--gate", action="store_true",
                    help="full login + hold + one chat message")
    ap.add_argument("--pair-test", action="store_true",
                    help="talker + fabricated-key witness DM "
                         "sessions; witness watches for the chat")
    ap.add_argument("--hold", type=float, default=60.0,
                    help="seconds to hold in-world before chat")
    ap.add_argument("--account", default=os.environ.get(
        "NWN_ACCOUNT", "dm"))
    ap.add_argument("--public-id", default=os.environ.get(
        "NWN_PUBLIC_ID", ""),
        help="public CD key id (public info; set yours via "
             "NWN_PUBLIC_ID)")
    ap.add_argument("--pass-file", default="~/.nwn-dm-pass")
    ap.add_argument("--cdkey-ini", default="~/.local/share/"
                    "Neverwinter Nights/cdkey.ini")
    ap.add_argument("--chat-text", default="dm-mcp gate test: "
                    "chat from a custom protocol client")
    ap.add_argument("--chat-f", action="store_true",
                    help="send the length=body-length chat "
                         "variant (diagnosis)")
    ap.add_argument("--chat-sweep", action="store_true",
                    help="send four candidate chat constructions "
                         "with distinct markers instead of one "
                         "message (construction diagnosis)")
    ap.add_argument("--flood",
                    help="file of captured frame hexes (one per "
                         "line) to replay verbatim after BNVR "
                         "instead of only the tiny requests")
    ap.add_argument("--replay-bncs",
                    help="legacy spike mode: file with hex of a "
                         "captured BNCS packet")
    args = ap.parse_args()
    try:
        validate_modes(args)
    except ProtocolRefusal as exc:
        ap.error(str(exc))
    hydrogen.load()
    if args.pair_test:
        return run_pair_test(args)
    if args.gate:
        return run_gate(args)

    sess = NWNSession(args.host, args.port)
    try:
        sess.handshake()
    except Exception:
        sess.close(); raise
    print("handshake complete (session id not printed)")
    if args.replay_bncs:
        with open(args.replay_bncs) as f:
            bncs = bytes.fromhex(f.read().strip())
        sess.send_plaintext(bncs)
        bncr = sess.recv_plaintext()
        challenges = parse_bncr(bncr)
        print(f"BNCR received ({len(bncr)} B); {len(challenges)} "
              f"challenges (values not printed)")
        sess.close(); return 0
    print("handshake-only run complete (use --gate for full login)")
    sess.close(); return 0


if __name__ == "__main__":
    sys.exit(main())
