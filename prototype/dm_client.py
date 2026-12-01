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

GUARDRAIL: refuses to talk to port 5121 (the live
server). Test target is a disposable spike server on UDP 5122
only. Run from a host with direct UDP reachability to the server.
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
import hashlib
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
    ch1, ch2, ch3 = challenges
    s1 = public_id + md5hex(cdkey + ch2)
    s2 = community_name_response("", ch3)
    s3 = md5hex(password + ch1)
    return s1, s2, s3


def load_cdkey_token(ini_path: str) -> str:
    """Extract the CD key exactly as stored in cdkey.ini (the first
    long alnum/dash token) - the form the client hashes with.
    The value is never printed."""
    with open(ini_path) as f:
        text = f.read()
    m = re.search(r"[A-Za-z0-9][A-Za-z0-9\- ]{7,}", text)
    if not m:
        raise SystemExit("no CD key token found in cdkey.ini")
    return m.group(0).strip()


# ---------------------------------------------------------------- BN messages

def build_bncs(account: str, public_id: str, udp_port: int,
               client_random: int) -> bytes:
    """Assemble a fresh BNCS (layout per SendBNCSMessage)."""
    psi = platform_specific_identifier()
    out = bytearray()
    out += b"BNCS"
    out += struct.pack("<H", udp_port)          # [4:6] client UDP port
    out += bytes([BNCS_CONN_BYTE])              # [6]
    out += struct.pack("<I", BUILD_NUMBER)      # [7:11]
    out += struct.pack("<H", 3)                 # [11:13]
    out += b"\x00"                              # [13]
    out += struct.pack("<I", client_random)     # [14:18]
    out += bytes([len(account)]) + account.encode()
    out += bytes([len(public_id)]) + public_id.encode()
    out += b"\x00"                              # DM string (empty)
    out += bytes([PLATFORM_ID])
    out += bytes([len(psi)]) + psi.encode()
    out += struct.pack("<I", BUILD_REVISION)
    out += bytes([len(BUILD_GITHASH)]) + BUILD_GITHASH
    out += struct.pack("<I", BUILD_POSTFIX)
    return bytes(out)


def parse_bncr(packet: bytes) -> list:
    """BNCR carries the server's challenges as 32-char hex strings."""
    return [m.decode() for m in re.findall(rb"[0-9a-f]{32}", packet)]


def build_bnvs(s1: str, s2: str, s3: str) -> bytes:
    return (b"BNVS" + b"\x50\x01\x28" + s1.encode() + b" "
            + s2.encode() + b" " + s3.encode())


def parse_bnvr(packet: bytes):
    """BNVR success is a 21-byte packet (byte 4 == 0x41); rejection
    is 'BNVR' + 'R' (0x52) + a code byte (0x03 = bad password)."""
    if len(packet) >= 6 and packet[4] == 0x52:
        return ("rejected", packet[5])
    if len(packet) == 21 and packet[4] == 0x41:
        return ("success", None)
    return ("unknown", packet.hex())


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
    out = bytearray(b"\x4d\x00\x00")
    out += struct.pack(">H", frame_id & 0xFFFF)
    out += struct.pack(">H", ack & 0xFFFF)
    out += bytes([ftype])
    if ftype == 0x10:
        out += b"\x00\x00\x00\x00"
    else:
        out += b"\x00\x01\x00"
        out += bytes([len(payload) if len(payload) < 256 else 255])
        out += payload
    cks = frame_checksum(bytes(out))
    out[1] = (cks >> 8) & 0xFF
    out[2] = cks & 0xFF
    return bytes(out)


def parse_frame(buf: bytes) -> dict:
    return {
        "checksum_ok": len(buf) >= 3
        and frame_checksum(buf) == int.from_bytes(buf[1:3], "big"),
        "frame_id": int.from_bytes(buf[3:5], "big"),
        "ack": int.from_bytes(buf[5:7], "big"),
        "type": buf[7],
        "payload": buf[12:],
    }


def build_message(major: int, minor: int, body: bytes) -> bytes:
    """A 'p' message with the u32 length field:
    [dir][major][minor][u32 LE length of everything after the dir
    byte] + body. (Settings-sync and server messages use this
    form; CNWCMessage::SendPlayerToServerMessage products do NOT -
    see build_chat.)"""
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
        if port == 5121:
            raise SystemExit("refusing to connect to the live server "
                             "(5121); spike target is 5122")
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

    def probe_bnes(self) -> bytes:
        self._send(b"BNES\xca\xa0" + b"\x00" * 12)
        return self._recv()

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


# ---------------------------------------------------------------- gate run

def run_gate(args) -> int:
    with open(os.path.expanduser(args.pass_file)) as f:
        password = f.read().strip()
    cdkey = load_cdkey_token(os.path.expanduser(args.cdkey_ini))
    print(f"cdkey token loaded (length {len(cdkey)}; value not "
          f"printed); public id {args.public_id}")
    sess = NWNSession(args.host, args.port)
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
        print(f"unexpected login reply ({len(bncr)} B): "
              f"{bncr.hex()}")
        return 1
    challenges = parse_bncr(bncr)
    print(f"BNCR received ({len(bncr)} B), {len(challenges)} "
          f"challenges (values not printed)")
    assert len(challenges) == 3, challenges
    s1, s2, s3 = bnvs_strings(cdkey, args.public_id, password,
                              challenges)
    sess.send_plaintext(build_bnvs(s1, s2, s3))
    print("BNVS sent (responses computed locally)")

    bnvr = sess.recv_plaintext()
    assert bnvr[:4] == b"BNVR", bnvr[:4]
    verdict, code = parse_bnvr(bnvr)
    print(f"BNVR: {verdict}" + (f" code {code}" if code else ""))
    if verdict != "success":
        return 1

    # ---- framed phase ----
    next_id = 0
    last_ack = 0xFFFF       # last contiguous server frame id
    seen_server_ids = set()
    in_world_at = None
    chat_sent_at = None
    start = time.time()
    last_send = 0.0

    def send_data(ftype, payload, first_len=None):
        nonlocal next_id, last_send
        frame = build_frame(next_id, last_ack, ftype, payload)
        sess.send_plaintext(frame)
        next_id = (next_id + 1) & 0xFFFF
        last_send = time.time()

    def send_control():
        nonlocal last_send
        sess.send_plaintext(build_frame(0, last_ack, 0x10))
        last_send = time.time()

    if args.flood:
        with open(args.flood) as f:
            flood = [bytes.fromhex(ln.strip()) for ln in f
                     if ln.strip()]
        for fr_bytes in flood:
            sess.send_plaintext(fr_bytes)
            time.sleep(0.01)
        next_id = len(flood)
        print(f"replayed {len(flood)} captured frames (3 tiny "
              f"requests + settings flood)")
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
                for name, msg in variants:
                    send_data(0x4A, msg)
                    print(f"chat variant sent: {name}")
                    time.sleep(3)
                chat_sent_at = time.time()
            elif args.chat_f:
                body = struct.pack("<I", 13) + b"gateF dm test"
                msg = (b"p\x09\x0e"
                       + struct.pack("<I", len(body)) + body)
                send_data(0x4A, msg)
                print("chat variant sent: F dm len=bodylen")
                time.sleep(3)
                body = struct.pack("<I", 15) + b"gateF talk test"
                msg = (b"p\x09\x01"
                       + struct.pack("<I", len(body)) + body)
                send_data(0x4A, msg)
                print("chat variant sent: F talk len=bodylen")
                chat_sent_at = time.time()
            else:
                send_data(0x4A, build_dm_chat(args.chat_text))
                chat_sent_at = now
                print(f"chat sent at +{now - start:.1f}s: "
                      f"{args.chat_text!r}")
        if chat_sent_at and now - chat_sent_at >= 8:
            print(f"gate complete: held "
                  f"{now - in_world_at:.1f}s in-world, chat sent")
            return 0
        if now - last_send >= 1.5:
            send_control()
        try:
            plain = sess.recv_plaintext(timeout=0.5)
        except socket.timeout:
            continue
        except AssertionError:
            continue
        if not plain or plain[0] != 0x4D:
            continue
        fr = parse_frame(plain)
        fid = fr["frame_id"]
        if fr["type"] in (0x0A, 0x4A):
            print(f"  frame in: type {fr['type']:#x} id {fid} "
                  f"payload[:9] {fr['payload'][:9].hex()}")
        if fid not in seen_server_ids:
            seen_server_ids.add(fid)
            expect = 0 if last_ack == 0xFFFF else (last_ack + 1) \
                & 0xFFFF
            if fid == expect:
                last_ack = fid
        payload = fr["payload"]
        if fr["type"] in (0x0A, 0x4A) and payload[:1] == b"P":
            if payload[1:3] == b"\x31\x03" and not in_world_at:
                in_world_at = time.time()
                print(f"in-world at +{in_world_at - start:.1f}s "
                      f"(P 31 03 character message, DM avatar)")
            elif payload[1:3] == b"\x01\x03":
                print("ServerStatus received (P 01 03)")
        if fr["type"] == 0x10:
            send_control()
    print("gate timed out before completion", file=sys.stderr)
    return 1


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
        print(f"[{account}] unexpected BNCR reply "
              f"({len(bncr)} B): {bncr.hex()}")
        return False
    challenges = parse_bncr(bncr)
    s1, s2, s3 = bnvs_strings(cdkey, public_id, password, challenges)
    sess.send_plaintext(build_bnvs(s1, s2, s3))
    bnvr = sess.recv_plaintext()
    verdict, code = parse_bnvr(bnvr)
    print(f"[{account}] BNVR: {verdict}"
          + (f" code {code}" if code else ""))
    return verdict == "success"


def _flood(sess, flood_frames):
    for fr_bytes in flood_frames:
        sess.send_plaintext(fr_bytes)
        time.sleep(0.01)


def run_pair_test(args) -> int:
    """Talker + witness DM sessions in one process. The witness
    uses a fabricated CD-key token / public id (the DM password is
    the real one) - if the server accepts it, its frame log is an
    independent witness for the talker's chat delivery."""
    import threading

    with open(os.path.expanduser(args.pass_file)) as f:
        password = f.read().strip()
    real_key = load_cdkey_token(os.path.expanduser(args.cdkey_ini))
    with open(args.flood) as f:
        flood_frames = [bytes.fromhex(ln.strip()) for ln in f
                        if ln.strip()]
    fake_key = "WITNESSKEY" + "X" * 31  # 41 chars, fabricated
    state = {"witness_in_world": threading.Event(),
             "talker_in_world": threading.Event(),
             "done": False, "chat_seen": None}

    def hold_loop(sess, tag, in_world_evt, on_payload=None):
        next_ack = {"last": 0xFFFF, "seen": set()}
        sess.sock.settimeout(0.5)
        last_send = 0.0
        start = time.time()
        while time.time() - start < 55 and not state["done"]:
            now = time.time()
            if now - last_send >= 1.5:
                sess.send_plaintext(
                    build_frame(0, next_ack["last"], 0x10))
                last_send = now
            try:
                plain = sess.recv_plaintext(timeout=0.5)
            except Exception:
                continue
            if not plain or plain[0] != 0x4D:
                continue
            fr = parse_frame(plain)
            fid = fr["frame_id"]
            if fid not in next_ack["seen"]:
                next_ack["seen"].add(fid)
                expect = 0 if next_ack["last"] == 0xFFFF \
                    else (next_ack["last"] + 1) & 0xFFFF
                if fid == expect:
                    next_ack["last"] = fid
            payload = fr["payload"]
            if fr["type"] in (0x0A, 0x4A) and payload:
                if payload[:3] == b"P\x31\x03":
                    in_world_evt.set()
                    print(f"[{tag}] in-world")
                if on_payload:
                    on_payload(payload)

    def witness_payload(payload):
        if b"gatewitness" in payload:
            state["chat_seen"] = payload
            print(f"[witness] CHAT DELIVERED: {payload!r}")

    def witness():
        sess = NWNSession(args.host, args.port)
        if not _login(sess, "witness", "WITNESS1", fake_key,
                      password):
            print("[witness] login failed (key auth is real)")
            state["done"] = True
            return
        _flood(sess, flood_frames)
        hold_loop(sess, "witness", state["witness_in_world"],
                  witness_payload)
        print("[witness] exiting")

    def talker():
        sess = NWNSession(args.host, args.port)
        if not _login(sess, args.account, args.public_id, real_key,
                      password):
            state["done"] = True
            return
        _flood(sess, flood_frames)
        # talker needs its own mini hold until both are in-world
        sess.sock.settimeout(0.5)
        last_ack = 0xFFFF
        seen = set()
        last_send = 0.0
        start = time.time()
        sent = False
        while time.time() - start < 55:
            now = time.time()
            if not sent and state["witness_in_world"].is_set() \
                    and state["talker_in_world"].is_set():
                sess.send_plaintext(build_frame(
                    72, last_ack, 0x4A,
                    build_dm_chat("gatewitness dm chat check")))
                print("[talker] DM chat sent")
                sent = True
                time.sleep(6)
                break
            if now - last_send >= 1.5:
                sess.send_plaintext(build_frame(0, last_ack, 0x10))
                last_send = now
            try:
                plain = sess.recv_plaintext(timeout=0.5)
            except Exception:
                continue
            if not plain or plain[0] != 0x4D:
                continue
            fr = parse_frame(plain)
            fid = fr["frame_id"]
            if fid not in seen:
                seen.add(fid)
                expect = 0 if last_ack == 0xFFFF \
                    else (last_ack + 1) & 0xFFFF
                if fid == expect:
                    last_ack = fid
            if fr["payload"][:3] == b"P\x31\x03":
                state["talker_in_world"].set()
                print("[talker] in-world")
        state["done"] = True

    wt = threading.Thread(target=witness, daemon=True)
    wt.start()
    time.sleep(2)
    talker()
    wt.join(timeout=20)
    if state["chat_seen"]:
        print("PAIR TEST PASS: witness received the DM chat")
        return 0
    print("PAIR TEST: chat not observed by witness")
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

    hydrogen.load()
    if args.pair_test:
        return run_pair_test(args)
    if args.gate:
        return run_gate(args)

    sess = NWNSession(args.host, args.port)
    sess.handshake()
    print("handshake OK; session id", sess.session_id.hex())
    if args.replay_bncs:
        with open(args.replay_bncs) as f:
            bncs = bytes.fromhex(f.read().strip())
        sess.send_plaintext(bncs)
        bncr = sess.recv_plaintext()
        challenges = parse_bncr(bncr)
        print(f"BNCR received ({len(bncr)} B); {len(challenges)} "
              f"challenges (values not printed)")
        return 0
    print("handshake-only run complete (use --gate for full login)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
