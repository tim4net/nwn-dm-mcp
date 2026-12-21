#!/usr/bin/env python3
"""BNXR version extraction pinning (#107, hardened #474).

parse_bnxi_reply must take the server build only from a whole,
bounded, length-prefixed version record after a well-formed
module record: not from module-name text, not from a substring
of a URL record, not past a truncated/invalid module, and not
from an over-bound component. Every case asserts the exact
result dict, so a stale error key, wrong count_byte/raw_len,
or a refusal for the wrong cause cannot pass.

Run: python3 tests/test_poll_version_pin.py
Also under -O: verdicts raise SystemExit, never assert
(the negatives leg AST-scans this file for Assert nodes).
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

REAL = b"8193.37.17.26c6e573.S.11.0.RX"
FAKE = b"8193.99.99.deadbeef.S.99.99.RX"

# Named fixed-header fields, per the documented BNXR layout in
# poll.py: magic, mid bytes, count byte at [10], tail bytes.
MAGIC = b"BNXR"
HEADER_MID = b"\x02\x14\xfd\x00\x01\x28"
HEADER_TAIL = b"\x06\x00\x01\x01\x00\x01\x01\x00"

CHECKS = [0]


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise SystemExit("FAIL: " + msg)


def lp(payload):
    check(len(payload) <= 255, "fixture record over 255 bytes")
    return bytes([len(payload)]) + payload


def bnxr(records, count=1, declared=None):
    """records: list of payloads after the header. The first is
    the module record; declared overrides its length byte."""
    header = MAGIC + HEADER_MID + bytes([count]) + HEADER_TAIL
    check(len(header) == 19, "fixture header is 19 bytes")
    body = b""
    for i, payload in enumerate(records):
        if i == 0 and declared is not None:
            body += bytes([declared]) + payload
        else:
            body += lp(payload)
    return header + body


def expect(packet, fields, label):
    """Exact-dict assertion: raw_len plus exactly `fields`."""
    want = {"raw_len": len(packet)}
    want.update(fields)
    got = poll.parse_bnxi_reply(packet)
    check(got == want, f"{label}: got {got!r} want {want!r}")
    return got


def ok_fields(module, version=None, count=1):
    fields = {"count_byte": count, "module": module}
    if version is not None:
        fields["version"] = version.decode("ascii")
    return fields


# A BNXR packet written out as literal bytes, independent of
# the builder above: count 2, module "Mod1", a URL record, a
# hash record, then the REAL version record. If builder and
# parser drifted together, this fixture still pins the layout.
CAPTURED = bytes.fromhex(
    "424e5852"          # BNXR
    "0214fd000128"      # header mid
    "02"                # count byte
    "0600010100010100"  # header tail
    "04" "4d6f6431"     # module record: Mod1
    "11" "68747470733a2f2f782e6578616d706c65"  # https://x.example
    "08" "6465616462656566"                    # deadbeef
    "1d" "383139332e33372e31372e32366336653537332e532e31312e302e5258"
)


def test_captured_literal_fixture():
    check(len(CAPTURED) == 19 + 5 + 18 + 9 + 30,
          "captured fixture length")
    expect(CAPTURED, ok_fields("Mod1", REAL, count=2),
           "captured literal BNXR")


def test_real_version_after_module_ok():
    expect(bnxr([b"Mod1", REAL]), ok_fields("Mod1", REAL),
           "real version after module")


def test_count_byte_variation():
    for count in (0, 2, 255):
        expect(bnxr([b"Mod1", REAL], count=count),
               ok_fields("Mod1", REAL, count=count),
               f"count byte {count}")


def test_header_byte_mutation_refused():
    base = bytearray(bnxr([b"Mod1", REAL]))
    for idx in list(range(4, 10)) + list(range(11, 19)):
        mutated = bytearray(base)
        mutated[idx] ^= 0xFF
        expect(bytes(mutated),
               {"error": "BNXR fixed header mismatch"},
               f"header byte {idx} mutated")
    bad_magic = b"BNXS" + bytes(base[4:])
    expect(bad_magic, {"error": "not a BNXR packet"}, "bad magic")
    expect(b"BNXR\x02", {"error": "not a BNXR packet"}, "short")
    expect(b"", {"error": "not a BNXR packet"}, "empty")


def test_version_inside_module_name_ignored():
    mod = b"Mod " + FAKE
    expect(bnxr([mod, REAL]),
           ok_fields(mod.decode("ascii"), REAL),
           "fake version inside module name, module untruncated")
    # Fake in the module name and no real record: no version.
    expect(bnxr([mod]), ok_fields(mod.decode("ascii")),
           "fake version inside module name only")


def test_module_boundary_table():
    # Declared one past carried, valid version record present in
    # the carried bytes: still truncated, no version, no module.
    carried = b"Mod1" + lp(REAL)
    expect(bnxr([carried], declared=len(carried) + 1),
           {"error": "truncated BNXR module record"},
           "declared carried+1")
    expect(bnxr([b"Mod " + FAKE], declared=200),
           {"error": "truncated BNXR module record"},
           "declared 200 over fake-bearing name")
    # Declared exactly carried, no version record: module only.
    expect(bnxr([b"Mod1"]), ok_fields("Mod1"),
           "module only, no version record")
    # Empty / invalid-UTF8 / control module, each followed by a
    # valid version record: invalid, and no version leaks.
    for label, mod in (("empty", b""),
                       ("invalid utf8", b"Mod\xff1"),
                       ("control", b"Mod\x011"),
                       ("nul", b"Mod\x001")):
        expect(bnxr([mod, REAL]),
               {"error": "invalid BNXR module record"},
               f"{label} module with valid version after")


def test_over_bound_components_refused_as_whole_records():
    over = [
        b"8193333.37.17.26c6e573.S.11.0.RX",   # 7-digit build
        b"8193.3737373.17.26c6e573.S.11.0.RX",  # 7-digit segment
        b"8193.37.1717171.26c6e573.S.11.0.RX",
        b"8193.37.17.26c6e57326c6e5732.S.11.0.RX",  # 17-char hex
        b"8193.37.17.26c6e573.S.1111111.0.RX",
        b"8193.37.17.26c6e573.S.11.0000000.RX",
    ]
    for payload in over:
        expect(bnxr([b"Mod1", payload]), ok_fields("Mod1"),
               f"over-bound whole record {payload!r}")
    # A refused over-bound record does not poison a later real one.
    expect(bnxr([b"Mod1", over[0], REAL]),
           ok_fields("Mod1", REAL), "over-bound then real")


def test_at_bound_and_variation_positives():
    positives = [
        b"123456.123456.123456.0123456789abcdef.S.123456.123456.RX",
        b"1.2.3.a.S.4.5.RX",                    # 1-digit segments
        b"9000.1.2.ABCDEF12.S.3.4.RX",          # other build, upper hex
        b"08193.037.017.26C6E573.S.011.00.RX",  # leading zeros
        b"18193.37.17.26c6e573.S.11.0.RX",  # digit-prefixed = other build
    ]
    for payload in positives:
        expect(bnxr([b"Mod1", payload]),
               ok_fields("Mod1", payload),
               f"at-bound/variation positive {payload!r}")


def test_malformed_version_records_refused():
    bad = [
        b"x" + REAL,                 # prefixed inside one record
        REAL + b"9",                 # suffixed inside one record
        b"8193.37.17.26c6e573.S.11.RX",       # missing segment
        b"8193.37.17.26c6e573.S.11.0.0.RX",   # extra segment
        b"8193.37.17.26c6e573.s.11.0.RX",     # lowercase .s.
        b"8193.37.17.26c6e573.S.11.0.rx",     # lowercase .rx
        b"8193.37.17.26c6e57g.S.11.0.RX",     # non-hex hash char
        b"8193.37.17..S.11.0.RX",             # empty hash
        b"8193..17.26c6e573.S.11.0.RX",       # empty segment
    ]
    for payload in bad:
        expect(bnxr([b"Mod1", payload]), ok_fields("Mod1"),
               f"malformed whole record {payload!r}")


def test_raw_append_overrun_leg():
    # Labelled overrun leg (not a bounds witness): a raw giant
    # run after the module is not length-prefixed records, so
    # the walk ends on overrun and no version is presented.
    giant = b"8193." + b"9" * 60000 + b".17.26c6e573.S.11.0.RX"
    packet = bnxr([b"Mod1"]) + giant
    expect(packet, ok_fields("Mod1"), "raw giant append overrun")
    packet = bnxr([b"Mod1"]) + b"1" + REAL
    expect(packet, ok_fields("Mod1"), "raw prefixed append overrun")


def test_record_walk_semantics():
    url_with_fake = b"https://x.example/" + FAKE
    # URL/hash records before the version (the real layout),
    # with a version-shaped substring inside the URL record.
    expect(bnxr([b"Mod1", url_with_fake, b"deadbeef", REAL]),
           ok_fields("Mod1", REAL), "url substring then real")
    expect(bnxr([b"Mod1", url_with_fake]),
           ok_fields("Mod1"), "url substring only")
    # Duplicate version records: first wins.
    expect(bnxr([b"Mod1", REAL, FAKE]),
           ok_fields("Mod1", REAL), "duplicate versions first wins")
    # Zero-length record before the version is stepped over.
    expect(bnxr([b"Mod1", b"", REAL]),
           ok_fields("Mod1", REAL), "zero-length record before")
    # Overrunning record before a valid version ends the walk:
    # the version after it is not reached.
    packet = bnxr([b"Mod1"]) + bytes([200]) + b"short" + lp(REAL)
    expect(packet, ok_fields("Mod1"), "overrun record ends walk")
    # Trailing garbage after the version changes nothing.
    packet = bnxr([b"Mod1", REAL]) + b"\xff\xffgarbage"
    expect(packet, ok_fields("Mod1", REAL), "trailing garbage")


def _bner(name):
    raw = name.encode()
    return b"BNER" + b"\x55" + struct.pack("<I", len(raw)) + raw


class _FakeSocket:
    def __init__(self, queue):
        self.queue = list(queue)
        self.sent = []
        self.closed = False

    def settimeout(self, value):
        pass

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, bufsize):
        if not self.queue:
            raise real_socket.timeout("queue empty")
        return self.queue.pop(0)

    def close(self):
        self.closed = True


def _run_poll(bnxr_packet):
    host, port = "192.0.2.10", 5121
    fake = _FakeSocket([(_bner("Real Name"), (host, port)),
                        (bnxr_packet, (host, port))])
    namespace = types.SimpleNamespace(
        socket=lambda family, socktype: fake,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=lambda h, p, fam, typ: [
            (real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
             "", (host, port))],
    )
    real = poll.socket
    poll.socket = namespace
    try:
        result = poll.poll_server(host, port, timeout=3.0)
    finally:
        poll.socket = real
    check(fake.closed, "poll socket closed")
    return result


def test_poll_server_integration_spoof_shapes():
    mod = b"Mod " + FAKE
    packet = bnxr([mod, REAL])
    result = _run_poll(packet)
    want = {"host": "192.0.2.10", "port": 5121,
            "server_name": "Real Name", "raw_len": len(packet),
            "count_byte": 1, "module": mod.decode("ascii"),
            "version": REAL.decode("ascii")}
    check(result == want,
          f"poll_server module-name spoof: {result!r}")
    over = b"8193333.37.17.26c6e573.S.11.0.RX"
    packet = bnxr([b"Mod1", over])
    result = _run_poll(packet)
    want = {"host": "192.0.2.10", "port": 5121,
            "server_name": "Real Name", "raw_len": len(packet),
            "count_byte": 1, "module": "Mod1"}
    check(result == want,
          f"poll_server over-bound record: {result!r}")
    packet = bnxr([b"Mod1", b"https://x.example/" + FAKE])
    result = _run_poll(packet)
    want["raw_len"] = len(packet)
    check(result == want,
          f"poll_server url substring: {result!r}")


def test_no_bare_asserts():
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(not asserts,
          f"bare assert nodes present: {len(asserts)}")


def main():
    tests = [(name, fn) for name, fn in sorted(globals().items())
             if name.startswith("test_") and callable(fn)]
    check(len(tests) >= 10, f"registry found {len(tests)} tests")
    for _name, fn in tests:
        fn()
    print(f"poll version pin OK ({len(tests)} tests, "
          f"{CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
