"""Cleartext server polling (BNES/BNER, BNXI/BNXR).

Unauthenticated UDP probes any client may send (SPIKE.md SS2).
Packet layouts are taken byte-for-byte from a captured real-client
poll sequence; only the account name and public CD key id are
parameterized (both are broadcast in cleartext by design).

BNXR layout (147 B for the reference server):
  [0:4]  "BNXR"
  [4:10] 02 14 fd 00 01 28
  [10]   count byte - verified against controlled joins
         (2026-12-01): 1 on an idle server, 2 with exactly one
         session in-world. Reported raw; treat as an approximate
         connection count, not a roster
  [11:19] 06 00 01 01 00 01 01 00
  then length-prefixed records: module name (tag 0x18), NWSync URL,
  content hash, version string.
"""
import math
import re
import socket
import struct
import time

from .protocol import BUILD_GITHASH, BUILD_NUMBER, BUILD_POSTFIX, \
    BUILD_REVISION

_CLIENT_TAG = b"\xca\xa0"  # per-client constant seen in BNES/BNXI/BNLM

# BNXR fixed header bytes around the count byte at [10]. A reply
# whose fixed bytes differ is not the documented BNXR layout, so
# none of its fields (count included) are reported (#300).
_BNXR_HEADER_MID = b"\x02\x14\xfd\x00\x01\x28"
_BNXR_HEADER_TAIL = b"\x06\x00\x01\x01\x00\x01\x01\x00"

# Per-phase cap on dropped datagrams (wrong source, wrong magic,
# invalid BNER, non-timeout recv error). Without it a mismatched
# flood spins the receive loop for the whole budget (#300).
_MAX_DROPPED_PER_PHASE = 128

# Version strings are their own length-prefixed record after the
# module record. The shape is general (any build number, either
# hex case) so a build bump does not silently turn every real
# version into "no version"; component bounds keep a lying
# record from presenting a giant digit/hex run as the version.
_VERSION_RECORD = re.compile(
    rb"\d{1,6}\.\d{1,6}\.\d{1,6}\.[0-9a-fA-F]{1,16}"
    rb"\.S\.\d{1,6}\.\d{1,6}\.RX")


def _has_control(text: str) -> bool:
    return any(ord(ch) < 0x20 or 0x7f <= ord(ch) < 0xa0
               for ch in text)


def _clean_wire_text(raw: bytes):
    """Decode a peer-supplied name strictly, or refuse it.

    Lossy replacement decoding let distinct invalid-UTF-8 names
    collide as U+FFFD runs, and NUL/newline/ANSI-escape bytes
    passed unsanitized into dm_who text output (log/terminal
    injection from a spoofed-but-expected-source responder).
    Returns None for invalid UTF-8 or control characters (#300).
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    if _has_control(text):
        return None
    return text


def _identity_field(value, label: str, *, allow_empty: bool) -> bytes:
    if not isinstance(value, str):
        raise ValueError(
            f"poll {label} must be a string, got "
            f"{type(value).__name__}")
    if not value and not allow_empty:
        raise ValueError(f"poll {label} must not be empty")
    if _has_control(value):
        # Length-prefix framing survives a NUL, but a server
        # truncating at NUL would see a different identity than
        # the caller sent.
        raise ValueError(
            f"poll {label} must not contain control characters")
    try:
        return value.encode("utf-8")
    except UnicodeEncodeError:
        raise ValueError(
            f"poll {label} is not encodable as UTF-8") from None


def _lp(s: bytes, label: str = "field") -> bytes:
    if len(s) > 255:
        # Name the field: an unnamed 255 error left the caller
        # guessing whether account or public_id was refused
        # (#468).
        raise ValueError(
            f"poll {label} is {len(s)} bytes; "
            "the one-byte length prefix caps it at 255")
    return bytes([len(s)]) + s


def build_bnes() -> bytes:
    return b"BNES" + _CLIENT_TAG + b"\x00" * 12


def build_bnxi(account: str, public_id: str) -> bytes:
    out = bytearray()
    out += b"BNXI" + _CLIENT_TAG + b"\x06"
    out += _lp(_identity_field(account, "account",
                               allow_empty=False), "account")
    out += _lp(_identity_field(public_id, "public_id",
                               allow_empty=True), "public_id")
    out += b"\x00\x00"          # conn-record tail
    out += b"\x20"              # connection byte (as BNCS[6])
    out += b"\x0b"              # platform id 11
    out += _lp(str(BUILD_NUMBER).encode())
    out += _lp(str(BUILD_REVISION).encode())
    out += _lp(str(BUILD_POSTFIX).encode())
    out += _lp(BUILD_GITHASH)
    return bytes(out)


def parse_bner(packet: bytes):
    """BNER: 'BNER' + 0x55 + u32 LE name length + server name."""
    if len(packet) < 9 or packet[:4] != b"BNER":
        return None
    if packet[4] != 0x55:
        # The marker byte is part of the documented layout;
        # without it this is not a BNER name record, and its
        # payload must not pose as the server name (nor earn
        # the BNXI that poll_server aims at the responder).
        return None
    n = struct.unpack_from("<I", packet, 5)[0]
    if n > 255:
        # Real BNER packets are ~30 B and every length-
        # prefixed poll field caps at 255; an unbounded u32
        # let a lying datagram present a ~64 KiB run as the
        # server name.
        return None
    if 9 + n != len(packet):
        # Declared name length overruns the datagram, or
        # trailing bytes follow the declared name: refuse
        # rather than present a truncated or padded name as
        # the server name (#300).
        return None
    return _clean_wire_text(packet[9:9 + n])


def parse_bnxi_reply(packet: bytes) -> dict:
    """Parse a BNXR reply into its labelled fields.

    On any parse error the dict carries only raw_len and error:
    count_byte in particular is omitted, so a caller cannot
    present the count from a reply whose other fields were
    refused (#300)."""
    info = {"raw_len": len(packet)}
    if len(packet) < 20 or packet[:4] != b"BNXR":
        info["error"] = "not a BNXR packet"
        return info
    if packet[4:10] != _BNXR_HEADER_MID \
            or packet[11:19] != _BNXR_HEADER_TAIL:
        info["error"] = "BNXR fixed header mismatch"
        return info
    # First record after the 19-byte fixed header: module name.
    pos = 19
    n = packet[pos]
    if pos + 1 + n > len(packet):
        # Declared module length overruns the datagram:
        # refuse the field rather than present a truncated
        # module name as fact.
        info["error"] = "truncated BNXR module record"
        return info
    module = _clean_wire_text(packet[pos + 1:pos + 1 + n])
    if not module:
        # Empty, invalid-UTF-8, or control-bearing module name:
        # not a module witness.
        info["error"] = "invalid BNXR module record"
        return info
    info["count_byte"] = packet[10]
    info["module"] = module
    pos += 1 + n
    # Remaining records (NWSync URL, content hash, version) are
    # length-prefixed. The version is accepted only when a whole
    # record payload is exactly the version string: scanning all
    # post-module bytes let a version-shaped substring inside the
    # URL pose as the server build (#300). A record whose length
    # overruns the datagram ends the walk with no version.
    while pos < len(packet):
        n = packet[pos]
        if pos + 1 + n > len(packet):
            break
        payload = packet[pos + 1:pos + 1 + n]
        if _VERSION_RECORD.fullmatch(payload):
            info["version"] = payload.decode("ascii")
            break
        pos += 1 + n
    return info


def _validate_host_port(host, port) -> None:
    if not isinstance(host, str) or not host \
            or _has_control(host) \
            or any(ch.isspace() for ch in host):
        # host=None resolved to 127.0.0.1, silently aiming BNXI
        # at localhost (#300).
        raise ValueError(
            f"poll host must be a non-empty hostname or IPv4 "
            f"address, got {host!r}")
    if ":" in host:
        # The whole client is AF_INET; refuse an IPv6 literal
        # cleanly instead of a raw gaierror (#300).
        raise ValueError(
            f"poll host {host!r} is an IPv6 literal; "
            "cleartext polling is IPv4-only")
    if isinstance(port, bool) or not isinstance(port, int) \
            or not 1 <= port <= 65535:
        raise ValueError(
            f"poll port must be an integer in 1..65535, "
            f"got {port!r}")


def _validate_timeout(timeout) -> float:
    if isinstance(timeout, bool) \
            or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) \
            or not 0 < timeout <= 3600:
        raise ValueError(
            f"poll timeout must be a finite number of seconds "
            f"in (0, 3600], got {timeout!r}")
    return float(timeout)


def _resolve_addrs(host: str, port: int) -> list:
    """Resolve the polled host ONCE to its (ip, port) addresses, in
    resolver order, deduplicated. Every address is a BNES send
    destination and the whole set is the accepted reply sources, so
    the two can never disagree: handing the hostname to sendto
    would resolve a second time, and a DNS flip between the
    resolutions would send to an address outside the expected set
    and fail closed on a genuine reply. A hostname may resolve to
    several addresses; any of them, on the polled port, counts as
    a reply source."""
    _validate_host_port(host, port)
    try:
        infos = socket.getaddrinfo(host, port, socket.AF_INET,
                                   socket.SOCK_DGRAM)
    except OSError as exc:
        raise OSError(
            f"cannot resolve poll host {host!r} to an IPv4 "
            f"address: {exc}") from exc
    addrs = []
    for info in infos:
        addr = (info[4][0], info[4][1])
        if addr not in addrs:
            addrs.append(addr)
    if not addrs:
        raise OSError(f"no addresses resolved for {host!r}")
    return addrs


def _recv_from_expected(sock, expected: set, timeout: float,
                        magic: bytes, validate=None):
    """Receive one datagram from an expected source address whose
    payload carries this phase's magic (BNER, then BNXR) and, when
    validate is given, passes it (a BNER must parse as a real name
    record before it earns the BNXI identity packet, #300).

    Returns (data, addr) so the caller can aim the next phase at
    the address that actually answered. Datagrams from any other
    sender, datagrams from an expected sender carrying the wrong
    magic or failing validation, and non-timeout recv errors are
    dropped and the wait continues until the timeout budget for
    this phase expires or the per-phase drop cap is hit, so a
    stray or spoofed reply cannot pose as the polled server, a
    duplicate BNER cannot be consumed as the BNXR reply, a
    mismatched flood cannot spin the loop for the whole budget,
    and one ICMP-refused recv cannot kill a wait another resolved
    address might still answer. Raises socket.timeout if no
    matching reply arrives in time."""
    deadline = time.monotonic() + timeout
    dropped = 0
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout(
                "no reply from polled server within timeout")
        sock.settimeout(remaining)
        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            raise
        except OSError:
            data, addr = None, None
        if data is not None \
                and (addr[0], addr[1]) in expected \
                and data[:4] == magic \
                and (validate is None or validate(data)):
            return data, (addr[0], addr[1])
        dropped += 1
        if dropped > _MAX_DROPPED_PER_PHASE:
            raise socket.timeout(
                "too many mismatched datagrams from polled "
                "server within timeout")


def poll_server(host: str, port: int, account: str = "dm",
                public_id: str = "", timeout: float = 3.0) -> dict:
    """Poll a server in cleartext. Returns a dict with whatever
    answered: server_name (BNER), module / count_byte / version
    (BNXR). Only replies whose UDP source address matches the
    polled host and port are accepted; others are ignored.

    The timeout budget applies per phase (BNER wait, then BNXR
    wait), so a poll can take up to twice the timeout in waits;
    name resolution is blocking DNS outside that budget. Raises
    socket.timeout only if nothing answers the BNER phase: once a
    valid BNER has answered, a BNXI send failure or BNXR timeout
    returns the partial result with an "error" key instead of
    discarding the server name the caller already earned (#300).
    Invalid host/port/account/public_id/timeout raise ValueError
    before anything is resolved or sent."""
    # Validate everything and build both packets before resolving
    # or sending, so bad inputs fail cleanly up front instead of
    # after the BNES datagram is already on the wire (#300).
    _validate_host_port(host, port)
    timeout = _validate_timeout(timeout)
    bnes = build_bnes()
    bnxi = build_bnxi(account, public_id)
    resolved = _resolve_addrs(host, port)
    expected = set(resolved)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        result = {"host": host, "port": port}
        # BNES is an unauthenticated probe with nothing sensitive
        # in it, so send it to every resolved address: probing
        # only resolved[0] left no fallback when the first
        # address was dead but a later one was the live server,
        # even though replies from that later address were
        # already accepted. The first valid reply wins, and
        # BNXI - which carries the account and public_id - goes
        # only to the address that answered with a BNER that
        # parses as a real name record. A send error on one
        # address (e.g. no route) must not kill the fallback to
        # the rest; only if every send fails does it raise.
        sent = 0
        last_error = None
        for addr in resolved:
            try:
                sock.sendto(bnes, addr)
                sent += 1
            except OSError as exc:
                last_error = exc
        if not sent:
            raise last_error
        data, responder = _recv_from_expected(
            sock, expected, timeout, b"BNER",
            validate=lambda pkt: parse_bner(pkt) is not None)
        result["server_name"] = parse_bner(data)
        try:
            sock.sendto(bnxi, responder)
        except OSError as exc:
            result["error"] = f"bnxi send failed: {exc}"
            return result
        # Pin the BNXR wait to the BNER responder: BNXI went only
        # there, so a BNXR from another resolved address (a second
        # server behind the hostname, or a spoof from that
        # address) is not a reply to this poll and must not supply
        # the module fields.
        try:
            data, _responder = _recv_from_expected(
                sock, {responder}, timeout, b"BNXR")
        except socket.timeout:
            result["error"] = "bnxr timeout"
            return result
        result.update(parse_bnxi_reply(data))
        return result
    finally:
        sock.close()
