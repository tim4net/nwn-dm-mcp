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
import socket
import struct
import time

from .protocol import BUILD_GITHASH, BUILD_NUMBER, BUILD_POSTFIX, \
    BUILD_REVISION

_CLIENT_TAG = b"\xca\xa0"  # per-client constant seen in BNES/BNXI/BNLM


def _lp(s: bytes) -> bytes:
    if len(s) > 255:
        raise ValueError(
            f"length-prefixed poll field is {len(s)} bytes; "
            "the one-byte length prefix caps it at 255")
    return bytes([len(s)]) + s


def build_bnes() -> bytes:
    return b"BNES" + _CLIENT_TAG + b"\x00" * 12


def build_bnxi(account: str, public_id: str) -> bytes:
    out = bytearray()
    out += b"BNXI" + _CLIENT_TAG + b"\x06"
    out += _lp(account.encode())
    out += _lp(public_id.encode())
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
    if 9 + n > len(packet):
        # Declared name length overruns the datagram: refuse
        # rather than present a truncated name as the server
        # name.
        return None
    return packet[9:9 + n].decode("utf-8", "replace")


def parse_bnxi_reply(packet: bytes) -> dict:
    """Parse a BNXR reply into its labelled fields."""
    info = {"raw_len": len(packet)}
    if len(packet) < 20 or packet[:4] != b"BNXR":
        info["error"] = "not a BNXR packet"
        return info
    info["count_byte"] = packet[10]
    # First record after the 19-byte fixed header: module name.
    pos = 19
    if pos < len(packet):
        n = packet[pos]
        if pos + 1 + n > len(packet):
            # Declared module length overruns the datagram:
            # refuse the field rather than present a truncated
            # module name as fact.
            info["error"] = "truncated BNXR module record"
        else:
            info["module"] = packet[pos + 1:pos + 1 + n].decode(
                "utf-8", "replace")
        pos += 1 + n
    # Remaining records are tag/length framed loosely; the version
    # string is a printable run - extract it directly by pattern,
    # but only from the records after the module record: searching
    # the whole packet let a version-shaped run inside the module
    # name (or inside a truncated module record, above) pose as
    # the server build, ahead of the real version record. The
    # component bounds keep a lying datagram from presenting a
    # tens-of-kilobytes digit/hex run as the version; the real
    # string is 8193.37.17.26c6e573.S.11.0.RX, so six digits and
    # sixteen hex chars per component is generous headroom. The
    # lookarounds refuse a match that is merely the tail/head of
    # a longer alphanumeric run.
    if "error" not in info:
        import re as _re
        m = _re.search(
            rb"(?<![0-9A-Za-z.])8193\.\d{1,6}\.\d{1,6}"
            rb"\.[0-9a-f]{1,16}\.S\.\d{1,6}\.\d{1,6}\.RX"
            rb"(?![0-9A-Za-z])",
            packet[pos:])
        if m:
            info["version"] = m.group(0).decode("ascii")
    return info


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
    infos = socket.getaddrinfo(host, port, socket.AF_INET,
                               socket.SOCK_DGRAM)
    addrs = []
    for info in infos:
        addr = (info[4][0], info[4][1])
        if addr not in addrs:
            addrs.append(addr)
    if not addrs:
        raise OSError(f"no addresses resolved for {host!r}")
    return addrs


def _recv_from_expected(sock, expected: set, timeout: float,
                        magic: bytes):
    """Receive one datagram from an expected source address whose
    payload carries this phase's magic (BNER, then BNXR).

    Returns (data, addr) so the caller can aim the next phase at
    the address that actually answered. Datagrams from any other
    sender, and datagrams from an expected sender carrying the
    wrong magic, are ignored and the wait continues until the
    timeout budget for this phase expires, so a stray or spoofed
    reply cannot pose as the polled server and a duplicate BNER
    (BNES goes to every resolved address, so a second address
    may answer too, or the server may retransmit) cannot be
    consumed as the BNXR reply and lose the module fields.
    Raises socket.timeout if no matching reply arrives in time."""
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise socket.timeout(
                "no reply from polled server within timeout")
        sock.settimeout(remaining)
        data, addr = sock.recvfrom(65535)
        if (addr[0], addr[1]) in expected \
                and data[:4] == magic:
            return data, (addr[0], addr[1])
        # Mismatched source or wrong-phase magic: drop it and
        # keep waiting within the same budget.


def poll_server(host: str, port: int, account: str = "dm",
                public_id: str = "", timeout: float = 3.0) -> dict:
    """Poll a server in cleartext. Returns a dict with whatever
    answered: server_name (BNER), module / count_byte / version
    (BNXR). Only replies whose UDP source address matches the
    polled host and port are accepted; others are ignored.
    Raises socket.timeout if nothing answers."""
    # Build both packets before resolving or sending, so an
    # oversize account/public_id fails cleanly up front instead
    # of after the BNES datagram is already on the wire.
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
        # already accepted. The first expected reply wins, and
        # BNXI - which carries the account and public_id - goes
        # only to the address that answered. A send error on one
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
            sock, expected, timeout, b"BNER")
        name = parse_bner(data)
        if name is not None:
            result["server_name"] = name
        sock.sendto(bnxi, responder)
        # Pin the BNXR wait to the BNER responder: BNXI went only
        # there, so a BNXR from another resolved address (a second
        # server behind the same hostname, or a spoof from that
        # address) is not a reply to this poll and must not supply
        # the module fields.
        data, _responder = _recv_from_expected(
            sock, {responder}, timeout, b"BNXR")
        result.update(parse_bnxi_reply(data))
        return result
    finally:
        sock.close()
