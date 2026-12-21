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

The player path (PLAYER.md) shares the transport and differs
where noted: BNCS connection-record byte 0x10, a two-challenge
BNCR answered by a two-string BNVS under a 'V' prefix, the
character list (P 11 02), character select (p 11 03), the IFO
login (p 02 0f), and player chat (9, 1).
"""
import hashlib
import math
import os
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
BNCS_CONN_BYTE_PLAYER = 0x10  # same byte for a player login

# BNVR rejection codes observed live (AUTH.md SS6)
BNVR_CODES = {
    0x03: "bad password",
    0x0C: "invalid / unregistered CD key",
}


def md5hex(s: str) -> str:
    """MD5 hex of a string, with the named ValueError family
    (#339): a non-str used to raise AttributeError and a
    surrogate-bearing str an unnamed UnicodeEncodeError, far
    from the login step that fed it in. Empty is legal (the
    community-name response hashes the empty stored string)."""
    if not isinstance(s, str):
        raise ValueError(
            f"md5hex input must be a string, got "
            f"{type(s).__name__}")
    try:
        encoded = s.encode()
    except UnicodeEncodeError:
        raise ValueError(
            "md5hex input is not encodable as UTF-8") from None
    return hashlib.md5(encoded).hexdigest()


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
    community string in1 is empty. The challenge is pinned to
    the BNCR shape (#339): called directly with an empty or
    non-hex challenge this used to mint a valid-looking
    response, bypassing _check_challenges entirely."""
    if not isinstance(challenge, str) \
            or not re.fullmatch(r"[0-9a-f]{32}", challenge):
        raise ValueError(
            "challenge is not 32-char lowercase hex")
    return md5hex(md5hex(in1) + challenge)


def _check_challenges(challenges, want: int) -> list:
    """BNCR challenges are exact 32-char lowercase hex; a
    wrong count/shape here otherwise surfaces as a far-away
    unpack error or a silently wrong hash (#304)."""
    if not isinstance(challenges, (list, tuple)) \
            or len(challenges) != want:
        raise ValueError(
            f"expected {want} BNCR challenges, got "
            f"{len(challenges) if hasattr(challenges, '__len__') else type(challenges).__name__}")
    for ch in challenges:
        if not isinstance(ch, str) \
                or not re.fullmatch(r"[0-9a-f]{32}", ch):
            raise ValueError(
                "BNCR challenge is not 32-char lowercase hex")
    # Distinctness (#339, carried from #304): a repeated
    # challenge hashes the same string in two roles, so the
    # three BNVS strings collapse toward each other with no
    # local cause when the server refuses.
    if len(set(challenges)) != len(challenges):
        raise ValueError("BNCR challenges are not distinct")
    return list(challenges)


# Stored CD key form (AUTH.md / CDKEY.md): 41 chars, seven
# dash-separated groups of five; the binary itself requires
# length 0x29. The value is hashed exactly as stored, so case
# is preserved and never printed.
_CDKEY_TOKEN_RE = re.compile(
    r"[A-Za-z0-9]{5}(?:-[A-Za-z0-9]{5}){6}")


def _check_public_id(public_id) -> None:
    """public_id rides verbatim in BNCS and at the head of
    the space-separated BNVS s1, so one rule at both steps
    (#339): printable ASCII, no whitespace. Space/DEL/C1/
    non-ASCII used to build and ship in BNCS, then refuse
    (or shift fields) at the BNVS step with the desync
    already sent."""
    if not isinstance(public_id, str) or not public_id \
            or any(not 0x21 <= ord(c) <= 0x7E
                   for c in public_id):
        raise ValueError(
            "public_id must be a non-empty printable-ASCII "
            "string without whitespace")
    if len(public_id) > 255:
        raise ValueError(
            "public_id exceeds the 255-byte BNCS field")


def _check_bnvs_inputs(cdkey, public_id, password) -> None:
    for name, val in (("cdkey", cdkey),
                      ("password", password)):
        if not isinstance(val, str) or not val:
            raise ValueError(f"{name} must be a non-empty string")
    # cdkey shape pinned to the stored-token form (#339): any
    # non-empty string used to hash into a plausible BNVS that
    # failed at the server as a bad key with no local cause.
    if not _CDKEY_TOKEN_RE.fullmatch(cdkey):
        raise ValueError(
            "cdkey is not the 41-char stored-key form "
            "(seven dash-separated groups of five)")
    _check_public_id(public_id)


def bnvs_strings(cdkey: str, public_id: str, password: str,
                 challenges: list) -> tuple:
    """The three BNVS strings for a 'P' BNCR (see AUTH.md):
    s1 = public_id + md5hex(cdkey + ch2)
    s2 = GCNR("", ch3)
    s3 = md5hex(password + ch1)"""
    _check_bnvs_inputs(cdkey, public_id, password)
    ch1, ch2, ch3 = _check_challenges(challenges, 3)
    s1 = public_id + md5hex(cdkey + ch2)
    s2 = community_name_response("", ch3)
    s3 = md5hex(password + ch1)
    return s1, s2, s3


def bnvs_strings_player(cdkey: str, public_id: str, password: str,
                        challenges: list) -> tuple:
    """The two BNVS strings for a player ('V') BNCR, which
    carries two challenges (PLAYER.md): the key proof and the
    password response, built with the same constructions and
    the same challenge roles as the DM's s1/s3 (key proof
    answers the second challenge, password the first); the
    community-name string is not part of a player login."""
    _check_bnvs_inputs(cdkey, public_id, password)
    ch1, ch2 = _check_challenges(challenges, 2)
    s1 = public_id + md5hex(cdkey + ch2)
    s3 = md5hex(password + ch1)
    return s1, s3


def load_cdkey_token(ini_path: str) -> str:
    """Extract the CD key exactly as stored in cdkey.ini: the
    Key1 value of the [CDKEY] section, the form the client
    hashes with. Anchored to that entry (#304): the first
    long token anywhere in the file (a comment, another
    section) used to win and the login hashed the wrong
    string, presenting as a bad-key rejection with no local
    cause. The value is never printed or logged, including
    in errors.

    Second pass (#339): the whole file is scanned, so a
    duplicate Key1 line or duplicate [CDKEY] section refuses
    as ambiguous instead of the stale first entry winning;
    a file past the 64 KiB cap refuses instead of silently
    truncating (a Key1 past the cap, or straddling it,
    hashed wrong or reported missing); a UTF-8 BOM before a
    first-line [CDKEY] header is stripped; the token is
    pinned to the 41-char stored form (an 8-char truncated
    value used to pass); path errors join the named
    ValueError family instead of escaping as OSError /
    TypeError."""
    if not isinstance(ini_path, (str, os.PathLike)):
        raise ValueError(
            f"cdkey.ini path must be a string, got "
            f"{type(ini_path).__name__}")
    try:
        with open(ini_path, "rb") as f:
            raw = f.read(65537)
    except OSError as exc:
        raise ValueError(
            f"cannot read cdkey.ini: "
            f"{exc.strerror or type(exc).__name__}") from None
    if len(raw) > 65536:
        raise ValueError(
            "cdkey.ini exceeds the 65536-byte read cap; "
            "refusing to parse a truncated file")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(
            "cdkey.ini is not valid UTF-8 text") from None
    section = None
    seen_cdkey_section = False
    token = None
    for line in text.splitlines():
        line = line.strip()
        if not line or line[0] in ";#":
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip().lower()
            if section == "cdkey":
                if seen_cdkey_section:
                    raise ValueError(
                        "cdkey.ini has a duplicate [CDKEY] "
                        "section; refusing to guess which "
                        "Key1 the client hashes")
                seen_cdkey_section = True
            continue
        if section == "cdkey" and "=" in line:
            key, _, value = line.partition("=")
            if key.strip().lower() == "key1":
                if token is not None:
                    raise ValueError(
                        "cdkey.ini [CDKEY] has a duplicate "
                        "Key1 entry; refusing to guess "
                        "which one the client hashes")
                token = value.strip()
    if token is None:
        raise ValueError(
            "no [CDKEY] Key1 entry found in cdkey.ini")
    if not _CDKEY_TOKEN_RE.fullmatch(token):
        raise ValueError(
            "cdkey.ini [CDKEY] Key1 is not the 41-char "
            "stored-key form")
    return token


# ---------------------------------------------------------------- BN messages


def build_bncs(account: str, public_id: str, udp_port: int,
               client_random: int,
               conn_byte: int = BNCS_CONN_BYTE) -> bytes:
    """Assemble a fresh BNCS (layout per SendBNCSMessage). The
    connection-record byte at [6] selects the login class:
    0x20 DM (default), 0x10 player."""
    # True-int check BEFORE membership (#339): 32.0 equals
    # 0x20, passed the in-tuple test, then bytes([32.0])
    # raised a bare TypeError instead of the named family.
    if not isinstance(conn_byte, int) \
            or isinstance(conn_byte, bool) \
            or conn_byte not in (BNCS_CONN_BYTE,
                                 BNCS_CONN_BYTE_PLAYER):
        raise ValueError(
            f"conn_byte must be a known login class "
            f"(0x20 DM / 0x10 player), got {conn_byte!r}")
    _word_field("udp_port", udp_port)
    if udp_port == 0:
        # Pinned (#339): BNCS advertises the client UDP port
        # the server answers on; 0 is the ephemeral-request
        # value, never a bound port to advertise.
        raise ValueError(
            "udp_port must be the bound client UDP port, "
            "not 0")
    if not isinstance(client_random, int) \
            or isinstance(client_random, bool) \
            or not 0 <= client_random <= 0xFFFFFFFF:
        raise ValueError(
            f"client_random must be a u32, got "
            f"{client_random!r}")
    # public_id gets the BNVS rule here, at step one (#339),
    # not after BNCS has shipped: printable ASCII, no
    # whitespace/DEL/C1/non-ASCII. Account keeps the wider
    # rule (non-ASCII account names are a legal form, #304).
    _check_public_id(public_id)
    if not isinstance(account, str) or not account \
            or any(ord(c) < 0x20 or ord(c) == 0x7F
                   for c in account):
        raise ValueError(
            "account must be a non-empty string without "
            "control characters")
    fields = []
    for name, val in (("account", account),
                      ("public_id", public_id)):
        # Length prefix counts ENCODED bytes, not characters:
        # a non-ASCII value desynced every following field
        # when the prefix counted characters (#304).
        try:
            enc = val.encode()
        except UnicodeEncodeError:
            raise ValueError(
                f"{name} is not encodable as UTF-8") from None
        if len(enc) > 255:
            raise ValueError(
                f"{name} exceeds the 255-byte BNCS field")
        fields.append(enc)
    psi = platform_specific_identifier()
    # The PSI length byte assumed under 256 chars with no
    # check (#339); a longer or non-str identifier wrapped
    # the prefix and desynced the trailing fields.
    if not isinstance(psi, str) or not psi \
            or len(psi) > 255 \
            or any(not 0x21 <= ord(c) <= 0x7E for c in psi):
        raise ValueError(
            "platform specific identifier must be a "
            "non-empty printable-ASCII string of at most "
            "255 chars")
    out = bytearray()
    out += b"BNCS"
    out += struct.pack("<H", udp_port)          # [4:6] client UDP port
    out += bytes([conn_byte])                   # [6]
    out += struct.pack("<I", BUILD_NUMBER)      # [7:11]
    out += struct.pack("<H", 3)                 # [11:13]
    out += b"\x00"                              # [13]
    out += struct.pack("<I", client_random)     # [14:18]
    out += bytes([len(fields[0])]) + fields[0]
    out += bytes([len(fields[1])]) + fields[1]
    out += b"\x00"                              # DM string (empty)
    out += bytes([PLATFORM_ID])
    out += bytes([len(psi)]) + psi.encode()
    out += struct.pack("<I", BUILD_REVISION)
    out += bytes([len(BUILD_GITHASH)]) + BUILD_GITHASH
    out += struct.pack("<I", BUILD_POSTFIX)
    return bytes(out)


def _bytes_field(name, value) -> bytes:
    """Bytes-like input as bytes, named ValueError otherwise
    (#339). One rule for payloads, packets, frames and crc
    input: bytes / bytearray / byte-format memoryview. A
    memoryview over a non-byte format (16-bit units, say)
    used to be silently reinterpreted as its raw byte image
    by bytes(); a str/int/list escaped as a bare TypeError
    mid-parse. The parsers below disagreed with parse_frame
    on memoryview; now they all share this."""
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    if isinstance(value, memoryview):
        if value.format not in (None, "B", "b", "c") \
                or value.ndim != 1:
            raise ValueError(
                f"{name} must be a byte-format buffer, got "
                f"memoryview format {value.format!r}")
        return value.tobytes()
    raise ValueError(
        f"{name} must be bytes, got {type(value).__name__}")


def parse_bncr(packet: bytes) -> list:
    """BNCR carries the server's challenges as 32-char hex
    strings. Exact shapes only (#304): DM is 106 B
    (BNCR + 02 14 'P ' + 3 space-separated challenges),
    player 73 B (02 14 'V ' + 2). Regex-mining any hex run
    anywhere let a false/truncated challenge pad the list
    and hash the wrong string with no local cause.
    Memoryview accepted like parse_frame, duplicate
    challenges refused (#339)."""
    try:
        packet = _bytes_field("BNCR packet", packet)
    except ValueError:
        raise ValueError(
            "not a BNCR challenge packet") from None
    if packet[:4] != b"BNCR" \
            or packet[4:6] != b"\x02\x14" \
            or packet[6:7] not in (b"P", b"V") \
            or packet[7:8] != b" ":
        raise ValueError("not a BNCR challenge packet")
    want = 3 if packet[6:7] == b"P" else 2
    parts = packet[8:].split(b" ")
    if len(parts) != want or any(
            not re.fullmatch(rb"[0-9a-f]{32}", p)
            for p in parts):
        raise ValueError(
            f"BNCR marker {chr(packet[6])} must carry "
            f"{want} 32-char lowercase-hex challenges")
    if len(set(parts)) != len(parts):
        raise ValueError("BNCR challenges are not distinct")
    return [p.decode() for p in parts]


def _check_bnvs_fields(s1, rest) -> None:
    """BNVS role shapes (#339). Space-separated wire form:
    whitespace/control inside a field shifts every following
    field (#304). On top of that, each field now carries its
    role shape so a malformed string refuses locally instead
    of failing at the server as a bad key/password: s1 is
    public_id (printable ASCII, bounded by the 255-byte BNCS
    field) plus a 32-char lowercase-hex proof; every later
    field is exactly a 32-char lowercase-hex response. Two
    same-shape responses swapped between slots remain
    indistinguishable here by construction; bnvs_strings is
    the authoritative slot assignment."""
    if not isinstance(s1, str) \
            or not re.fullmatch(
                r"[!-~]{1,255}[0-9a-f]{32}", s1):
        raise ValueError(
            "BNVS field 1 must be public_id plus a 32-char "
            "lowercase-hex proof")
    for i, s in enumerate(rest, start=2):
        if not isinstance(s, str) \
                or not re.fullmatch(r"[0-9a-f]{32}", s):
            raise ValueError(
                f"BNVS field {i} must be a 32-char "
                f"lowercase-hex response")


def build_bnvs(s1: str, s2: str, s3: str) -> bytes:
    _check_bnvs_fields(s1, (s2, s3))
    return (b"BNVS" + b"\x50\x01\x28" + s1.encode() + b" "
            + s2.encode() + b" " + s3.encode())


def build_player_bnvs(s1: str, s3: str) -> bytes:
    """Player BNVS: the 'V' (0x56) prefix form matching the
    player BNCR marker, carrying the key proof and the password
    response (PLAYER.md)."""
    _check_bnvs_fields(s1, (s3,))
    return (b"BNVS" + b"\x56\x01\x28" + s1.encode() + b" "
            + s3.encode())


def parse_bnvr(packet: bytes):
    """BNVR success is a 21-byte packet (byte 4 == 0x41); rejection
    is exactly 'BNVR' + 'R' (0x52) + a code byte (see
    BNVR_CODES). Anything else bytes-like is unknown and
    reports only its length, never the packet hex (#304).

    Second pass (#339): memoryview accepted like parse_frame;
    a rejection code outside BNVR_CODES (0 included) returns
    ("rejected_unknown_code", code) instead of an unflagged
    rejection; non-bytes-like input raises the named
    ValueError instead of a witness-shaped unknown length
    for a packet that never existed. The 16 success-tail
    bytes carry no documented shape in AUTH.md, so they stay
    opaque: exact length plus the 0x41 marker is the pin,
    and inventing a tail rule could refuse a live success."""
    packet = _bytes_field("BNVR packet", packet)
    if packet[:4] == b"BNVR":
        if len(packet) == 6 and packet[4] == 0x52:
            if packet[5] in BNVR_CODES:
                return ("rejected", packet[5])
            return ("rejected_unknown_code", packet[5])
        if len(packet) == 21 and packet[4] == 0x41:
            return ("success", None)
    return ("unknown", len(packet))


# ---------------------------------------------------------------- frame layer

_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def crc_block(data: bytes) -> int:
    """CNetLayerInternal::CRCBlock: reflected CRC-32 recurrence,
    init 0, no final XOR. Bytes-like only (#339): a str or
    int used to escape as a bare TypeError mid-recurrence
    instead of the named ValueError family."""
    data = _bytes_field("crc input", data)
    crc = 0
    for b in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ b) & 0xFF]
    return crc


def frame_checksum(frame: bytes) -> int:
    """Checksum over frame bytes [3:]. Refuses a buffer
    shorter than the magic-plus-checksum prefix (#339):
    under 3 bytes this used to checksum the empty slice and
    return a plausible value for a non-frame."""
    frame = _bytes_field("frame", frame)
    if len(frame) < 3:
        raise ValueError(
            f"frame buffer too short for a checksum: "
            f"{len(frame)} B, header prefix alone is 3")
    return crc_block(frame[3:]) & 0xFFFF


FRAME_PAYLOAD_CAP = 948  # 960-byte frame cap minus 12-byte header
FRAME_CAP = 960  # CExoNet::MAX_MESSAGE_LENGTH, header included
# Documented frame types (AUTH.md): DATA 0x0A login phase /
# 0x4A in-world, control 0x10. Anything else is not a frame
# this module may ship (#339).
FRAME_TYPES = (0x0A, 0x4A, 0x10)


def _check_payload(payload) -> bytes:
    return _bytes_field("payload", payload)


def _check_ftype(ftype) -> int:
    _byte_field("ftype", ftype)
    if ftype not in FRAME_TYPES:
        raise ValueError(
            f"ftype must be a documented frame type "
            f"(0x0A/0x4A DATA, 0x10 control), got {ftype!r}")
    return ftype


def build_frame(frame_id: int, ack: int, ftype: int,
                payload: bytes = b"") -> bytes:
    """Build one 0x4D frame. DATA frames (0x0A login phase, 0x4A
    in-world) carry [8:10]=00 01, [10]=0, [11]=first message
    length; control frames (0x10) are 12 bytes, all-zero tail.

    [11] caps at 255 for payloads of 256..948 bytes: that is
    the established single-frame form the session sends up to
    its 948-byte FRAGMENT_CHUNK (pinned by
    test_fragmentation + test_login_frame_304_residual), not
    a length the receiver walks. Past the 948 cap this
    refuses and names build_frame_multi instead of shipping
    an oversize frame (#304); header fields validate rather
    than mask, and a control frame refuses a payload instead
    of silently dropping it."""
    _word_field("frame_id", frame_id)
    _word_field("ack", ack)
    _check_ftype(ftype)
    payload = _check_payload(payload)
    if ftype == 0x10 and payload:
        raise ValueError(
            "control frame (0x10) carries no payload; "
            "refusing to drop it silently")
    if len(payload) > FRAME_PAYLOAD_CAP:
        raise ValueError(
            f"payload {len(payload)} B exceeds the "
            f"{FRAME_PAYLOAD_CAP}-byte frame cap; use "
            f"build_frame_multi")
    out = bytearray(b"\x4d\x00\x00")
    out += struct.pack(">H", frame_id)
    out += struct.pack(">H", ack)
    out += bytes([ftype])
    if ftype == 0x10:
        out += b"\x00\x00\x00\x00"
    else:
        out += b"\x00\x01\x00"
        out += bytes([min(len(payload), 255)])
        out += payload
    cks = frame_checksum(bytes(out))
    out[1] = (cks >> 8) & 0xFF
    out[2] = cks & 0xFF
    return bytes(out)


def build_frame_multi(frame_id: int, ack: int, ftype: int,
                      chunk: bytes, total_frames: int) -> bytes:
    """Build one frame of a multi-frame message (the net
    layer's fragmentation form, traced from the real
    client - INWORLD.md Door 1): the frame header's
    [8:10] is the u16 BE TOTAL frame count for the
    message and [10:12] the u16 BE payload length of
    THIS frame; payload per frame is capped at 948
    bytes (CExoNet::MAX_MESSAGE_LENGTH 960 minus the
    12-byte frame header). A single-frame message is the
    total_frames == 1 case, which build_frame already
    emits in its own established form; this builder is
    for the fragmented sends build_frame cannot express
    (it hardcodes [8:10] = 00 01 and caps [11] at 255).
    Header fields validate rather than mask (#304): a
    total_frames of 0/65536 used to ship as 0, and the
    948-byte chunk cap was stated but never enforced.
    Second pass (#339): ftype is pinned to the documented
    set, control type 0x10 refuses here exactly as in
    build_frame (this builder used to ship the
    control-with-payload form the sibling refuses), and
    total_frames == 1 refuses naming build_frame, so one
    message has one wire form. No total-vs-chunk-size
    relation is pinned: this builder emits one frame of a
    message at an unknown position, and a 1-byte final
    chunk of a large message is a legal form."""
    _word_field("frame_id", frame_id)
    _word_field("ack", ack)
    _check_ftype(ftype)
    if ftype == 0x10:
        raise ValueError(
            "control frame (0x10) carries no payload; "
            "use build_frame for the 12-byte control form")
    _word_field("total_frames", total_frames)
    if total_frames < 2:
        raise ValueError(
            "total_frames must be at least 2 in the "
            "multi-frame form; a single-frame message is "
            "build_frame in its established form")
    chunk = _check_payload(chunk)
    if not chunk:
        raise ValueError("chunk must not be empty")
    if len(chunk) > FRAME_PAYLOAD_CAP:
        raise ValueError(
            f"chunk {len(chunk)} B exceeds the "
            f"{FRAME_PAYLOAD_CAP}-byte frame payload cap")
    out = bytearray(b"\x4d\x00\x00")
    out += struct.pack(">H", frame_id)
    out += struct.pack(">H", ack)
    out += bytes([ftype])
    out += struct.pack(">H", total_frames)
    out += struct.pack(">H", len(chunk))
    out += chunk
    cks = frame_checksum(bytes(out))
    out[1] = (cks >> 8) & 0xFF
    out[2] = cks & 0xFF
    return bytes(out)


def parse_frame(buf: bytes) -> dict:
    # Payload is bounded by the [10:12] length when it fits
    # the buffer: a datagram can batch several frames, and
    # the unbounded buf[12:] this replaces fed frame 2's
    # 'M' header to the message walker as a message - the
    # walk desynced there and an EchoRequest (54, 2) riding
    # a later frame was never counted (entry limbo,
    # 2026-12-12 tap verdict: server sending, ticks=0).
    # A length that does not fit (fragment forms carry 0,
    # surprises happen) falls back to the rest of the
    # buffer, never worse than the old parse.
    #
    # Second pass (#339): build_frame caps [11] at 255 for
    # payloads of 256..948 bytes ([10]=0, [11]=255,
    # [8:10]=00 01), and reading [10:12] as a u16 length
    # truncated that own form to 255 bytes with a false
    # checksum verdict and no fallback flag. That capped
    # form is now recognised: the payload end is the split
    # (256..948, or the whole buffer) whose checksum
    # verifies, so a batched capped frame also bounds
    # correctly. With no verifying split the parse falls
    # back to the rest of the buffer with length_capped and
    # length_fallback both set, never truncated-and-
    # confident. total_frames ([8:10]) is returned as the
    # reassembly signal, and a bounded frame past the
    # 960-byte cap is flagged oversize.
    buf = _bytes_field("frame buffer", buf)
    if len(buf) < 12:
        raise ValueError(
            f"frame buffer too short: {len(buf)} B, "
            f"header alone is 12")
    if buf[0] != 0x4D:
        raise ValueError(
            f"frame magic must be 0x4D, got 0x{buf[0]:02x}")
    total_frames = int.from_bytes(buf[8:10], "big")
    lenf = int.from_bytes(buf[10:12], "big")
    stored = int.from_bytes(buf[1:3], "big")
    capped = total_frames == 1 and buf[10] == 0 \
        and buf[11] == 255 and len(buf) - 12 > 255
    if capped:
        payload = None
        bounded = None
        # Whole buffer first (the unbatched form), then
        # every split a following batched frame could start
        # at; the checksum is the only length witness the
        # capped form carries.
        candidates = [len(buf) - 12] + [
            n for n in range(
                256, min(FRAME_PAYLOAD_CAP,
                         len(buf) - 24) + 1)]
        for n in candidates:
            if n > FRAME_PAYLOAD_CAP:
                continue
            if frame_checksum(buf[:12 + n]) == stored:
                payload = buf[12:12 + n]
                bounded = buf[:12 + n]
                break
        if payload is None:
            payload = buf[12:]
            bounded = buf
            fallback = True
        else:
            fallback = False
    elif 0 < lenf <= len(buf) - 12:
        payload = buf[12:12 + lenf]
        bounded = buf[:12 + lenf]
        fallback = False
    elif lenf == 0 and len(buf) == 12:
        payload = b""
        bounded = buf
        fallback = False
    else:
        payload = buf[12:]
        bounded = buf
        fallback = True
    return {
        # Checksum over the BOUNDED frame: over the whole
        # buffer a correctly batched first frame reported
        # False, the exact case the payload bound exists
        # for (#304).
        "checksum_ok": frame_checksum(bounded) == stored,
        "frame_id": int.from_bytes(buf[3:5], "big"),
        "ack": int.from_bytes(buf[5:7], "big"),
        "type": buf[7],
        "payload": payload,
        "length_fallback": fallback,
        "length_capped": capped,
        "total_frames": total_frames,
        "frame_length": len(bounded),
        "oversize": len(bounded) > FRAME_CAP,
    }


def build_message(major: int, minor: int, body: bytes) -> bytes:
    """A 'p' message with the u32 length field:
    [dir][major][minor][u32 LE length of everything after the dir
    byte] + body. The form the server actually accepts, including
    for chat (see build_party_chat / build_player_chat)."""
    _byte_field("major", major)
    _byte_field("minor", minor)
    body = _check_payload(body)
    return (b"p" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def fragment_byte(bools) -> int:
    """Encode ReadBOOL fields as the trailing CNWMessage
    fragment byte (INTERACT.md pass 22 + gui-open pass):
    the top 3 bits are the fragment bit count B = 3 +
    len(bools) (CreateWriteMessage's 3 leading zero
    bits), and the BOOLs follow MSB-first from mask
    0x10. One BOOL: true = 0x90, false = 0x80. The
    pre-fix builders put the first BOOL at mask 0x80,
    which the reader takes as bit-count header -- so a
    "true" 0x80 read back as BOOL false (gui_open
    closed the GUI). At most 5 BOOLs fit one byte; at 5 the
    count 3+5=8 wraps the 3-bit header to 0, the wire form
    (pinned in test_login_frame_304_residual). Entries must
    be actual bools: truthy ints/strings used to encode as
    BOOLs silently (#304)."""
    if isinstance(bools, (str, bytes, bytearray)):
        raise ValueError(
            "fragment_byte takes an iterable of bools")
    try:
        bools = list(bools)
    except TypeError:
        raise ValueError(
            "fragment_byte takes an iterable of bools") \
            from None
    if len(bools) > 5:
        raise ValueError("fragment_byte holds <= 5 BOOLs")
    if any(not isinstance(b, bool) for b in bools):
        raise ValueError(
            "fragment_byte entries must be bools")
    byte = ((3 + len(bools)) % 8) << 5
    for i, b in enumerate(bools):
        if b:
            byte |= 0x10 >> i
    return byte


def _byte_field(name, value) -> int:
    """Validate a BYTE wire field instead of masking it.

    Builders used to mask byte fields with & 0xFF, so an
    out-of-range value silently wrapped (grid x=300 sent
    as 44, property_index=256 as 0) and the server acted
    on a different cell/property than the caller named --
    the same silent-drop family as the use_item origin
    Vector and the cast target-without-flag trap
    (2026-12-11/12 builders audit). Raise instead.
    OBJECTID masking stays: oids legitimately carry the
    high bit and -1 is the OBJECT_INVALID form."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not 0 <= value <= 0xFF:
        raise ValueError(
            f"{name} must be a byte 0..255, got {value!r}")
    return value


def _word_field(name, value) -> int:
    """WORD twin of _byte_field (0..65535, no masking)."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not 0 <= value <= 0xFFFF:
        raise ValueError(
            f"{name} must be a word 0..65535, got {value!r}")
    return value


def _dword_field(name, value) -> int:
    """DWORD twin of _byte_field (0..2**32-1, no masking)."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not 0 <= value <= 0xFFFFFFFF:
        raise ValueError(
            f"{name} must be a dword 0..4294967295, "
            f"got {value!r}")
    return value


def _int_field(name, value, lo, hi) -> int:
    """Range-checked int field (bool/float/str refuse)."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not lo <= value <= hi:
        raise ValueError(
            f"{name} must be an int {lo}..{hi}, got {value!r}")
    return value


# The receive parser caps a CExoString at 16384 bytes
# (_read_exo_string); a longer send could never parse its
# own echo back, so builders cap at the same bound (#315).
_CHAT_TEXT_MAX = 16384


# Format characters that change how sent text displays
# without changing the witnessed string (#337): zero-width
# and bidi controls, word joiner, BOM-as-format.
_CHAT_FORMAT_CHARS = frozenset(
    "\u200b\u200c\u200d\u200e\u200f\u202a\u202b\u202c"
    "\u202d\u202e\u2060\u2066\u2067\u2068\u2069\ufeff")


def _chat_text(name, text) -> bytes:
    """Validate one chat/script/name string field and return
    its UTF-8 bytes (#315). Builders used to call
    text.encode() bare: non-str raised AttributeError, empty
    text built a valid-looking message the server may drop
    silently, oversize text exceeded the receive cap, and
    embedded NUL/control characters passed into the
    CExoString where display truncation could make the
    witnessed text differ from the sent text. Second pass
    (#337): whitespace-only text, C1 controls and
    zero-width/bidi format characters refuse for the same
    reason -- a blank or display-shifted message is not the
    message the caller witnessed sending."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(
            f"{name} must be a non-empty string, got {text!r}")
    if any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F
           or c in _CHAT_FORMAT_CHARS for c in text):
        raise ValueError(
            f"{name} must not contain NUL/control characters")
    try:
        encoded = text.encode()
    except UnicodeEncodeError:
        raise ValueError(
            f"{name} is not encodable as UTF-8") from None
    if len(encoded) > _CHAT_TEXT_MAX:
        raise ValueError(
            f"{name} exceeds {_CHAT_TEXT_MAX} bytes")
    return encoded


def _oid_field(name, value) -> int:
    """Validate an OBJECTID wire field: -1 (OBJECT_INVALID
    form) or a u32, bool refused, no masking past the u32
    bound (#315). Returns the u32 to pack."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not -1 <= value <= 0xFFFFFFFF:
        raise ValueError(
            f"{name} must be an object id -1..4294967295, "
            f"got {value!r}")
    return value & 0xFFFFFFFF


def _target_oid_field(name, value, allow_module=False) -> int:
    """_oid_field narrowed per verb (#337): _oid_field
    deliberately allows the module object (0) and
    OBJECT_INVALID (-1) for builders where those are
    meaningful, but a targeted DM/party verb aimed at
    either ships a no-reply message that cannot land --
    the silent no-op family on the oid axis. Targeted
    verbs refuse both; cheat/setvar keep the module
    default and refuse only OBJECT_INVALID."""
    oid = _oid_field(name, value)
    if oid == 0xFFFFFFFF:
        raise ValueError(
            f"{name} must not be OBJECT_INVALID, got {value!r}")
    if oid & 0x7FFFFFFF == 0 \
            and not (allow_module and oid == 0):
        # 0 is the module object and 0x80000000 is its
        # high-bit alias: neither names a target (#361).
        raise ValueError(
            f"{name} must name a target object, not the "
            f"module object 0")
    return oid


def _bounded_field(name, value, lo, hi) -> int:
    """Validate an int wire field against its real bound
    (e.g. the 3x10 barter grid), not just its BYTE width
    (#328). Bool refused, no masking."""
    if not isinstance(value, int) or isinstance(value, bool) \
            or not lo <= value <= hi:
        raise ValueError(
            f"{name} must be {lo}..{hi}, got {value!r}")
    return value


def _dword_field(name, value) -> int:
    """DWORD twin of _byte_field (0..4294967295)."""
    return _bounded_field(name, value, 0, 0xFFFFFFFF)


def _float_field(name, value) -> float:
    """Validate a FLOAT wire field: a finite real number,
    no bool/str, packable as f32 (#328). NaN/inf used to
    ship as drop/use positions (the origin-trap family)
    and huge values raised bare OverflowError."""
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)):
        raise ValueError(
            f"{name} must be a finite number, got {value!r}")
    value = float(value)
    if not math.isfinite(value):
        raise ValueError(
            f"{name} must be a finite number, got {value!r}")
    try:
        struct.pack("<f", value)
    except OverflowError:
        raise ValueError(
            f"{name} is outside FLOAT range, got {value!r}") \
            from None
    return value


def _vec3_field(name, position) -> tuple:
    """Validate an [x, y, z] position: exactly three
    finite real numbers (#328). Numeric strings, bools,
    NaN/inf and dict-key iteration used to coerce through
    float() and ship."""
    if isinstance(position, (str, bytes, bytearray, dict)):
        raise ValueError(
            f"{name} must be [x, y, z], got {position!r}")
    try:
        values = list(position)
    except TypeError:
        raise ValueError(
            f"{name} must be [x, y, z], got {position!r}") \
            from None
    if len(values) != 3:
        raise ValueError(
            f"{name} must be [x, y, z], got {position!r}")
    return tuple(_float_field(f"{name}[{i}]", v)
                 for i, v in enumerate(values))


def _fragment_bools(byte, count):
    """Decode a fragment byte holding `count` BOOLs, or
    None when the top-3 bitpos is not 3+count (#328): a
    0x00/0xFF tail is not a fragment section at all and
    must not mint a flag. Low padding bits are stale
    fragment-buffer contents (dialog-entry shape) and
    are ignored."""
    if byte >> 5 != (3 + count) % 8:
        return None
    return [bool(byte & (0x10 >> i)) for i in range(count)]


def build_dm_chat(text: str) -> bytes:
    """DM chat message (9, 14)
    (CNWCMessage::SendPlayerToServerChat_DungeonMaster), in the
    full length-fielded form with the trailing zero byte. The
    short form (no length field, no trailing byte) is silently
    dropped by the server — live-verified 2026-12-02 in the
    two-seat talk test: short form never heard in either
    direction, full form heard both directions twice."""
    t = _chat_text("text", text)
    return build_message(0x09, 0x0E,
                         struct.pack("<I", len(t)) + t + b"\x00")


def build_cheat_runscript(script: str, target_object_id: int = 0) -> bytes:
    """Cheat_RunScript (15, 0x08) — the DM console dm_runscript
    path (COMMANDS.md §4): CExoString script + OBJECTID target.
    The target is the script's OBJECT_SELF; the module object is
    0, and module scripts that only use GetModule() (e.g. the
    Arc 1 flag-clear utility rgx_a1_clrarc) do not depend on it.
    A server may gate the cheat family independently of DM
    login, so the send is verified by its effect, not by an
    ack — there is no reply frame."""
    s = _chat_text("script", script)
    target_object_id = _target_oid_field(
        "target_object_id", target_object_id,
        allow_module=True)
    # Trailing zero byte: framing slack (see build_party_action).
    # Without it the final OBJECTID read overflows the length-3
    # bound and reads truncated/zero -- silent no-effect.
    return build_message(0x0F, 0x08,
                         struct.pack("<I", len(s)) + s
                         + struct.pack("<I", target_object_id)
                         + b"\x00")


def build_dm_setvar_int(target_object_id: int, name: str,
                        value: int) -> bytes:
    """DM SetVar, INT form (31, 0x86) — the DM client's primary
    family (COMMANDS.md §2): BYTE type (0 = INT), OBJECTID,
    CExoString name, INT value. Sets a local int on the target
    object; the module object is 0. This is the fallback when
    the cheat family (15, x) does not execute: clearing a stale
    Arc 1 flag is setting its module local int to 0, which is
    exactly what Arc1ClearFlag does in memory (the DB mirror
    is only rewritten when the flag is set again, which the
    trigger itself does when it fires)."""
    n = _chat_text("name", name)
    target_object_id = _target_oid_field(
        "target_object_id", target_object_id,
        allow_module=True)
    if not isinstance(value, int) or isinstance(value, bool) \
            or not -0x80000000 <= value <= 0x7FFFFFFF:
        raise ValueError(
            f"value must be a signed 32-bit int, got {value!r}")
    # Trailing zero byte: framing slack (see build_party_action).
    # The no-slack form only ever worked for value 0, whose
    # truncated final INT still reads 0 (Glimmer desk-check,
    # 2026-12-10); a non-zero value would lose its top byte.
    return build_message(0x1F, 0x86,
                         bytes([0])
                         + struct.pack("<I", target_object_id)
                         + struct.pack("<I", len(n)) + n
                         + struct.pack("<i", value)
                         + b"\x00")


# Named DM targeted verbs only (#315): heal/kill/goto/select.
# Any other minor through the generic builder is a caller typo
# firing a different verb (or a silent no-op), not a tool call.
_DM_TARGETED_MINORS = frozenset((0x20, 0x21, 0x22, 0x28))


def build_dm_targeted(minor: int, target_object_id: int) -> bytes:
    """DM targeted verb (31, minor) — the generic
    SendPlayerToServerDungeonMaster(minor, oid) helper
    (COMMANDS.md §2a): payload is the OBJECTID only.
    Heal is minor 0x20, Kill is minor 0x21. Same family as
    the live-proven SetVar (31, 0x86); no reply frame, verify
    by effect (HP restored / death line / journal stage).

    The trailing zero byte is framing slack (see
    build_party_action): an OBJECTID-only body without it
    overflows the length-3 read bound, the oid reads 0, and
    the handler silently returns. That was the 2026-12-10
    finale failure -- heal/kill/goto/select all no-effect
    bare and select-first (Glimmer desk-check of
    HandlePlayerToServerDungeonMasterMessage: no DM
    elevation/manifestation/area gate in the handler)."""
    if minor not in _DM_TARGETED_MINORS:
        raise ValueError(
            f"minor must be a named DM targeted verb "
            f"{sorted(_DM_TARGETED_MINORS)}, got {minor!r}")
    return build_message(
        0x1F, minor,
        struct.pack("<I", _target_oid_field(
            "target_object_id", target_object_id)) + b"\x00")


def build_dm_heal(target_object_id: int) -> bytes:
    """DM Heal (31, 0x20) on one object (COMMANDS.md §2a)."""
    return build_dm_targeted(0x20, target_object_id)


def build_dm_kill(target_object_id: int) -> bytes:
    """DM Kill (31, 0x21) on one object (COMMANDS.md §2a)."""
    return build_dm_targeted(0x21, target_object_id)


def build_dm_goto(target_object_id: int) -> bytes:
    """DM Goto (31, 0x22) — DM avatar jumps to the object
    (COMMANDS.md §2a). Puts the DM in the target area so the
    object stream perceives it; targeted verbs fired from
    another area showed no effect live (2026-12-10 finale)."""
    return build_dm_targeted(0x22, target_object_id)


def build_dm_select(target_object_id: int) -> bytes:
    """DM Select object (31, 0x28) — chooser selection
    (COMMANDS.md §2a). Hypothesis (2026-12-10 finale):
    targeted verbs heal/kill/goto showed no effect fired
    bare; the chooser flow selects first, so selection may
    be a server-side prerequisite."""
    return build_dm_targeted(0x28, target_object_id)


def build_player_chat(text: str) -> bytes:
    """Player talk message (9, 1)
    (CNWCMessage::SendPlayerToServerChat_Talk), in the full
    length-fielded form with the trailing zero byte — same
    finding as build_dm_chat (live-verified 2026-12-02)."""
    t = _chat_text("text", text)
    return build_message(0x09, 0x01,
                         struct.pack("<I", len(t)) + t + b"\x00")


def build_chat_shout(text: str) -> bytes:
    """Player shout message (9, 2)
    (CNWCMessage::SendPlayerToServerChat_Shout), in the
    full length-fielded form with the trailing zero byte -
    live-verified 2026-12-03 on the spike: a protocol
    seat's shout was delivered to a second protocol seat
    and to GUI clients, and the server echoes it back to
    the sender with the full-form tail (speaker position +
    name strings), which makes a shout a position probe
    for the sending seat itself."""
    t = _chat_text("text", text)
    return build_message(0x09, 0x02,
                         struct.pack("<I", len(t)) + t + b"\x00")


def build_chat_tell(player_id: int, text: str) -> bytes:
    """Player tell message (9, 4), BY-ID form
    (CNWCMessage::SendPlayerToServerChat_Tell).

    Wire form, ground-truthed 2026-12-03 against the
    server binary (nwserver, symbols intact) and verified
    live on the spike (probe rounds 7-8: delivery to the
    target seat's census + the server's CHAT [ch 4] log
    line, both):

        body = DWORD target player id + CExoString text
               + one trailing bit-region byte (0x00)

    The handler (CNWSMessage::
    HandlePlayerToServerChatMessage, minor 4) reads FIRST
    a BOOL by-name flag - then either a CExoString target
    name (flag set, resolved by
    CServerExoApp::ResolvePlayerByFirstName) or a DWORD
    player id (flag clear) - and only then the text
    CExoString every channel reads. The BOOL is not a
    byte in the byte stream: ReadBOOL is ReadUnsigned(1),
    a single BIT taken from the message's trailing bit
    region (SetReadMessage aims the bit cursor at the
    body's last byte; bit 0 is its 0x80 mask). The byte
    stream therefore carries NO flag at all, and the
    trailing byte this builder appends is that bit region
    (0x00 = by-id). Twenty earlier constructions all put
    a flag BYTE in the byte stream, shifting every field
    after it, and left the bit byte 0x00 - so the server
    read them all as by-id with a garbled id and dropped
    them before its chat relay.

    `player_id` is the server's player slot for the
    target connection: the 0-based index the engine log
    prints one higher ("Joined as Player N" in the log
    is wire id N-1). It is NOT the roster object id -
    tells addressed to an object id reach the relay (the
    CHAT [ch 4] line fires) but deliver to nobody.

    The by-name form (name CExoString + text + trailing
    byte 0x80) takes the handler's name path - no CHAT
    log line, so the resolver runs - but
    ResolvePlayerByFirstName matched none of the name
    forms offered on the spike (exact first name,
    trailing-space full name, vault resref; probe round
    8), so by-name is not built here; see PLAYER.md,
    Chat."""
    # No masking (#315): a wrapped player_id tells a
    # different human recipient (2**32 -> slot 0, -1 ->
    # 0xFFFFFFFF, True -> slot 1). A player slot id is not
    # an OBJECTID, so the OBJECTID masking rationale does
    # not apply; refuse outside the u32 the tool layer
    # already enforces.
    if not isinstance(player_id, int) \
            or isinstance(player_id, bool) \
            or not 0 <= player_id <= 0xFFFFFFFF:
        raise ValueError(
            f"player_id must be an int 0..4294967295, "
            f"got {player_id!r}")
    t = _chat_text("text", text)
    return build_message(0x09, 0x04,
                         struct.pack("<I", player_id)
                         + struct.pack("<I", len(t)) + t + b"\x00")


def build_party_chat(text: str) -> bytes:
    """Party chat message (9, 6)
    (CNWCMessage::SendPlayerToServerChat_Party), in the
    full length-fielded form with the trailing zero byte
    (see build_party_action for the read-bound arithmetic
    that requires both). The chat body proper is the
    WriteCExoString form (u32 length + text). Only party
    members can send on this channel and only members
    receive it, which makes it a grouping witness as well
    as a channel - live-verified 2026-12-02: after a
    minor-11 accept, party chat crossed between the two
    seats in both directions."""
    t = _chat_text("text", text)
    return build_message(0x09, 0x06,
                         struct.pack("<I", len(t)) + t + b"\x00")


# Menu-facing QuickChat names -> candidate WORD ids
# (docs/quickchat-builder-spec.md; WORD == VOICE_CHAT_*
# index is BUILDER-VERIFY until Leg B witnesses an id on
# an observer seat). Numeric ids 0..48 stay available at
# the tool layer; only these lines carry names.
QUICKCHAT_NAMES = {
    "attack": 0, "healme": 4, "help": 5, "flee": 7,
    "guardme": 9, "hold": 10, "follow": 22, "group": 24,
    "hello": 34, "yes": 35, "no": 36, "stop": 37,
    "rest": 38, "bored": 39, "goodbye": 40, "thanks": 41,
    "laugh": 42, "cheer": 44,
}

QUICKCHAT_MAX_ID = 48


def resolve_quickchat_voice_id(voice_id=None, name=None) -> int:
    """Resolve a player_quickchat tool call to a WORD id.

    Exactly one of voice_id / name, or both agreeing.
    Ids outside 0..48 are refused: that bound is the
    sourced VOICE_CHAT_* table, and sending an unsourced
    id is a probe, not a tool call (spec, #129)."""
    named = None
    if name is not None:
        if not isinstance(name, str):
            raise ValueError(
                "quickchat name must be a string, got %r"
                % (name,))
        key = name.strip().lower()
        if key not in QUICKCHAT_NAMES:
            raise ValueError(
                "unknown quickchat name %r; known: %s"
                % (name, ", ".join(sorted(QUICKCHAT_NAMES))))
        named = QUICKCHAT_NAMES[key]
    if voice_id is None:
        if named is None:
            raise ValueError(
                "player_quickchat needs voice_id (0..48) "
                "or a name")
        return named
    if (not isinstance(voice_id, int)
            or isinstance(voice_id, bool)
            or not 0 <= voice_id <= QUICKCHAT_MAX_ID):
        raise ValueError(
            "voice_id must be an int 0..48, got %r"
            % (voice_id,))
    if named is not None and named != voice_id:
        raise ValueError(
            "name %r is voice_id %d, not %r"
            % (name, named, voice_id))
    return voice_id


def build_player_quickchat(voice_id: int) -> bytes:
    """QuickChat (22, 0) SendPlayerToServerQuickChat:
    WORD voice id, length-fielded build_message form +
    trailing zero byte (family shape; BUILDER-VERIFY on
    first live fire, #129 Leg B - if every id is silent
    on the observer, the one allowed variant is dropping
    the trailing byte, then re-pin from capture). The
    The 0..48 sourced bound is enforced here as well as at
    the tool layer (resolve_quickchat_voice_id): a direct
    builder caller sending an unsourced id is a probe, not
    a tool call (#315). No sit claim: no sit entry exists
    in the voice table."""
    if not isinstance(voice_id, int) \
            or isinstance(voice_id, bool) \
            or not 0 <= voice_id <= QUICKCHAT_MAX_ID:
        raise ValueError(
            f"voice_id must be an int 0..{QUICKCHAT_MAX_ID}, "
            f"got {voice_id!r}")
    return build_message(
        0x16, 0x00,
        struct.pack("<H", voice_id) + b"\x00")


def parse_quickchat_bark(body: bytes):
    """Parse a server -> client (22, 0) body: the
    QuickChat bark broadcast, NOT a (9, 7) chat frame
    and NOT a chat-ring text entry (#129 Leg B re-pin,
    2026-12-16). Captured ambient bodies near Celie
    (INTERACT.md pass 13, 2026-12-08) are 7 bytes:
    [wire oid u32 LE][WORD voice id][tail byte], e.g.
    e64d0080 2a00 61 (oid 0x4de6, voice 42) and
    e84d0080 2400 63 (oid 0x4de8, voice 36); the
    35/36/42 values seen sit inside the sourced
    VOICE_CHAT_* 0..48 table. The tail byte (0x61 /
    0x63 in the captures, fragment/bit-region shaped)
    is retained, not decoded. An 8-byte variant with
    one further trailing byte (the family trailing-byte
    shape the send side carries) also decodes, that byte
    retained undecoded as trailing_byte - before this
    it landed unparsed-raw in the ring (Glimmer wart on
    PR #153, 2026-12-16). Returns None for any
    other shape - the caller still records the raw
    frame, so a bark form this does not pin stays
    visible instead of vanishing. Whether a player
    (22, 0) send draws this broadcast naming the
    sender is the Leg B live witness; until then the
    send form stays BUILDER-VERIFY. Non-bytes input
    returns None like the other receive parsers instead
    of escaping as TypeError (#337); bytearray and
    byte-format memoryview parse like bytes."""
    try:
        body = _bytes_field("bark body", body)
    except ValueError:
        return None
    if len(body) not in (7, 8):
        return None
    (wire,) = struct.unpack_from("<I", body, 0)
    (voice_id,) = struct.unpack_from("<H", body, 4)
    if not wire & 0x80000000 or wire == 0x80000000:
        return None
    # A structurally bark-shaped frame with an out-of-table
    # voice id is flagged, not conflated with garbage in
    # the same None (#315): a future bark variant must stay
    # visible as itself. tail_byte is validated only
    # against the captured 0x61/0x63 values.
    bark = {"speaker_id": wire & 0x7FFFFFFF,
            "wire_oid": wire,
            "voice_id": voice_id,
            "out_of_table": voice_id > QUICKCHAT_MAX_ID,
            "tail_byte": body[6],
            "tail_byte_validated": body[6] in (0x61, 0x63)}
    if len(body) == 8:
        bark["trailing_byte"] = body[7]
    return bark


# ---------------------------------------------------------------- party

# Party actions ride major 14. The client builds them all in
# CNWCMessage::SendPlayerToServerParty_Action(oid, action):
# CreateWriteMessage, one WriteOBJECTIDClient (a plain u32),
# and a jump table on the action argument selecting the wire
# minor. The server dispatches in CNWSMessage::
# HandlePlayerToServerParty on the minor (its own jump table,
# minors 0-0x0d; unlisted minors fall through and do nothing).
# Both tables were read out of the binaries on 2026-12-02;
# the semantics below are the server handler's:
#
#   minor 2   party-list request: the handler reads no body
#             and answers with SendServerToPlayerParty_List
#             (client action 8)
#   minor 9   invite: if neither side already carries a
#             party id, the inviter's faction InviteMember()s
#             the target (client action 4)
#   minor 10  ignore the inviter: ReplyToInvitation reply 2
#             (the inviter lands on your ignored list)
#   minor 11  accept: ReplyToInvitation reply 0 (the
#             inviter's faction AddMember()s you)
#   minor 12  decline: ReplyToInvitation reply 1. The oid
#             may be the sentinel 0x7f000000, in which case
#             the server substitutes the stored inviter
#   minor 7   remove attempt (CNWSFaction::AttemptRemove)
#   minor 8   transfer leadership (TransferLeadership)
#   minor 13  remove associate (not a party verb proper)
#
# The ReplyToInvitation mode labels were pinned down live
# on 2026-12-02 by the feedback strings each reply draws:
# minor 10 leaves the inviter on the accepter's ignored
# list (a re-invite is then refused with the "ignoring"
# feedback), minor 12 draws the rejection feedback pair,
# and only minor 11 forms the party (party chat crosses
# both ways; a re-invite then draws feedback 202, "already
# in a party"). An earlier reading of the handler had
# replies 0/1 labelled decline/accept; the wire disagrees.
#
# The oid is the OTHER character's game object id: the
# invitee for an invite, the inviter for accept / decline /
# ignore. The wire form is the length-fielded build_message
# form with ONE trailing zero byte inside the counted body
# - see build_party_action for why both parts are required.

PARTY_MINOR_LIST = 2
PARTY_MINOR_REMOVE = 7
PARTY_MINOR_TRANSFER = 8
PARTY_MINOR_INVITE = 9
PARTY_MINOR_IGNORE = 10
PARTY_MINOR_DECLINE = 12
PARTY_MINOR_ACCEPT = 11

# Named party verbs only through the generic builder (#315):
# list/remove/transfer/invite/accept have named builders;
# ignore (10), decline (12) and remove-associate (13) do not,
# so a generic call naming them is refused rather than firing
# a verb no named path owns.
_PARTY_ACTION_MINORS = frozenset((
    PARTY_MINOR_LIST, PARTY_MINOR_REMOVE,
    PARTY_MINOR_TRANSFER, PARTY_MINOR_INVITE,
    PARTY_MINOR_ACCEPT))


def build_party_action(minor: int, object_id: int) -> bytes:
    """A party action message (14, minor) carrying one
    OBJECTID (u32 LE), in the length-fielded build_message
    form with one trailing zero byte inside the counted
    body. Both parts are required, and both failure modes
    are silent - live-proven on the spike 2026-12-02:

    - Bare (no length field): CNWMessage::SetReadMessage
      reads the body's first u32 as the message length and
      drops the message with an engine-log warning
      ("m_nReadFragmentsOffset overflows read buffer")
      when length-3 >= the delivered body length. A bare
      party body's first u32 is the object id itself
      (0x7fffff..), so every bare invite/accept died at
      that gate (one warning per attempt).
    - Length field but no trailing byte: the message
      passes SetReadMessage, but the handler's reads are
      bounded by length-3 with the read cursor starting
      at 4, so the 4-byte oid read needs length-3 >= 8
      while the gate needs length-3 < body length; with
      no trailing byte both cannot hold, the oid reads
      as 0, and the handler silently does nothing. The
      trailing byte is the slack the read bounds require
      (the same off-by-one the resref reads of the
      character select absorb via their NUL padding).

    With the trailing byte the exchange verifies end to
    end: invite draws the sent/received feedback pair,
    a duplicate invite draws feedback 34 ("already
    considering an invitation"), accept (minor 11) forms
    the party, and party chat crosses both ways."""
    if minor not in _PARTY_ACTION_MINORS:
        raise ValueError(
            f"minor must be a named party verb "
            f"{sorted(_PARTY_ACTION_MINORS)}, got {minor!r}")
    if minor == PARTY_MINOR_LIST:
        # The list handler reads no body and build_party_list
        # pins oid 0; a nonzero oid here is a caller naming
        # a target the verb does not have (#337).
        if _oid_field("object_id", object_id) != 0:
            raise ValueError(
                "party-list carries oid 0, got "
                f"{object_id!r}")
        oid = 0
    else:
        oid = _target_oid_field("object_id", object_id)
        if minor == PARTY_MINOR_ACCEPT \
                and oid == 0x7F000000:
            # 0x7f000000 is the decline stored-inviter
            # sentinel (minor 12, no builder); an accept
            # naming it names neither the inviter nor a
            # form the accept handler substitutes (#337).
            raise ValueError(
                "party accept must name the inviter, not "
                "the decline sentinel 0x7f000000")
    return build_message(
        0x0E, minor,
        struct.pack("<I", oid) + b"\x00")


def build_party_invite(object_id: int) -> bytes:
    """Invite the character with this game object id to your
    party (14, 9)."""
    return build_party_action(PARTY_MINOR_INVITE, object_id)


def build_party_transfer(object_id: int) -> bytes:
    return build_party_action(PARTY_MINOR_TRANSFER, object_id)


def build_party_accept(object_id: int) -> bytes:
    """Accept a party invitation from the character with this
    game object id (14, 11; 12 is decline)."""
    return build_party_action(PARTY_MINOR_ACCEPT, object_id)


def build_party_list() -> bytes:
    """Party-list request (14, 2). The server handler reads
    no body and answers with SendServerToPlayerParty_List;
    the oid field carries 0 (the client sender always writes
    one OBJECTID, and the length/trailing-byte form is the
    live-pinned party shape)."""
    return build_party_action(PARTY_MINOR_LIST, 0)


def build_party_remove(object_id: int) -> bytes:
    """Remove attempt (14, 7): CNWSFaction::AttemptRemove on
    the named character. Own oid = leave, another member's
    oid = kick (leader-side rules are the server's). Desk-
    pinned from the handler table; not yet live-fired."""
    return build_party_action(PARTY_MINOR_REMOVE, object_id)


def build_death_respawn() -> bytes:
    """DeathRespawn (0x25, 0x01), empty body plus the
    trailing zero byte inside the counted length. Its own
    major, not the Input family. Live-proven 2026-12-10
    (taptest3: dm_kill on the dais, frame from the dead
    seat, location row to TheGatesofHades in <10 s,
    reconnect alive); frame pinned 7025010700000000."""
    return build_message(0x25, 0x01, b"\x00")


# ------------------------------------------------------- chat receive

# Server -> client chat (major 9), client handler
# HandleServerToPlayerChat. The receive minors mirror the
# channels but are NOT the send minors: 0x0e is a DM-channel
# send and a silent-shout receive (COMMANDS.md SS6).
CHAT_CHANNELS = {
    0x01: "talk",
    0x02: "shout",
    0x03: "whisper",
    0x04: "tell",
    0x05: "server tell",
    0x06: "party",
    0x0E: "silent shout",
    0x11: "DM talk",
    0x13: "DM whisper",
    0x1E: "DM silent shout",
}

# Payload shapes from the server senders (COMMANDS.md SS6):
# short form (talk, whisper) is speaker + text; the full form
# (shout, tell, party, DM channels) adds the speaker position,
# two name LocStrings and a trailing string; server tell is a
# bare CExoString with no speaker.
#
# "Short form" here is the RECEIVE shape only. The send-side
# short form (no length field, no trailing byte) was refuted
# live 2026-12-02: the server silently drops it in both
# directions, and only the full length-fielded form with a
# trailing zero byte is heard (see build_player_chat). Talk
# therefore arrives speaker + text inside the length-fielded
# message framing, optionally followed by that same trailing
# zero byte; the parser accepts the byte and flags any other
# trailing bytes instead of guessing at them.
_CHAT_SHORT_FORM = frozenset((0x01, 0x03))
_CHAT_FULL_FORM = frozenset(
    (0x02, 0x04, 0x06, 0x0E, 0x11, 0x13, 0x1E))


def _decode_lossy(raw: bytes):
    """Decode wire text, reporting loss (#315): invalid
    UTF-8 / legacy-codepage bytes used to become U+FFFD
    silently, so two different speakers/texts could compare
    identical and a witness string match could pass on
    mangled text. Returns (text, lossy)."""
    try:
        return raw.decode("utf-8"), False
    except UnicodeDecodeError:
        return raw.decode("utf-8", errors="replace"), True


def _read_exo_string(body: bytes, pos: int):
    """Read one CExoString (u32 LE length + bytes) at pos.
    Returns (text, new_pos, decode_lossy); raises ValueError
    when the field does not fit."""
    if pos + 4 > len(body):
        raise ValueError("short string header")
    (n,) = struct.unpack_from("<I", body, pos)
    if n > 16384 or pos + 4 + n > len(body):
        raise ValueError("string overruns message")
    text, lossy = _decode_lossy(body[pos + 4:pos + 4 + n])
    return text, pos + 4 + n, lossy


def _read_loc_string(body: bytes, pos: int):
    """Read one CExoLocString in its serialized form: u32
    total size of everything after that field, u32 string
    ref, u32 substring count, then per substring a u32
    language id, a u32 length and the bytes. Returns (text,
    new_pos, decode_lossy, empty): text is the language-0
    substring when present (#315 - the first substring used
    to win regardless of language), the sole substring when
    there is exactly one, and "" with empty True for
    count=0 (distinguishable from a missing name). A
    multi-language string with no language-0 substring is
    ambiguous and raises ValueError, as does any structure
    that does not validate exactly. Second pass (#337):
    duplicate language-0 substrings raise instead of
    first-wins, and a count=0 string whose ref is a real
    string-table ref (not 0 / 0xFFFFFFFF, the no-ref forms)
    returns ref_unresolved True instead of posing as a
    genuinely empty name. Returns (text, new_pos,
    decode_lossy, empty, ref_unresolved)."""
    if pos + 4 > len(body):
        raise ValueError("short loc string header")
    (total,) = struct.unpack_from("<I", body, pos)
    end = pos + 4 + total
    if total < 8 or end > len(body):
        raise ValueError("loc string size does not fit")
    p = pos + 4
    ref, count = struct.unpack_from("<II", body, p)
    p += 8
    if count > 16:
        raise ValueError("loc string substring count")
    subs = []
    for _ in range(count):
        if p + 8 > end:
            raise ValueError("loc substring header overruns")
        lang, n = struct.unpack_from("<II", body, p)
        p += 8
        if p + n > end:
            raise ValueError("loc substring overruns")
        subs.append((lang, body[p:p + n]))
        p += n
    if p != end:
        raise ValueError("loc string has trailing bytes")
    if not subs:
        if ref not in (0, 0xFFFFFFFF):
            return "", end, False, False, True
        return "", end, False, True, False
    lang0 = [raw for lang, raw in subs if lang == 0]
    if len(lang0) > 1:
        raise ValueError(
            "loc string has duplicate language-0 substrings")
    if lang0:
        chosen = lang0[0]
    elif len(subs) > 1:
        raise ValueError(
            "loc string has no language-0 substring")
    else:
        chosen = subs[0][1]
    text, lossy = _decode_lossy(chosen)
    return text, end, lossy, False, False


# Live-observed full-form tail trailing bytes: 0xd1 in the
# 2026-12-03 captures, 0xd0 on a seat's own shout echo
# (test_chat_captured). Anything else is reported
# unvalidated rather than tail_ok (#315).
_CHAT_TAIL_BYTES = frozenset((0xD0, 0xD1))

# Speaker positions are area coordinates: the largest area
# is 32x32 tiles of 10 m, so a coordinate past this bound
# is not a position a speaker stood at (#337). Generous
# margin; past it the tail reports position_out_of_range
# and tail_ok False instead of validating the number.
_CHAT_POSITION_BOUND = 10000.0


def _parse_chat_tail(body: bytes, pos: int):
    """The full-form chat tail after speaker + text.

    Live-observed form (spike, 2026-12-03, three captures
    from two speakers, one cross-checked against the
    server's own location record to the centimetre):
    Vector speaker position, then the speaker's two name
    forms as plain CExoStrings (first, last), then ONE
    trailing byte (0xd1 in every capture, 0xd0 on a seat's
    own shout echo; role unknown). The Dec 1 decompile
    reading (BOOL, LocString, LocString, BOOL, CExoString -
    COMMANDS.md SS6) is kept as a fallback: accept the BOOL
    width (1 or 4) under which both LocStrings validate and
    the trailing string ends exactly at the message end,
    with the BOOL contents themselves validated 0/1.
    Non-finite position floats validate in neither form.
    Returns a dict, or None when no form validates. A
    live-form tail whose trailing byte is not an observed
    value still returns its names/position with tail_ok
    False and trailing_byte_unvalidated True: tail_ok must
    not claim more validation than was done (#315).
    Second pass (#337): a missing trailing byte is
    trailing_byte_missing with tail_ok False (a truncated
    tail is not a validated one), empty live-form names
    carry the same empty flags as the LocString form, and
    a position past _CHAT_POSITION_BOUND is
    position_out_of_range with tail_ok False in both
    forms."""
    try:
        p = pos
        x, y, z = struct.unpack_from("<fff", body, p)
        p += 12
        if not all(math.isfinite(v) for v in (x, y, z)):
            raise ValueError("non-finite speaker position")
        name, p, lossy1 = _read_exo_string(body, p)
        name2, p, lossy2 = _read_exo_string(body, p)
        if len(body) - p in (0, 1):
            tail = {"position": (x, y, z),
                    "speaker_name": name,
                    "speaker_name2": name2,
                    "trailing": body[p:].hex(),
                    "decode_lossy": lossy1 or lossy2,
                    "tail_ok": True}
            if not name:
                tail["speaker_name_empty"] = True
            if not name2:
                tail["speaker_name2_empty"] = True
            if any(abs(v) > _CHAT_POSITION_BOUND
                   for v in (x, y, z)):
                tail["tail_ok"] = False
                tail["position_out_of_range"] = True
            if len(body) - p == 0:
                tail["tail_ok"] = False
                tail["trailing_byte_missing"] = True
            elif body[p] not in _CHAT_TAIL_BYTES:
                tail["tail_ok"] = False
                tail["trailing_byte_unvalidated"] = True
            return tail
    except (ValueError, struct.error, IndexError):
        pass
    for boolw in (1, 4):
        try:
            p = pos
            x, y, z = struct.unpack_from("<fff", body, p)
            if not all(math.isfinite(v) for v in (x, y, z)):
                continue
            p += 12
            if boolw == 1:
                if body[p] not in (0, 1):
                    continue
            elif struct.unpack_from("<I", body, p)[0] \
                    not in (0, 1):
                continue
            p += boolw
            name, p, lossy1, empty1, ref1 = \
                _read_loc_string(body, p)
            name2, p, lossy2, empty2, ref2 = \
                _read_loc_string(body, p)
            if boolw == 1:
                if body[p] not in (0, 1):
                    continue
            elif struct.unpack_from("<I", body, p)[0] \
                    not in (0, 1):
                continue
            p += boolw
            trailing, p, lossy3 = _read_exo_string(body, p)
            if p != len(body):
                continue
            tail = {"position": (x, y, z),
                    "speaker_name": name,
                    "speaker_name2": name2,
                    "trailing": trailing,
                    "decode_lossy": lossy1 or lossy2 or lossy3,
                    "tail_ok": True}
            if empty1:
                tail["speaker_name_empty"] = True
            if empty2:
                tail["speaker_name2_empty"] = True
            if ref1:
                tail["speaker_name_ref_unresolved"] = True
                tail["tail_ok"] = False
            if ref2:
                tail["speaker_name2_ref_unresolved"] = True
                tail["tail_ok"] = False
            if any(abs(v) > _CHAT_POSITION_BOUND
                   for v in (x, y, z)):
                tail["tail_ok"] = False
                tail["position_out_of_range"] = True
            return tail
        except (ValueError, struct.error, IndexError):
            continue
    return None


def parse_chat_message(payload: bytes):
    """Parse one server -> client chat message (P 09 minor),
    given with its 7-byte message header like the other
    server-message parsers. The header u32 length field must
    match the payload size exactly (length == len - 1, the
    build_message convention the live captures carry): a
    truncated or over-long payload is not a complete message
    and returns None (#315). Returns a dict with channel,
    minor, speaker_id normalized like the bark parser (wire
    high bit stripped, raw form kept as wire_oid; both None
    for a server tell), text, decode_lossy (any text/name
    bytes that did not decode as UTF-8), and - on the full
    form, when the tail validates - position, speaker_name /
    speaker_name2 and trailing. A full-form message whose
    tail does not validate still returns its core fields
    with tail_ok False: the text is the witness that
    matters. Short-form (talk/whisper) and server-tell
    entries carry tail_ok True when the text ends the
    message or is followed by the single trailing zero byte,
    False on any other trailing bytes. Returns None for
    non-chat messages, unknown minors and bodies whose core
    fields do not parse. Second pass (#337): non-bytes
    input returns None instead of escaping as
    TypeError/AttributeError (bytearray and byte-format
    memoryview parse like bytes, matching the bark parser
    and the #328 family), and speaker identity carries
    speaker_id_validated: True only when the wire oid
    passes the bark gate (high bit set, not the bare
    0x80000000). Sentinel wire oids (0, 0x80000000,
    OBJECT_INVALID) mint no speaker_id at all; a nonzero
    oid without the high bit keeps its id flagged
    unvalidated, and the text witness survives either
    way."""
    try:
        payload = _bytes_field("chat payload", payload)
    except ValueError:
        return None
    if len(payload) < 7 or payload[0] != 0x50 \
            or payload[1] != 0x09:
        return None
    minor = payload[2]
    channel = CHAT_CHANNELS.get(minor)
    if channel is None:
        return None
    (length,) = struct.unpack_from("<I", payload, 3)
    if length != len(payload) - 1:
        return None
    body = payload[7:]
    try:
        if minor == 0x05:
            text, pos, lossy = _read_exo_string(body, 0)
            return {"channel": channel, "minor": minor,
                    "speaker_id": None, "wire_oid": None,
                    "speaker_id_validated": False,
                    "speaker_name": None,
                    "text": text, "decode_lossy": lossy,
                    "tail_ok": body[pos:] in (b"", b"\x00")}
        (wire_oid,) = struct.unpack_from("<I", body, 0)
        text, pos, lossy = _read_exo_string(body, 4)
    except (ValueError, struct.error, IndexError):
        return None
    if wire_oid in (0, 0x80000000, 0xFFFFFFFF):
        speaker_id = None
        validated = False
    else:
        speaker_id = wire_oid & 0x7FFFFFFF
        validated = bool(wire_oid & 0x80000000)
    entry = {"channel": channel, "minor": minor,
             "speaker_id": speaker_id,
             "speaker_id_validated": validated,
             "wire_oid": wire_oid,
             "speaker_name": None,
             "text": text, "decode_lossy": lossy}
    if minor in _CHAT_FULL_FORM:
        tail = _parse_chat_tail(body, pos)
        if tail is None:
            entry["tail_ok"] = False
        else:
            entry.update(tail)
            entry["decode_lossy"] = \
                lossy or tail.get("decode_lossy", False)
    elif minor in _CHAT_SHORT_FORM:
        # Talk/whisper receive shape is speaker + text, with
        # the trailing zero byte the live-verified send form
        # carries (2026-12-02) accepted after the text. Any
        # other trailing bytes are flagged, not guessed at:
        # the text is still the witness that matters.
        rest = body[pos:]
        entry["tail_ok"] = rest in (b"", b"\x00")
    return entry


_RESREF_CHARS = frozenset(
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")


def _build_resref_field(name, resref) -> bytes:
    """Validate a CResRef and return its fixed 16-byte field
    (#319). Both character-entry builders share this: a
    resref longer than 16 chars used to truncate silently in
    build_login_load_character (selecting a different
    character than the session recorded), and empty, space,
    control or non-ASCII resrefs shipped verbatim. A resref
    is 1..16 chars of [A-Za-z0-9_]; anything else refuses
    before any send."""
    if not isinstance(resref, str) \
            or not 1 <= len(resref) <= 16 \
            or any(c not in _RESREF_CHARS for c in resref):
        raise ValueError(
            f"{name} must be a resref of 1..16 chars "
            f"[A-Za-z0-9_], got {resref!r}")
    return resref.encode().ljust(16, b"\x00")


def _parse_entry_resref(field):
    """Decode a fixed 16-byte CResRef field strictly (#319):
    a non-empty [A-Za-z0-9_] resref, then all-NUL padding.
    Junk after the first NUL used to be ignored, collapsing
    distinct wire fields to one resref, and a space-only
    field passed. Returns the resref or None."""
    if len(field) != 16:
        return None
    raw, sep, pad = field.partition(b"\x00")
    if sep and any(pad):
        return None
    if not raw or any(chr(c) not in _RESREF_CHARS for c in raw):
        return None
    return raw.decode("ascii")


def _entry_name(raw):
    """Decode a character-entry name strictly (#319): UTF-8
    (the roster parser already decoded UTF-8 while the
    vault-list parser screened ASCII-only, so one accented
    name vanished with every entry after it), no NUL/control
    or format characters, no replacement-char collapse.
    Returns the name or None."""
    try:
        name = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if any(ord(c) < 0x20 or 0x7F <= ord(c) <= 0x9F
           or c in _CHAT_FORMAT_CHARS for c in name):
        return None
    return name


def _declared_length_ok(payload) -> bool:
    """The u32 at bytes 3..6 declares everything after the
    direction byte, so a well-formed message is exactly
    declared + 1 bytes (#319). The session walker bounds
    slices today; the parsers check it themselves so direct
    callers cannot feed a mis-framed payload."""
    return len(payload) >= 7 and \
        int.from_bytes(payload[3:7], "little") == len(payload) - 1


def build_character_select(flag: int, resref: str) -> bytes:
    """Character select / list-update message (11, 3), the
    product of CNWCMessage::
    SendPlayerToServer_RequestCharacterListUpdate: a WriteBYTE
    flag taken from the selected list entry, then the
    character resref as a fixed 16-byte field (PLAYER.md).
    Flag and resref validate through _byte_field /
    _resref_field (#315, #319): no silent truncation, no
    bool flag, no empty/control/non-ASCII resref."""
    body = bytes([_byte_field("flag", flag)]) + \
        _build_resref_field("resref", resref)
    return build_message(0x11, 0x03, body)


def build_login_ifo() -> bytes:
    """Enter-world request (2, 15) with an empty body:
    CNWCMessage::SendPlayerToServerLogin_LoginIFOCharacter -
    log in with the character the server has staged (the IFO)
    for this session (PLAYER.md). This is the length-fielded
    form the player session sends; the DM session sends the
    bare 3-byte DM_LOGIN_IFO instead (session.py note, #319
    minor: the two forms are pinned distinct in tests)."""
    return build_message(0x02, 0x0F, b"")


def build_login_load_character(resref: str) -> bytes:
    """Direct server-vault character load (2, 17): the server
    registers SERVERVAULT:<public-id> for the connection and
    loads the named .bic itself - the DM entry path that
    works (INWORLD.md). The CResRef is a typed field, and in
    this message stream the value precedes its type tag: the
    body is the fixed 16-byte resref field followed by the
    0x0d tag byte. Tag-first arrives with the tag baked into
    the resref first byte, and the load fails inside the
    server resource manager. The resref validates through
    _build_resref_field (#319): overlong resrefs refuse instead of
    truncating to a different character."""
    body = _build_resref_field("resref", resref) + b"\x0d"
    return build_message(0x02, 0x11, body)


def parse_character_list(payload: bytes):
    """Parse a server character-list message (P 11 02) into
    (name, resref) pairs, or None when the message is
    malformed (#319). Entry layout (ground-truthed against
    live captures, 2026-12-02): u16 count, then per entry a
    CExoString FIRST name, a CExoString LAST name, the 16-byte
    CResRef field, and a 25-byte tail (portrait marker
    0x11 0xff 0xff, the 16-byte portrait resref, and 6
    trailing bytes), then the one fragment byte both live
    captures carry.

    Malformed returns None, never a partial list: the old
    parser broke out of the loop on a bad entry and returned
    the survivors as if complete, so select ran on a
    silently shortened vault list, and malformed was
    indistinguishable from a well-formed empty list ([])
    that the DM path treats as empty-by-construction. The
    tail (presence, marker, portrait resref) validates
    before the entry is appended, names decode strict
    UTF-8, resref fields screen strictly, duplicate resrefs
    refuse, and direction byte, declared length and
    trailing bytes past the fragment byte all check.

    The previous layout note claimed "name, four zero bytes,
    resref" - the four zero bytes were the EMPTY last name
    length field, so the parse silently returned [] for any
    character with a last name, which stalled player entry
    (no list entry -> no select -> no load) for exactly the
    characters that have one. Regression captures for both
    shapes live in tests/test_character_list.py."""
    if not isinstance(payload, (bytes, bytearray)) \
            or len(payload) < 9 or payload[0] != 0x50 \
            or payload[1] != 0x11 or payload[2] != 0x02 \
            or not _declared_length_ok(payload):
        return None
    body = bytes(payload[7:])
    count = int.from_bytes(body[0:2], "little")
    pos = 2  # u16 count

    def exo(pos):
        if pos + 4 > len(body):
            return None, pos
        nlen = int.from_bytes(body[pos:pos + 4], "little")
        if nlen > 64 or pos + 4 + nlen > len(body):
            return None, pos
        name = _entry_name(body[pos + 4:pos + 4 + nlen])
        if name is None:
            return None, pos
        return name, pos + 4 + nlen

    out = []
    seen = set()
    for _ in range(count):
        first, pos = exo(pos)
        if not first or not first.strip():
            return None
        last, pos = exo(pos)
        if last is None:
            return None
        if pos + 16 + 25 > len(body):
            return None
        resref = _parse_entry_resref(body[pos:pos + 16])
        tail = body[pos + 16:pos + 16 + 25]
        if resref is None or tail[:3] != b"\x11\xff\xff" \
                or _parse_entry_resref(tail[3:19]) is None:
            return None
        if resref.lower() in seen:
            return None
        seen.add(resref.lower())
        pos += 16 + 25
        out.append(((first + " " + last).strip(), resref))
    # At most the one fragment byte may trail the entries.
    if len(body) - pos > 1:
        return None
    return out


# ---------------------------------------------------------------- roster

PLAY_MODULE_LIST_REQUEST = b"p\x31\x01"
"""PlayModule character-list request (31, 01): the bare
schema-less 3-byte form, like DM_LOGIN_IFO. Probed live on the
test server (2026-12-02): the bare form is answered with a
single (31, 03) - in every probe, the most recently joined
in-world character's, the requester's own included when it
joined last - while a length-fielded form and a body
carrying the object-list fields of the client decompile
(COMMANDS.md SS1) were both silently dropped. The full
roster reaches a session as join pushes, not pulls: the
joining session is sent the existing characters, existing
sessions are sent the new arrival. The server handler is
PlayModuleCharacterList_Start (INWORLD.md), not the
object-list request the client binary's sender table also
labels (31, 0x01) - the two sources disagree, and the wire
decided."""


def parse_play_module_character(payload: bytes):
    """Parse one PlayModule character-list message (P 31 03),
    SendServerToPlayerPlayModuleCharacterListResponse. One
    message describes ONE in-world character:

        u32 LE      game object id (the server assigns PC
                    object ids downward from 0x7fffffff)
        CExoString  first name (u32 length + bytes)
        CExoString  last name
        u16         0xffff in every sample (opaque)
        CResRef     portrait, fixed 16-byte field
        4-byte tail 01 <class id> 01 d1 in every sample; the
                    second byte matches the first class in the
                    character .bic (ground-truthed against
                    the repo fixtures), the rest is opaque.

    There is no area or position field - this message cannot
    witness where a character is, only that it is in-world.
    Returns a dict, or None when the message does not parse.

    Every documented constant validates (#319): the opaque
    u16, the three fixed tail bytes, a PC-range object id
    (1..0x7fffffff, never 0 or the high-bit creature form),
    a non-empty strict-UTF-8 name (no replacement-char
    collapse of distinct wire names), a strict portrait
    resref field, the direction byte, the declared length,
    and no trailing bytes. The roster keys joins by object
    id, so identity-shaped garbage must not mint a phantom
    in-world character in the witness surface."""
    if not isinstance(payload, (bytes, bytearray)) \
            or len(payload) < 7 or payload[0] != 0x50 \
            or payload[1] != 0x31 or payload[2] != 0x03 \
            or not _declared_length_ok(payload):
        return None
    body = bytes(payload[7:])
    pos = 0

    def take(n):
        nonlocal pos
        if pos + n > len(body):
            raise ValueError("short body")
        chunk = body[pos:pos + n]
        pos += n
        return chunk

    def exo_string():
        (n,) = struct.unpack("<I", take(4))
        if n > 256:
            raise ValueError("string too long")
        name = _entry_name(take(n))
        if name is None:
            raise ValueError("bad name")
        return name

    try:
        (object_id,) = struct.unpack("<I", take(4))
        first = exo_string()
        last = exo_string()
        opaque = take(2)
        portrait = _parse_entry_resref(take(16))
        tail = take(4)
    except (ValueError, struct.error):
        return None
    if not 1 <= object_id <= 0x7FFFFFFF \
            or not first.strip() \
            or opaque != b"\xff\xff" \
            or portrait is None \
            or tail[0] != 0x01 or tail[2] != 0x01 \
            or tail[3] != 0xD1 \
            or pos != len(body):
        return None
    name = (first + " " + last).strip()
    return {
        "object_id": object_id,
        "first_name": first,
        "last_name": last,
        "name": name,
        "portrait": portrait,
        "class_id": tail[1],
    }


# ------------------------------------------------------- object stream

# Server -> client game-object updates (major 5, minor 1),
# CNWSMessage::SendServerToPlayerGameObjUpdate. The gate
# that elicits the stream is (3, 2) ModuleLoaded after the
# character load (session.MODULE_LOADED); the layout below
# was reversed 2026-12-04 from live spike captures with
# ground truth (a bridge-driven walk, witnessed by the
# module's own location record) and cross-checked against
# the server binary's writers
# (WriteGameObjUpdate_UpdateObject @0x5c7510 writes
# CHAR 0x55; WriteGameObjUpdate_PlayerUpdate @0x5ab360
# writes CHAR 0x49).
#
# A (5, 1) body is a sequence of typed records plus ONE
# trailing bit-region byte (the BOOL field bits, as in
# the chat builders):
#
#   - an optional leading section of (OBJECTID, WORD)
#     pairs with WORD 0x8000 - the area-object sync sent
#     to an area's occupants when a creature loads in:
#     the area objects' ids, no positions;
#   - UpdateObject records (CHAR 0x55): BYTE 0x05,
#     OBJECTID (creatures carry the roster id with the
#     high bit set, as in the chat tails), a DWORD field
#     mask, then field groups per the mask:
#       mask & 0x07: the position group - x and y as
#         u16 words (WriteFLOAT at 16 bits: the value
#         quantized in centimetre steps over the area
#         range; cm-accurate against the location
#         record in every capture), 3 opaque bytes and
#         a float32 (1.0 in every sample - the sender's
#         visual-transform scale write);
#       a movement-target group, present while the
#         creature has a path target: a DWORD (nonzero
#         when a target follows), a BYTE, and the target
#         x/y in the same u16 form - the pathfinding
#         destination, NOT the raw commanded point (a
#         bridge move to (50.0, 37.44) carried target
#         (50.90, 37.39), where the creature stopped);
#         the cleared form is the zero DWORD + BYTE;
#       mask & 0x40: a 6-byte group (ff ff .. .. .. ..)
#         on movement records, not decoded; on a
#         record with no position group (mask 0x42
#         action state) a 12-byte group carrying the
#         action target oid - decoded, pinned shape
#         only (#21, see parse_object_update).
#   - PlayerUpdate records (CHAR 0x49): OBJECTID, then a
#     variable body (spell-panel and action data - one
#     sample carries the queued move action's destination
#     as full floats). Only the subject oid is decoded;
#     the record is treated as the message's last.
#
# Anything not understood stops the walk: the records
# decoded so far stand, the rest is reported as an
# unparsed_tail record (record_type + FULL raw hex) -
# a witness that drops its failures is worth nothing
# (same rule as the chat parser). This is the #39 spawn
# discriminator: the parser knows only 'U' (0x55) Update
# and 0x49 PlayerUpdate, so a post-entry spawn Add record
# (whatever its type byte) would stop the walk here. If
# spawns never produce an unparsed_tail, they were never
# sent (server replication gate); if they do, the tail
# hex is the Add record to decode next.


def _obj_word_pos(body, pos):
    """One quantized position pair: two u16 LE words,
    centimetres (see the family note above)."""
    x, y = struct.unpack_from("<HH", body, pos)
    return (x / 100.0, y / 100.0)


# Repository GUI records in the (5, 1) stream are
# 'G' + tag + op (desk read 2026-12-10, spike binary
# md5 0fa8c362: WriteGameObjUpdate_MajorGUIPanels_
# Inventory @0x5a7410, WriteRepositoryUpdate
# @0x5a5560, WriteStoreInventoryUpdate @0x5a5ab0).
# The tag names the repository: 'C' container, 'R'
# inventory repository, 'I' equipped slots, 'M'
# store/merchant; lowercase c/r/i is another
# creature's inventory GUI. Ops: 'A' add, 'D' delete,
# 'U' update, 'M' move, 'P' panel/page. The store
# capture that pinned the add layout was tag 'M'
# (GMP panel + GMA adds); inventory/container adds
# are GRA/GCA with the same layout, which the first
# decode missed - and MajorGUIPanels writes the
# PlayerUpdate record BEFORE the inventory panels in
# the same (5, 1), so those records also ride after
# a 0x49 record the walk used to stop at. That pair
# is why chest/inventory contents never surfaced
# while the store (MinorGUIPanels, own message) did.
# Lowercase 'm' is NOT a tag (#336): the family note
# defines lowercase c/r/i only, so an undefined tag
# must not parse as a first-class record.
_REPOSITORY_TAGS = b"CRIMcri"

# Wire oids that name no object in any form (#336):
# the bare high bit (roster id 0), OBJECT_INVALID in
# wire form, and the all-ones sentinel. Creature
# roster ids near 0x7FFFFFFF are real (the mover
# 0x7FFFFFDB) and still decode.
_SENTINEL_WIRE_OIDS = (0x80000000, 0xFF000000,
                       0xFFFFFFFF)


def _sane_wire_oid(wire) -> bool:
    return bool(wire & 0x80000000) \
        and wire not in _SENTINEL_WIRE_OIDS


def _repository_name(rec, start):
    """First printable ASCII run >= 4 chars in rec at
    or after start (the custom item name, when the
    add record carries one inline), else None."""
    run_start = None
    for j in range(start, len(rec) + 1):
        b = rec[j] if j < len(rec) else 0
        if 0x20 <= b < 0x7F:
            if run_start is None:
                run_start = j
        else:
            if run_start is not None \
                    and j - run_start >= 4:
                return rec[run_start:j].decode("ascii")
            run_start = None
    return None


def parse_repository_items(raw: bytes):
    """Decode (5, 1) repository GUI records ('G' + tag
    + op, see _REPOSITORY_TAGS above) anywhere in raw:
    a tail may bundle several records, and inventory
    records ride after the PlayerUpdate record in the
    same message. Layouts, pinned against the live
    2026-12-10 store capture (1366 bytes, Fixture
    Store; buy of helm oid 8512 witnessed in server
    text) and the spike binary's writers:

        G<tag>A add (tag C/R/M): +3 grid x, +4 grid y,
          +5 item oid u32 LE (high bit set; roster form
          clears it), +9 base-item type, custom name
          inline later when present, then appearance /
          property data (undecoded).
        GIA/GiA slot add: +3 slot mask u32 (1 << slot),
          +7 item oid, appearance/properties after.
        G<tag>D delete: +3 item oid (slot form GID:
          +3 slot mask u32, no oid).
        G<tag>U update: +3 item oid, two DWORDs.
        G<tag>M move: +3 grid x, +4 grid y, +5 oid.
        G<tag>P panel/page: skipped (no item oid).

    Returns a list of {"tag", "op", "object_id",
    "wire_oid", "grid", "base_item", "slot_mask",
    "name"} for the A/D/U/M records found, or None
    when raw carries none. Records are located by
    signature, not a pinned length walk (add records
    are variable-length), so a 'G<tag><op>' byte run
    inside appearance data could false-positive; the
    guards are the oid sanity checks (high bit set,
    roster form nonzero and below the PC oid range)
    and, for adds/moves, grid bytes <= 32. The store
    capture's 20 records all pass them.

    Hardening (#336): every item carries
    signature_scan True (found by signature, not a
    length walk - an unbound candidate, not a walked
    record) and name_heuristic True when a name was
    mined from printable bytes; slot masks must be
    single-bit (the layout is 1 << slot); duplicate
    oids and add+delete conflicts in one decode are
    flagged on the items instead of passing silent;
    a truncated final record surfaces as a marker
    item (truncated True, object_id None) so the
    remainder does not pose as complete; non-bytes
    input returns None like the chat parser."""
    try:
        raw = _bytes_field("repository raw", raw)
    except ValueError:
        return None
    starts = []
    for i in range(len(raw) - 2):
        if raw[i] == 0x47 \
                and raw[i + 1] in _REPOSITORY_TAGS \
                and raw[i + 2] in b"ADUM":
            starts.append(i)
    items = []
    for n, start in enumerate(starts):
        stop = starts[n + 1] if n + 1 < len(starts) \
            else len(raw)
        rec = raw[start:stop]
        tag = chr(rec[1])
        op = chr(rec[2])
        item = {"tag": tag, "op": op, "object_id": None,
                "wire_oid": None, "grid": None,
                "base_item": None, "slot_mask": None,
                "name": None, "signature_scan": True}
        # Minimum pinned layout per op/tag; a final
        # record shorter than its layout is truncated,
        # marked rather than silently dropped (#336).
        if tag in "Ii":
            min_len = 11 if op == "A" else 7
        elif op in "DU":
            min_len = 7
        elif op == "M":
            min_len = 9
        else:
            min_len = 10
        if len(rec) < min_len:
            if n == len(starts) - 1:
                item["truncated"] = True
                items.append(item)
            continue
        if tag in "Ii":
            # Equipped-slot records carry a slot mask
            # where repository records carry grid+oid.
            (mask,) = struct.unpack_from("<I", rec, 3)
            if not mask or mask & ~0x3FFFF \
                    or mask & (mask - 1):
                continue
            item["slot_mask"] = mask
            if op == "D":
                items.append(item)
                continue
            if op != "A" or len(rec) < 11:
                continue
            (wire_oid,) = struct.unpack_from("<I", rec, 7)
            if not wire_oid & 0x80000000 \
                    or not 0 < wire_oid & 0x7FFFFFFF \
                    < 0x7F000000:
                continue
            item["object_id"] = wire_oid & 0x7FFFFFFF
            item["wire_oid"] = wire_oid
            item["name"] = _repository_name(rec, 11)
            if item["name"] is not None:
                item["name_heuristic"] = True
            items.append(item)
            continue
        if op == "A":
            if len(rec) < 10 or rec[3] > 32 \
                    or rec[4] > 32:
                continue
            (wire_oid,) = struct.unpack_from("<I", rec, 5)
            if not wire_oid & 0x80000000 \
                    or not 0 < wire_oid & 0x7FFFFFFF \
                    < 0x7F000000:
                continue
            item.update({
                "object_id": wire_oid & 0x7FFFFFFF,
                "wire_oid": wire_oid,
                "grid": [rec[3], rec[4]],
                "base_item": rec[9],
                "name": _repository_name(rec, 10)})
            if item["name"] is not None:
                item["name_heuristic"] = True
            items.append(item)
        elif op == "M":
            if len(rec) < 9 or rec[3] > 32 \
                    or rec[4] > 32:
                continue
            (wire_oid,) = struct.unpack_from("<I", rec, 5)
            if not wire_oid & 0x80000000 \
                    or not 0 < wire_oid & 0x7FFFFFFF \
                    < 0x7F000000:
                continue
            item.update({
                "object_id": wire_oid & 0x7FFFFFFF,
                "wire_oid": wire_oid,
                "grid": [rec[3], rec[4]]})
            items.append(item)
        else:  # D delete / U update: oid at +3
            if len(rec) < 7:
                continue
            (wire_oid,) = struct.unpack_from("<I", rec, 3)
            if not wire_oid & 0x80000000 \
                    or not 0 < wire_oid & 0x7FFFFFFF \
                    < 0x7F000000:
                continue
            item["object_id"] = wire_oid & 0x7FFFFFFF
            item["wire_oid"] = wire_oid
            items.append(item)
    # Duplicate / conflicting oids in one decode flag
    # every item involved (#336): applying them in
    # order would otherwise mint a state the wire may
    # not support, with no marker.
    by_oid = {}
    for it in items:
        if it["object_id"] is not None:
            by_oid.setdefault(it["object_id"],
                              []).append(it)
    for group in by_oid.values():
        if len(group) < 2:
            continue
        ops = {it["op"] for it in group}
        for it in group:
            it["duplicate_oid"] = True
            if "A" in ops and "D" in ops:
                it["conflicting_ops"] = True
    return items or None


def playerupdate_body_len(rest: bytes):
    """Byte length of a PlayerUpdate body, rest being
    every byte after the subject oid. Layout pinned
    2026-12-14 from the writer trace (draft PR #78,
    WriteGameObjUpdate_PlayerUpdate @0x5ab360): WORD
    group mask LE, then one body per set bit in
    dispatch order. Only the groups seen live are
    decoded; any other set bit (bar 0x1000, never
    tested by the writer, header-only) or a truncated
    body returns None - the caller keeps rest whole
    rather than guessing a split.

    0x0100 (handler 0x5abc1e): count BYTE, then per
    item a type CHAR: 0x44 -> +WORD +WORD; 0x41 ->
    +WORD w1 +WORD w2, +OBJECTID if w1 & 0xfffd,
    +3 FLOAT if w1 in {0,2,4,16,19}, +DWORD if w1
    in {4,19}; 0x53 -> +WORD +WORD +OBJECTID; any
    other type -> log only, item is the type byte.
    0x2000 (handler 0x5abea4): DWORD n1 + n1
    OBJECTIDs, DWORD n2 + n2 OBJECTIDs (3 WriteBOOL
    per second-list entry go to the bit buffer, not
    the byte stream). Corpus 18B rest = counts 1,1.
    Dispatch order puts 0x0100 before 0x2000.

    Entry masks 0x2b00 / 0x2a00 (#90, live capture
    2026-12-15, exact to the byte, both forms):
    0x0200 automap (handler 0x5ac89e) in its
    BOOL(0,1) form is BYTE n + n bytes (n = 8 in an
    8x8-tile area), dispatched BEFORE 0x0100;
    0x0800 ability scores (handler 0x5ac0ed) in its
    WriteBOOL(1) form is 12 BYTEs, dispatched AFTER
    0x2000. The other automap/ability forms are
    selected by BOOLs in the bit region, which this
    function does not see, so a body using them must
    not split on a guessed length: when either bit
    is set, the split is accepted only if every
    group parses in bounds AND the bundled remainder
    is empty or starts with a known record byte
    (Add 0x41, Delete 0x44, repository 0x47,
    PlayerUpdate 0x49, UpdateObject 0x55). Anything
    else returns None and rest stays whole.

    Hardening (#336): the known-remainder check now
    applies to EVERY mask (a zero mask or 0x0100 /
    0x2000 alone used to accept any remainder, so a
    mis-split body still reported a pinned length),
    an unknown 0x0100 item type returns None instead
    of being eaten as a log-only item (0x41 is both
    an item type and the Add head), and non-bytes
    input returns None."""
    try:
        rest = _bytes_field("playerupdate rest", rest)
    except ValueError:
        return None
    if len(rest) < 2:
        return None
    (mask,) = struct.unpack_from("<H", rest, 0)
    if mask & ~0x3B00:
        return None
    pos = 2
    if mask & 0x0200:
        if pos >= len(rest):
            return None
        n = rest[pos]
        if not 1 <= n <= 32:
            return None
        pos += 1 + n
        if pos > len(rest):
            return None
    if mask & 0x0100:
        if pos >= len(rest):
            return None
        count = rest[pos]
        pos += 1
        for _ in range(count):
            if pos >= len(rest):
                return None
            itype = rest[pos]
            pos += 1
            if itype == 0x44:
                pos += 4
            elif itype == 0x41:
                if pos + 4 > len(rest):
                    return None
                (w1,) = struct.unpack_from("<H", rest, pos)
                pos += 4
                if w1 & 0xFFFD:
                    pos += 4
                if w1 in (0, 2, 4, 16, 19):
                    pos += 12
                if w1 in (4, 19):
                    pos += 4
            elif itype == 0x53:
                pos += 8
            else:
                # Unknown type: the writer logs it, but
                # for a split pin it means the bytes may
                # be bundled records, not group items
                # (#336). No guessed length.
                return None
            if pos > len(rest):
                return None
    if mask & 0x2000:
        for _ in range(2):
            if pos + 4 > len(rest):
                return None
            (n,) = struct.unpack_from("<I", rest, pos)
            pos += 4 + 4 * n
            if pos > len(rest):
                return None
    if mask & 0x0800:
        pos += 12
        if pos > len(rest):
            return None
    if pos < len(rest) \
            and rest[pos] not in (0x41, 0x44, 0x47,
                                  0x49, 0x55):
        return None
    return pos


def _bundled_add_records(bundled: bytes):
    """Decode a leading Add record from the bytes
    bundled after a PlayerUpdate (#39, live witness
    2026-12-15: dm_spawn commoner003 at Hall 37,33.6
    rode Glimmer's seat as PlayerUpdate mask 0x2000
    body_len 14 + bundled 41052c7c0080... - the Add
    the pre-#77 parser dropped whole).

    Add head: [0x41][subtype][wire oid u32 LE]. For
    subtype 5 (creature) the next two f32 are the
    spawn position (37.0, 33.6 in the witness; the
    Eltharion join Add carried his exact location
    record 28.72, 117.74). The creature name rides a
    following [0x50][0x05][wire oid][0xffff][len u32]
    [name] record in the same bundled run. Only the
    leading Add is decoded - record lengths past it
    are unpinned, and bundled_hex stays whole on the
    player_update record as the fixture. Returns []
    when the bundled run does not start with a sane
    Add head.

    Hardening (#336): only subtype 5 is pinned, so
    any other subtype mints nothing (it stays whole
    in bundled_hex as the fixture); sentinel wire
    oids mint nothing; a creature Add whose position
    floats are present but non-finite or outside
    0..1000 is refused whole rather than minting
    with position None."""
    try:
        bundled = _bytes_field("bundled add", bundled)
    except ValueError:
        return []
    if len(bundled) < 6 or bundled[0] != 0x41:
        return []
    subtype = bundled[1]
    (wire,) = struct.unpack_from("<I", bundled, 2)
    if subtype != 5 or not _sane_wire_oid(wire):
        return []
    position = None
    if len(bundled) >= 14:
        x, y = struct.unpack_from("<ff", bundled, 6)
        if not (math.isfinite(x) and math.isfinite(y)
                and 0.0 <= x <= 1000.0
                and 0.0 <= y <= 1000.0):
            return []
        position = (round(x, 2), round(y, 2))
    name = None
    needle = (b"\x50\x05" + struct.pack("<I", wire)
              + b"\xff\xff")
    at = bundled.find(needle)
    # A name record behind another Add head belongs
    # to that later object, not this one (#336).
    if at > 6 and b"\x41\x05" in bundled[6:at]:
        at = -1
    if at >= 0 and at + len(needle) + 4 <= len(bundled):
        (nlen,) = struct.unpack_from(
            "<I", bundled, at + len(needle))
        start = at + len(needle) + 4
        if 0 < nlen <= 64 and start + nlen <= len(bundled):
            raw = bundled[start:start + nlen]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text and all(
                    ch.isprintable() for ch in text):
                name = text
    return [{"kind": "bundled_add",
             "object_id": wire & 0x7FFFFFFF,
             "wire_oid": wire,
             "subtype": subtype,
             "position": position,
             "name": name}]


def _bundled_delete_records(bundled: bytes):
    """Decode the leading Delete record(s) from the
    bytes bundled after a PlayerUpdate (#90 residual
    1, layout pinned 2026-12-15 from retained seat
    samples: a mask-0x2000 PlayerUpdate with bundled
    exactly 440554550080 - Delete, subtype 5, wire
    oid 0x80005554, nothing after the oid - and a
    tail sample 4405fbffffff49... where the next
    record starts at +6). Head: [0x44][subtype]
    [wire oid u32 LE], 6 bytes total, no trailing
    fields.

    Only subtype 5 (creature) is a pinned Delete
    form - both retained samples and the entry-sync
    Deletes carry it - so any other subtype is not
    a sane head here: it stops the walk and pops
    nothing, rather than letting an arbitrary
    subtype byte with a high-bit oid delete a
    perception entry. An unpinned subtype stays
    visible whole in bundled_hex as the fixture
    for pinning it later.

    The head is fixed-length, so consecutive Deletes
    walk safely: two despawns in one update tick
    bundle as two 6-byte records, and decoding only
    the first would leave every later oid lingering
    in perception - the exact #90 defect, one record
    further in. The walk stops at the first byte
    that is not a sane Delete head; whatever follows
    (an Add, say) is the caller to decode at offset
    6 * len(records), and bundled_hex stays whole on
    the player_update record as the fixture. Returns
    [] when the bundled run does not start with a
    sane Delete head. The same head also rides
    standalone in the main record walk (message
    start, before a PlayerUpdate/UpdateObject);
    parse_object_update routes those here too -
    they are Deletes, not area-object pairs (#90
    re-pin, 2026-12-16).

    Hardening (#336): sentinel wire oids pop
    nothing, duplicate deletes of one oid flag the
    repeats, and a truncated trailing Delete head
    surfaces as an unparsed_tail marker instead of
    vanishing while the run looks fully decoded."""
    try:
        bundled = _bytes_field("bundled delete", bundled)
    except ValueError:
        return []
    records = []
    seen = set()
    pos = 0
    while pos + 6 <= len(bundled) \
            and bundled[pos] == 0x44:
        subtype = bundled[pos + 1]
        (wire,) = struct.unpack_from(
            "<I", bundled, pos + 2)
        if subtype != 5 or not _sane_wire_oid(wire):
            break
        rec = {"kind": "bundled_delete",
               "object_id": wire & 0x7FFFFFFF,
               "wire_oid": wire,
               "subtype": subtype}
        if wire in seen:
            rec["duplicate_oid"] = True
        seen.add(wire)
        records.append(rec)
        pos += 6
    if records and pos < len(bundled) \
            and bundled[pos] == 0x44 \
            and pos + 6 > len(bundled):
        records.append({
            "kind": "unparsed_tail",
            "record_type": 0x44,
            "tail_len": len(bundled) - pos,
            "tail_hex": bundled[pos:].hex(),
            "strings": [],
            "truncated_delete_head": True})
    return records


def parse_object_update(payload: bytes):
    """Parse one server -> client game-object update
    message (P 05 01), given with its 7-byte message
    header like the other server-message parsers.
    Returns a list of record dicts:

        {"kind": "area_object", "object_id"}
        {"kind": "update_object", "object_id", "wire_oid",
         "mask", "position": (x, y) | None,
         "target": (x, y) | None,
         "action_target_id": int | None,
         "action_target_wire_oid": int | None,
         "action_group_hex": str | None,
         "position_opaque_hex": str | None,
         "ff_group_hex": str | None,
         "record_hex": str}
         (action_* decode the mask-0x42 action-state
         group - see the walk below; None when the
         record carries no such group. The opaque
         position bytes, the mask-0x40 ff group, and
         the exact consumed record bytes are retained
         verbatim: a seated/animation state (#278) can
         only ride undecoded bytes like these, and a
         witness surface that drops them cannot diff
         seated against standing)
        {"kind": "player_update", "object_id", "wire_oid",
         "rest_len", "rest_hex", "mask", "body_len",
         "bundled_hex"}  (rest = every byte after the
         subject oid, before the trailing bit byte: the
         PlayerUpdate body PLUS anything bundled after
         it in the same message, retained whole so a
         record riding after a PlayerUpdate cannot
         vanish - #39 blind spot, 2026-12-14. When
         playerupdate_body_len can pin the body for the
         mask seen, body_len is its length and
         bundled_hex the bytes after it - empty for a
         plain PlayerUpdate, the bundled record bytes
         otherwise; both None when the mask carries a
         group not yet decoded)
        {"kind": "bundled_add", "object_id", "wire_oid",
         "subtype", "position", "name"} and
        {"kind": "bundled_delete", "object_id",
         "wire_oid", "subtype"}  (the leading record(s)
         in the bytes bundled after a PlayerUpdate
         whose body length pinned, in wire order: a
         run of fixed-length Deletes, then at most
         one Add, whose length past the head is
         unpinned; #39 spawn Add, #90 despawn Delete)
        {"kind": "repository_items", "record_type",
         "tail_len", "tail_hex", "strings", "items"}
         (0x47 'G<tag><op>' contents records, decoded
         by parse_repository_items; raw tail retained;
         "after_player_update" when the records rode
         after a 0x49 PlayerUpdate in the same message)
        {"kind": "unparsed_tail", "record_type", "tail_len",
         "tail_hex", "strings"}  (walk stopped early, or
         one bounded 6-byte 0x44 head skipped - see the
         standalone-0x44 walk below; tail_hex is the
         FULL tail, uncapped - the
         2026-12-10 store-open repository tail was 1366
         bytes and the old 128-byte cap destroyed the
         very fixture needed to decode it; strings are
         the printable ASCII runs >= 4 chars with their
         byte offsets, so item names surface even before
         the record layout is pinned)

    object_id is the roster-form id (high bit cleared);
    wire_oid is the id as it arrived. Returns None for
    non-(5, 1) messages; a (5, 1) whose body does not
    parse at all returns an empty list.

    Hardening (#336): non-bytes input and a declared
    length that disagrees with the payload return
    None (truncated/concatenated payloads no longer
    parse); area-object pair oids stay below
    OBJECT_INVALID; PlayerUpdate subjects and
    UpdateObject records with sentinel wire oids, and
    UpdateObject subtypes other than the pinned 5,
    surface whole as unparsed_tail instead of
    minting; the repository scan after a PlayerUpdate
    is confined to the pinned bundled remainder (the
    whole rest, flagged scan_unbound, only when the
    body length does not pin); a known record after
    the bundled Delete run surfaces as a tail; unknown
    UpdateObject mask bits flag the record and their
    payload is not consumed as optional groups; a
    NaN/implausible position-group scale flags
    position_group_invalid; the ff group must carry
    its pinned 00 00 01 tail; tail strings are
    labelled heuristic."""
    try:
        payload = _bytes_field("object update payload",
                               payload)
    except ValueError:
        return None
    if len(payload) < 7 or payload[0] != 0x50 \
            or payload[1] != 0x05 or payload[2] != 0x01 \
            or not _declared_length_ok(payload):
        return None
    body = payload[7:]
    if not body:
        return []
    # The final byte is the message's bit region, not a
    # record byte.
    end = len(body) - 1
    records = []
    pos = 0

    def tail(at):
        raw = body[at:end]
        strings = []
        run_start = None
        for i, b in enumerate(raw + b"\x00"):
            if 0x20 <= b < 0x7F:
                if run_start is None:
                    run_start = i
            else:
                if run_start is not None \
                        and i - run_start >= 4:
                    strings.append({
                        "offset": run_start,
                        "text": raw[run_start:i].decode(
                            "ascii"),
                        "heuristic": True})
                run_start = None
        items = parse_repository_items(raw)
        if items is not None:
            # Repository contents (store/container open):
            # item oids surface decoded; the raw tail is
            # retained alongside as the fixture.
            return {"kind": "repository_items",
                    "record_type": raw[0],
                    "tail_len": len(raw),
                    "tail_hex": raw.hex(),
                    "strings": strings,
                    "items": items}
        return {"kind": "unparsed_tail",
                "record_type": raw[0] if raw else None,
                "tail_len": len(raw),
                "tail_hex": raw.hex(),
                "strings": strings}

    # Leading (oid, 0x8000) area-object pairs. A leading
    # 0x44 is NOT a pair: it is a Delete record head
    # (44 <subtype> <wire oid>) whose bytes also satisfy
    # the pair shape whenever the wire oid is small
    # (0x80007a6d reads as pair oid 0x7a6d0544 + word
    # 0x8000) - the entry-sync fixture pair was exactly
    # that misread, and the PlayerUpdate after it lists
    # the Delete-form oids (6d7a0080), never the pair
    # form. Deletes go to the main walk below (#90
    # re-pin, 2026-12-16).
    while pos + 6 <= end and body[pos] != 0x44:
        (oid,) = struct.unpack_from("<I", body, pos)
        (word,) = struct.unpack_from("<H", body, pos + 4)
        if word != 0x8000 or oid & 0x80000000 or oid == 0 \
                or oid >= 0x7F000000:
            break
        records.append({"kind": "area_object",
                        "object_id": oid})
        pos += 6
    while pos < end:
        rtype = body[pos]
        if rtype == 0x44:
            # Standalone Delete record, same pinned
            # 6-byte head as the bundled form. Captured
            # standalone positions (#90 comment
            # 7758112906, 2026-12-15): before a
            # PlayerUpdate (4405fbffffff 49... - the
            # rig seat leaving) and before an
            # UpdateObject (4405fcffffff 55... on the
            # DM seat). Before this walk existed both
            # fell into unparsed_tail and popped
            # nothing, so a despawn/leave Delete in
            # standalone position left the perception
            # entry lingering - the parser-miss half
            # of the Dec 16 not-witnessed leg. Only
            # the pinned subtype-5 sane head decodes
            # as a Delete (and pops). Subtype 9 with a
            # sane wire oid (44 09 ... placeable sync,
            # the only non-5 form captured) is the same
            # fixed 6-byte head shape but an unpinned
            # form: skip exactly those 6 bytes and keep
            # walking, surfacing the head bounded as an
            # unparsed_tail record (subtype/object_id/
            # wire_oid attached, no pop, no perception
            # entry - the session counts/samples
            # unparsed_tail and moves on). Tail-whole
            # here swallowed every record after the
            # head - a PlayerUpdate or UpdateObject
            # riding behind a placeable sync vanished
            # into the tail (Glimmer wart on #153,
            # 2026-12-16). The skip is subtype-9 ONLY
            # (Glimmer wart on #156, 2026-12-16): the
            # 6-byte length is evidenced for 9 alone,
            # so any other non-5 subtype may carry a
            # longer body and skipping 6 would resync
            # the walk onto its payload. An unknown
            # subtype, an insane wire oid, or a
            # truncated head still stops as a tail
            # whole, kept whole as the fixture for
            # pinning that form from a real capture.
            deletes = _bundled_delete_records(
                body[pos:end])
            n_deletes = sum(
                1 for r in deletes
                if r["kind"] == "bundled_delete")
            if n_deletes:
                records.extend(deletes)
                pos += 6 * n_deletes
                if len(deletes) > n_deletes:
                    # Truncated trailing head marker
                    # already appended (#336).
                    break
                continue
            if pos + 6 <= end:
                subtype = body[pos + 1]
                (wire,) = struct.unpack_from(
                    "<I", body, pos + 2)
                if subtype == 9 and _sane_wire_oid(wire):
                    records.append({
                        "kind": "unparsed_tail",
                        "record_type": 0x44,
                        "tail_len": 6,
                        "tail_hex":
                            body[pos:pos + 6].hex(),
                        "strings": [],
                        "subtype": subtype,
                        "object_id":
                            wire & 0x7FFFFFFF,
                        "wire_oid": wire})
                    pos += 6
                    continue
            records.append(tail(pos))
            break
        if rtype == 0x49:
            # PlayerUpdate: subject oid only; the body is
            # variable and undecoded. It is NOT always
            # the message's last record: MajorGUIPanels
            # writes PlayerUpdate first, then the
            # inventory/container G-records, in the same
            # (5, 1) (desk read 2026-12-10) - stopping
            # here is why inventory/container contents
            # never surfaced. The PlayerUpdate body
            # length is unpinned, so the remainder is
            # scanned for repository G-records (signature
            # + oid/grid sanity in parse_repository_items)
            # rather than walked. Anything else in the
            # remainder is retained whole on the
            # player_update record (rest_hex): until
            # 2026-12-14 it vanished, so a spawn Add
            # bundled after a PlayerUpdate would have
            # left no witness at all (#39 blind spot,
            # proven synthetic). Body-vs-bundled split
            # pinned 2026-12-14 for the live-seen masks
            # (playerupdate_body_len); an undecoded mask
            # keeps body_len/bundled_hex None and rest
            # whole as the fixture.
            if pos + 5 > end:
                records.append(tail(pos))
                break
            (wire,) = struct.unpack_from("<I", body, pos + 1)
            if wire == 0 or wire in _SENTINEL_WIRE_OIDS:
                # Sentinel subject names no player
                # (#336); the whole record tails.
                records.append(tail(pos))
                break
            rest = body[pos + 5:end]
            body_len = playerupdate_body_len(rest)
            records.append({
                "kind": "player_update",
                "object_id": wire & 0x7FFFFFFF,
                "wire_oid": wire,
                "rest_len": len(rest),
                "rest_hex": rest.hex(),
                "mask": (struct.unpack_from(
                    "<H", rest, 0)[0]
                    if len(rest) >= 2 else None),
                "body_len": body_len,
                "bundled_hex": (rest[body_len:].hex()
                                if body_len is not None
                                else None)})
            # Repository scan confined to the pinned
            # bundled remainder (#336): a G-signature
            # inside the PlayerUpdate body itself must
            # not mint repository items. Only when the
            # body length does not pin does the scan
            # cover the whole rest (the MajorGUIPanels
            # inventory path), flagged scan_unbound.
            scan = rest[body_len:] \
                if body_len is not None else rest
            items = parse_repository_items(scan)
            if items is not None:
                repo_rec = {
                    "kind": "repository_items",
                    "record_type": 0x47,
                    "tail_len": len(scan),
                    "tail_hex": scan.hex(),
                    "strings": [],
                    "items": items,
                    "after_player_update": True}
                if body_len is None:
                    repo_rec["scan_unbound"] = True
                records.append(repo_rec)
            if body_len is not None:
                # Wire order: the fixed-length Delete
                # run first, then an Add riding after
                # it (despawn + spawn in one tick).
                # An Add first still decodes alone -
                # its length past the head is unpinned,
                # so nothing after it can be walked.
                bundled = rest[body_len:]
                deletes = _bundled_delete_records(
                    bundled)
                records.extend(deletes)
                n_deletes = sum(
                    1 for r in deletes
                    if r["kind"] == "bundled_delete")
                after = bundled[6 * n_deletes:]
                adds = _bundled_add_records(after) \
                    if len(deletes) == n_deletes else []
                records.extend(adds)
                if not adds and after \
                        and after[0] in (0x49, 0x55) \
                        and len(deletes) == n_deletes:
                    # A record riding after the bundled
                    # run was never decoded and posed
                    # as complete (#336); surface it.
                    records.append(tail(
                        pos + 5 + body_len
                        + 6 * n_deletes))
            break
        if rtype != 0x55:
            records.append(tail(pos))
            break
        # UpdateObject record.
        if pos + 10 > end:
            records.append(tail(pos))
            break
        (wire,) = struct.unpack_from("<I", body, pos + 2)
        (mask,) = struct.unpack_from("<I", body, pos + 6)
        if body[pos + 1] != 5 \
                or wire == 0 \
                or wire in _SENTINEL_WIRE_OIDS:
            # Only subtype 5 is pinned and sentinel
            # wire oids name no object (#336); the
            # record tails whole as the fixture.
            records.append(tail(pos))
            break
        rec = {"kind": "update_object",
               "object_id": wire & 0x7FFFFFFF,
               "wire_oid": wire, "mask": mask,
               "position": None, "target": None,
               "action_target_id": None,
               "action_target_wire_oid": None,
               "action_group_hex": None,
               "position_opaque_hex": None,
               "ff_group_hex": None,
               "record_hex": None}
        p = pos + 10
        ok = True
        if mask & 0x07 == 0x07:
            # Position group (11 bytes): x, y words, 3
            # opaque bytes, a float32 (1.0 in every
            # sample). The float is the alignment check:
            # if it is not a plausible scale, the group
            # is not what the captures pinned - drop the
            # position rather than invent one.
            if p + 11 > end:
                ok = False
            else:
                (scale,) = struct.unpack_from(
                    "<f", body, p + 7)
                if 0.05 < scale < 20.0:
                    rec["position"] = _obj_word_pos(body, p)
                else:
                    # NaN / implausible scale: the group
                    # is not the pinned form; flag it
                    # and stop, do not pose complete
                    # (#336).
                    rec["position_group_invalid"] = True
                    ok = False
                rec["position_opaque_hex"] = \
                    body[p + 4:p + 7].hex()
                p += 11
        # Optional groups, in either order, each at most
        # once and only when the mask calls for it: the
        # movement-target group rides the position group
        # (mask & 0x07 == 0x07 in every capture carrying
        # one), and the undecoded 6-byte group (ff ff ..)
        # rides mask & 0x40. Gating on the mask matters
        # for #39: an ungated walk eats a following
        # unknown record (a spawn Add) as a target group
        # and the witness never sees it.
        # Action-state group (#21): a mask-0x40 record
        # with NO position group (the mask-0x42 Use
        # witness, INTERACT.md pass 3) carries an
        # 11-byte group instead of the ff-group:
        #   lead byte (undecoded; 0xd7 in the fixture),
        #   the action target wire oid (high bit set),
        #   ff ff ff, one undecoded byte (0x1a in the
        #   fixture), then 00 00 01 - the same ff ..
        #   00 00 01 tail the movement ff-groups end
        #   with. Only that pinned shape decodes, and
        #   only when it ends the body or a known record
        #   follows; any deviation stops the walk and
        #   surfaces whole as an unparsed_tail exactly
        #   as before, so an unpinned action form (the
        #   attack witness shape is still unproven)
        #   keeps its fixture instead of being eaten.
        #   Before this decode the group surfaced as a
        #   0xd7 tail, polluting the #39 spawn-tail
        #   census with a known record, and the derived
        #   movement "target" had to be guarded against
        #   misreading the embedded oid (BUGS.md 16).
        #   The following-record gate admits every
        #   record start the main walk knows (0x55
        #   Update, 0x49 PlayerUpdate, 0x44 Delete,
        #   0x47 repository G): gating on 0x55/0x49
        #   alone tailed the group whole whenever a
        #   Delete rode behind it, swallowing the
        #   despawn so it never popped (#21 residual,
        #   2026-12-19). Sentinel embedded oids do
        #   not decode either: 0x80000000 is roster
        #   id 0 and 0xFF000000 is OBJECT_INVALID in
        #   wire form - neither names a target, and
        #   decoding one let a witness event name a
        #   non-object exact. Creature roster ids
        #   near 0x7FFFFFFF are real and still decode.
        if mask & 0x40 and mask & 0x07 != 0x07 \
                and not mask & ~0x47 \
                and p + 12 <= end \
                and body[p + 5:p + 8] == b"\xff\xff\xff" \
                and body[p + 9:p + 12] == b"\x00\x00\x01" \
                and (p + 12 == end
                     or body[p + 12]
                     in (0x55, 0x49, 0x44, 0x47)):
            (awire,) = struct.unpack_from("<I", body, p + 1)
            if awire & 0x80000000 \
                    and awire not in (0x80000000,
                                      0xFF000000):
                rec["action_target_id"] = \
                    awire & 0x7FFFFFFF
                rec["action_target_wire_oid"] = awire
                rec["action_group_hex"] = \
                    body[p:p + 12].hex()
                p += 12
        if mask & ~0x47:
            # Unknown mask bits (#336): their group
            # bytes are unpinned, so optional groups
            # are not consumed from the payload; the
            # remainder surfaces as a tail whole.
            rec["unknown_mask_bits"] = mask & ~0x47
            ok = False
        seen_ff = seen_target = False
        while ok and p < end:
            if body[p] in (0x55, 0x49, 0x44, 0x47):
                # Next record (or a tail the outer walk
                # judges); never eat a Delete/repository
                # head as a target group (#336).
                break
            if body[p] == 0xFF and p + 1 < end \
                    and body[p + 1] == 0xFF:
                if mask & 0x40 and not seen_ff \
                        and p + 6 <= end \
                        and body[p + 3:p + 6] \
                        == b"\x00\x00\x01":
                    seen_ff = True
                    rec["ff_group_hex"] = \
                        body[p:p + 6].hex()
                    p += 6
                    continue
                break
            if mask & 0x07 != 0x07 or seen_target:
                break
            seen_target = True
            if p + 5 <= end:
                (flag,) = struct.unpack_from("<I", body, p)
                if flag:
                    if p + 9 > end:
                        ok = False
                        break
                    rec["target"] = _obj_word_pos(body, p + 5)
                    p += 9
                else:
                    p += 5
                continue
            break
        rec["record_hex"] = body[pos:p].hex()
        records.append(rec)
        if not ok or p <= pos:
            if p < end:
                records.append(tail(p if p > pos else pos))
            break
        pos = p
    return records


# ------------------------------------------------------- input / movement

# Player movement rides major 6 (Input): the client sends
# DESTINATIONS and the server pathfinds (design:
# docs/movement-design.md, from the client binary's
# SendPlayerToServerInput_* senders and the matching server
# handlers). The builders below follow the surveyed write
# order. LIVE STATUS (spike, 2026-12-03): seven WalkTo
# constructions were sent to a direct-loaded protocol
# creature and none produced movement or a server-log
# trace; the creature stands at (0, 0, 0) - the direct
# load never runs the entry placement that puts a
# GUI-entered PC at the module start - and is absent from
# the module's location-persistence table. The working
# conclusion is that input is not processed for a creature
# in that un-placed state, not that one of the seven
# bodies was necessarily the wrong one; the flag bytes in
# the (6, 1) body also remain unpinned by meaning (the
# design's GUI-diff step). UPDATE (2026-12-09, Saskia's
# client-binary RE): the WalkTo body itself was wrong -
# the two BOOLs ride the trailing bit region, not the
# main stream, so the old 25-byte counted body tripped
# the server handler's exact-consumption check and was
# dropped whole. build_input_walk_to now emits the real
# client's 23-byte counted body (22 stream + 1 bit
# region). Still construction-verified only until a
# placed creature answers one live. See PLAYER.md,
# Movement.

OBJECT_INVALID = 0x7F000000


def build_input_walk_to(area_oid: int, x: float, y: float,
                        z: float = 0.0,
                        target_oid: int = OBJECT_INVALID,
                        flag_byte1: int = 0,
                        flag_byte2: int = 0,
                        bool_bits: int = 0) -> bytes:
    """WalkToWayPoint (6, 1), real-client write order
    (Saskia's client-binary RE, 2026-12-09): OBJECTID
    area, f32 x/y/z destination, BYTE, BOOL, BOOL, BYTE,
    OBJECTID walk-to-object target (OBJECT_INVALID for a
    plain ground click). The BOOLs go to the separate
    trailing bit region (CNWMessage WriteBOOL), NOT the
    main stream - counted body is 22 stream bytes + 1
    bit-region byte = 23. The pre-RE builder inlined all
    four flag bytes mid-stream (25 counted), shifting the
    final OBJECTID by 2 and tripping the server handler's
    exact-consumption check: dropped whole. Flag meanings
    (queue + gait options) remain unpinned; all zeroed by
    default, as before. `bool_bits` is the bit-region
    byte verbatim (first BOOL at mask 0x80, second 0x40,
    per the ReadBOOL cursor model)."""
    # #324: oids/floats validate, bool_bits is only the
    # two BOOL bits (0x80/0x40) -- low-bit garbage refused.
    if bool_bits not in (0, 0x40, 0x80, 0xC0):
        raise ValueError(
            f"bool_bits must be the two BOOL bits "
            f"(0/0x40/0x80/0xC0), got {bool_bits!r}")
    body = (struct.pack("<I", _oid_field('area_oid', area_oid))
            + struct.pack("<fff", _float_field('x', x),
                          _float_field('y', y),
                          _float_field('z', z))
            + bytes([_byte_field('flag_byte1', flag_byte1), _byte_field('flag_byte2', flag_byte2)])
            + struct.pack("<I", _oid_field('target_oid', target_oid)))
    return build_message(0x06, 0x01,
                         body + bytes([bool_bits]))


def build_input_follow(object_id: int) -> bytes:
    """FollowMe (6, 27): OBJECTID to follow, then the
    constant INT -5 (part of the wire form, not a
    parameter). Length-fielded with the trailing zero
    byte, like the other input builders. Not yet
    live-verified (see the family note above)."""
    body = (struct.pack(
                "<I", _target_oid_field('object_id', object_id))
            + struct.pack("<i", -5))
    return build_message(0x06, 0x1B, body + b"\x00")


def build_input_turn_on_spot(x: float, y: float) -> bytes:
    """TurnOnSpot (6, 28): face a point (FLOAT x, FLOAT y)
    without moving. Length-fielded with the trailing zero
    byte. Not yet live-verified."""
    return build_message(0x06, 0x1C,
                         struct.pack("<ff", _float_field('x', x),
                                     _float_field('y', y))
                         + b"\x00")


def build_input_drive_control(x: float, y: float,
                              area_oid: int,
                              word: int = 0,
                              byte1: int = 0,
                              byte2: int = 0) -> bytes:
    """DriveControl (6, 0x1D), handler
    HandlePlayerToServerInputDriveControl @0x65a3b0
    (desk-pinned 2026-12-11; dispatcher jump table
    @0xb4d76c entry 0x1D). Read order: FLOAT x, FLOAT y,
    OBJECTID, WORD(12 bits), BYTE, BYTE; overflow and
    underflow must both be 0. The WORD rides the
    WriteUnsigned(12) split: one main byte (word >> 4)
    in the byte stream, low 4 bits MSB-first in the
    trailing bit-region byte. Counted body is
    4+4+4+1+1+1 main + 1 bit byte = 16.

    Gates: creature and area non-null, creature+0x8a4
    == 0, the OBJECTID must equal the creature area
    oid (area+0x140), creature+0xec == 1 or nothing
    queues. On pass: ClearAllActions, ActionManager(8),
    AddDriveAction(0xffff, Vector(x, y, 0), word, byte1,
    byte2, 2) queues action 51; AIActionDrive @0x4b09b0
    executes server-side (SetPosition, walk/run rate,
    re-queues AddDriveAction) - unlike MoveToPoint,
    which waits on client locomotion. Live-proven
    form (2026-12-12, session.drive_to): FLOATs are a
    unit direction vector, WORD is heading degrees
    x10, byte1 0 / byte2 1 engages locomotion. The
    ClearAllActions on pass is the flee break-combat
    leg (#279: no distinct flee verb exists; the
    composition is this drive-away)."""
    # #324: validate instead of masking (heading 4096
    # used to wrap to due-north, byte2 257 to locomotion).
    word = _bounded_field('word', word, 0, 0xFFF)
    body = (struct.pack("<ff", _float_field('x', x),
                        _float_field('y', y))
            + struct.pack("<I", _oid_field('area_oid', area_oid))
            + bytes([word >> 4,
                     _byte_field('byte1', byte1),
                     _byte_field('byte2', byte2)]))
    bit_byte = (word & 0xF) << 4
    return build_message(0x06, 0x1D, body + bytes([bit_byte]))


def build_input_abort_drive_control() -> bytes:
    """AbortDriveControl (6, 0x21), handler
    HandlePlayerToServerInputAbortDriveControl
    @0x665340 (desk-pinned 2026-12-11; jump table entry
    0x21). Empty body: overflow/underflow only, then
    the queued action-51 (Drive) node is removed.
    Length-fielded with the trailing zero byte."""
    return build_message(0x06, 0x21, b"\x00")


# ------------------------------------------------------- input / interaction
#
# The interaction verbs (INTERACT.md): the dispatcher
# (HandlePlayerToServerInputMessage @0x6655b0) read
# sequences cross-checked against niv's published
# registry. Every case requires MessageReadOverflow() and
# MessageReadUnderflow() to both return 0, so the counted
# body must be exactly consumed, trailing bit-region byte
# included - the same family rule as chat and party.

#: UseObject (6, 0x0B) trailing fragment bytes. The
#: handler (@0x6661f0) reads close_inventory first, then
#: left_click (INTERACT.md pass 11: first bool sets the
#: close-inventory flag @0x66624e, second bool == 1 jumps
#: to the CScriptEvent 0x2a path @0x66766e). The BOOLs
#: ride the fragment byte (fragment_byte: 3-bit count
#: header, BOOLs MSB-first from mask 0x10), so the forms
#: are fragment_byte([close, left]) values, NOT raw masks.
#: The pre-2026-12-15 constants (0x80 / 0x40) put the
#: BOOLs in the count header: 0x00 / 0x40 / 0x80 all read
#: back both-BOOLs-false (which is why all three queued
#: identically), and 0xC0 declared count 6 against a
#: 5-bit cursor, so MessageReadUnderflow bailed and
#: nothing queued (#11; gui-open fragment pass,
#: INTERACT.md 2026-12-11).
USE_FORM_RADIAL = fragment_byte([False, False])        # 0xA0
USE_FORM_LEFT_CLICK = fragment_byte([False, True])     # 0xA8
USE_FORM_CLOSE_INVENTORY = fragment_byte([True, False])  # 0xB0
USE_FORM_BOTH = fragment_byte([True, True])            # 0xB8
USE_FORMS = (USE_FORM_RADIAL, USE_FORM_LEFT_CLICK,
             USE_FORM_CLOSE_INVENTORY, USE_FORM_BOTH)


def build_input_attack(object_id: int) -> bytes:
    """Attack (6, 2): OBJECTID only. The dispatcher's
    minor-0x02 case reads ReadOBJECTIDServer and nothing
    else (INTERACT.md first pass: dispatcher jump-table
    decode cross-checked against the published registry,
    which names the verb Attack). Same family shape as
    Examine/Dialog: length-fielded, trailing zero byte
    structural (no bits read from it). Desk-pinned only:
    no live send yet -- the queue/combat witness (action-
    state record naming the target, then combat-chat
    (18, x) traffic) is the live check owed at a free
    seat, INTERACT.md pass 28."""
    return build_message(
        0x06, 0x02,
        struct.pack(
            "<I", _target_oid_field('object_id', object_id))
        + b"\x00")


def build_input_examine(object_id: int) -> bytes:
    """Examine (6, 5): OBJECTID only (handler case
    @0x666b38 reads ReadOBJECTIDServer and nothing else,
    then dispatches on the target's internal type byte).
    The reply is immediate - an ExamineGui frame on major
    0x1B with a per-type minor (see parse_examine_reply) -
    no action is queued and the creature does not walk.
    Length-fielded with the trailing zero byte; the byte
    is structural (examine reads no bits from it)."""
    return build_message(
        0x06, 0x05,
        struct.pack(
            "<I", _target_oid_field('object_id', object_id))
        + b"\x00")


def build_input_dialog(object_id: int) -> bytes:
    """Dialog (6, 0x08): OBJECTID only - the dispatcher's
    direct conversation start (INTERACT.md pass 1 table;
    pass 15 desk read). This is the creature-talk verb:
    AIActionUseObject's in-range classification routes
    placeables to the OnUsed event and items to their
    branch, and everything else - creatures included -
    to a silent 500 ms DELAYSET completion (pass 11), so
    a Use on a dialog-bearing creature can never open
    its conversation (proven live on Celie 2026-12-08,
    Saskia's probe, 07da12c). Length-fielded with the
    trailing zero byte, exactly like Examine; the byte
    is structural. Live-proven 2026-12-08: Saskia's
    Celie re-probe opened the conversation 0.06 s after
    the send ((20,1) entry + (20,2) replies)."""
    return build_message(0x06, 0x08,
                         struct.pack("<I", _oid_field('object_id', object_id))
                         + b"\x00")


def build_dialog_reply(object_id: int, reply_index: int,
                       entry_index: int,
                       flag: int = 0) -> bytes:
    """Dialog reply selection (20, 3): OBJECTID +
    reply-index DWORD + flag byte + entry-index DWORD +
    trailing zero byte - a 14-byte body. The trailing
    byte is load-bearing: the 13-byte form is silently
    dropped by the handler's overflow/underflow gate
    (HandlePlayerToServerDialogMessage @0x659690; live
    proof 2026-12-08, Saskia's pass 17).

    reply_index is the reply's index in the entry's
    FULL RepliesList, NOT its visible position among
    the replies that passed their conditions. Sending
    visible positions lands one slot early wherever a
    gated reply precedes (pass 18, Celie legs R2-R7).
    The (20,2) frame DOES carry it: the per-reply x is
    the reply's own full RepliesList slot index
    (pinned 2026-12-08, Saskia's 04:05 run -
    SendDialogReplies @0x653970 builds indices[k] =
    slot index; 22/22 captured frames vs rgx_celie.dlg,
    zero mismatches), so the driver reads this DWORD
    straight from the (20,2) frame; a .dlg derivation
    is only a cross-check.
    entry_index is the entry the reply belongs to;
    flag 0 is the normal reply (the handler checks the
    entry)."""
    # #324: indices bound to DWORD (2**32 used to alias
    # slot 0), flag is a byte, bools refused.
    body = (struct.pack("<I", _oid_field('object_id', object_id))
            + struct.pack("<I", _dword_field('reply_index', reply_index))
            + bytes([_byte_field('flag', flag)])
            + struct.pack("<I", _dword_field('entry_index', entry_index))
            + b"\x00")
    return build_message(0x14, 0x03, body)


def build_input_use_object(object_id: int,
                           bit_byte: int = USE_FORM_LEFT_CLICK
                           ) -> bytes:
    """UseObject (6, 0x0B): OBJECTID + two ReadBOOLs
    riding the trailing fragment byte - close_inventory
    read first, then left_click (see USE_FORM_* above).
    With left_click set the server signals the module-
    visible click event (CScriptEvent 0x2a) on the target
    before queueing AddUseObjectAction - the action that
    walks the creature to the object and fires its
    used/open behaviour. Default is the plain GUI
    left-click form (0xA8); pass bit_byte verbatim for
    probes (0xA0 radial-style, 0xB0 close-inventory only,
    0xB8 both - well-formed under the fragment model but
    not yet live-probed, so the session/tool layers
    refuse it). The handler performs no area-object
    validation (the WalkTo blocker does not apply here).
    Desk-pinned (#11): the 0x2a signal from the 0xA8 form
    still wants its live witness on a scripted target."""
    # #324: only the four fragment forms ship; the
    # known-broken 0x00/0x40/0x80/0xC0 refuse by name.
    if bit_byte not in USE_FORMS:
        raise ValueError(
            f"bit_byte must be a use fragment form "
            f"(0xA0/0xA8/0xB0/0xB8), got {bit_byte!r}")
    return build_message(0x06, 0x0B,
                         struct.pack("<I", _oid_field('object_id', object_id))
                         + bytes([bit_byte]))


def build_input_change_door_state(object_id: int,
                                  animation: int) -> bytes:
    """ChangeDoorState (6, 3): OBJECTID + WORD animation
    selector. WORD 21 (0x15) queues AddOpenDoorAction;
    every other value queues AddCloseDoorAction (handler
    cmp $0x15, pinned desk-side and live-proven 2026-12-11:
    WORD 21 opened merchants door 0x1989, bridge inspect
    open:0 -> open:1; 0/1/2/3/204/205/206 close-or-nothing,
    Use neither opens nor closes). Length-fielded with the
    trailing zero byte."""
    # #324: only pinned selectors ship (21 open;
    # 0/1/2/3/204/205/206 close-or-nothing, live-probed);
    # a typo like 210 used to silently close.
    if isinstance(animation, bool) or animation not in \
            (0, 1, 2, 3, 21, 204, 205, 206):
        raise ValueError(
            f"animation must be a pinned door selector "
            f"(21 open; 0/1/2/3/204/205/206 close), "
            f"got {animation!r}")
    return build_message(0x06, 0x03,
                         struct.pack("<I", _oid_field('object_id', object_id))
                         + struct.pack("<H", animation)
                         + b"\x00")


# ------------------------------------------------- missing-verbs tail
#
# Lane 4 (2026-12-15): the remaining Input minors with no
# builder - UseFeat 0x06, UseSkill 0x07, ToggleMode 0x0A,
# UnlockObject 0x0C, LockObject 0x0E. Read sequences
# re-pinned this session from the running spike binary
# (md5 0fa8c362..., dispatcher HandlePlayerToServer
# InputMessage @0x6655b0, jump table @0xb4d76c decoded in
# full): every case below ends in the family overflow/
# underflow exact-consumption gate, so each counted body
# carries the trailing zero (bit-region) byte.
#
#   0x0C Unlock @0x666288: ReadOBJECTIDServer only, then
#     ActionManager(2), target must resolve, and the
#     lock-state fields gate AddUnlockObjectAction(oid,
#     OBJECT_INVALID, ...) - an unlocked or unlockable-
#     absent target queues nothing, silently.
#   0x0E Lock @0x665ae0: same shape, AddLockObjectAction
#     (oid) gated on the target being lockable + unlocked.
#   0x0A ToggleMode @0x666168: ReadBYTE mode; mode 5
#     (counterspell) alone then reads an OBJECTID
#     (@0x6675d2) and calls AddCounterSpellActions(oid)
#     before ToggleMode(5); every other mode is the bare
#     BYTE. Mode enum = NWScript ACTION_MODE_* (binary-
#     checked in CNWSCreature::ToggleMode @0x474420:
#     0 detect, 1 stealth - Hide/MoveSilently gated,
#     2 parry, 3 power attack HasFeat(28), 4 improved
#     power attack HasFeat(19), 5 counterspell, 6 flurry
#     HasFeat(204), 7 rapid shot HasFeat(30), 8 expertise
#     HasFeat(389), 9 improved expertise HasFeat(390),
#     10 defensive cast, 11 dirty fighting HasFeat(425),
#     12 unnamed in nwscript - feats 899/866/947 gated).
#   0x06 UseFeat @0x666d60: ReadWORD feat, ReadWORD
#     subfeat, ReadOBJECTIDServer; Vec3 (3x ReadFLOAT)
#     read ONLY when the oid is OBJECT_INVALID
#     (@0x6674f9), then UseFeat(feat, subfeat, oid,
#     area_oid, vec). A targeted feat must therefore NOT
#     carry the Vec3 or the underflow gate drops it.
#   0x07 UseSkill @0x667228: ReadBYTE skill, ReadBYTE
#     subskill, ReadOBJECTIDServer, Vec3 always (3x
#     ReadFLOAT), then UseSkill(skill, subskill, oid,
#     vec, area_oid, OBJECT_INVALID, 0).
#
# Skill/feat ids are the NWScript SKILL_*/FEAT_* values
# (skills.2da / feat.2da rows): search 14, taunt 18,
# pickpocket 13, open lock 9, disable trap 2, set trap
# 15, hide 5, move silently 8; knockdown 23, improved
# knockdown 17, disarm 9, improved disarm 16. The
# binary corroborates the feat table (disarm branch
# cmp $0x9 in UseFeat @0x468980; power attack 28 above).

MODE_DETECT = 0
MODE_STEALTH = 1
MODE_PARRY = 2
MODE_POWER_ATTACK = 3
MODE_IMPROVED_POWER_ATTACK = 4
MODE_COUNTERSPELL = 5
MODE_FLURRY = 6
MODE_RAPID_SHOT = 7
MODE_EXPERTISE = 8
MODE_IMPROVED_EXPERTISE = 9
MODE_DEFENSIVE_CAST = 10
MODE_DIRTY_FIGHTING = 11

SKILL_DISABLE_TRAP = 2
# Heal (skills.2da row 4): the targeted heal-kit route.
# A healer kit is not a cast-spell property use -- the
# (6, 9) UseItem handler discards target_id, so kit use
# on self/ally rides UseSkill SKILL_HEAL on the target
# creature; the engine picks a healer kit from the
# inventory, consumes one, and fires HealingKit spell
# 506 on the target (census #42, 2026-12-15).
SKILL_HEAL = 4
SKILL_HIDE = 5
SKILL_MOVE_SILENTLY = 8
SKILL_OPEN_LOCK = 9
SKILL_PICKPOCKET = 13
SKILL_SEARCH = 14
SKILL_SET_TRAP = 15
SKILL_TAUNT = 18

FEAT_DISARM = 9
FEAT_IMPROVED_DISARM = 16
FEAT_IMPROVED_KNOCKDOWN = 17
FEAT_KNOCKDOWN = 23


def _missing_verb_target_oid(object_id, allow_invalid=False):
    """Target oid for the missing-verbs tail (#460): a
    targeted lock/unlock/counterspell/skill/feat aimed at
    the module object (0 or its high-bit alias) or at
    OBJECT_INVALID ships a message that cannot land and
    then reads as a silent gated refusal. Refuse both
    here, as the other targeted input builders do.
    Ground skill/feat forms pass allow_invalid: both
    OBJECT_INVALID spellings (-1 and 0x7F000000)
    canonicalise to OBJECT_INVALID on the wire."""
    oid = _oid_field('object_id', object_id)
    if oid in (OBJECT_INVALID, 0xFFFFFFFF):
        if allow_invalid:
            return OBJECT_INVALID
        raise ValueError(
            "object_id must name a target object, not "
            f"OBJECT_INVALID, got {object_id!r}")
    if oid & 0x7FFFFFFF == 0:
        raise ValueError(
            "object_id must name a target object, not "
            f"the module object 0, got {object_id!r}")
    return oid


def build_input_unlock_object(object_id: int) -> bytes:
    """UnlockObject (6, 0x0C): OBJECTID only. Queues
    AddUnlockObjectAction server-side (the creature walks
    to the door/placeable and works the lock - key, then
    Open Lock skill, per the object lock settings).
    Length-fielded with the trailing zero byte."""
    return build_message(0x06, 0x0C,
                         struct.pack("<I", _missing_verb_target_oid(object_id))
                         + b"\x00")


def build_input_lock_object(object_id: int) -> bytes:
    """LockObject (6, 0x0E): OBJECTID only, the unlock
    twin. Queues AddLockObjectAction when the target is
    lockable and currently unlocked. Length-fielded with
    the trailing zero byte."""
    return build_message(0x06, 0x0E,
                         struct.pack("<I", _missing_verb_target_oid(object_id))
                         + b"\x00")


def build_input_toggle_mode(mode: int,
                            object_id: int = None) -> bytes:
    """ToggleMode (6, 0x0A): BYTE mode, plus an OBJECTID
    for counterspell (mode 5) only - the handler reads
    the oid solely on that branch, so carrying one for
    any other mode (or omitting it for counterspell)
    trips the exact-consumption gate and drops whole.
    Refused here instead of sent wrong. Trailing zero
    byte as family shape."""
    _bounded_field('mode', mode, 0, 12)  # #324 enum bound
    if mode == MODE_COUNTERSPELL:
        if object_id is None:
            raise ValueError(
                "counterspell (mode 5) needs the target "
                "object_id - the handler reads an OBJECTID "
                "on that branch only")
        body = (bytes([mode])
                + struct.pack("<I", _missing_verb_target_oid(object_id)))
    else:
        if object_id is not None:
            raise ValueError(
                "only counterspell (mode 5) carries an "
                "object_id; other modes are the bare BYTE "
                "and an oid would drop the message whole")
        body = bytes([mode])
    return build_message(0x06, 0x0A, body + b"\x00")


def build_input_use_feat(feat_id: int, object_id: int,
                         subfeat: int = 0,
                         position=None) -> bytes:
    """UseFeat (6, 0x06): WORD feat, WORD subfeat,
    OBJECTID target. The Vec3 position rides ONLY when
    the target is OBJECT_INVALID (ground-targeted feat);
    with a real target the handler reads no floats, so
    `position` is refused there rather than dropping the
    message at the underflow gate. Knockdown/disarm are
    feat 23/9 (improved 17/16) on a creature target,
    subfeat 0. Trailing zero byte."""
    oid = _missing_verb_target_oid(object_id, allow_invalid=True)
    # #324: -1 canonicalises to OBJECT_INVALID; a ground
    # feat requires an explicit position (no origin trap).
    invalid = oid in (OBJECT_INVALID, 0xFFFFFFFF)
    body = (struct.pack("<H", _word_field('feat_id', feat_id))
            + struct.pack("<H", _word_field('subfeat', subfeat))
            + struct.pack("<I", OBJECT_INVALID if invalid else oid))
    if invalid:
        if position is None:
            raise ValueError(
                "ground-targeted UseFeat (OBJECT_INVALID "
                "target) needs an explicit position; "
                "refusing the origin default")
        body += struct.pack("<fff", *_vec3_field('position', position))
    elif position is not None:
        raise ValueError(
            "position rides only with an OBJECT_INVALID "
            "target; a targeted UseFeat carrying a Vec3 "
            "drops whole at the handler gate")
    return build_message(0x06, 0x06, body + b"\x00")


def build_input_use_skill(skill_id: int, object_id: int,
                          subskill: int = 0,
                          position=(0.0, 0.0, 0.0)) -> bytes:
    """UseSkill (6, 0x07): BYTE skill, BYTE subskill,
    OBJECTID target, Vec3 position (always read, unlike
    UseFeat). Search/taunt/pickpocket/open-lock/disable-
    trap/set-trap are skills 14/18/13/9/2/15; subskill 0
    for the plain forms. Position is the ground point
    for area skills (search/set trap) and ignored-but-
    required for targeted ones. Trailing zero byte."""
    body = (bytes([_byte_field('skill_id', skill_id),
                   _byte_field('subskill', subskill)])
            + struct.pack("<I", _missing_verb_target_oid(
                object_id, allow_invalid=True))
            + struct.pack("<fff",
                          *_vec3_field('position', position)))
    return build_message(0x06, 0x07, body + b"\x00")


# ------------------------------------------------------------ loot / container
#
# Census #41 desk leg (INTERACT.md, loot pass): the majors
# come from the HandlePlayerToServerMessage jump table
# (@0x677f90, table 0xb4d8e0, major <= 0x37) - Inventory
# 12, GuiInventory 13, GuiContainer 25, validated against
# the known Input 6 / Dialog 20 / Chat 9 / DM 31 entries.
# HandlePlayerToServerGuiContainerMessage @0x659cb0 takes
# minors 1/2/3 only: 1 reads OBJECTID (placeable/item ->
# CNWSPlayerContainerGUI::SetOpen(player, oid); anything
# else -> SetOpen(player, OBJECT_INVALID), the close
# form), 2/3 read nothing (SetNextPage/SetPreviousPage).
# HandlePlayerToServerInventoryMessage @0x65db80 minor
# table (0xb4d600): 5 is the pickup - OBJECTID item,
# OBJECTID container/repository, BYTE x, BYTE y ->
# CNWSCreature::AddPickUpItemActions(item, container,
# x, y) (first oid proven the item: AddPickUpItemActions
# @0x4532b0 resolves it via GetItemByGameObjectID).
# Replies mirror the minors: container status (25, 1)
# and pickup (12, 5), each OBJECTID + WriteBOOL
# (SendServerToPlayerGuiContainerObject_Status @0x5bc8e0,
# SendServerToPlayerInventory_Pickup @0x5b7ad0). The
# BOOL rides the fragment byte: 3 leading zero bits +
# the BOOL = bitpos 4 in the top 3 bits, BOOL at mask
# 0x10 (fragment model, INTERACT.md pass 22). What the
# BOOL means (open state / success) is NOT pinned - the
# parsers report it as flag, raw kept. Container
# CONTENTS are not in either reply; they ride the
# repository update in the (5, 1) stream
# (WriteRepositoryUpdate), still undecoded - opening a
# container surfaces its status, not its items, until
# that record is read. Nothing here is live-verified.


def build_gui_container_open(object_id: int) -> bytes:
    """GuiContainer open/close (25, 1): OBJECTID only.
    A placeable/item oid opens its container GUI
    server-side; OBJECT_INVALID (or a non-container)
    closes it. Length-fielded, trailing zero byte."""
    return build_message(
        0x19, 0x01,
        struct.pack("<I", _oid_field("object_id", object_id))
        + b"\x00")


def build_gui_container_page(next_page: bool = True) -> bytes:
    """GuiContainer page turn (25, 2 next / 25, 3
    previous): empty body, trailing zero byte."""
    if not isinstance(next_page, bool):
        raise ValueError(
            f"next_page must be a bool, got {next_page!r}")
    return build_message(0x19, 0x02 if next_page else 0x03,
                         b"\x00")


def build_inventory_pickup(item_id: int,
                           container_id: int = OBJECT_INVALID,
                           x: int = 0, y: int = 0) -> bytes:
    """Inventory pickup (12, 5): OBJECTID item, OBJECTID
    container/repository, BYTE x, BYTE y (destination
    grid position in the player's inventory). Queues
    AddPickUpItemActions server-side: the creature
    walks to the item and takes it. GROUND ITEMS ONLY:
    AIActionPickUpItem @0x4a783e requires the item
    possessor (item+0x3c0) == OBJECT_INVALID, so an
    item inside a container fails silently here -
    container take is repository move (12, 9) with
    repository OBJECT_INVALID (see below). Length-
    fielded, trailing zero byte."""
    # x/y are BYTEs on the wire with no builder-known
    # inventory-grid bound; BYTE range is the contract
    # here (unlike the pinned 3x10 barter grid, #328).
    return build_message(
        0x0C, 0x05,
        struct.pack("<II", _oid_field('item_id', item_id),
                    _oid_field('container_id', container_id))
        + bytes([_byte_field('x', x), _byte_field('y', y)]) + b"\x00")


def parse_oid_flag_reply(body: bytes):
    """Parse an OBJECTID + WriteBOOL reply body - the
    (25, 1) container-status and (12, 5) pickup forms.
    Returns {object_id, flag, fragment, raw} or None
    when malformed. flag is the fragment BOOL at mask
    0x10; its meaning is unpinned (see section note).
    Exact length + fragment bitpos (#328): trailing
    garbage or a non-fragment tail must not mint a
    witness-shaped reply."""
    if not isinstance(body, (bytes, bytearray)) \
            or len(body) != 5:
        return None
    bools = _fragment_bools(body[4], 1)
    if bools is None:
        return None
    return {"object_id": int.from_bytes(body[0:4], "little"),
            "flag": bools[0],
            "fragment": body[4], "raw": bytes(body).hex()}


# ------------------------------------------------------------ store
#
# Census #40 desk leg (INTERACT.md, store pass):
# HandlePlayerToServerStoreMessage @0x65b0f0, major 7,
# minors 0-7 (jump table 0xb4d520; 0 and 3 are no-ops).
# The store is IMPLICIT - every case resolves it from
# the player's open-store GUI state (player+0x88), so
# there is NO client open verb: a store opens only
# server-side (script OpenStore / dialog), which sends
# the (7, 4) panel (SendServerToPlayerOpenStoreInventory
# @0x5b4c20). Cases: 1 buy - OBJECTID item, BYTE x,
# BYTE y, OBJECTID target creature (OBJECT_INVALID or
# own oid = self) -> RequestBuy + CNWSStore::SellItem
# into grid (x, y); 2 sell - OBJECTID item ->
# RequestSell + CNWSStore::AcquireItem; 4/5 read one
# BYTE into the GUI state (+4, clearing +5 / +5 - panel
# selectors, semantics unpinned); 6 close -
# CNWSPlayerStoreGUI::CloseStore, empty body; 7
# identify - OBJECTID item -> PayToIdentifyItem.
# Buy/sell answer (7, 3) ConfirmTransaction
# (@0x5bde60): OBJECTID item + INT store gold (field
# +0x384, -1 = unlimited). The sender's success int is
# NOT written - the gold delta / inventory is the
# witness, not the confirm alone. Panel (7, 4) header:
# BYTE page, SHORT sell rate, BYTE buy rate, BYTE
# field+0x374, INT +0x388, INT +0x38c, INT gold, BOOL
# +0x370, BOOL 1, then conditional INT lists (counts
# +0x398/+0x3a8) - the tail is kept raw. Item contents
# ride the repository update in the (5, 1) stream,
# still undecoded. Nothing here is live-verified.


def build_store_buy(item_id: int, x: int = 0, y: int = 0,
                    target_id: int = OBJECT_INVALID) -> bytes:
    """Store buy (7, 1): OBJECTID item, BYTE x, BYTE y
    (destination inventory grid), OBJECTID target
    creature (OBJECT_INVALID = self). The store is
    whichever one the server has open for the player.
    Length-fielded, trailing zero byte."""
    return build_message(
        0x07, 0x01,
        struct.pack("<I", _oid_field('item_id', item_id))
        + bytes([_byte_field('x', x), _byte_field('y', y)])
        + struct.pack("<I", _oid_field('target_id', target_id))
        + b"\x00")


def build_store_sell(item_id: int) -> bytes:
    """Store sell (7, 2): OBJECTID item only; the open
    store is implicit. Length-fielded, trailing zero.
    Refusal feedbacks from RequestSell @0x469bf0:
    251 = store will not buy this base item type
    (GetIsRestrictedBuyItem), 250 = stolen item and
    store does not buy stolen, 99/100/101 = item-flag
    refusals. A 251 is the verb working, not a wire
    failure - sell a type the store buys."""
    return build_message(
        0x07, 0x02,
        struct.pack("<I", _oid_field('item_id', item_id))
        + b"\x00")


def build_store_panel(minor: int, value: int) -> bytes:
    """Store panel selector (7, 4)/(7, 5): one BYTE
    into the store GUI state. Semantics unpinned
    (panel/category selectors). Trailing zero byte."""
    if minor not in (4, 5):
        raise ValueError("store panel minor must be 4 or 5")
    return build_message(0x07, minor,
                         bytes([_byte_field('value', value)]) + b"\x00")


def build_store_close() -> bytes:
    """Store close (7, 6): empty body, trailing zero."""
    return build_message(0x07, 0x06, b"\x00")


def build_store_identify(item_id: int) -> bytes:
    """Store identify (7, 7): OBJECTID item ->
    PayToIdentifyItem against the open store.
    Length-fielded, trailing zero byte."""
    return build_message(
        0x07, 0x07,
        struct.pack("<I", _oid_field('item_id', item_id))
        + b"\x00")


# ------------------------------------------------------------ barter / trade
#
# Census missing row "player trade" desk leg (2026-12-15,
# lane A). Barter is its own major 0x23 (35), not Input.
# Wire forms pinned from the client senders
# CNWCMessage::SendPlayerToServerBarter* and cross-checked
# against the server handlers
# CNWSMessage::HandlePlayerToServerBarter_* (dispatcher
# minors <= 0x0D) in the local nwmain-linux build; the
# spike-binary handler addresses are in INTERACT.md
# (lane-4 pass). Client -> server minors:
#   1  StartBarter: OBJECTID recipient, OBJECTID
#      initiator. The server reads both and passes them
#      to CNWSCreature::StartBarter(recipient, initiator,
#      0): the FIRST oid is the trade partner (equal to
#      own oid -> INVALIDTARGET reject; resolved creature
#      is busy-recipient / invitations-ignored checked).
#      The second oid is stored but never read by
#      StartBarter; the GUI client writes its own oid.
#   3  CloseBarter: BOOL (client hardcodes true).
#   5  AddItem: OBJECTID item, BYTE x, BYTE y (barter
#      grid position; CNWSBarter MAX_WIDTH 3, MAX_HEIGHT
#      10, so x 0-2 / y 0-9 in the GUI grid).
#   6  RemoveItem: OBJECTID item, BYTE x, BYTE y.
#   7  LockList: BOOL locked.
#   9  AcceptTrade: BOOL accepted.
#   12 Window: BOOL (barter window open/close notice).
#   13 MoveItem: OBJECTID item, BYTE x, BYTE y.
# BOOLs ride the fragment byte (fragment_byte), exactly
# as the GUI senders WriteBOOL them; OID/BYTE bodies
# carry the usual trailing zero byte. Server replies
# (same major): 2 StartBarter OBJECTID + OBJECTID,
# 4 CloseBarter BOOL, 8 LockList BOOL + BOOL,
# 10 AcceptTrade BOOL + BOOL, 11 Reject BYTE + BYTE +
# OBJECTID (reason bytes below; the second BYTE is the
# sender constant 1 in every StartBarter reject path
# read). Add/remove/move have no dedicated reply sender;
# the item lists ride the (5, 1) repository stream.
# State bits (CNWSBarter::GetState): initiator locked 1,
# initiator accepted 2, recipient locked 4, recipient
# accepted 8. Nothing here is live-verified yet: the
# witness is a two-seat trade (start reply (35, 2) or
# reject (35, 11), then item transfer in both
# inventories after lock + accept on both sides).

BARTER_MAJOR = 0x23
BARTER_MINOR_START = 1
BARTER_MINOR_CLOSE = 3
BARTER_MINOR_ADD_ITEM = 5
BARTER_MINOR_REMOVE_ITEM = 6
BARTER_MINOR_LOCK_LIST = 7
BARTER_MINOR_ACCEPT = 9
BARTER_MINOR_WINDOW = 12
BARTER_MINOR_MOVE_ITEM = 13

BARTER_REPLY_START = 2
BARTER_REPLY_CLOSE = 4
BARTER_REPLY_LOCK_LIST = 8
BARTER_REPLY_ACCEPT = 10
BARTER_REPLY_REJECT = 11

# CNWSBarter::STARTBARTER_REJECTION_* byte values.
BARTER_REJECT_REASONS = {
    1: "invalid_target",
    2: "busy_recipient",
    3: "busy_initiator",
    4: "recipient_reject",
    5: "too_far_away",
    6: "associate",
}


def build_barter_start(recipient_id: int,
                       initiator_id: int = OBJECT_INVALID
                       ) -> bytes:
    """Barter start (35, 1): OBJECTID recipient (the
    trade partner; own oid draws an INVALIDTARGET
    reject), OBJECTID initiator (own oid in the GUI
    client; unread server-side - the OBJECT_INVALID
    initiator default is deliberate for that reason,
    #328). Trailing zero byte. The documented reject
    shapes are refused here instead of drawing a
    server INVALIDTARGET: recipient OBJECT_INVALID
    (either spelling) or recipient == initiator."""
    recipient = _oid_field('recipient_id', recipient_id)
    initiator = _oid_field('initiator_id', initiator_id)
    if recipient in (OBJECT_INVALID, 0xFFFFFFFF):
        raise ValueError(
            "recipient_id must be a trade partner, "
            f"got {recipient_id!r}")
    if initiator not in (OBJECT_INVALID, 0xFFFFFFFF) \
            and recipient == initiator:
        raise ValueError(
            "recipient_id must differ from initiator_id "
            "(self-trade draws INVALIDTARGET)")
    return build_message(
        BARTER_MAJOR, BARTER_MINOR_START,
        struct.pack("<II", recipient, initiator) + b"\x00")


def build_barter_close() -> bytes:
    """Barter close (35, 3): BOOL true, as the GUI
    sender hardcodes it (fragment byte)."""
    return build_message(
        BARTER_MAJOR, BARTER_MINOR_CLOSE,
        bytes([fragment_byte([True])]))


def _build_barter_item(minor: int, item_id: int,
                       x: int, y: int) -> bytes:
    # Grid-bounded, not BYTE-bounded (#328): CNWSBarter
    # MAX_WIDTH 3 / MAX_HEIGHT 10; add/remove/move have
    # no reply, so an off-grid cell would present as a
    # sent verb with no witness of the refusal.
    return build_message(
        BARTER_MAJOR, minor,
        struct.pack("<I", _oid_field('item_id', item_id))
        + bytes([_bounded_field('x', x, 0, 2),
                 _bounded_field('y', y, 0, 9)])
        + b"\x00")


def build_barter_add_item(item_id: int, x: int = 0,
                          y: int = 0) -> bytes:
    """Barter add item (35, 5): OBJECTID item, BYTE x,
    BYTE y barter-grid position (grid is 3 wide, 10
    tall). The item must be in own inventory and a
    barter must be open. Trailing zero byte."""
    return _build_barter_item(BARTER_MINOR_ADD_ITEM,
                              item_id, x, y)


def build_barter_remove_item(item_id: int, x: int = 0,
                             y: int = 0) -> bytes:
    """Barter remove item (35, 6): OBJECTID item,
    BYTE x, BYTE y. Trailing zero byte."""
    return _build_barter_item(BARTER_MINOR_REMOVE_ITEM,
                              item_id, x, y)


def build_barter_move_item(item_id: int, x: int = 0,
                           y: int = 0) -> bytes:
    """Barter move item (35, 13): OBJECTID item,
    BYTE x, BYTE y (new grid position). Trailing zero."""
    return _build_barter_item(BARTER_MINOR_MOVE_ITEM,
                              item_id, x, y)


def build_barter_lock_list(locked: bool = True) -> bytes:
    """Barter lock list (35, 7): BOOL locked (fragment
    byte). Both sides lock before either can accept."""
    return build_message(
        BARTER_MAJOR, BARTER_MINOR_LOCK_LIST,
        bytes([fragment_byte([locked])]))


def build_barter_accept(accepted: bool = True) -> bytes:
    """Barter accept trade (35, 9): BOOL accepted
    (fragment byte). The transfer fires when both
    sides have locked and accepted."""
    return build_message(
        BARTER_MAJOR, BARTER_MINOR_ACCEPT,
        bytes([fragment_byte([accepted])]))


def build_barter_window(open_: bool = True) -> bytes:
    """Barter window notice (35, 12): BOOL (fragment
    byte), the GUI open/close notification."""
    return build_message(
        BARTER_MAJOR, BARTER_MINOR_WINDOW,
        bytes([fragment_byte([open_])]))


def parse_barter_reply(minor: int, body: bytes):
    """Parse a server barter reply body (major 35).
    Returns a dict naming the reply kind, or None for
    an unpinned minor / short body. BOOLs ride the
    fragment byte: first BOOL at mask 0x10, second at
    0x08 (fragment_byte order)."""
    # Exact length + fragment bitpos per kind (#328):
    # trailing garbage / non-fragment tails return None
    # instead of a witness-shaped dict.
    if not isinstance(body, (bytes, bytearray)) \
            or not isinstance(minor, int) \
            or isinstance(minor, bool):
        return None
    if minor == BARTER_REPLY_START:
        if len(body) != 8:
            return None
        return {"kind": "start",
                "object_id": int.from_bytes(
                    body[0:4], "little"),
                "other_id": int.from_bytes(
                    body[4:8], "little"),
                "raw": bytes(body).hex()}
    if minor == BARTER_REPLY_CLOSE:
        if len(body) != 1:
            return None
        bools = _fragment_bools(body[0], 1)
        if bools is None:
            return None
        return {"kind": "close",
                "flag": bools[0],
                "fragment": body[0], "raw": bytes(body).hex()}
    if minor in (BARTER_REPLY_LOCK_LIST,
                 BARTER_REPLY_ACCEPT):
        if len(body) != 1:
            return None
        bools = _fragment_bools(body[0], 2)
        if bools is None:
            return None
        return {"kind": ("lock_list"
                         if minor == BARTER_REPLY_LOCK_LIST
                         else "accept"),
                "flags": bools,
                "fragment": body[0], "raw": bytes(body).hex()}
    if minor == BARTER_REPLY_REJECT:
        if len(body) != 6:
            return None
        return {"kind": "reject",
                "reason": body[0],
                "reason_name": BARTER_REJECT_REASONS.get(
                    body[0], f"reason_{body[0]}"),
                "byte2": body[1],
                "object_id": int.from_bytes(
                    body[2:6], "little"),
                "raw": bytes(body).hex()}
    return None


def parse_store_confirm(body: bytes):
    """Parse a (7, 3) ConfirmTransaction body:
    OBJECTID item + INT store gold (-1 unlimited).
    No success flag is written (see section note).
    Returns {object_id, store_gold, raw} or None.
    Exact length, and gold below -1 (only -1 =
    unlimited is documented) is malformed (#328)."""
    if not isinstance(body, (bytes, bytearray)) \
            or len(body) != 8:
        return None
    gold = int.from_bytes(body[4:8], "little", signed=True)
    if gold < -1:
        return None
    return {"object_id": int.from_bytes(body[0:4], "little"),
            "store_gold": gold,
            "raw": bytes(body).hex()}


def parse_store_open(body: bytes):
    """Parse a (7, 4) open-store panel header: BYTE
    page, SHORT sell rate, BYTE buy rate, BYTE
    field_374, INT field_388, INT field_38c, INT
    store gold, then BOOLs + conditional INT lists
    kept raw in tail and marked tail_unparsed: its
    conditional-list counts are not cross-checked
    against its length (#328). The named header ends
    at byte 17 and the two BOOLs ride at least one
    fragment byte, so the true minimum is 18.
    Returns None when too short or gold < -1."""
    if not isinstance(body, (bytes, bytearray)) \
            or len(body) < 18:
        return None
    gold = int.from_bytes(body[13:17], "little", signed=True)
    if gold < -1:
        return None
    return {"page": body[0],
            "sell_rate": int.from_bytes(
                body[1:3], "little", signed=True),
            "buy_rate": body[3],
            "field_374": body[4],
            "field_388": int.from_bytes(
                body[5:9], "little", signed=True),
            "field_38c": int.from_bytes(
                body[9:13], "little", signed=True),
            "store_gold": gold,
            "tail": bytes(body[17:]).hex(),
            "tail_unparsed": True,
            "raw": bytes(body).hex()}


# ------------------------------------------------------------ inventory
#
# Census #42 desk leg (INTERACT.md, inventory pass):
# HandlePlayerToServerInventoryMessage @0x65db80, major
# 12, minor jump table 0xb4d600 (minors > 13 and the
# even minors 0/2/4/6/8/10 are no-ops). Cases, reads in
# handler order: 1 equip - OBJECTID item, OBJECTID
# creature (OBJECT_INVALID or the familiar oid =
# self/familiar), DWORD slot -> AddEquipItemActions;
# 3 drop - OBJECTID item, 3 FLOAT (drop position) ->
# AddDropItemActions; 5 pickup (loot pass); 7 unequip
# - OBJECTID item, OBJECTID creature, BYTE x, BYTE y
# (destination grid) -> AddUnequipActions; 9 repository
# move - OBJECTID object, OBJECTID repository, BYTE x,
# BYTE y -> AddRepositoryMoveActions; 11 equip/unequip
# toggle - OBJECTID item, BOOL has-swap, [OBJECTID swap
# item] (BOOL rides the trailing bit byte, mask 0x80;
# server equips an inventory item / unequips a slotted
# one, swap item is the displaced counterpart); 12 use
# item script - OBJECTID item -> RunScript("itemuse",
# item) with no ownership check in the handler; 13
# learn scroll - OBJECTID item -> LearnScroll(item).
# Replies mirror the minors (senders @0x5b75xx-0x5c1350):
# equip (12, 1) / equip-cancel (12, 2) carry OBJECTID +
# WriteBOOL + DWORD slot; drop 3 / drop-cancel 4 /
# unequip 7 / unequip-cancel 8 / repository-move 9 /
# move-cancel 10 / confirm-drop 15 / learn-scroll 14
# carry OBJECTID + WriteBOOL (parse_oid_flag_reply;
# learn-scroll's BOOL is written 0, not the result).
# GuiInventory (13, x) @0x659970: 1 = BOOL open +
# OBJECTID owner (fragment byte: open 0x90) ->
# CNWSPlayerInventoryGUI::SetOpen/SetOwner; 2 = BYTE
# panel + BOOL -> SetPanel; reply SelectPanel (13, 2)
# is one BYTE. Use-item proper is Input (6, 9)
# @0x666fa0: OBJECTID item, BYTE property index, BOOL
# has-subproperty [BYTE subproperty], BOOL has-target
# [OBJECTID target], BOOL has-position [3 FLOAT] ->
# CNWSCreature::UseItem; the three BOOLs ride the
# fragment byte masks 0x10/0x08/0x04 in read order.
# CORRECTION 2026-12-15 (Lane B, #42): the target is
# NOT discarded. Has-target==1 jumps @0x667004 ->
# @0x6675c5, which ReadOBJECTIDServer-s the target
# and rejoins @0x667013, storing eax into the target
# slot -0xa8(%rbp); has-target==0 stores INVALIDOBJID
# into the same slot. The earlier discard claim
# misread that convergence. UseItem @0x474f20 then
# dispatches on the active property type: 0x0f cast
# spell -> AddItemCastSpellActions, 0x37 ->
# UseSkill(9), 0x46 -> AddTrapActions, 0x50 healer
# kit -> UseSkill(4=Heal, 0, target, Vector, area,
# item, property_index) -> AddHealActions (action
# 0x38). ROOT CAUSE pinned
# 2026-12-11 (Saskia): no position = Vector (0,0,0);
# UseItem @0x474f20 -> AddItemCastSpellActions
# @0x452680 range-checks creature->Vector and queues
# AddMoveToPointAction ahead of the cast when out of
# range - the potion sat behind a walk to the origin.
# Fix shape: targetless use sends position = own
# feet (session defaults it); targeted use may omit
# position - the handler Vector then defaults
# (0,0,0) but the heal/skill branches act on the
# target oid, not the Vector. CONTENTS ride the
# undecoded (5, 1) repository update - these verbs act
# on item oids the caller already knows; listing the
# inventory remains blocked on that record (shared
# #41/#40). Nothing here is live-verified.


def build_inventory_equip(item_id: int, slot: int,
                          creature_id: int = OBJECT_INVALID
                          ) -> bytes:
    """Inventory equip (12, 1): OBJECTID item, OBJECTID
    creature (OBJECT_INVALID = self), DWORD slot.
    Length-fielded, trailing zero byte."""
    return build_message(
        0x0C, 0x01,
        struct.pack("<II", _oid_field('item_id', item_id),
                    _oid_field('creature_id', creature_id))
        + struct.pack("<I", _dword_field('slot', slot))
        + b"\x00")


def build_inventory_drop(item_id: int, x: float,
                         y: float,
                         z: float = 0.0) -> bytes:
    """Inventory drop (12, 3): OBJECTID item, 3 FLOAT
    drop position. x/y are REQUIRED - the old (0, 0)
    default dropped at the area origin, the same
    origin-Vector trap as use_item (below); the session
    defaults them to the seat's own perceived position.
    Length-fielded, trailing zero."""
    return build_message(
        0x0C, 0x03,
        struct.pack("<I", _oid_field('item_id', item_id))
        + struct.pack("<fff", _float_field('x', x),
                      _float_field('y', y),
                      _float_field('z', z)) + b"\x00")


def build_inventory_unequip(item_id: int, x: int = 0,
                            y: int = 0,
                            creature_id: int = OBJECT_INVALID
                            ) -> bytes:
    """Inventory unequip (12, 7): OBJECTID item,
    OBJECTID creature (OBJECT_INVALID = self), BYTE x,
    BYTE y destination grid. Trailing zero byte."""
    return build_message(
        0x0C, 0x07,
        struct.pack("<II", _oid_field('item_id', item_id),
                    _oid_field('creature_id', creature_id))
        + bytes([_byte_field('x', x), _byte_field('y', y)]) + b"\x00")


def build_inventory_repository_move(object_id: int,
                                    repository_id: int,
                                    x: int = 0,
                                    y: int = 0) -> bytes:
    """Repository move (12, 9): OBJECTID object,
    OBJECTID repository, BYTE x, BYTE y grid. The
    repository oid is the DESTINATION owner:
    OBJECT_INVALID = the player's own inventory
    (AIActionRepositoryMove @0x4a4922), a container
    oid = deposit there; the source repository is
    resolved from the item's possessor. Container
    take = (item, OBJECT_INVALID, x, y). Replies
    (12, 9) move / (12, 10) cancel. Length-fielded,
    trailing zero byte."""
    return build_message(
        0x0C, 0x09,
        struct.pack("<II", _oid_field('object_id', object_id),
                    _oid_field('repository_id', repository_id))
        + bytes([_byte_field('x', x), _byte_field('y', y)]) + b"\x00")


def build_inventory_toggle(item_id: int,
                           swap_id: int = None) -> bytes:
    """Equip/unequip toggle (12, 11): OBJECTID item,
    BOOL has-swap (fragment byte, see fragment_byte),
    [OBJECTID swap item]. Server equips an inventory
    item or unequips a slotted one."""
    body = struct.pack("<I", _oid_field('item_id', item_id))
    if swap_id is not None:
        # _oid_field refuses False: a bool sentinel must
        # not pack swap oid 0 with has-swap true (#328).
        body += struct.pack(
            "<I", _oid_field('swap_id', swap_id))
    return build_message(
        0x0C, 0x0B,
        body + bytes([fragment_byte([swap_id is not None])]))


def build_inventory_itemuse(item_id: int) -> bytes:
    """Use-item script (12, 12): OBJECTID item ->
    RunScript("itemuse", item). Trailing zero byte."""
    return build_message(
        0x0C, 0x0C,
        struct.pack("<I", _oid_field('item_id', item_id))
        + b"\x00")


def build_inventory_learn_scroll(item_id: int) -> bytes:
    """Learn scroll (12, 13): OBJECTID item ->
    LearnScroll(item); reply (12, 14). Trailing zero."""
    return build_message(
        0x0C, 0x0D,
        struct.pack("<I", _oid_field('item_id', item_id))
        + b"\x00")


def build_gui_inventory_open(open_: bool = True,
                             owner_id: int = OBJECT_INVALID
                             ) -> bytes:
    """GuiInventory open/close (13, 1): BOOL open
    (fragment byte: open 0x90, close 0x80 -- the
    pre-fix 0x80/0x00 both read as close, which is
    why GRA/GCA never surfaced), OBJECTID owner."""
    return build_message(
        0x0D, 0x01,
        struct.pack("<I", _oid_field('owner_id', owner_id))
        + bytes([fragment_byte([open_])]))


def build_gui_inventory_panel(panel: int,
                              flag: bool = False) -> bytes:
    """GuiInventory panel (13, 2): BYTE panel, BOOL
    (fragment byte) -> SetPanel."""
    return build_message(
        0x0D, 0x02,
        bytes([_byte_field('panel', panel), fragment_byte([flag])]))


def build_input_use_item(item_id: int, property_index: int = 0,
                         subproperty: int = None,
                         target_id: int = None,
                         position: tuple = None) -> bytes:
    """UseItem (6, 9): OBJECTID item, BYTE property
    index, BOOL has-subproperty [BYTE], BOOL has-target
    [OBJECTID], BOOL has-position [3 FLOAT]; BOOLs ride
    the fragment byte (see fragment_byte).

    position is REQUIRED for targetless use (own feet
    for a self-use): root cause pinned 2026-12-11
    (Saskia, desk) - with
    no position the handler @0x666fa0 defaults the
    Vector to (0, 0, 0), CNWSCreature::UseItem
    @0x474f20 passes it to AddItemCastSpellActions
    @0x452680, the creature->Vector distance exceeds
    the item spell's range, and AddMoveToPointAction
    @0x452e21 queues AHEAD of the cast - a walk protocol
    seats never drain, so the potion never fires.
    Sending position=own feet keeps it in range.

    target_id IS preserved by the handler (correction
    2026-12-15, #42): has-target==1 reads the OBJECTID
    @0x6675c5 and stores it as UseItem's target;
    has-target==0 stores OBJECT_INVALID. A healer kit
    (active property type 0x50) therefore heals the
    named target via UseSkill(Heal) -> AddHealActions;
    feedback 55+56 with no consumption is the
    target-at-full-HP refusal (AIActionHeal
    @0x4c31b7), not a discarded target.

    position may be omitted only when target_id is
    given (target-only form, has-position BOOL 0).
    Targetless use still requires position: omitting
    it defaults the handler Vector to (0, 0, 0) and
    queues the item cast behind a walk to the origin
    that never drains."""
    if position is None and target_id is None:
        raise ValueError(
            "use_item position is required for targetless "
            "use (own feet, [x, y, z]): omitting it "
            "defaults the handler Vector to (0, 0, 0) and "
            "queues the item cast behind a walk to the "
            "origin that never drains; pass target_id "
            "for the target-only form")
    if position is not None:
        position = _vec3_field('position', position)
    body = (struct.pack("<I", _oid_field('item_id', item_id))
            + bytes([_byte_field('property_index', property_index)]))
    if subproperty is not None:
        body += bytes([_byte_field('subproperty', subproperty)])
    if target_id is not None:
        # _oid_field refuses False: it must not satisfy
        # the position-or-target gate as oid 0 (#328).
        body += struct.pack(
            "<I", _oid_field('target_id', target_id))
    if position is not None:
        body += struct.pack("<fff", *position)
    return build_message(
        0x06, 0x09,
        body + bytes([fragment_byte(
            [subproperty is not None,
             target_id is not None,
             position is not None])]))


def parse_inventory_equip_reply(body: bytes):
    """Parse a (12, 1) equip / (12, 2) equip-cancel
    body: OBJECTID item + WriteBOOL + DWORD slot.
    Main region first (oid + slot), fragment byte last
    (BOOL at mask 0x10, as parse_oid_flag_reply).
    Returns {object_id, flag, fragment, slot, raw}
    or None when malformed (exact length + fragment
    bitpos, #328)."""
    if not isinstance(body, (bytes, bytearray)) \
            or len(body) != 9:
        return None
    bools = _fragment_bools(body[8], 1)
    if bools is None:
        return None
    return {"object_id": int.from_bytes(body[0:4], "little"),
            "flag": bools[0],
            "fragment": body[8],
            "slot": int.from_bytes(body[4:8], "little"),
            "raw": bytes(body).hex()}


# ---------------------------------------------------------------- dialog
#
# The dialog lane (INTERACT.md passes 16-19): the conversation
# opens server-side (Dialog (6, 0x08) queues action 24, event 7
# fires the target's OnConversation -> BeginConversation ->
# StartDialog); the server then sends the entry on (20, 1) and
# the reply list on (20, 2); the client answers on (20, 3)
# with the reply's index in the entry's FULL RepliesList
# (pass 18 proved it live: a visible-position send lands one
# slot early wherever a gated reply precedes it).


def _dialog_body(body, what):
    """Shared body coercion for the dialog parsers (#331):
    bytes-like, or a strict hex string (no whitespace, even
    length). Anything else is a named ValueError, so callers
    catching ValueError for malformed frames see every bad
    input shape, not TypeError/struct.error leaks."""
    if isinstance(body, (bytes, bytearray, memoryview)):
        return bytes(body)
    if isinstance(body, str):
        if len(body) % 2 or any(
                c not in "0123456789abcdefABCDEF" for c in body):
            raise ValueError(
                "%s body is not strict hex" % what)
        return bytes.fromhex(body)
    raise ValueError("%s body is not bytes or hex: %s"
                     % (what, type(body).__name__))


def _dialog_text(raw, what):
    """Strict UTF-8 for dialog witness text (#331): lossy
    replacement decoding collapses distinct wire texts to
    one witness string, so invalid bytes refuse."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("%s text is not valid UTF-8" % what) from exc


def _dialog_reply_pairs(body, off, count, what, seen_slots):
    """Walk count (len, text, slot-index) reply records.
    Slots must be strictly increasing within the list and
    distinct across visible+gated (seen_slots): a duplicate
    aliases the witness text onto another reply send.
    Empty text refuses. Returns (pairs, new_off)."""
    pairs = []
    prev = None
    for _ in range(count):
        if off + 4 > len(body):
            raise ValueError(
                "dialog replies frame truncated at %s reply" % what)
        ln = struct.unpack_from("<I", body, off)[0]
        if off + 8 + ln > len(body):
            raise ValueError(
                "dialog replies frame truncated in %s reply text"
                % what)
        txt = _dialog_text(body[off + 4:off + 4 + ln],
                           "dialog %s reply" % what)
        if not txt:
            raise ValueError(
                "dialog %s reply text is empty" % what)
        idx = struct.unpack_from("<I", body, off + 4 + ln)[0]
        if prev is not None and idx <= prev:
            raise ValueError(
                "dialog %s reply slot indices not increasing: "
                "%d after %d" % (what, idx, prev))
        if idx in seen_slots:
            raise ValueError(
                "dialog reply slot index %d duplicated" % idx)
        seen_slots.add(idx)
        prev = idx
        pairs.append((idx, txt))
        off += 8 + ln
    return pairs, off


def _dialog_fragment_len(total_replies):
    """Fragment bytes the sender wrote for a (20, 2) frame:
    3 leading bits + 2 header BOOLs + 1 locstring BOOL per
    stored reply (visible, then gated)."""
    return (3 + 2 + total_replies + 7) // 8


def _dialog_check_tail(body, off, total_replies):
    """One trailing-length rule for both replies parsers
    (#331): the declared body carries exactly 1 fragment
    byte, the extended wire body carries all of them
    (pass 23). Any other length -- longer, or an
    intermediate short body that is neither form -- is
    malformed, never silently ignored or misread as
    declared-only truncation."""
    frag_len = len(body) - off
    need = _dialog_fragment_len(total_replies)
    if frag_len not in (1, need):
        raise ValueError(
            "dialog replies fragment section %d bytes for %d "
            "stored replies (declared 1, extended %d)"
            % (frag_len, total_replies, need))
    return body[off]


def parse_dialog_replies_frame(body, expected_player_oid=None):
    """Parse a (20, 2) dialog-replies frame body (pass 19,
    corrected -- pass 17 parse was shifted one DWORD by a
    missing header field). Layout (CNWSMessage::
    SendServerToPlayerDialogReplies @0x5b6280, built by
    CNWSDialog::SendDialogReplies @0x653970): DWORD
    entry_index, OBJECTID player, DWORD visible-count,
    DWORD gated-count, then per visible reply: DWORD len,
    text bytes, DWORD slot-index -- the reply index in the
    entry FULL RepliesList, the value the (20, 3) send
    takes. Gated replies whose +0x2c is set follow as the
    same (len, text, slot-index) records (#331: walked and
    returned, never decoded as fragment bytes). Then the
    CNWMessage FRAGMENT section (pass 22/23): declared
    body carries frag[0] only, extended wire body carries
    every fragment byte; both lengths accept, no other.
    The header player OID must be nonzero and match
    expected_player_oid when given, so a frame addressed
    to another seat never parses as this seat list.
    Accepts bytes-like or strict hex. Returns
    (entry_index, [(slot, text)] visible,
    [(slot, text)] gated, tail_byte frag[0]).
    Raises ValueError on any malformed body."""
    body = _dialog_body(body, "dialog replies frame")
    if len(body) < 17:
        raise ValueError("dialog replies frame too short: %d bytes"
                         % len(body))
    entry_index, player, count, gated_count = \
        struct.unpack_from("<IIII", body, 0)
    if not player:
        raise ValueError("dialog replies player oid is zero")
    if expected_player_oid is not None \
            and player != expected_player_oid:
        raise ValueError(
            "dialog replies player oid %#x does not match "
            "expected %#x" % (player, expected_player_oid))
    seen = set()
    replies, off = _dialog_reply_pairs(
        body, 16, count, "visible", seen)
    gated, off = _dialog_reply_pairs(
        body, off, gated_count, "gated", seen)
    tail = _dialog_check_tail(body, off, count + gated_count)
    return entry_index, replies, gated, tail


def parse_dialog_replies_fragment(body):
    """Decode the CNWMessage FRAGMENT section of a (20, 2)
    dialog-replies frame body (pass 23). Stream: 3 leading
    zero bits, 2 header BOOLs, then 1 locstring BOOL per
    stored reply in write order (visible, then gated --
    #331 accounting covers gated replies, so the bitpos
    check applies whether or not gated replies are stored).
    frag[0] top 3 bits are bitpos (B mod 8). Declared-only
    body (1 fragment byte): BOOLs past its end come back
    None, named truncation; extended body carries all
    fragment bytes. Intermediate lengths refuse (see
    _dialog_check_tail). Returns (bitpos, header_bools,
    locstring_bools) with locstring_bools for the visible
    replies. Raises ValueError on a malformed body."""
    body = _dialog_body(body, "dialog replies frame")
    _, replies, gated, _ = parse_dialog_replies_frame(body)
    count = len(replies)
    total = count + len(gated)
    off = 16
    for _idx, _txt in replies + gated:
        ln = struct.unpack_from("<I", body, off)[0]
        off += 8 + ln
    frag = body[off:]
    _dialog_check_tail(body, off, total)
    bitpos = frag[0] >> 5
    if bitpos != (3 + 2 + total) % 8:
        raise ValueError("dialog replies fragment bitpos mismatch: "
                         "%d for %d stored replies"
                         % (bitpos, total))

    def _bit(s):
        if s // 8 >= len(frag):
            return None
        return (frag[s // 8] >> (7 - (s % 8))) & 1

    header = (_bit(3), _bit(4))
    locstring = [_bit(5 + i) for i in range(count)]
    return bitpos, header, locstring


def parse_dialog_reply_echo_frame(body):
    """Parse a (9, 12) dialog-reply-echo frame body (pass 21,
    live-verified 2026-12-08 against two Celie captures).
    Layout (SendServerToPlayerChatMultiLang_Helper
    @0x5b0ae0, channel 8): OBJECTID speaker written TWICE,
    plain length-prefixed CExoString (u32 len + reply text
    verbatim), 16-byte CResRef (empty/zero for Celie
    replies), OBJECTID target (high bit set), 1 trailing
    FRAGMENT byte: bitpos 5, locstring BOOL 0, Helper
    BOOL 0, low bits stale padding. Total 33 + len(text).
    Documented constants validate (#331): nonzero speaker,
    high-bit target, nonempty strict-UTF-8 text, resref
    all-NUL or strict resref charset with NUL padding
    (junk after the first NUL refuses), tail bitpos/BOOLs.
    Accepts bytes-like or strict hex. Returns
    (speaker_oid, text, resref_bytes, target_oid, tail).
    Raises ValueError on any malformed body."""
    body = _dialog_body(body, "dialog reply echo frame")
    if len(body) < 33:
        raise ValueError("dialog reply echo frame too short: %d bytes"
                         % len(body))
    oid1, oid2 = struct.unpack_from("<II", body, 0)
    if oid1 != oid2:
        raise ValueError("dialog reply echo speaker oids differ")
    if not oid1:
        raise ValueError("dialog reply echo speaker oid is zero")
    (ln,) = struct.unpack_from("<I", body, 8)
    if 8 + 4 + ln + 16 + 4 + 1 != len(body):
        raise ValueError("dialog reply echo length mismatch: "
                         "len field %d, body %d" % (ln, len(body)))
    text = _dialog_text(body[12:12 + ln], "dialog reply echo")
    if not text:
        raise ValueError("dialog reply echo text is empty")
    resref = body[12 + ln:12 + ln + 16]
    nul = resref.find(b"\x00")
    head = resref if nul < 0 else resref[:nul]
    if (nul >= 0 and any(resref[nul:])) or any(
            chr(c) not in
            "abcdefghijklmnopqrstuvwxyz"
            "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_"
            for c in head):
        raise ValueError("dialog reply echo resref malformed: %r"
                         % (resref,))
    (target_oid,) = struct.unpack_from("<I", body, 12 + ln + 16)
    if not target_oid & 0x80000000:
        raise ValueError(
            "dialog reply echo target oid %#x lacks high bit"
            % target_oid)
    tail = body[12 + ln + 16 + 4]
    if tail >> 5 != 5 or tail & 0x18:
        raise ValueError(
            "dialog reply echo fragment tail %#04x is not "
            "bitpos 5 with both BOOLs 0" % tail)
    return oid1, text, resref, target_oid, tail


def parse_dialog_entry_frame(body, expected_target_oid=None,
                             expected_player_oid=None):
    """Parse a (20, 1) dialog-entry frame body: OBJECTID
    target twice (high bit set), OBJECTID player, DWORD
    len, text bytes, 1 FRAGMENT byte (bitpos 4, locstring
    BOOL 0, low 4 bits stale -- 0x80/0x81/0x83/0x84 seen
    on Celie entries). Exact length 16 + len + 1 (#331:
    truncated text and trailing garbage both refuse, the
    header OIDs validate and bind to the expected values
    when given). Accepts bytes-like or strict hex.
    Returns the entry text. Raises ValueError on any
    malformed body."""
    body = _dialog_body(body, "dialog entry frame")
    if len(body) < 17:
        raise ValueError("dialog entry frame too short: %d bytes"
                         % len(body))
    target, target2, player = struct.unpack_from("<III", body, 0)
    if target != target2:
        raise ValueError("dialog entry header target oids differ")
    if not target & 0x80000000:
        raise ValueError(
            "dialog entry target oid %#x lacks high bit" % target)
    if not player:
        raise ValueError("dialog entry player oid is zero")
    if expected_target_oid is not None \
            and target != expected_target_oid:
        raise ValueError(
            "dialog entry target oid %#x does not match "
            "expected %#x" % (target, expected_target_oid))
    if expected_player_oid is not None \
            and player != expected_player_oid:
        raise ValueError(
            "dialog entry player oid %#x does not match "
            "expected %#x" % (player, expected_player_oid))
    ln = struct.unpack_from("<I", body, 12)[0]
    if 16 + ln + 1 != len(body):
        raise ValueError(
            "dialog entry length mismatch: len field %d, "
            "body %d" % (ln, len(body)))
    tail = body[16 + ln]
    if tail >> 5 != 4 or tail & 0x10:
        raise ValueError(
            "dialog entry fragment tail %#04x is not "
            "bitpos 4 with locstring BOOL 0" % tail)
    return _dialog_text(body[16:16 + ln], "dialog entry")


# ------------------------------------------------------- input / cast + rest
#
# The casting/resting lane (CAST_REST_RESEARCH.md): the
# same Input dispatcher (HandlePlayerToServerInputMessage
# @0x6655b0), same family rules - length-fielded form
# with the trailing zero byte, overflow/underflow gate.
# Rest is LIVE-PROVEN (2026-12-06 probe: both the
# length-fielded form below and the bare b"p\\x06\\x0d"
# drew "You have begun to rest" from the spike).
# Cast / memorize / SLA builders are spec-pinned from
# the research doc and NOT yet live-probed.

#: CastSpell (6, 0x12) flags byte bits (spec).
CAST_FLAG_HAS_TARGET = 0x01
CAST_FLAG_HAS_POSITION = 0x02
CAST_FLAG_SPONTANEOUS = 0x04

# #334 named caps for the cast/memorize enum fields: a
# creature carries at most 3 classes, spell/domain levels
# run 0..9, metamagic is the 6-bit mask (empower/extend/
# maximize/quicken/silent/still = 0x01..0x20), memorized
# slots per level stay well under 64, and an SLA caster
# level of 0 (or past any creature level) ships a talent
# that cannot land. spell_target_type stays WORD-wide: it
# is compared for equality against the spell's own uint16
# (CNWSpell+0x50; proven value 43), so no small cap is
# pinned builder-side.
_CAST_MULTI_CLASS_MAX = 2
_CAST_SPELL_LEVEL_MAX = 9
_CAST_META_TYPE_MAX = 0x3F
_CAST_SPELL_SLOT_MAX = 63
_SLA_CASTER_LEVEL_MAX = 60


def _cast_flags(flags, allowed, verb):
    """Validate cast/SLA flags before any bit test (#334):
    the without-flag guards used to bit-test the raw
    argument, so flags="x" raised bare TypeError, True
    passed as HAS_TARGET, and unknown bits shipped to a
    handler that pins only the allowed set."""
    flags = _byte_field("flags", flags)
    if flags & ~allowed:
        raise ValueError(
            f"{verb} flags has unknown bits "
            f"0x{flags & ~allowed:02x} (allowed "
            f"0x{allowed:02x}), got {flags!r}")
    return flags


def _cast_target(verb, flags, target, position):
    """Validate the flag-gated target/position pair (#334):
    target through _oid_field (no masking past u32, bool
    refused), position through _vec3_field (exactly three
    finite floats), and HAS_TARGET with an OBJECT_INVALID
    target but no position refused -- that shape fires at
    the area origin (0, 0, 0) with nothing naming it.
    Returns (oid_or_None, vec3_or_None) to pack."""
    if target is not None and not flags & CAST_FLAG_HAS_TARGET:
        raise ValueError(
            f"{verb} target given without HAS_TARGET flag "
            "(0x1) - it would be silently dropped")
    if position is not None \
            and not flags & CAST_FLAG_HAS_POSITION:
        raise ValueError(
            f"{verb} position given without HAS_POSITION "
            "flag (0x2) - it would be silently dropped")
    oid = vec = None
    if flags & CAST_FLAG_HAS_TARGET:
        if target is None:
            raise ValueError(
                f"{verb} flags HAS_TARGET needs target")
        oid = _oid_field("target", target)
    if flags & CAST_FLAG_HAS_POSITION:
        if position is None:
            raise ValueError(
                f"{verb} flags HAS_POSITION needs position")
        vec = _vec3_field("position", position)
    if oid in (OBJECT_INVALID, 0xFFFFFFFF) and vec is None:
        raise ValueError(
            f"{verb} HAS_TARGET with OBJECT_INVALID target "
            "and no HAS_POSITION would fire at the area "
            "origin (0, 0, 0); name a position or a target")
    return oid, vec


def build_input_rest() -> bytes:
    """Rest (6, 0x0D): empty body - the handler case
    @0x6674d3 performs zero reads and calls
    CNWSCreature::Rest(0, 0). Length-fielded with the
    trailing zero byte. Live-proven 2026-12-06: the
    spike answered "You have begun to rest". Rest is a
    process, not an instant - the wire completion witness
    is the (18, 0x0B) feedback 19 (REST_FINISHED_REST),
    ~11.6 s after the begin on this module (probe,
    twice); the .bic after logout stays ground truth for
    HP and spell uses restored. Do NOT wait on the
    (51, 4) CutsceneFadeFromBlack as a completion signal
    - it is script-sent (cs_rest's 25 s fade-up failsafe
    is the likely source) and arrives ~13.5 s after the
    finish feedback."""
    return build_message(0x06, 0x0D, b"\x00")


def build_input_cast_spell(spell_id: int, multi_class: int,
                           domain_level: int = 0,
                           meta_type: int = 0, flags: int = 0,
                           target: int = None,
                           position: tuple = None,
                           spell_target_type: int = 0) -> bytes:
    """CastSpell (6, 0x12): DWORD spell_id, BYTE
    multi_class (class-list index), BYTE domain_level,
    BYTE meta_type (metamagic), BYTE flags (0x1
    HAS_TARGET, 0x2 HAS_POSITION, 0x4 SPONTANEOUS),
    OBJECTID target only if flags & 0x1, Vector
    position only if flags & 0x2, WORD
    spell_target_type. Spec order per niv's
    registry; binary cross-check @0x6656a0 agrees
    (ReadDWORD, 4 x ReadBYTE, ReadWORD, then the
    overflow/underflow gate). A flags=0 self-cast
    still reads the WORD - start at 0. Refusals are
    silent or feedback messages; there is no deny
    frame, so witnesses must not wait for one.
    target/position supplied WITHOUT their flag raise:
    they would be silently dropped off the wire, the
    same silent-default family as the use_item origin
    Vector (2026-12-11 audit)."""
    flags = _cast_flags(
        flags,
        CAST_FLAG_HAS_TARGET | CAST_FLAG_HAS_POSITION
        | CAST_FLAG_SPONTANEOUS, "cast")
    oid, vec = _cast_target("cast", flags, target, position)
    body = (struct.pack("<I", _dword_field('spell_id', spell_id))
            + bytes([_bounded_field(
                         'multi_class', multi_class,
                         0, _CAST_MULTI_CLASS_MAX),
                     _bounded_field(
                         'domain_level', domain_level,
                         0, _CAST_SPELL_LEVEL_MAX),
                     _bounded_field(
                         'meta_type', meta_type,
                         0, _CAST_META_TYPE_MAX),
                     flags]))
    if oid is not None:
        body += struct.pack("<I", oid)
    if vec is not None:
        body += struct.pack("<fff", *vec)
    body += struct.pack("<H", _word_field('spell_target_type', spell_target_type))
    return build_message(0x06, 0x12, body + b"\x00")


def build_input_cast_spell_like_ability(
        spell_id: int, caster_level: int, flags: int = 0,
        target: int = None, position: tuple = None) -> bytes:
    """CastSpellLikeAbility (6, 0x23): DWORD spell_id,
    BYTE caster_level, BYTE flags (same bits as cast),
    [OBJECTID], [Vector]. Handler pinned in the server
    binary (HandlePlayerToServerInputMessage block
    @0x6664b8, 2026-12-15): ReadDWORD, 2x ReadBYTE,
    flag 0x1 reads an OBJECTID (ReadOBJECTIDServer
    @0x6675b2), flag 0x2 reads FLOATx3 inline, then the
    overflow/underflow gate, GetSpell validation,
    ActionManager(1), and AddUseTalentOnObjectActions
    (talent 0, spell, target, category 0xfe, item
    INVALID, caster_level) - or AddUseTalentAtLocation
    Actions when the target is OBJECT_INVALID
    (0x7f000000, the no-target default), with the
    position defaulting to (0, 0, 0). Category 0xfe
    lands in AddCastSpellActions @0x463438:
    GetIsInSpellLikeAbilityList(spell_id) must pass or
    the cast is refused pre-queue, silently. So this
    is the TRUE spell-like path only: the spell must
    sit in the creature's SpecAbilityList (GFF list
    read in ReadStatsFromGff; entries Spell /
    SpellFlags / SpellCasterLevel). Item "Cast Spell"
    properties are NOT in that list and are refused
    here - item casts and potions ride use_item
    (6, 0x09). Memorized spells ride (6, 0x12).
    target/position without their flag raise, as in
    build_input_cast_spell."""
    flags = _cast_flags(
        flags,
        CAST_FLAG_HAS_TARGET | CAST_FLAG_HAS_POSITION, "SLA")
    oid, vec = _cast_target("SLA", flags, target, position)
    body = (struct.pack("<I", _dword_field('spell_id', spell_id))
            + bytes([_bounded_field(
                         'caster_level', caster_level,
                         1, _SLA_CASTER_LEVEL_MAX),
                     flags]))
    if oid is not None:
        body += struct.pack("<I", oid)
    if vec is not None:
        body += struct.pack("<fff", *vec)
    return build_message(0x06, 0x23, body + b"\x00")


def build_input_memorize_spell(multi_class: int,
                               spell_id: int, spell_slot: int,
                               domain_level: int = 0,
                               meta_type: int = 0) -> bytes:
    """MemorizeSpell (6, 0x10): BYTE multi_class, DWORD
    spell_id, BYTE spell_slot, BYTE domain_level, BYTE
    meta_type. Lands in
    CNWSCreatureStats::SetMemorizedSpellSlot. A GUI
    wizard edits the spellbook over the wire, so
    post-rest re-memorization rides this verb."""
    body = (bytes([_bounded_field(
                        'multi_class', multi_class,
                        0, _CAST_MULTI_CLASS_MAX)])
            + struct.pack("<I", _dword_field('spell_id', spell_id))
            + bytes([_bounded_field(
                         'spell_slot', spell_slot,
                         0, _CAST_SPELL_SLOT_MAX),
                     _bounded_field(
                         'domain_level', domain_level,
                         0, _CAST_SPELL_LEVEL_MAX),
                     _bounded_field(
                         'meta_type', meta_type,
                         0, _CAST_META_TYPE_MAX)]))
    return build_message(0x06, 0x10, body + b"\x00")


def build_input_unmemorize_spell(multi_class: int,
                                 spell_level: int,
                                 spell_slot: int) -> bytes:
    """UnMemorizeSpell (6, 0x11): BYTE multi_class, BYTE
    spell_level, BYTE spell_slot. Calls
    CNWSCreatureStats::ClearMemorizedSpellSlot."""
    body = bytes([_bounded_field(
                      'multi_class', multi_class,
                      0, _CAST_MULTI_CLASS_MAX),
                  _bounded_field(
                      'spell_level', spell_level,
                      0, _CAST_SPELL_LEVEL_MAX),
                  _bounded_field(
                      'spell_slot', spell_slot,
                      0, _CAST_SPELL_SLOT_MAX)])
    return build_message(0x06, 0x11, body + b"\x00")


#: ExamineGui reply kinds by minor (major 0x1B): the
#: per-type senders' constants, read at each sender's
#: SendServerToPlayerMessage call (INTERACT.md).
EXAMINE_REPLY_KINDS = {
    0x02: "item",
    0x03: "creature",
    0x04: "placeable",
    0x05: "trap",
    0x06: "door",
}


def _bytes_like(value):
    """Shared bytes-like guard for the examine/feedback/
    area slice (#333): bytes/bytearray/memoryview become
    bytes, anything else is None so the parsers keep
    their documented None refusal instead of dying on
    .hex()/struct with a str/int/list body."""
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value)
    return None


def _capped_hex(data: bytes, cap: int = 1024):
    """Hex for a raw/payload field, capped (#333): returns
    (hex, truncated). An alien body must not hex-dump
    whole into logs/results."""
    if len(data) <= cap:
        return data.hex(), False
    return data[:cap].hex(), True


def _scan_exo_strings(body: bytes, base: int = 0,
                      start: int = 0):
    """Scan a body for CExoString-shaped fields (u32 LE
    length + that many bytes of printable text). Returns
    [(offset, text)] with offsets relative to the body.
    Tolerant by design: a candidate must be fully in
    bounds and decode as printable ASCII/UTF-8.

    HEURISTIC (#333): every offset from `start` is tried,
    so a plausible length inside binary fields can mint
    a string; callers mark the result heuristic and pass
    start=4 so the leading target oid cannot mint the
    first string. The 4096 cap matches the panel reader
    (a >512 description was invisible to the scan while
    the creature panel read it). Empty strings are
    omitted by explicit decision: zero length words are
    everywhere in binary tails, so an empty field is
    only trustworthy where a pinned layout reads it
    (the creature panel names)."""
    body = _bytes_like(body)
    if body is None:
        return []
    found = []
    pos = start
    while pos + 4 <= len(body):
        ln = int.from_bytes(body[pos:pos + 4], "little")
        if 0 < ln <= 4096 and pos + 4 + ln <= len(body):
            raw = body[pos + 4:pos + 4 + ln]
            try:
                text = raw.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text and all(c.isprintable() or c in "\r\n\t"
                            for c in text):
                found.append((base + pos, text))
                pos += 4 + ln
                continue
        pos += 1
    return found


def _read_panel_exo_string(body: bytes, pos: int):
    """Read one CExoString (u32 LE length + bytes) at pos
    for the examine panel parser. Returns (text, new_pos),
    or (None, pos) when the body is short, the length is
    implausible, or the bytes are not UTF-8 text. Named
    apart from the chat parser's _read_exo_string (which
    raises ValueError) so the two contracts cannot shadow
    each other. Control characters (bar CR/LF/TAB) refuse:
    a panel string carrying them is alien, not text."""
    body = _bytes_like(body)
    if body is None or not isinstance(pos, int) \
            or isinstance(pos, bool) or pos < 0:
        return None, pos
    if pos + 4 > len(body):
        return None, pos
    (n,) = struct.unpack("<I", body[pos:pos + 4])
    if n > 4096 or pos + 4 + n > len(body):
        return None, pos
    try:
        text = body[pos + 4:pos + 4 + n].decode("utf-8")
    except UnicodeDecodeError:
        return None, pos
    if not all(c.isprintable() or c in "\r\n\t"
               for c in text):
        return None, pos
    return text, pos + 4 + n


def _resref_field(field: bytes, allow_empty: bool = False):
    """Validate a fixed 16-byte CResRef field (#333):
    [a-z0-9_] only, and every byte after the first NUL
    must be NUL (garbage after the terminator is alien,
    not padding). Returns the resref str or None."""
    head, sep, rest = field.partition(b"\x00")
    if sep and any(rest):
        return None
    if not head and not allow_empty:
        return None
    if any(not (0x61 <= b <= 0x7A or 0x30 <= b <= 0x39
                or b == 0x5F) for b in head):
        return None
    return head.decode("ascii")


def parse_examine_creature_panel(body: bytes):
    """Parse an ExamineGui creature-panel body (major
    0x1B, minor 0x03) into its named fields.

    Layout, pinned by the Lane 2 golden fixture (three
    byte-identical self-examine bodies of Eltharion
    Moonwatcher, INTERACT.md pass 10):

        u32 LE      target object id
        CExoString  description (the examine text)
        CExoString  first name
        CExoString  last name
        u16         marker, 0xFFFE in the fixture - the
                    (31, 03) roster message carries
                    0xFFFF at the same slot (opaque)
        CResRef     portrait, fixed 16-byte field
        tail        12 bytes in the fixture, read as
                    positional primitives only
                    (u8, u8, f32, u16, u16, u16) -
                    semantics OPEN (INTERACT.md pass 13);
                    the non-self 334-byte form is not in
                    the repo, so the tail may differ there

    The body as recorded carries one trailing bit-region
    byte past the panel fields (the CNWMessage trailing
    byte, 0x86 in the fixture); it is returned as
    "trailing" when exactly one byte is left, and any
    further leftover is capped "extra_hex" (#333).
    Returns None when the body is too short for the
    fixed prefix, a string field fails, the marker is
    neither known value (0xFFFE panel / 0xFFFF roster),
    the portrait is not a clean resref field, or the
    tail f32 is non-finite. A tail under 12 bytes is
    flagged tail_incomplete, never silent success."""
    body = _bytes_like(body)
    if body is None or len(body) < 4:
        return None
    pos = 0
    (target_oid,) = struct.unpack("<I", body[pos:pos + 4])
    pos += 4
    description, pos = _read_panel_exo_string(body, pos)
    if description is None:
        return None
    first, pos = _read_panel_exo_string(body, pos)
    if first is None:
        return None
    last, pos = _read_panel_exo_string(body, pos)
    if last is None:
        return None
    if pos + 2 + 16 > len(body):
        return None
    (marker,) = struct.unpack("<H", body[pos:pos + 2])
    pos += 2
    if marker not in (0xFFFE, 0xFFFF):
        return None
    portrait = _resref_field(body[pos:pos + 16],
                             allow_empty=True)
    if portrait is None:
        return None
    pos += 16
    out = {
        "target_oid": target_oid,
        "description": description,
        "first_name": first,
        "last_name": last,
        "name": (first + " " + last).strip(),
        "marker": marker,
        "portrait": portrait,
    }
    rest = body[pos:]
    if len(rest) < 12:
        # Short body: the panel tail is incomplete; keep
        # what is there, unparsed, and say so (#333).
        out["tail_hex"] = rest.hex()
        out["tail_incomplete"] = True
        return out
    raw = rest[:12]
    out["tail_hex"] = raw.hex()
    # Positional split of the 12-byte tail (fixture:
    # 01 01 | float 1.0 | u16 2 | u16 44 | u16 43). The
    # f32/word boundary is the natural reading - a 1.0
    # float - but the tail semantics are unconfirmed; the
    # alternative 4-byte-tail split (01 01 00 00, as the
    # (31, 03) roster tail reads) is recorded in
    # INTERACT.md pass 13.
    (f32,) = struct.unpack("<f", raw[2:6])
    if not math.isfinite(f32):
        return None
    out["tail_fields"] = {
        "u8_0": raw[0],
        "u8_1": raw[1],
        "f32": f32,
        "u16_0": struct.unpack("<H", raw[6:8])[0],
        "u16_1": struct.unpack("<H", raw[8:10])[0],
        "u16_2": struct.unpack("<H", raw[10:12])[0],
    }
    leftover = rest[12:]
    if len(leftover) == 1:
        out["trailing"] = leftover[0]
    elif leftover:
        extra_hex, truncated = _capped_hex(leftover, 64)
        out["extra_hex"] = extra_hex
        if truncated:
            out["extra_len"] = len(leftover)
            out["extra_truncated"] = True
    return out


def parse_examine_item_panel(body: bytes):
    """Structured view of an ExamineGui item-panel body
    (major 0x1B, minor 0x02; #105 identify desk pin).

    No captured ItemData fixture pins the per-field
    layout past the leading target OBJECTID, so this
    does NOT invent an identified-flag offset:
    identified_state is explicitly "undecoded" and the
    witness is the panel strings themselves -- the
    lore route (UseLoreOnItem runs server-side before
    ItemData, INTERACT.md examine pass) flips the
    name/description strings on a pass, so a baseline
    vs post-roll strings diff is the readable signal
    (examine_witnessed computes it). Strings carry
    their body offsets so the first live ItemData
    capture can pin fields against them, and are marked
    heuristic (the scan tries every offset; #333).
    Returns None when the body cannot hold the target
    oid plus one string field, or no string scans: a
    4-byte stub must not mint a panel the identify
    witness can diff. The scan starts at offset 4 so
    the oid bytes cannot mint the first string."""
    body = _bytes_like(body)
    if body is None or len(body) < 9:
        return None
    strings = _scan_exo_strings(body, start=4)
    if not strings:
        return None
    return {
        "target_oid": int.from_bytes(body[0:4], "little"),
        "strings": [{"offset": off, "text": text}
                    for off, text in strings],
        "strings_heuristic": True,
        "identified_state": "undecoded",
        "body_len": len(body),
    }


def parse_examine_reply(payload: bytes):
    """Parse one ExamineGui reply message (major 0x1B,
    full payload including the dir byte). Every sender's
    body opens with WriteOBJECTIDServer(target); the
    placeable form follows with a WriteBOOL, the creature
    form goes straight to the description CExoString -
    then per-type fields (INTERACT.md); the per-type
    layouts are decoded as far as the fixtures pin them -
    the target oid and every CExoString-shaped field are
    extracted, the remainder stays available as capped
    raw hex, the creature (0x03) form additionally
    carries a "panel" dict from
    parse_examine_creature_panel, and the item (0x02)
    form a "panel" dict from parse_examine_item_panel
    (#105: strings are the identify witness, no flag
    offset is pinned). A refused panel is explicit:
    panel=None plus panel_refused, never a silently
    omitted key (#333). Strings are heuristic (scan).
    Returns None for a non-examine payload: wrong
    direction byte (server-to-client is 0x50), wrong
    major, unknown minor, a header length field that
    does not match the payload, or a body too short
    for the target oid."""
    payload = _bytes_like(payload)
    if payload is None or len(payload) < 7 \
            or payload[0] != 0x50 or payload[1] != 0x1B:
        return None
    minor = payload[2]
    kind = EXAMINE_REPLY_KINDS.get(minor)
    if kind is None:
        return None
    if int.from_bytes(payload[3:7], "little") \
            != len(payload) - 1:
        return None
    body = payload[7:]
    if len(body) < 4:
        return None
    raw_hex, truncated = _capped_hex(body)
    out = {"minor": minor, "kind": kind, "raw": raw_hex,
           "target_oid": int.from_bytes(body[0:4], "little"),
           "strings": _scan_exo_strings(body, start=4),
           "strings_heuristic": True}
    if truncated:
        out["raw_len"] = len(body)
        out["raw_truncated"] = True
    if minor in (0x02, 0x03):
        panel = (parse_examine_creature_panel(body)
                 if minor == 0x03
                 else parse_examine_item_panel(body))
        out["panel"] = panel
        if panel is None:
            out["panel_refused"] = (
                "creature panel body refused"
                if minor == 0x03
                else "item panel body refused")
    return out


# ------------------------------------------------------------ rest feedback
#
# Server-to-client rest witnesses, decoded from the
# 2026-12-06 ctrl2 probe census
# (data/probe-20261206/interact_ctrl2.json). Two families:
#
# (18, 0x0B) feedback messages: WORD LE feedback id, then
# the per-id payload, then one trailing bit-region byte
# (the same structural byte every CNWMessage carries
# after its fields). Ids from niv's FeedbackType enum
# (client_side_message_feedback.py); only the ids this
# probe actually saw are named here. The rest pair is
# 18 REST_BEGINNING_REST / 19 REST_FINISHED_REST - the
# engine sends 19 ~11.6 s after 18 on this module, twice
# in the probe, so 19 IS the wire rest-completion signal.
#
# (51, 0x04) CutsceneFadeFromBlack (niv cutscene.py):
# FLOAT LE speed + the trailing bit-region byte. The
# binary's sender (SendServerToPlayerCutscene_FadeFromBlack
# @0x5bcbb0) is called from exactly one place in the whole
# binary - the script VM command ExecuteCommandSetFade
# (command 695) - so the frame is SCRIPT-sent, never
# engine-sent, and is NOT a rest-completion signal: the
# probe's one (51, 4) arrived 25.0 s after the second
# rest began (13.5 s after its feedback 19), matching
# cs_rest's DelayCommand(25.0, cs_rest_fadeUpFallback)
# to within 0.05 s, but the paired (51, 3) FadeToBlack
# at rest start was never seen, so the failsafe
# attribution is likely, not proven. Its speed decodes
# to 0.01 - the compiled-in default: a bare
# FadeFromBlack(oPC) in this module's scripts compiles
# to CONST float 0.01 (teleport.ncs, x2_mod_def_rest.ncs),
# while FADE_SPEED_FASTEST compiles to 0.25
# (item_flyto_261.ncs).

# Feedback ids observed on the wire, named from niv's
# FeedbackType enum. Keep this to observed ids only.
# 15 observed on lock attempts 2026-12-15 (#108).
# 57 and 150 observed on pickpocket attempts
# 2026-12-16 (#105 comment 7776815837: 150 twice on
# detected attempts, 57 once, no transfer); the other
# predicted pickpocket ids (4/5/46/47/48) stay out
# until observed.
FEEDBACK_NAMES = {
    15: "OBJECT_SPECIAL_KEY",
    18: "REST_BEGINNING_REST",
    19: "REST_FINISHED_REST",
    57: "SKILL_PICKPOCKET_TARGET_BROKE",
    94: "FLOATY_TEXT_STRING",
    121: "EQUIP_ONE_HANDED_WEAPON",
    150: "SKILL_PICKPOCKET_ATTEMPT_DETECTED",
    204: "SEND_MESSAGE_TO_PC",
}

# Predicted pickpocket feedback ids (niv FeedbackType
# enum), NOT observed on the wire yet (#105). Kept in
# their own table beside FEEDBACK_NAMES so the session
# wrapper can classify a first-fire id as a prediction
# without promoting it; tools/staging_specs.py carries
# the same literal for its fire order and a test asserts
# the two agree. An id moves into FEEDBACK_NAMES only
# when observed live.
PICKPOCKET_PREDICTED_FEEDBACK = {
    4: "SKILL_PICKPOCKET_STOLE_ITEM",
    5: "SKILL_PICKPOCKET_STOLE_GOLD",
    46: "SKILL_PICKPOCKET_ATTEMPTING_TO_STEAL",
    47: "SKILL_PICKPOCKET_STOLE_ITEM_TARGET",
    48: "SKILL_PICKPOCKET_STOLE_GOLD_TARGET",
}


#: Feedback ids whose pinned payload shape is empty
#: (bare id + trailing bit-region byte; #333). A
#: non-empty rest refuses the whole parse: a malformed
#: 19 must not read as rest completion.
FEEDBACK_EMPTY_IDS = frozenset({15, 18, 19, 121})


def _feedback_text(raw: bytes):
    """Decode a feedback CExoString payload. Returns
    (text, lossy) or None when control characters make
    it alien. Replacement decode stays (module strings
    carry raw bytes: the 204 fixture colour tag holds
    non-UTF-8 bytes) but lossy is flagged so distinct
    raw strings collapsing to one text is visible."""
    try:
        text = raw.decode("utf-8")
        lossy = False
    except UnicodeDecodeError:
        text = raw.decode("utf-8", "replace")
        lossy = True
    if not all(c.isprintable() or c in "\r\n\t"
               for c in text):
        return None
    return text, lossy


def parse_feedback_message(body: bytes):
    """Parse one (18, 0x0B) feedback body (message body
    only, without the 7-byte frame header). Returns None
    if the body is too short to hold an id plus the
    trailing bit-region byte, or a pinned per-id shape
    is violated (#333): the empty ids (15, 18, 19, 121)
    carry nothing but the id, id 94 an unsigned object
    id + CExoString consumed exactly, id 204 a CExoString
    consumed exactly (empty text is valid for both).
    Every other id (unknown, pickpocket 57/150 whose
    payloads are unrecorded) returns id/name/shape
    "unknown" with the payload as capped hex and mints
    no text: only the pinned string ids carry text."""
    body = _bytes_like(body)
    if body is None or len(body) < 3:
        return None
    fid = int.from_bytes(body[0:2], "little")
    rest = body[2:-1]
    raw_hex, truncated = _capped_hex(body)
    out = {"id": fid, "name": FEEDBACK_NAMES.get(fid),
           "raw": raw_hex, "bit_region": body[-1]}
    if truncated:
        out["raw_len"] = len(body)
        out["raw_truncated"] = True
    if fid in FEEDBACK_EMPTY_IDS:
        if rest:
            return None
        out["shape"] = "empty"
        return out
    if fid == 94:
        # FLOATY_TEXT_STRING: OBJECTID + CExoString, exact.
        if len(rest) < 8:
            return None
        ln = int.from_bytes(rest[4:8], "little")
        if ln != len(rest) - 8:
            return None
        decoded = _feedback_text(rest[8:])
        if decoded is None:
            return None
        out["shape"] = "object_string"
        out["object_id"] = int.from_bytes(rest[0:4],
                                          "little")
        out["text"], lossy = decoded
        if lossy:
            out["text_lossy"] = True
        return out
    if fid == 204:
        # SEND_MESSAGE_TO_PC: CExoString, exact.
        if len(rest) < 4:
            return None
        ln = int.from_bytes(rest[0:4], "little")
        if ln != len(rest) - 4:
            return None
        decoded = _feedback_text(rest[4:])
        if decoded is None:
            return None
        out["shape"] = "string"
        out["text"], lossy = decoded
        if lossy:
            out["text_lossy"] = True
        return out
    out["shape"] = "unknown"
    payload_hex, payload_truncated = _capped_hex(rest, 256)
    out["payload_hex"] = payload_hex
    if payload_truncated:
        out["payload_len"] = len(rest)
        out["payload_truncated"] = True
    return out


# ------------------------------------------------------------ client area
#
# (4, 1) ClientArea: the server's area-transition announce,
# decoded from the run #94 T3 probe bodies (INTERACT.md
# pass 30, 2026-12-08). Body layout, offsets from the body
# start (after the 7-byte frame header):
#   +0   DWORD, unpinned (0x56 in the Hall body, 0x40 in
#        the Square/South bodies)
#   +4   FLOAT x, +8 FLOAT y, +12 FLOAT z - the landing
#        position (matched the bridge jump targets)
#   +16  FLOAT facing
#   +20  DWORD oid-ish (0x80001987 / 0x80004c97 /
#        0x800050eb in the three bodies; likely the area
#        OID, unpinned)
#   +24  area resref, 16-byte NUL-padded field
#        (dmfi_start_area / riverthrowvillag /
#        sheninfarmsnorth)
#   +40  display name as a CExoString: DWORD length +
#        bytes ("Port Chene - Market Square" etc.)
# The message arrives on entry and once per cross-area
# transition; entry can carry TWO (the pre-restore area,
# then the restore area), so the latest one is current.


def parse_client_area(body: bytes):
    """Parse one (4, 1) ClientArea body (message body only,
    without the 7-byte frame header). Returns None when
    the body is too short to hold the resref field, the
    resref is not a clean [a-z0-9_] field (post-NUL
    garbage included), or a position/facing float is
    non-finite - a truncated or alien body must not
    invent an area or poison latest-wins perception
    (#333). The display name is best-effort but its
    state is explicit: name_state present (empty name
    included), absent (body ends at the resref), or
    refused (partial/overrunning length, control
    characters); trailing bytes past the name are
    flagged trailing_len, never silently eaten."""
    body = _bytes_like(body)
    if body is None or len(body) < 40:
        return None
    resref = _resref_field(body[24:40])
    if resref is None:
        return None
    x, y, z, facing = struct.unpack_from("<ffff", body, 4)
    if not all(math.isfinite(v)
               for v in (x, y, z, facing)):
        return None
    name = None
    name_state = "absent"
    trailing_len = 0
    name_lossy = False
    if len(body) > 40:
        name_state = "refused"
        if len(body) >= 44:
            ln = int.from_bytes(body[40:44], "little")
            if ln <= len(body) - 44:
                raw_name = body[44:44 + ln]
                try:
                    decoded = raw_name.decode("utf-8")
                except UnicodeDecodeError:
                    decoded = raw_name.decode(
                        "utf-8", "replace")
                    name_lossy = True
                if all(c.isprintable() for c in decoded):
                    name = decoded
                    name_state = "present"
                    trailing_len = len(body) - 44 - ln
                else:
                    name_lossy = False
    out = {
        "resref": resref,
        "name": name,
        "name_state": name_state,
        "position": [x, y, z],
        "facing": facing,
        "area_oid": int.from_bytes(body[20:24], "little"),
        "header_dword": int.from_bytes(body[0:4], "little"),
    }
    if trailing_len:
        out["trailing_len"] = trailing_len
    if name_lossy:
        out["name_lossy"] = True
    return out


def parse_cutscene_fade_from_black(body: bytes):
    """Parse one (51, 0x04) CutsceneFadeFromBlack body
    (message body only): FLOAT LE speed + the trailing
    bit-region byte, exact length 5 (#333: trailing
    garbage refuses, it does not shift bit_region).
    Speed must be finite, non-negative, and within a
    generous bound (documented speeds run 0.01 default
    to 0.25 fastest; 10.0 leaves headroom). Returns None
    otherwise. The probe fixture is speed 0.01 - the
    compiled-in default fade speed."""
    body = _bytes_like(body)
    if body is None or len(body) != 5:
        return None
    speed = struct.unpack("<f", body[0:4])[0]
    if not math.isfinite(speed) or speed < 0 \
            or speed > 10.0:
        return None
    return {"speed": speed, "bit_region": body[4],
            "raw": body.hex()}


# ------------------------------------------------------------ level-up
#
# The level-up family (major 0x1D), from the published
# message spec (niv's nwn-message registry, itself read
# out of the game binary) cross-checked against the
# handler read sequences in this build's server binary
# (HandlePlayerToServerLevelUpMessage @0x668130;
# CHARGEN_RESEARCH.md has the full derivation). Flow:
# client sends Begin (1D, 04, empty); server answers
# (1D, 04) with a BYTE count and the valid-class bit
# list; client sends the submission (1D, 00); server
# validates (CNWSCreatureStats::ValidateLevelUp) and
# answers Confirmation (1D, 01) or Deny (1D, 02).


def build_levelup_begin() -> bytes:
    """Level-up Begin request (1D, 04): the BARE form -
    'p', major, minor and nothing else. The real client
    sends exactly 3 bytes (tap capture, Glimmer's Lueur
    level-up, 2026-12-04T13:01:37Z: dispatch len=3,
    handler buflen=0). The length-fielded form this
    builder used before leaves the u32 length in the
    handler's buffer (buflen=3, cursor=4 on the L2 run -
    a read past the end), the handler's underflow check
    aborts it, and the level-up state is never armed:
    no Begin reply is sent and a following submission
    reaches the handler's CanLevelUp()-false branch
    with a null state pointer and crashes the server
    (L2, 2026-12-04T05:57Z). Same lesson as the DM IFO
    message: handlers that read nothing want the bare
    form. The server's answer to a clean Begin carries
    which classes the character may take."""
    return b"p" + bytes([0x1D, 0x04])


def build_levelup_submission(class_id, hit_die,
                             skill_changes=None,
                             skill_points_remaining=0,
                             feats=None, spells_added=None,
                             spells_removed=None,
                             ability_gain=None,
                             familiar_type=0, familiar_name="",
                             companion_type=0,
                             companion_name="",
                             domains=None, school=None) -> bytes:
    """Level-up submission (1D, 00). Body fields in
    the order the SERVER handler reads them -
    CNWSMessage::HandlePlayerToServerLevelUpMessage,
    read instruction-by-instruction from the binary
    (2026-12-04) and proven live the same day (below).
    This order overturns the layout this builder was
    first written with, which had been reverse-derived
    from a GUI capture whose zero-valued fields hid
    the transpositions:

      BYTE class taken (ReadBYTE @0x668379);
      BYTE ability gain - ONLY when `ability_gain` is
        not None: the handler reads this byte only
        when its GetLevel gate fires (@0x66839d,
        ReadBYTE @0x6683ae), i.e. when the level being
        gained carries an ability increase (a multiple
        of 4); passing None omits the byte entirely;
      BYTE hit die rolled (ReadBYTE @0x6683c7);
      DWORD skill bitmask (ReadDWORD @0x6683e1; bit i
        = skill 2DA row i changed) + one CHAR (signed)
        rank change per set bit, ascending
        (ReadCHAR @0x66843a) - rows >= 32 cannot be
        signalled through the DWORD and raise
        ValueError;
      WORD skill points remaining (ReadWORD @0x668478,
        stored at CNWLevelStats+0x158) - BEFORE the
        feat count; the old builder had these two
        swapped, which misaligned every field after
        them whenever the feat count was nonzero and
        left the handler one byte short otherwise;
      BYTE feat count (ReadBYTE @0x668498) + WORD
        feat ids (ReadWORD @0x6684b0);
      spell changes for spell levels 0..9 (@0x6684e8),
        each: BYTE added count + DWORD ids, BYTE
        removed count + DWORD ids (`spells_added` /
        `spells_removed` are {level: [ids]});
      INT familiar type (ReadINT @0x668594) +
        CExoString familiar name (@0x6685b7);
      INT animal-companion type (ReadINT @0x668602) +
        CExoString name (@0x668621);
      BYTE domain x2 - only when `domains` is given:
        read at the TAIL (@0x668848/@0x66885d), gated
        on the class-rules flag at +0x4f4 (Cleric);
      BYTE spell school - only when `school` is
        given: read last (@0x6686a4), gated on the
        class-rules flag at +0x4f8 (Wizard). The old
        builder emitted this byte before the spells
        and added a phantom post-companion "choice
        byte"; @0x6686a4 IS the school read - there is
        no choice byte. After these reads the handler
        runs its MessageReadOverflow/Underflow checks
        (@0x6686b2/@0x6686c2) and ValidateLevelUp.
      one trailing zero byte (the message's bit
        region, appended by the return below): NOT
        optional framing - CNWMessage::SetReadMessage
        rejects a message whose boundary DWORD equals
        its total length, and the dispatcher then drops
        it without ever calling the handler (proven
        live 2026-12-04T22:16-22:47Z: three submissions
        built without the trailing byte were dispatched
        and silently dropped; the same content with it
        reached the handler).

    Live proof (spike, 2026-12-04T22:53:15Z and
    22:53:25Z): legalplayer3 (Druid, XP 3026) leveled
    1->2 and 2->3 with submissions in exactly this
    layout (points 8, feats [], companion 6
    "Limarik"); the server applied both (the saved
    .bic went from one LvlStatList entry to three,
    SkillPoints 8) and did not crash, because the
    seat was ARMED: it had sent (3, 2) ModuleLoaded
    at entry, so the update cycle had created the
    CNWSPlayerLastUpdateObject at player+0xa8 that
    the handler's post-validation code dereferences
    (@0x668815). The identical content from an
    unarmed seat crashed nwserver twice
    (2026-12-04T05:57:39Z, 21:52:01Z) - never submit
    except through PlayerSession.level_up(), whose
    session always sends (3, 2) at entry.

    Glimmer's GUI capture (Wizard 1->2, tap
    2026-12-04T13:09:19Z) is this same layout with
    ONE extra 0x00 inserted at body offset 9, between
    the skill CHARs and the points WORD: with that
    byte removed, this builder reproduces her
    submission byte-exact (regression test). Why the
    GUI's writer emits the extra byte is not pinned
    (a rules-driven extra CHAR read for her skill
    set is the leading candidate); the handler
    consumed her submission and applied her choices
    exactly (points 3, spells added [66, 417] at
    level 1, familiar 6 "Mouche", school 0).

    The server validates the whole submission
    (ValidateLevelUp + ELC): an illegal combination
    is denied, not corrected."""
    # Every field validated, none masked or coerced (#322):
    # this builder is the last writer for a submission the
    # server applies to the persisted character, so a
    # wrapped/coerced value would level a different choice
    # than the caller named. Refusals are ValueError, which
    # the tool layer already wraps.
    class_id = _byte_field("class_id", class_id)
    hit_die = _byte_field("hit_die", hit_die)
    if ability_gain is not None:
        ability_gain = _byte_field("ability_gain", ability_gain)
    skill_points_remaining = _word_field(
        "skill_points_remaining", skill_points_remaining)
    # The domains/school tail bytes are read only under the
    # class-rules gates (Cleric +0x4f4 / Wizard +0x4f8);
    # emitting them for another class leaves unread bytes
    # in the handler buffer, and omitting them for the
    # gated class misaligns the tail. Refuse the mismatch
    # here, before any wire traffic.
    if domains is not None and class_id != 2:
        raise ValueError(
            f"domains are read only for Cleric (class 2), "
            f"not class {class_id}")
    if school is not None and class_id != 10:
        raise ValueError(
            f"school is read only for Wizard (class 10), "
            f"not class {class_id}")
    if skill_changes is None:
        skill_changes = {}
    if not isinstance(skill_changes, dict):
        raise ValueError(
            "skill_changes must be a dict {row: change}, "
            f"got {skill_changes!r}")
    changes = {}
    for row, delta in skill_changes.items():
        row = _int_field("skill row", row, 0, 31)
        delta = _int_field("skill rank change", delta,
                           -128, 127)
        if delta == 0:
            raise ValueError(
                f"skill row {row} rank change 0 would set "
                "the mask bit for a skill that did not change")
        changes[row] = delta
    if feats is None:
        feats = []
    if not isinstance(feats, (list, tuple)):
        raise ValueError(
            f"feats must be a list of feat ids, got {feats!r}")
    feats = [_word_field("feat id", f) for f in feats]
    if len(feats) > 0xFF:
        raise ValueError("feat count exceeds a BYTE")
    if len(set(feats)) != len(feats):
        raise ValueError(f"duplicate feat ids {feats}")
    spell_maps = []
    for what, mapping in (("spells_added", spells_added),
                          ("spells_removed", spells_removed)):
        if mapping is None:
            mapping = {}
        if not isinstance(mapping, dict):
            raise ValueError(
                f"{what} must be a dict {{level: [ids]}}, "
                f"got {mapping!r}")
        clean = {}
        for level, ids in mapping.items():
            level = _int_field("spell level", level, 0, 9)
            if not isinstance(ids, (list, tuple)):
                raise ValueError(
                    f"{what}[{level}] must be a list of "
                    f"spell ids, got {ids!r}")
            ids = [_dword_field("spell id", s) for s in ids]
            if len(ids) > 0xFF:
                raise ValueError(
                    "spell change count exceeds a BYTE")
            if len(set(ids)) != len(ids):
                raise ValueError(
                    f"duplicate spell ids in {what}[{level}]")
            clean[level] = ids
        spell_maps.append(clean)
    spells_added, spells_removed = spell_maps
    for level in range(10):
        both = (set(spells_added.get(level, []))
                & set(spells_removed.get(level, [])))
        if both:
            raise ValueError(
                f"spell ids {sorted(both)} both added and "
                f"removed at level {level}")
    mask = 0
    for row in changes:
        mask |= 1 << row
    body = struct.pack("<B", class_id)
    if ability_gain is not None:
        body += struct.pack("<B", ability_gain)
    body += struct.pack("<B", hit_die)
    body += struct.pack("<I", mask)
    for row in sorted(changes):
        body += struct.pack("<b", changes[row])
    body += struct.pack("<H", skill_points_remaining)
    body += struct.pack("<B", len(feats))
    for feat in feats:
        body += struct.pack("<H", feat)
    for level in range(10):
        added = spells_added.get(level, [])
        removed = spells_removed.get(level, [])
        body += struct.pack("<B", len(added))
        for spell in added:
            body += struct.pack("<I", spell)
        body += struct.pack("<B", len(removed))
        for spell in removed:
            body += struct.pack("<I", spell)
    for what, typ, name in (
            ("familiar", familiar_type, familiar_name),
            ("companion", companion_type, companion_name)):
        typ = _int_field(f"{what}_type", typ,
                         -0x80000000, 0x7FFFFFFF)
        if not isinstance(name, str):
            raise ValueError(
                f"{what}_name must be a string, got {name!r}")
        if any(ord(c) < 0x20 or ord(c) == 0x7F for c in name):
            raise ValueError(
                f"{what}_name carries control characters: "
                f"{name!r}")
        encoded = name.encode("utf-8")
        if len(encoded) > 256:
            raise ValueError(
                f"{what}_name exceeds 256 bytes")
        # Type 0 (or negative: none chosen) with a name, or
        # a chosen type with no name, serializes a creature
        # the caller did not describe.
        if typ > 0 and not name:
            raise ValueError(
                f"{what}_type {typ} needs a {what}_name")
        if typ <= 0 and name:
            raise ValueError(
                f"{what}_name {name!r} with {what}_type "
                f"{typ} (none chosen)")
        body += struct.pack("<i", typ)
        body += struct.pack("<I", len(encoded)) + encoded
    if domains is not None:
        if not isinstance(domains, (list, tuple)) \
                or len(domains) != 2:
            raise ValueError(
                f"domains must be a pair, got {domains!r}")
        d = [_byte_field("domain", x) for x in domains]
        if d[0] == d[1]:
            raise ValueError(
                f"domains must differ, got {domains!r}")
        body += struct.pack("<BB", d[0], d[1])
    if school is not None:
        body += struct.pack(
            "<B", _byte_field("school", school))
    return build_message(0x1D, 0x00, body + b"\x00")


def build_login_new_character(bic_bytes: bytes) -> bytes:
    """Character creation upload (02, 0x13): DWORD length
    + the raw .bic bytes (a VOIDPtr in the handler's
    read), then the trailing bit-region byte. There
    is no chargen protocol on this build - the client
    builds the character locally and uploads the finished
    file; the login handler passes it to
    LoadCharacterStart / ValidateCharacter, so ELC
    legality is the server's call (CHARGEN_RESEARCH.md).

    The bit-region byte is 0x60, NOT the 0x00 the other
    builders append: the native writer seeds every
    message with a 3-bit write (CNWMessage::CreateWrite
    Message writes 3 zero bits before any field), so the
    first fragments byte carries the valid-bit count 3
    in its top three bits (0b011 << 5 = 0x60) with the
    three seeded bits zero. Byte-verified 2026-12-04
    against dripbilliam/NWNClientRewrite's
    characterBlobRequest (its NativeMessageWriter is a
    binary-derived reimplementation): for the same .bic
    the reference output and this builder's differed in
    exactly this one byte. A 0x00 byte declares zero
    valid bits, and the upload died with it at every
    size tried (CHARGEN_RESEARCH.md SS4/SS5 L3)."""
    # Validate before upload (#322): bytes() turned an int
    # into that many zero bytes and a list into a blob, and
    # any file at all rode to the server ELC. A .bic is a
    # GFF file: "BIC " type + "V3.2" version (every fixture
    # in fixtures/bic) and at least the 56-byte GFF header;
    # the 1 MiB cap is ~20x the largest fixture and keeps
    # the DWORD length honest.
    if not isinstance(bic_bytes, (bytes, bytearray,
                                  memoryview)):
        raise ValueError(
            "bic_bytes must be bytes, got "
            f"{type(bic_bytes).__name__}")
    bic_bytes = bytes(bic_bytes)
    if len(bic_bytes) < 56:
        raise ValueError(
            f"bic is {len(bic_bytes)} bytes - smaller than "
            "a GFF header, not a character")
    if len(bic_bytes) > 1 << 20:
        raise ValueError(
            f"bic is {len(bic_bytes)} bytes - over the "
            "1 MiB upload cap")
    if bic_bytes[:4] != b"BIC " or bic_bytes[4:8] != b"V3.2":
        raise ValueError(
            "bic header is not BIC V3.2 GFF: "
            f"{bic_bytes[:8]!r}")
    body = (struct.pack("<I", len(bic_bytes)) + bic_bytes
            + b"\x60")
    return build_message(0x02, 0x13, body)
