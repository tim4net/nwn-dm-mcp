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

from .protocol import BUILD_GITHASH, BUILD_NUMBER, BUILD_POSTFIX, \
    BUILD_REVISION

_CLIENT_TAG = b"\xca\xa0"  # per-client constant seen in BNES/BNXI/BNLM


def _lp(s: bytes) -> bytes:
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
    n = struct.unpack_from("<I", packet, 5)[0]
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
        info["module"] = packet[pos + 1:pos + 1 + n].decode(
            "utf-8", "replace")
        pos += 1 + n
    # Remaining records are tag/length framed loosely; the version
    # string is a printable run - extract it directly by pattern.
    import re as _re
    m = _re.search(rb"8193\.\d+\.\d+\.[0-9a-f]+\.S\.\d+\.\d+\.RX",
                   packet)
    if m:
        info["version"] = m.group(0).decode("ascii")
    return info


def poll_server(host: str, port: int, account: str = "dm",
                public_id: str = "", timeout: float = 3.0) -> dict:
    """Poll a server in cleartext. Returns a dict with whatever
    answered: server_name (BNER), module / count_byte / version
    (BNXR). Raises socket.timeout if nothing answers."""
    if port == 5121:
        raise ValueError("refusing to poll the live server port "
                         "(5121)")
    addr = (host, port)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)
    try:
        result = {"host": host, "port": port}
        sock.sendto(build_bnes(), addr)
        data, _ = sock.recvfrom(65535)
        name = parse_bner(data)
        if name is not None:
            result["server_name"] = name
        sock.sendto(build_bnxi(account, public_id), addr)
        data, _ = sock.recvfrom(65535)
        result.update(parse_bnxi_reply(data))
        return result
    finally:
        sock.close()
