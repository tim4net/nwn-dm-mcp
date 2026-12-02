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


def bnvs_strings_player(cdkey: str, public_id: str, password: str,
                        challenges: list) -> tuple:
    """The two BNVS strings for a player ('V') BNCR, which
    carries two challenges (PLAYER.md): the key proof and the
    password response, built with the same constructions and
    the same challenge roles as the DM's s1/s3 (key proof
    answers the second challenge, password the first); the
    community-name string is not part of a player login."""
    ch1, ch2 = challenges
    s1 = public_id + md5hex(cdkey + ch2)
    s3 = md5hex(password + ch1)
    return s1, s3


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
               client_random: int,
               conn_byte: int = BNCS_CONN_BYTE) -> bytes:
    """Assemble a fresh BNCS (layout per SendBNCSMessage). The
    connection-record byte at [6] selects the login class:
    0x20 DM (default), 0x10 player."""
    psi = platform_specific_identifier()
    out = bytearray()
    out += b"BNCS"
    out += struct.pack("<H", udp_port)          # [4:6] client UDP port
    out += bytes([conn_byte])                   # [6]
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


def build_player_bnvs(s1: str, s3: str) -> bytes:
    """Player BNVS: the 'V' (0x56) prefix form matching the
    player BNCR marker, carrying the key proof and the password
    response (PLAYER.md)."""
    return (b"BNVS" + b"\x56\x01\x28" + s1.encode() + b" "
            + s3.encode())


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


def build_player_chat(text: str) -> bytes:
    """Player talk message (9, 1)
    (CNWCMessage::SendPlayerToServerChat_Talk)."""
    return build_chat(9, 1, text)


def build_character_select(flag: int, resref: str) -> bytes:
    """Character select / list-update message (11, 3), the
    product of CNWCMessage::
    SendPlayerToServer_RequestCharacterListUpdate: a WriteBYTE
    flag taken from the selected list entry, then the
    character's CResRef written as a fixed 16-byte field
    (PLAYER.md)."""
    body = bytes([flag]) + resref.encode().ljust(16, b"\x00")[:16]
    return build_message(0x11, 0x03, body)


def build_login_ifo() -> bytes:
    """Enter-world request (2, 15) with an empty body:
    CNWCMessage::SendPlayerToServerLogin_LoginIFOCharacter -
    log in with the character the server has staged (the IFO)
    for this session (PLAYER.md)."""
    return build_message(0x02, 0x0F, b"")


def build_login_load_character(resref: str) -> bytes:
    """Direct server-vault character load (2, 17): the server
    registers SERVERVAULT:<public-id> for the connection and
    loads the named .bic itself - the DM entry path that
    works (INWORLD.md). The CResRef is a typed field, and in
    this message stream the value precedes its type tag: the
    body is the fixed 16-byte resref field followed by the
    0x0d tag byte. Tag-first arrives with the tag baked into
    the resref's first byte, and the load fails inside the
    server's resource manager."""
    body = resref.encode().ljust(16, b"\x00")[:16] + b"\x0d"
    return build_message(0x02, 0x11, body)


def parse_character_list(payload: bytes) -> list:
    """Parse a server character-list message (P 11 02) into
    (name, resref) pairs. Entry layout (observed live,
    PLAYER.md): u16 count, then per entry a CExoString name,
    four zero bytes, and the 16-byte CResRef field, followed by
    per-entry tail data (portrait and flags). The scan is
    tolerant: it looks for the name/zeros/resref pattern rather
    than trusting tail lengths."""
    out = []
    if len(payload) < 9 or payload[1] != 0x11 or payload[2] != 0x02:
        return out
    body = payload[7:]
    pos = 2  # u16 count
    while pos + 4 <= len(body):
        nlen = int.from_bytes(body[pos:pos + 4], "little")
        if not (1 <= nlen <= 32) or pos + 4 + nlen + 20 > len(body):
            break
        name = body[pos + 4:pos + 4 + nlen]
        if not all(32 <= c < 127 for c in name):
            break
        after = pos + 4 + nlen
        if body[after:after + 4] != b"\x00" * 4:
            break
        resref = body[after + 4:after + 20].split(b"\x00")[0]
        if not resref or not all(32 <= c < 127 for c in resref):
            break
        out.append((name.decode(), resref.decode()))
        # Skip the per-entry tail (flags + 16-byte portrait
        # field + trailing fields, 25 bytes in the observed
        # layout) to land on the next entry.
        pos = after + 20 + 25
    return out


# ---------------------------------------------------------------- chat receive

class ChatParseError(ValueError):
    """A server chat message could not be parsed. The message
    is refused and counted, never guessed at."""


# Receive-side chat minors (COMMANDS.md SS6, handler
# HandleServerToPlayerChat): minor -> (channel, payload form).
# Short form: OBJECTID speaker + CExoString text. Full form:
# OBJECTID + text + Vector + BOOL + LocString + LocString +
# BOOL + CExoString. Server tell is a bare CExoString.
# Minor 0x0e is silent shout here (it is the DM channel on the
# send side - direction-dependent).
CHAT_CHANNELS = {
    1: ("talk", "short"),
    2: ("shout", "full"),
    3: ("whisper", "short"),
    4: ("tell", "full"),
    5: ("server_tell", "server_tell"),
    6: ("party", "full"),
    0x0E: ("silent_shout", "full"),
    0x11: ("dm_talk", "full"),
    0x13: ("dm_whisper", "full"),
    0x1E: ("dm_silent_shout", "full"),
}

# OBJECTID value NWN uses for "no object"; a chat speaker can
# carry it (system-originated lines).
OBJECT_INVALID = 0x7F000000


def _decode_chat_text(raw: bytes):
    """Decode chat text bytes. EE chat is expected to be
    UTF-8; fall back to latin-1 (a lossless byte mapping) so
    legacy-encoded text is witnessed, never dropped."""
    try:
        return raw.decode("utf-8"), "utf-8"
    except UnicodeDecodeError:
        return raw.decode("latin-1"), "latin-1"


def _read_u32(body: bytes, pos: int, what: str):
    if pos + 4 > len(body):
        raise ChatParseError(f"truncated {what}")
    return int.from_bytes(body[pos:pos + 4], "little"), pos + 4


def _read_cexostring(body: bytes, pos: int, what: str):
    n, pos = _read_u32(body, pos, what + " length")
    if pos + n > len(body):
        raise ChatParseError(
            f"{what} length {n} overruns message body")
    text, enc = _decode_chat_text(body[pos:pos + n])
    return text, enc, pos + n


class _BitReader:
    """Bit reader for the full-form chat tail.

    ASSUMPTION (needs spike-capture confirmation): bits are
    packed LSB-first within each byte, matching the usual
    CNWMessage bit order, and multi-bit fields are written
    least-significant bit first. COMMANDS.md establishes that
    BOOL is a single bit in this write layer; the bit order
    itself was not pinned down."""

    def __init__(self, data: bytes):
        self._data = data
        self._bitpos = 0

    def remaining_bits(self) -> int:
        return len(self._data) * 8 - self._bitpos

    def read_bits(self, n: int) -> int:
        if self.remaining_bits() < n:
            raise ChatParseError("truncated chat tail")
        value = 0
        for i in range(n):
            byte = self._data[self._bitpos >> 3]
            bit = (byte >> (self._bitpos & 7)) & 1
            value |= bit << i
            self._bitpos += 1
        return value

    def read_bool(self) -> bool:
        return bool(self.read_bits(1))

    def read_u32(self) -> int:
        return self.read_bits(32)

    def read_bytes(self, n: int) -> bytes:
        return bytes(self.read_bits(8) for _ in range(n))


def _read_locstring_uncertain(br: _BitReader):
    """Read one LocString under a stated hypothesis.

    ASSUMPTION (needs spike-capture confirmation): the
    message-layer LocString mirrors the GFF CExoLocString -
    u32 stringref, u32 entry count, then per entry u32
    language + u32 length + text bytes. If that shape does
    not validate, a second hypothesis (u32 stringref + one
    CExoString) is tried. Either way the result is marked
    uncertain by the caller; the raw tail is always kept."""
    start = br._bitpos
    try:
        strref = br.read_u32()
        count = br.read_u32()
        if count > 64:
            raise ChatParseError("locstring count implausible")
        entries = []
        for _ in range(count):
            lang = br.read_u32()
            n = br.read_u32()
            if n > 4096:
                raise ChatParseError("locstring text implausible")
            text, _enc = _decode_chat_text(br.read_bytes(n))
            entries.append((lang, text))
        return {"strref": strref, "entries": entries,
                "text": entries[0][1] if entries else None,
                "shape": "gff"}
    except ChatParseError:
        br._bitpos = start
    strref = br.read_u32()
    n = br.read_u32()
    if n > 4096:
        raise ChatParseError("locstring text implausible")
    text, _enc = _decode_chat_text(br.read_bytes(n))
    return {"strref": strref, "entries": [(0, text)],
            "text": text, "shape": "strref+string"}


def _plausible_text(text) -> bool:
    return text is not None and all(
        c.isprintable() or c in " \t" for c in text)


def _parse_chat_tail_uncertain(tail: bytes) -> dict:
    """Parse a full-form chat tail (Vector, BOOL, LocString,
    LocString, BOOL, CExoString) under stated assumptions.

    ASSUMPTIONS (each needs spike-capture confirmation):
    FLOAT is a 32-bit IEEE-754 value read through the bit
    layer (COMMANDS.md calls WriteFLOAT compressed; if the
    compression changes the width, this parse fails its
    exact-consumption check and the tail stays raw), bits
    are LSB-first (see _BitReader), and LocString follows
    _read_locstring_uncertain. The parse only succeeds when
    every field validates AND the tail is consumed exactly
    (final-byte padding aside), so a wrong assumption yields
    'tail unparsed', never invented names or positions."""
    br = _BitReader(tail)
    position = []
    for _ in range(3):
        v = struct.unpack("<f", br.read_bytes(4))[0]
        if v != v or v in (float("inf"), float("-inf")) \
                or abs(v) > 100000.0:
            raise ChatParseError("speaker position implausible")
        position.append(round(v, 3))
    flag1 = br.read_bool()
    name1 = _read_locstring_uncertain(br)
    name2 = _read_locstring_uncertain(br)
    flag2 = br.read_bool()
    n = br.read_u32()
    if n > 8192:
        raise ChatParseError("trailing string implausible")
    trailing, _enc = _decode_chat_text(br.read_bytes(n))
    if br.remaining_bits() >= 8:
        raise ChatParseError("chat tail not consumed exactly")
    for nm in (name1, name2):
        if nm["text"] is not None and not _plausible_text(nm["text"]):
            raise ChatParseError("speaker name implausible")
    if trailing and not _plausible_text(trailing):
        raise ChatParseError("trailing string implausible")
    return {
        "position": tuple(position),
        "flags": (flag1, flag2),
        "name_forms": (name1, name2),
        "speaker_name": name1["text"] or name2["text"],
        "trailing": trailing,
    }


def parse_chat_message(message: bytes) -> dict:
    """Parse one server chat message ('P' 9 <minor>, the
    length-fielded server form) into a chat entry dict.

    The head (speaker OBJECTID + text, or the bare server-
    tell string) is byte-aligned and parsed strictly: a
    malformed head raises ChatParseError. The full-form
    tail is decoded best-effort under the assumptions in
    _parse_chat_tail_uncertain; a tail that does not
    validate leaves the entry with tail_parsed False and
    the raw tail preserved - the witnessed text is never
    held hostage to the tail."""
    if len(message) < 7:
        raise ChatParseError("chat message too short")
    if message[0] != 0x50:
        raise ChatParseError("not a server ('P') message")
    if message[1] != 9:
        raise ChatParseError(
            f"not a chat message (major {message[1]})")
    minor = message[2]
    if minor not in CHAT_CHANNELS:
        raise ChatParseError(f"unknown chat minor {minor}")
    mlen = int.from_bytes(message[3:7], "little")
    if mlen < 6 or 1 + mlen > len(message):
        raise ChatParseError("chat message length inconsistent")
    body = message[7:1 + mlen]
    channel, form = CHAT_CHANNELS[minor]
    entry = {
        "channel": channel,
        "minor": minor,
        "form": form,
        "speaker_id": None,
        "speaker_name": None,
        "text": None,
        "text_encoding": None,
        "position": None,
        "flags": None,
        "name_forms": None,
        "trailing": None,
        "tail_parsed": False,
        "tail_uncertain": False,
        "tail_raw": b"",
        "notes": [],
    }
    if form == "server_tell":
        text, enc, pos = _read_cexostring(body, 0, "server tell")
        entry["text"], entry["text_encoding"] = text, enc
        if pos < len(body):
            entry["tail_raw"] = body[pos:]
            entry["notes"].append(
                "unexpected bytes after server-tell string")
        else:
            entry["tail_parsed"] = True
        return entry
    speaker, pos = _read_u32(body, 0, "speaker OBJECTID")
    entry["speaker_id"] = speaker
    text, enc, pos = _read_cexostring(body, pos, "chat text")
    entry["text"], entry["text_encoding"] = text, enc
    tail = body[pos:]
    entry["tail_raw"] = tail
    if form == "short":
        if tail:
            entry["notes"].append(
                "unexpected tail on short-form chat minor")
        else:
            entry["tail_parsed"] = True
        return entry
    # full form
    if not tail:
        entry["notes"].append("full-form chat tail missing")
        return entry
    try:
        parsed = _parse_chat_tail_uncertain(tail)
    except ChatParseError as e:
        entry["notes"].append(f"chat tail unparsed: {e}")
        return entry
    entry.update(parsed)
    entry["tail_parsed"] = True
    entry["tail_uncertain"] = True
    return entry


def parse_chat_payload(payload: bytes):
    """Extract and parse every server chat message in one
    frame payload. Returns (entries, refusals): refusals is
    a list of (offset, reason) for length-fielded major-9
    messages whose head did not parse.

    The payload is walked by the length field first. If the
    walk desyncs (a schema-less bare message in the bundle),
    the remainder is scanned for chat signatures; scan hits
    are speculative, so only hits that parse cleanly are
    accepted and failed hits are skipped silently (they are
    most likely signature bytes inside another message's
    body)."""
    entries, refusals = [], []
    pos, n = 0, len(payload)
    desync_at = None
    while pos + 7 <= n:
        mlen = int.from_bytes(payload[pos + 3:pos + 7], "little")
        if mlen < 6 or pos + 1 + mlen > n:
            desync_at = pos
            break
        if payload[pos] == 0x50 and payload[pos + 1] == 9:
            try:
                entries.append(parse_chat_message(
                    payload[pos:pos + 1 + mlen]))
            except ChatParseError as e:
                refusals.append((pos, str(e)))
        pos += 1 + mlen
    if desync_at is None and pos < n:
        desync_at = pos
    if desync_at is not None:
        scan = desync_at
        while scan + 7 <= n:
            hit = payload.find(b"P\x09", scan)
            if hit < 0 or hit + 7 > n:
                break
            if payload[hit + 2] not in CHAT_CHANNELS:
                scan = hit + 1
                continue
            mlen = int.from_bytes(
                payload[hit + 3:hit + 7], "little")
            if mlen < 6 or hit + 1 + mlen > n:
                scan = hit + 1
                continue
            try:
                entries.append(parse_chat_message(
                    payload[hit:hit + 1 + mlen]))
                scan = hit + 1 + mlen
            except ChatParseError:
                scan = hit + 1
    return entries, refusals
