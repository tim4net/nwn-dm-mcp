"""Wire constructions for the NWN:EE direct-connect DM protocol.

Everything here is a pure function copied from the gate-verified
spike prototype (prototype/dm_client.py). The constructions and
their evidence are documented in AUTH.md:

  * BNCS/BNCR/BNVS login (EncryptString = MD5; the BNVS slot
    mapping s1<->ch2, s2<->ch3, s3<->ch1; the BNCS trailing field
    is a secretbox "platform specific identifier" under a
    never-written zero key),
  * the 0x4D frame layer (checksum = low 16 bits of the raw
    reflected CRC-32 recurrence over frame bytes [3:], BE),
  * DM chat (message major 9, minor 14, no total-length field).
"""
import hashlib
import re
import struct

from .hydrogen import secretbox_encrypt

PLAYER_CTX = b"player\x00\x00"
PSI_CTX = b"psid\x00\x00\x00\x00"
PSI_KEY = b"\x00" * 32
PLATFORM_ID = 11
BUILD_NUMBER = 8193
BUILD_REVISION = 37
BUILD_POSTFIX = 17
BUILD_GITHASH = b"26c6e573"
BNCS_CONN_BYTE = 0x20  # connection-record byte at BNCS[6] (DM)

# BNVR rejection codes observed live (AUTH.md SS6)
BNVR_CODES = {
    0x03: "bad password",
    0x0C: "invalid / unregistered CD key",
}


def md5hex(s: str) -> str:
    return hashlib.md5(s.encode()).hexdigest()


# ---------------------------------------------------------------- auth

def platform_specific_identifier() -> str:
    """BNCS trailing identifier: hex of a secretbox encryption of
    the empty message (randomized AEAD; the server validates by
    decryption - CConnectionLib::GetPlatformSpecificIdentifier /
    ValidatePlatformSpec in the client binary)."""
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
    The value is never printed or logged."""
    with open(ini_path) as f:
        text = f.read()
    m = re.search(r"[A-Za-z0-9][A-Za-z0-9\- ]{7,}", text)
    if not m:
        raise ValueError("no CD key token found in cdkey.ini")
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
    is 'BNVR' + 'R' (0x52) + a code byte (see BNVR_CODES)."""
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
