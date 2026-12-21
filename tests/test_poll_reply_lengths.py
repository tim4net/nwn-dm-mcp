#!/usr/bin/env python3
"""Poll reply length-field strictness (#107, hardened #468).

parse_bner trusted the peer-declared u32 name length and
parse_bnxi_reply trusted the module length byte, so a truncated
or lying datagram yielded a cut-off server/module name presented
as fact. Declared lengths that overrun the datagram refuse the
field. build_bnxi refuses an account/public_id over the 255-byte
length-prefix cap with a field-named error, and poll_server
builds that packet before resolving or sending.

Hardened per #468: verdicts are explicit checks, never bare
asserts, so the verdict survives python3 -O (the negatives leg
AST-scans this file for Assert nodes); golden literal packets pin
the BNER/BNXR layouts independently of the builders; trailing,
declared-shorter, NUL/control/non-UTF8, multibyte-boundary,
short-packet and max-u32 cases are witnessed; BNXR results are
exact dicts with count variation and per-header-byte mutation;
build_bnxi structure/order/encoding are pinned exactly; the
poll_server fake counts socket creation/close, records
settimeout, and drives oversize-account, oversize-public_id,
positive-control and wrong-marker (no BNXI sent) legs. Each BNER
refusal is paired with its repaired variant parsing, so a refusal
for the wrong cause cannot pass.

Run: python3 tests/test_poll_reply_lengths.py
Also under -O: same verdict, same check count.
"""
import ast
import os
import socket as real_socket
import struct
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll  # noqa: E402
from nwn_dm_mcp.protocol import (  # noqa: E402
    BUILD_GITHASH, BUILD_NUMBER, BUILD_POSTFIX, BUILD_REVISION)

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: " + msg)


# Named layout fields, per poll.py docstrings.
BNER_MAGIC = b"BNER"
BNER_MARKER = 0x55
BNXR_MAGIC = b"BNXR"
BNXR_MID = b"\x02\x14\xfd\x00\x01\x28"
BNXR_TAIL = b"\x06\x00\x01\x01\x00\x01\x01\x00"


def bner_declared(declared, raw, marker=BNER_MARKER,
                  magic=BNER_MAGIC):
    return magic + bytes([marker]) + struct.pack("<I", declared) + raw


def bnxr_declared(declared, raw, count=1):
    header = BNXR_MAGIC + BNXR_MID + bytes([count]) + BNXR_TAIL
    check(len(header) == 19, "fixture BNXR header is 19 bytes")
    return header + bytes([declared]) + raw


def lp(payload):
    check(len(payload) <= 255, "fixture record over 255 bytes")
    return bytes([len(payload)]) + payload


# Golden literals, independent of the builders above.
GOLDEN_BNER = bytes.fromhex(
    "424e4552"      # BNER
    "55"            # marker
    "04000000"      # u32 LE name length 4
    "5265616c")     # Real
GOLDEN_BNXR = bytes.fromhex(
    "424e5852"          # BNXR
    "0214fd000128"      # header mid
    "02"                # count byte
    "0600010100010100"  # header tail
    "04" "4d6f6431")    # module record: Mod1


def expect_bnxi(packet, fields, label):
    want = {"raw_len": len(packet)}
    want.update(fields)
    got = poll.parse_bnxi_reply(packet)
    check(got == want, f"{label}: got {got!r} want {want!r}")


def expect_value_error(fn, needles, label):
    try:
        fn()
    except ValueError as exc:
        for needle in needles:
            check(needle in str(exc),
                  f"{label}: error {exc!r} lacks {needle!r}")
    else:
        raise SystemExit(f"FAIL: {label}: no ValueError raised")


# --- BNER -------------------------------------------------------

def test_bner_golden_and_exact_length():
    check(GOLDEN_BNER == bner_declared(4, b"Real"),
          "golden BNER matches builder shape")
    check(poll.parse_bner(GOLDEN_BNER) == "Real", "golden BNER")
    check(poll.parse_bner(bner_declared(1, b"R")) == "R", "1-byte")
    # Zero-length is an empty name, distinct from the None refusal.
    zero = poll.parse_bner(bner_declared(0, b""))
    check(zero == "" and zero is not None, "zero-length BNER is ''")


def test_bner_overrun_and_declared_shorter_refused():
    for declared, raw in [(100, b"Real"), (5, b"Real"),
                          (0xFFFFFFFF, b"Real"), (256, b"R" * 4),
                          (60000, b"Real")]:
        check(poll.parse_bner(bner_declared(declared, raw)) is None,
              f"overrun declared={declared}")
    # Declared shorter than carried: no silent truncation to "Re",
    # and trailing garbage after the declared name refuses too.
    check(poll.parse_bner(bner_declared(2, b"Real")) is None,
          "declared 2 carries Real")
    check(poll.parse_bner(bner_declared(4, b"Real") + b"junk")
          is None, "trailing garbage")
    check(poll.parse_bner(bner_declared(0, b"R")) is None,
          "declared 0 carries 1")
    # Repaired variants parse: refusal was the length, not the name.
    check(poll.parse_bner(bner_declared(4, b"Real")) == "Real",
          "repaired length parses")


def test_bner_short_and_wrong_magic_refused():
    for cut in range(len(GOLDEN_BNER)):
        check(poll.parse_bner(GOLDEN_BNER[:cut]) is None,
              f"BNER truncated to {cut} bytes")
    for magic in (b"BNEX", b"bner", b"BNXR", b"\x00NER"):
        check(poll.parse_bner(
            bner_declared(4, b"Real", magic=magic)) is None,
            f"wrong magic {magic!r}")
    check(poll.parse_bner(bner_declared(4, b"Real")) == "Real",
          "repaired magic parses")


def test_bner_marker_sweep_refused():
    # Every marker but 0x55 refuses; a wrong-marker responder must
    # not earn the BNXI identity packet (integration leg below).
    for marker in range(256):
        if marker == BNER_MARKER:
            continue
        check(poll.parse_bner(
            bner_declared(4, b"Real", marker=marker)) is None,
            f"marker {marker:#04x} refused")
    check(poll.parse_bner(
        bner_declared(4, b"Real", marker=BNER_MARKER)) == "Real",
        "marker 0x55 parses")


def test_bner_name_cap_and_multibyte_boundary():
    check(poll.parse_bner(bner_declared(255, b"R" * 255))
          == "R" * 255, "255 ASCII parses")
    check(poll.parse_bner(bner_declared(256, b"R" * 256)) is None,
          "256 ASCII refused")
    # Cap is on bytes: 127 two-byte chars + 1 ASCII = 255 bytes.
    name = "é" * 127 + "R"
    raw = name.encode("utf-8")
    check(len(raw) == 255, "multibyte fixture is 255 bytes")
    check(poll.parse_bner(bner_declared(255, raw)) == name,
          "255-byte multibyte parses whole")
    raw256 = ("é" * 128).encode("utf-8")
    check(len(raw256) == 256, "multibyte fixture is 256 bytes")
    check(poll.parse_bner(bner_declared(256, raw256)) is None,
          "256-byte multibyte refused, not split")


def test_bner_dirty_names_refused():
    for raw, label in [(b"Re\x00al", "embedded NUL"),
                       (b"Re\nal", "newline"),
                       (b"Re\x1b[31m", "ANSI escape"),
                       (b"Re\x7f", "DEL"),
                       ("Re\u0080".encode("utf-8"), "C1 control"),
                       (b"Re\xffal", "invalid UTF-8"),
                       (b"Re\xc3", "truncated UTF-8")]:
        check(poll.parse_bner(bner_declared(len(raw), raw)) is None,
              f"dirty name refused: {label}")
    check(poll.parse_bner(bner_declared(4, b"Real")) == "Real",
          "clean name still parses")


# --- BNXR -------------------------------------------------------

def test_bnxi_golden_exact_dict_and_count_variation():
    expect_bnxi(GOLDEN_BNXR, {"count_byte": 2, "module": "Mod1"},
                "golden BNXR")
    for count in (0, 1, 2, 255):
        expect_bnxi(bnxr_declared(4, b"Mod1", count=count),
                    {"count_byte": count, "module": "Mod1"},
                    f"count byte {count}")


def test_bnxi_header_mutation_refused():
    base = bytearray(bnxr_declared(4, b"Mod1"))
    for idx in list(range(4, 10)) + list(range(11, 19)):
        mutated = bytearray(base)
        mutated[idx] ^= 0xFF
        expect_bnxi(bytes(mutated),
                    {"error": "BNXR fixed header mismatch"},
                    f"header byte {idx} mutated")
    expect_bnxi(b"BNXS" + bytes(base[4:]),
                {"error": "not a BNXR packet"}, "bad magic")
    expect_bnxi(b"bnxr" + bytes(base[4:]),
                {"error": "not a BNXR packet"}, "lowercase magic")


def test_bnxi_module_refusals_exact_dict():
    # Overrun: only raw_len + error, no module/count presented.
    expect_bnxi(bnxr_declared(200, b"Mod1"),
                {"error": "truncated BNXR module record"},
                "module overrun")
    expect_bnxi(bnxr_declared(5, b"Mod1"),
                {"error": "truncated BNXR module record"},
                "module overrun by one")
    # Independently shaped 19-byte header-only packet (not a
    # builder slice) and shorter packets hit the floor.
    header_only = BNXR_MAGIC + BNXR_MID + b"\x01" + BNXR_TAIL
    check(len(header_only) == 19, "header-only fixture is 19")
    expect_bnxi(header_only, {"error": "not a BNXR packet"},
                "19-byte header only")
    expect_bnxi(b"", {"error": "not a BNXR packet"}, "empty")
    expect_bnxi(BNXR_MAGIC, {"error": "not a BNXR packet"}, "magic")
    # Zero-length, dirty and non-UTF8 module names refuse.
    expect_bnxi(bnxr_declared(0, b""),
                {"error": "invalid BNXR module record"},
                "zero-length module")
    for raw, label in [(b"Mo\x00d", "NUL"), (b"Mo\nd", "newline"),
                       (b"Mo\xff", "invalid UTF-8")]:
        expect_bnxi(bnxr_declared(len(raw), raw),
                    {"error": "invalid BNXR module record"},
                    f"dirty module {label}")


def test_bnxi_trailing_records():
    base = bnxr_declared(4, b"Mod1")
    ok = {"count_byte": 1, "module": "Mod1"}
    # Trailing non-version record: ignored, module stands.
    expect_bnxi(base + lp(b"junk"), ok, "trailing junk record")
    # Trailing record whose length overruns: walk ends, no version,
    # module already earned stands.
    expect_bnxi(base + b"\x05ab", ok, "trailing overrun record")
    expect_bnxi(base + b"\x00", ok, "trailing zero record")
    # Multibyte module at the byte cap parses whole.
    name = "é" * 127 + "R"
    raw = name.encode("utf-8")
    expect_bnxi(bnxr_declared(255, raw),
                {"count_byte": 1, "module": name},
                "255-byte multibyte module")


# --- build_bnxi -------------------------------------------------

def parse_bnxi_fields(packet):
    check(packet[:4] == b"BNXI", "BNXI magic")
    check(packet[4:7] == b"\xca\xa0\x06", "BNXI client tag + 0x06")
    pos = 7
    fields = []
    for _ in range(2):
        n = packet[pos]
        fields.append(packet[pos + 1:pos + 1 + n])
        pos += 1 + n
    check(packet[pos:pos + 4] == b"\x00\x00\x20\x0b",
          "BNXI conn tail / connection / platform bytes")
    pos += 4
    for _ in range(4):
        n = packet[pos]
        fields.append(packet[pos + 1:pos + 1 + n])
        pos += 1 + n
    check(pos == len(packet), "BNXI has no trailing bytes")
    return fields


def test_build_bnxi_exact_structure():
    packet = poll.build_bnxi("dm", "pub123")
    fields = parse_bnxi_fields(packet)
    check(fields[0] == b"dm", "account field first, exact content")
    check(fields[1] == b"pub123",
          "public_id field second, exact content")
    check(fields[2] == str(BUILD_NUMBER).encode(), "build number")
    check(fields[3] == str(BUILD_REVISION).encode(), "revision")
    check(fields[4] == str(BUILD_POSTFIX).encode(), "postfix")
    check(fields[5] == BUILD_GITHASH, "git hash")
    # Swapped order would be a different packet and parse swapped.
    swapped = parse_bnxi_fields(poll.build_bnxi("pub123", "dm"))
    check(swapped[0] == b"pub123" and swapped[1] == b"dm",
          "field order is positional")
    # At-cap fields build with exact 255 prefixes and content.
    packet = poll.build_bnxi("a" * 255, "b" * 255)
    fields = parse_bnxi_fields(packet)
    check(fields[0] == b"a" * 255, "255 account exact")
    check(fields[1] == b"b" * 255, "255 public_id exact")
    # Empty public_id is allowed; empty account is not.
    check(parse_bnxi_fields(poll.build_bnxi("dm", ""))[1] == b"",
          "empty public_id builds")
    expect_value_error(lambda: poll.build_bnxi("", "x"),
                       ["account", "empty"], "empty account")


def test_build_bnxi_oversize_field_named_errors():
    expect_value_error(lambda: poll.build_bnxi("a" * 256, ""),
                       ["account", "256", "255"],
                       "oversize account names account")
    expect_value_error(lambda: poll.build_bnxi("dm", "b" * 256),
                       ["public_id", "256", "255"],
                       "oversize public_id names public_id")
    # Both oversize: account is refused first.
    expect_value_error(
        lambda: poll.build_bnxi("a" * 300, "b" * 400),
        ["account", "300"], "both oversize names account first")
    # Cap is UTF-8 bytes, not characters: 128 two-byte chars.
    expect_value_error(lambda: poll.build_bnxi("é" * 128, ""),
                       ["account", "256", "255"],
                       "multibyte oversize account")
    check(parse_bnxi_fields(
        poll.build_bnxi("é" * 127 + "R", ""))[0]
        == ("é" * 127 + "R").encode("utf-8"),
        "255-byte multibyte account builds exact")


def test_build_bnxi_wrong_types_and_dirty():
    for bad in (None, 123, b"dm", True):
        expect_value_error(lambda bad=bad: poll.build_bnxi(bad, ""),
                           ["account", "string"],
                           f"account type {type(bad).__name__}")
        expect_value_error(lambda bad=bad: poll.build_bnxi("dm", bad),
                           ["public_id", "string"],
                           f"public_id type {type(bad).__name__}")
    expect_value_error(lambda: poll.build_bnxi("d\x00m", ""),
                       ["account", "control"], "NUL account")
    expect_value_error(lambda: poll.build_bnxi("dm", "p\nx"),
                       ["public_id", "control"], "newline public_id")
    expect_value_error(lambda: poll.build_bnxi("\ud800", ""),
                       ["account", "UTF-8"], "surrogate account")


# --- poll_server integration ------------------------------------

ADDR = ("192.0.2.10", 5121)


class FakeNet:
    """Socket factory + resolver double that records everything."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.created = []
        self.sent = []
        self.closes = 0
        self.timeouts = []
        self.resolutions = []

    def socket(self, family, socktype):
        self.created.append((family, socktype))
        net = self

        class FakeSocket:
            def settimeout(self, value):
                net.timeouts.append(value)

            def sendto(self, data, addr):
                net.sent.append((data, addr))

            def recvfrom(self, bufsize):
                check(bufsize == 65535, "recv buffer size")
                if not net.replies:
                    raise real_socket.timeout("no more replies")
                return net.replies.pop(0)

            def close(self):
                net.closes += 1

        return FakeSocket()

    def getaddrinfo(self, host, port, family, socktype):
        self.resolutions.append((host, port, family, socktype))
        return [(real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
                 "", ADDR)]


def run_poll(net, **kwargs):
    real = poll.socket
    poll.socket = types.SimpleNamespace(
        socket=net.socket,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=net.getaddrinfo)
    try:
        return poll.poll_server("192.0.2.10", 5121, **kwargs)
    finally:
        poll.socket = real


def test_poll_server_oversize_before_resolve_or_send():
    for kwargs, field in [({"account": "a" * 256}, "account"),
                          ({"account": "dm",
                            "public_id": "b" * 256}, "public_id")]:
        net = FakeNet([])
        expect_value_error(lambda: run_poll(net, **kwargs),
                           [field, "255"],
                           f"poll oversize {field}")
        check(net.created == [], f"{field}: no socket created")
        check(net.resolutions == [], f"{field}: no resolution")
        check(net.sent == [], f"{field}: nothing sent")
        check(net.closes == 0, f"{field}: nothing to close")


def test_poll_server_positive_control():
    net = FakeNet([(GOLDEN_BNER, ADDR), (GOLDEN_BNXR, ADDR)])
    result = run_poll(net, account="dm", public_id="pub123",
                      timeout=2.0)
    check(result == {"host": "192.0.2.10", "port": 5121,
                     "server_name": "Real",
                     "raw_len": len(GOLDEN_BNXR),
                     "count_byte": 2, "module": "Mod1"},
          f"positive control result {result!r}")
    check(net.created == [(real_socket.AF_INET,
                           real_socket.SOCK_DGRAM)],
          "one AF_INET/SOCK_DGRAM socket created")
    check(net.resolutions == [("192.0.2.10", 5121,
                               real_socket.AF_INET,
                               real_socket.SOCK_DGRAM)],
          "resolved once with AF_INET/SOCK_DGRAM")
    check([data[:4] for data, _ in net.sent] == [b"BNES", b"BNXI"],
          "BNES then BNXI sent")
    check(net.sent[1][0] == poll.build_bnxi("dm", "pub123"),
          "BNXI on the wire is the exact built packet")
    check(all(addr == ADDR for _, addr in net.sent),
          "both datagrams to the resolved address")
    check(net.closes == 1, "socket closed exactly once")
    check(len(net.timeouts) == 2
          and all(0 < t <= 2.0 for t in net.timeouts),
          f"settimeout recorded per phase {net.timeouts!r}")


def test_poll_server_wrong_marker_earns_no_bnxi():
    wrong = bner_declared(4, b"Real", marker=0x54)
    net = FakeNet([(wrong, ADDR)])
    try:
        run_poll(net, account="dm", public_id="pub123", timeout=2.0)
    except real_socket.timeout:
        pass
    else:
        raise SystemExit("FAIL: wrong-marker poll did not time out")
    check([data[:4] for data, _ in net.sent] == [b"BNES"],
          "wrong-marker BNER earns no BNXI")
    check(net.closes == 1, "socket closed after timeout")


def test_no_bare_asserts():
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(asserts == [], "no bare assert nodes (verdict under -O)")


def main():
    tests = [(name, obj) for name, obj in sorted(globals().items())
             if name.startswith("test_") and callable(obj)]
    check(len(tests) >= 14, f"registry found {len(tests)} tests")
    for _name, fn in tests:
        fn()
    print(f"poll reply lengths OK ({len(tests)} tests, "
          f"{CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
