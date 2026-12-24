#!/usr/bin/env python3
"""poll.py residual audit fixes (#300), audit-hardened (#689).

Every verdict goes through counted check()/check_eq()/
check_raises() helpers raising AssertionError, so the verdict
survives python3 -O (the old file had 44 bare asserts and
printed ok unconditionally; under -O every positive pin
vanished). An AST self-check pins zero bare asserts, a
negative control proves check() can fail, and the final line
pins the exact check count, identical plain and -O.

Exact pins: full result dicts (host/port/server_name/raw_len/
count_byte/module/version/error, no extra keys), full sent
packet bytes with destination addresses, exact tool_who
envelope text for partial/full/error-only/no-host shapes,
and per-branch refusal type plus exact reason text.
Deconflated legs: each invalid BNER shape alone earns no
BNXI; every one of the 14 BNXR fixed-header bytes flipped
individually; timeout/identity/host/port branches separated
by reason. Boundary matrices: timeout -inf/just-over-max/
largest legal, port -1/65536/legal 1 and 65535, host
whitespace/control/overlong/legal hostname, identity length
255/256 per field, DEL and C0/C1 controls in names/modules.
Version legs: hash-shaped record, leading/trailing junk,
duplicate records (first wins), record after a truncated
record. Flood legs pin the exact 128-drop cap, mismatched-
address flood, and the exact unconsumed remainder. Partial
matrix: BNXR parse error, mismatched-address BNXR, and a
second BNER during the BNXI wait. Fake state asserted
everywhere: socket closed, settimeout values, recv bufsize,
resolve calls, queue remainder.

Residuals pinned as-is, not endorsed: an empty BNER name
parses to "" and earns the BNXI identity packet; an
overlong (300-char) host passes validation and is handed to
the resolver; duplicate version records keep the first.

Run: python3 tests/test_poll_300_residual.py
"""
import ast
import os
import socket as real_socket
import struct
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll, server  # noqa: E402

HOST = "192.0.2.10"
PORT = 5121
GOOD = (HOST, PORT)
OTHER = ("192.0.2.99", PORT)
REAL_VERSION = b"8193.37.17.26c6e573.S.11.0.RX"
FAKE_VERSION = b"8193.99.99.deadbeef.S.99.99.RX"
BNES_PACKET = bytes.fromhex(
    "424e4553caa0000000000000000000000000")
BNXI_DM_EMPTY = bytes.fromhex(
    "424e5849caa00602646d000000200b043831393302333702313708"
    "3236633665353733")
BNXI_DM_PUB = bytes.fromhex(
    "424e5849caa00602646d035055420000200b043831393302333702"
    "3137083236633665353733")
NOTE_LINE = (
    "Note: the count above is the quick approximate check. "
    "For the named roster (each in-world character's name, "
    "first class and portrait) use dm_roster.")

CHECKS = [0]
EXPECTED_CHECKS = 399


def check(cond, label):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(label)


def check_eq(got, want, label):
    CHECKS[0] += 1
    if got != want:
        raise AssertionError(
            f"{label}: got {got!r}, want {want!r}")


def check_raises(exc_type, label, fn, *args, **kwargs):
    CHECKS[0] += 1
    try:
        fn(*args, **kwargs)
    except exc_type as exc:
        return exc
    raise AssertionError(
        f"{label}: {fn.__name__} accepted {args!r} {kwargs!r}")


def bner(name=b"Real Name", marker=b"\x55", declared=None,
         trailing=b""):
    if declared is None:
        declared = len(name)
    return (b"BNER" + marker + struct.pack("<I", declared)
            + name + trailing)


def bnxr(module=b"RealModule", count=2, records=b"",
         header_mid=b"\x02\x14\xfd\x00\x01\x28",
         header_tail=b"\x06\x00\x01\x01\x00\x01\x01\x00",
         declared=None):
    header = b"BNXR" + header_mid + bytes([count]) + header_tail
    if len(header) != 19:
        raise ValueError(f"fixture header {len(header)} != 19")
    if declared is None:
        declared = len(module)
    return header + bytes([declared]) + module + records


def record(payload):
    if len(payload) > 255:
        raise ValueError("fixture record too long")
    return bytes([len(payload)]) + payload


class FakeSocket:
    def __init__(self, queue, fail_bnxi=False, fail_bnes=False):
        self.queue = list(queue)
        self.sent = []
        self.closed = False
        self.fail_bnxi = fail_bnxi
        self.fail_bnes = fail_bnes
        self.timeouts = []
        self.bufsizes = []
        self.resolve_calls = []

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendto(self, data, addr):
        if self.fail_bnxi and data[:4] == b"BNXI":
            raise OSError("bnxi send refused")
        if self.fail_bnes and data[:4] == b"BNES":
            raise OSError("bnes send refused")
        self.sent.append((data, addr))

    def recvfrom(self, bufsize):
        self.bufsizes.append(bufsize)
        if not self.queue:
            raise real_socket.timeout("queue empty")
        item = self.queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def close(self):
        self.closed = True


def run_poll(queue, holder=None, addrs=None, **kwargs):
    fake = FakeSocket(
        queue,
        fail_bnxi=kwargs.pop("fail_bnxi", False),
        fail_bnes=kwargs.pop("fail_bnes", False))
    if holder is not None:
        holder.append(fake)
    resolve_calls = []

    def fake_getaddrinfo(h, port, family, socktype):
        resolve_calls.append((h, port, family, socktype))
        return [(real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
                 "", addr) for addr in (addrs or [GOOD])]

    namespace = types.SimpleNamespace(
        socket=lambda family, socktype: fake,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=fake_getaddrinfo,
        gaierror=real_socket.gaierror,
    )
    fake.resolve_calls = resolve_calls
    real = poll.socket
    poll.socket = namespace
    try:
        result = poll.poll_server(
            kwargs.pop("host", HOST), kwargs.pop("port", PORT),
            **kwargs)
    finally:
        poll.socket = real
    fake.resolve_calls = resolve_calls
    return result, fake


def check_fake_done(fake, label, timeout=3.0):
    check(fake.closed, f"{label}: socket closed")
    check_eq(set(fake.bufsizes), {65535},
             f"{label}: recv bufsize")
    check(len(fake.timeouts) >= 1,
          f"{label}: settimeout called")
    check(all(0 < value <= timeout for value in fake.timeouts),
          f"{label}: settimeout values within budget")
    check(all(value > timeout - 1 for value in fake.timeouts),
          f"{label}: settimeout values near budget")


def full_result(**over):
    result = {"host": HOST, "port": PORT,
              "server_name": "Real Name", "raw_len": 30,
              "count_byte": 2, "module": "RealModule"}
    result.update(over)
    return result


def test_harness_self_check():
    with open(os.path.abspath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    bare = [n for n in ast.walk(tree)
            if isinstance(n, ast.Assert)]
    check_eq(len(bare), 0, "zero bare asserts in file")
    before = CHECKS[0]
    try:
        check(False, "negative control")
    except AssertionError:
        pass
    else:
        raise AssertionError("check(False) did not raise")
    CHECKS[0] = before
    check(True, "negative control raised as required")


def test_packet_builders_exact():
    check_eq(poll.build_bnes(), BNES_PACKET, "BNES exact bytes")
    check_eq(poll.build_bnxi("dm", ""), BNXI_DM_EMPTY,
             "BNXI empty public_id exact bytes")
    check_eq(poll.build_bnxi("dm", "PUB"), BNXI_DM_PUB,
             "BNXI normal identity exact bytes")
    check_eq(len(poll.build_bnxi("x" * 255, "")), 288,
             "BNXI account 255 legal")
    check_eq(len(poll.build_bnxi("dm", "y" * 255)), 290,
             "BNXI public_id 255 legal")
    exc = check_raises(ValueError, "account 256",
                       poll.build_bnxi, "x" * 256, "")
    check_eq(str(exc),
             "poll account is 256 bytes; the one-byte length "
             "prefix caps it at 255", "account 256 reason")
    exc = check_raises(ValueError, "public_id 256",
                       poll.build_bnxi, "dm", "y" * 256)
    check_eq(str(exc),
             "poll public_id is 256 bytes; the one-byte length "
             "prefix caps it at 255", "public_id 256 reason")


def test_invalid_bner_shapes_each_earn_no_bnxi():
    shapes = [
        ("bad marker", bner(b"Garbage", marker=b"\x00")),
        ("trailing junk", bner(b"Real Name", trailing=b"junk")),
        ("wrong magic", b"XXXX" + bner()[4:]),
        ("declared overrun", bner(b"Real", declared=200)),
        ("declared underrun", bner(b"Real Name", declared=4)),
        ("control name", bner(b"Bad\x00Name")),
        ("lossy name", bner(b"Bad\xffName")),
        ("short packet", b"BNER\x55\x01"),
    ]
    for label, packet in shapes:
        holder = []
        exc = check_raises(real_socket.timeout, label, run_poll,
                           [(packet, GOOD)], holder=holder)
        check_eq(str(exc), "queue empty",
                 f"{label}: timeout reason")
        check_eq(holder[0].sent, [(BNES_PACKET, GOOD)],
                 f"{label}: only BNES sent, no BNXI")
        check_eq(holder[0].queue, [],
                 f"{label}: queue drained")
        check_fake_done(holder[0], label)
    # Combined leg: bad shapes first, then the good reply wins
    # and the full result/packet surfaces are exact.
    queue = [(bner(b"Garbage", marker=b"\x00"), GOOD),
             (bner(b"Real Name", trailing=b"junk"), GOOD),
             (bner(), GOOD), (bnxr(), GOOD)]
    result, fake = run_poll(queue)
    check_eq(result, full_result(), "good wins exact result")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNXI_DM_EMPTY, GOOD)],
             "good wins exact sent packets and addrs")
    check_eq(fake.resolve_calls,
             [(HOST, PORT, real_socket.AF_INET,
               real_socket.SOCK_DGRAM)],
             "good wins resolve call exact")
    check_eq(fake.queue, [], "good wins queue drained")
    check_fake_done(fake, "good wins")


def test_bner_only_partials_exact():
    result, fake = run_poll([(bner(), GOOD)])
    check_eq(result,
             {"host": HOST, "port": PORT,
              "server_name": "Real Name",
              "error": "bnxr timeout"},
             "BNXI timeout partial exact")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNXI_DM_EMPTY, GOOD)],
             "BNXI timeout partial sent exact")
    check_fake_done(fake, "bnxi timeout partial")

    result, fake = run_poll([(bner(), GOOD)], fail_bnxi=True)
    check_eq(result,
             {"host": HOST, "port": PORT,
              "server_name": "Real Name",
              "error": "bnxi send failed: bnxi send refused"},
             "BNXI send-error partial exact")
    check_eq(fake.sent, [(BNES_PACKET, GOOD)],
             "BNXI send-error partial sent exact")
    check_fake_done(fake, "bnxi send-error partial")

    # BNXR parse error after a good BNER: partial carries the
    # parse error and raw_len, never count/module/version.
    result, fake = run_poll(
        [(bner(), GOOD), (b"BNXR" + b"\x00" * 25, GOOD)])
    check_eq(result,
             {"host": HOST, "port": PORT,
              "server_name": "Real Name", "raw_len": 29,
              "error": "BNXR fixed header mismatch"},
             "BNXR parse-error partial exact")
    check_fake_done(fake, "bnxr parse-error partial")

    # BNXR from a mismatched address is not this poll's reply.
    result, fake = run_poll([(bner(), GOOD), (bnxr(), OTHER)])
    check_eq(result,
             {"host": HOST, "port": PORT,
              "server_name": "Real Name",
              "error": "bnxr timeout"},
             "mismatched BNXR partial exact")
    check_eq(fake.queue, [], "mismatched BNXR consumed/dropped")
    check_fake_done(fake, "mismatched bnxr partial")

    # A second BNER during the BNXI wait is dropped, not
    # consumed as the BNXR reply; the real BNXR still lands.
    result, fake = run_poll(
        [(bner(), GOOD), (bner(b"Second"), GOOD),
         (bnxr(), GOOD)])
    check_eq(result, full_result(),
             "second BNER dropped, exact result")
    check_fake_done(fake, "second bner")

    # Residual pinned as-is: empty BNER name parses to "" and
    # earns BNXI.
    result, fake = run_poll([(bner(b""), GOOD), (bnxr(), GOOD)])
    check_eq(result, full_result(server_name=""),
             "empty BNER name residual exact")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNXI_DM_EMPTY, GOOD)],
             "empty BNER name earned BNXI")
    check_fake_done(fake, "empty bner name")


def test_tool_who_shapes_exact():
    saved_env = {k: os.environ.pop(k, None) for k in
                 ("NWN_DM_HOST", "NWN_DM_PORT", "NWN_ACCOUNT",
                  "NWN_PUBLIC_ID")}
    saved = server.poll_server
    try:
        cases = [
            ({"host": HOST, "port": PORT,
              "server_name": "Real Name",
              "error": "bnxr timeout"},
             "Server: Real Name (module: ?, build: ?)\n"
             "Cleartext poll incomplete: bnxr timeout (the "
             "server answered the name probe; the extended "
             "module/count reply did not validate)\n"
             + NOTE_LINE),
            (full_result(raw_len=60,
                         version=REAL_VERSION.decode()),
             "Server: Real Name (module: RealModule, build: "
             + REAL_VERSION.decode() + ")\n"
             "BNXR poll count byte: 2 (raw value from the "
             "extended poll reply; verified against controlled "
             "joins: 1 on an idle server, 2 with one session "
             "in-world - an approximate connection count, not "
             "a roster)\n" + NOTE_LINE),
            ({"host": HOST, "port": PORT,
              "server_name": "Real Name", "raw_len": 29,
              "error": "BNXR fixed header mismatch"},
             "Server: Real Name (module: ?, build: ?)\n"
             "Cleartext poll incomplete: BNXR fixed header "
             "mismatch (the server answered the name probe; "
             "the extended module/count reply did not "
             "validate)\n" + NOTE_LINE),
            (TimeoutError("no reply"),
             f"No cleartext poll answer from {HOST}:{PORT}.\n"
             + NOTE_LINE),
        ]
        for polled, want_text in cases:
            calls = []

            def fake_poll(*args, **kwargs):
                calls.append((args, kwargs))
                if isinstance(polled, BaseException):
                    raise polled
                return polled

            server.poll_server = fake_poll
            out = server.tool_who(
                {"host": HOST, "port": PORT, "account": "dm",
                 "public_id": "PUB"})
            check_eq(out,
                     {"content": [{"type": "text",
                                   "text": want_text}],
                      "isError": False},
                     "tool_who exact envelope")
            check_eq(calls,
                     [((HOST, PORT, "dm", "PUB"),
                       {"timeout": 3.0})],
                     "tool_who poll call exact")

        def forbidden_poll(*args, **kwargs):
            raise AssertionError("polled with no host")

        server.poll_server = forbidden_poll
        out = server.tool_who({})
        check_eq(out,
                 {"content": [{"type": "text",
                               "text": "No server known (not "
                               "connected, no host given).\n"
                               + NOTE_LINE}],
                  "isError": False},
                 "tool_who no-host exact envelope")
    finally:
        server.poll_server = saved
        for key, value in saved_env.items():
            if value is not None:
                os.environ[key] = value


def test_bnxr_fixed_header_every_byte():
    good = bnxr()
    check_eq(poll.parse_bnxi_reply(good),
             {"raw_len": 30, "count_byte": 2,
              "module": "RealModule"},
             "BNXR good exact parse")
    for pos in list(range(4, 10)) + list(range(11, 19)):
        mutated = bytearray(good)
        mutated[pos] ^= 0xFF
        info = poll.parse_bnxi_reply(bytes(mutated))
        check_eq(info,
                 {"raw_len": 30,
                  "error": "BNXR fixed header mismatch"},
                 f"BNXR header byte {pos} flip exact")
    check_eq(poll.parse_bnxi_reply(b"BNXR\x02"),
             {"raw_len": 5, "error": "not a BNXR packet"},
             "BNXR short exact")
    check_eq(poll.parse_bnxi_reply(b"XXXX" + good[4:]),
             {"raw_len": 30, "error": "not a BNXR packet"},
             "BNXR wrong magic exact")
    check_eq(poll.parse_bnxi_reply(bnxr(b"Mod1", declared=200)),
             {"raw_len": 24,
              "error": "truncated BNXR module record"},
             "BNXR truncated module exact")
    check_eq(poll.parse_bnxi_reply(bnxr(count=0)),
             {"raw_len": 30, "count_byte": 0,
              "module": "RealModule"},
             "BNXR count 0 exact")
    check_eq(poll.parse_bnxi_reply(bnxr(count=255)),
             {"raw_len": 30, "count_byte": 255,
              "module": "RealModule"},
             "BNXR count 255 exact")


def test_name_and_module_refusals():
    for label, packet in [
            ("trailing", bner(b"Real", trailing=b"x")),
            ("NUL", bner(b"Bad\x00Name")),
            ("newline", bner(b"Bad\nName")),
            ("ESC", bner(b"Bad\x1b[31mName")),
            ("DEL", bner(b"Bad\x7fName")),
            ("C1", bner("BadName".encode("utf-8"))),
            ("lossy", bner(b"Bad\xffName")),
            ("declared 256", bner(b"a" * 256))]:
        check_eq(poll.parse_bner(packet), None,
                 f"BNER {label} refused")
    check_eq(poll.parse_bner(bner(b"Good Name")), "Good Name",
             "BNER good name exact")
    check_eq(poll.parse_bner(bner(b"a" * 255)), "a" * 255,
             "BNER 255 name legal")
    check_eq(poll.parse_bner(bner(b"")), "",
             "BNER empty name residual")
    for module in (b"", b"Bad\x00Mod", b"Bad\nMod",
                   b"Bad\x7fMod", b"Bad\xffMod"):
        info = poll.parse_bnxi_reply(bnxr(module))
        check_eq(info,
                 {"raw_len": 20 + len(module),
                  "error": "invalid BNXR module record"},
                 f"BNXR module {module!r} exact refusal")


def test_version_record_matrix():
    url = b"https://example.invalid/" + FAKE_VERSION + b"/x"
    info = poll.parse_bnxi_reply(bnxr(
        records=record(url) + record(b"a" * 64)
        + record(REAL_VERSION)))
    check_eq(info,
             {"raw_len": 30 + len(record(url)) + 65
              + len(record(REAL_VERSION)),
              "count_byte": 2, "module": "RealModule",
              "version": REAL_VERSION.decode()},
             "version own record exact")
    cases = [
        ("url only", record(url)),
        ("hash only", record(b"a" * 64)),
        ("leading junk", record(b"x" + REAL_VERSION)),
        ("trailing junk", record(REAL_VERSION + b"x")),
        ("after truncated record",
         bytes([200]) + b"short"),
        ("junk then truncated",
         record(b"junk") + bytes([200]) + b"ab"),
    ]
    for label, records in cases:
        info = poll.parse_bnxi_reply(bnxr(records=records))
        check_eq(info,
                 {"raw_len": 30 + len(records),
                  "count_byte": 2, "module": "RealModule"},
                 f"version {label}: no version, exact")
    other = b"8194.1.2.ABCDEF.S.11.0.RX"
    info = poll.parse_bnxi_reply(bnxr(records=record(other)))
    check_eq(info.get("version"), other.decode(),
             "version uppercase hex other build exact")
    # Duplicate version records: first wins (residual).
    info = poll.parse_bnxi_reply(bnxr(
        records=record(REAL_VERSION) + record(FAKE_VERSION)))
    check_eq(info.get("version"), REAL_VERSION.decode(),
             "version duplicate first wins")


def test_timeout_validation_matrix():
    for bad in (float("nan"), float("inf"), float("-inf"),
                "3", True, 0, -1, None, 10 ** 9, 3600.001):
        holder = []
        exc = check_raises(ValueError, f"timeout {bad!r}",
                           run_poll, [(bner(), GOOD)],
                           holder=holder, timeout=bad)
        check_eq(str(exc),
                 "poll timeout must be a finite number of "
                 f"seconds in (0, 3600], got {bad!r}",
                 f"timeout {bad!r} exact reason")
        check_eq(holder[0].sent, [],
                 f"timeout {bad!r}: nothing sent")
        check_eq(holder[0].resolve_calls, [],
                 f"timeout {bad!r}: nothing resolved")
    # Largest legal and tiny legal timeouts run to completion
    # and reach settimeout.
    for legal in (3600, 0.5):
        result, fake = run_poll(
            [(bner(), GOOD), (bnxr(), GOOD)], timeout=legal)
        check_eq(result, full_result(),
                 f"timeout {legal} legal exact result")
        check_fake_done(fake, f"timeout {legal}",
                        timeout=float(legal))


def test_identity_validation_matrix():
    cases = [
        (("", "PUB"), "poll account must not be empty"),
        (("a\x00b", "PUB"),
         "poll account must not contain control characters"),
        (("a\x7fb", "PUB"),
         "poll account must not contain control characters"),
        (("dm", "P\x1bUB"),
         "poll public_id must not contain control characters"),
        (("dm", "PUB"),
         "poll public_id must not contain control characters"),
        ((None, "PUB"),
         "poll account must be a string, got NoneType"),
        (("dm", 42),
         "poll public_id must be a string, got int"),
        (("\ud800", "PUB"),
         "poll account is not encodable as UTF-8"),
    ]
    for (account, public_id), reason in cases:
        exc = check_raises(ValueError,
                           f"identity {account!r}/{public_id!r}",
                           poll.build_bnxi, account, public_id)
        check_eq(str(exc), reason,
                 f"identity {account!r}/{public_id!r} reason")


def test_host_port_validation_matrix():
    host_cases = [
        (None, "poll host must be a non-empty hostname or "
               "IPv4 address, got None"),
        ("", "poll host must be a non-empty hostname or "
             "IPv4 address, got ''"),
        (42, "poll host must be a non-empty hostname or "
             "IPv4 address, got 42"),
        ("bad host", "poll host must be a non-empty hostname "
                     "or IPv4 address, got 'bad host'"),
        ("bad\thost", "poll host must be a non-empty hostname "
                      "or IPv4 address, got 'bad\\thost'"),
        ("host\x7f", "poll host must be a non-empty hostname "
                     "or IPv4 address, got 'host\\x7f'"),
        ("::1", "poll host '::1' is an IPv6 literal; "
                "cleartext polling is IPv4-only"),
    ]
    for host, reason in host_cases:
        holder = []
        exc = check_raises(ValueError, f"host {host!r}",
                           run_poll, [(bner(), GOOD)],
                           holder=holder, host=host)
        check_eq(str(exc), reason, f"host {host!r} exact reason")
        check_eq(holder[0].sent, [], f"host {host!r}: no send")
        check_eq(holder[0].resolve_calls, [],
                 f"host {host!r}: no resolve")
    for port in (True, 0, -1, 65536, 70000, "5121"):
        holder = []
        exc = check_raises(ValueError, f"port {port!r}",
                           run_poll, [(bner(), GOOD)],
                           holder=holder, port=port)
        check_eq(str(exc),
                 "poll port must be an integer in 1..65535, "
                 f"got {port!r}",
                 f"port {port!r} exact reason")
        check_eq(holder[0].sent, [], f"port {port!r}: no send")
        check_eq(holder[0].resolve_calls, [],
                 f"port {port!r}: no resolve")
    # Legal hostname success leg: resolver sees the hostname,
    # packets go to the resolved address, result keeps the
    # hostname.
    result, fake = run_poll([(bner(), GOOD), (bnxr(), GOOD)],
                            host="example.invalid")
    check_eq(result, full_result(host="example.invalid"),
             "hostname success exact result")
    check_eq(fake.resolve_calls,
             [("example.invalid", PORT, real_socket.AF_INET,
               real_socket.SOCK_DGRAM)],
             "hostname resolve call exact")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNXI_DM_EMPTY, GOOD)],
             "hostname sent to resolved addr exact")
    check_fake_done(fake, "hostname success")
    # Residual pinned as-is: overlong host passes validation.
    long_host = "x" * 300
    result, fake = run_poll([(bner(), GOOD), (bnxr(), GOOD)],
                            host=long_host)
    check_eq(result, full_result(host=long_host),
             "overlong host residual exact")
    check_fake_done(fake, "overlong host")
    # Legal port boundaries.
    for port in (1, 65535):
        result, fake = run_poll([(bner(), GOOD), (bnxr(), GOOD)],
                                port=port)
        check_eq(result, full_result(port=port),
                 f"port {port} legal exact result")
        check_fake_done(fake, f"port {port}")


def test_multi_address_and_send_failure():
    result, fake = run_poll([(bner(), OTHER), (bnxr(), OTHER)],
                            addrs=[GOOD, OTHER])
    check_eq(result, full_result(), "multi-addr exact result")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNES_PACKET, OTHER),
              (BNXI_DM_EMPTY, OTHER)],
             "BNES to all, BNXI only to responder")
    check_fake_done(fake, "multi-addr")

    holder = []
    exc = check_raises(OSError, "all BNES sends fail", run_poll,
                       [(bner(), GOOD)], holder=holder,
                       fail_bnes=True)
    check_eq(str(exc), "bnes send refused",
             "all BNES sends fail exact reason")
    check_eq(holder[0].sent, [], "all BNES fail: nothing sent")
    check(holder[0].closed, "all BNES fail: socket closed")


def test_flood_cap_exact():
    junk = (b"JUNK" + b"\x00" * 20, GOOD)
    for n in (127, 128):
        queue = [junk] * n + [(bner(), GOOD), (bnxr(), GOOD)]
        result, fake = run_poll(queue)
        check_eq(result, full_result(),
                 f"flood {n} under cap exact result")
        check_eq(fake.queue, [], f"flood {n} queue drained")
        check_fake_done(fake, f"flood {n}")
    queue = [junk] * 129 + [(bner(), GOOD), (bnxr(), GOOD)]
    holder = []
    exc = check_raises(real_socket.timeout, "flood 129",
                       run_poll, queue, holder=holder)
    check_eq(str(exc),
             "too many mismatched datagrams from polled "
             "server within timeout",
             "flood 129 exact reason")
    check_eq(holder[0].sent, [(BNES_PACKET, GOOD)],
             "flood 129: only BNES sent")
    check_eq(holder[0].queue, [(bner(), GOOD), (bnxr(), GOOD)],
             "flood 129: genuine reply unconsumed exact")
    check_fake_done(holder[0], "flood 129")
    # Mismatched-address flood hits the same cap.
    queue = [(bner(), OTHER)] * 200 + [(bner(), GOOD),
                                       (bnxr(), GOOD)]
    holder = []
    exc = check_raises(real_socket.timeout, "addr flood",
                       run_poll, queue, holder=holder)
    check_eq(str(exc),
             "too many mismatched datagrams from polled "
             "server within timeout",
             "addr flood exact reason")
    check_eq(len(holder[0].queue), 73,
             "addr flood exact remainder")
    check_eq(holder[0].sent, [(BNES_PACKET, GOOD)],
             "addr flood: only BNES sent")
    check_fake_done(holder[0], "addr flood")


def test_recv_oserror_matrix():
    result, fake = run_poll([
        OSError("connection refused"), (bner(), GOOD),
        OSError("connection refused"), (bnxr(), GOOD)])
    check_eq(result, full_result(),
             "recv OSError drops exact result")
    check_eq(fake.sent,
             [(BNES_PACKET, GOOD), (BNXI_DM_EMPTY, GOOD)],
             "recv OSError drops sent exact")
    check_fake_done(fake, "recv oserror drops")

    # Timeout-subclass recv error propagates immediately.
    holder = []
    exc = check_raises(real_socket.timeout, "timeout subclass",
                       run_poll, [real_socket.timeout("t")],
                       holder=holder)
    check_eq(str(exc), "t", "timeout subclass exact reason")
    check_eq(holder[0].sent, [(BNES_PACKET, GOOD)],
             "timeout subclass sent exact")
    check_fake_done(holder[0], "timeout subclass")

    # Repeated OSError before any BNER exhausts the drop cap.
    holder = []
    exc = check_raises(real_socket.timeout, "oserror exhaustion",
                       run_poll, [OSError("refused")] * 200,
                       holder=holder)
    check_eq(str(exc),
             "too many mismatched datagrams from polled "
             "server within timeout",
             "oserror exhaustion exact reason")
    check_eq(len(holder[0].queue), 71,
             "oserror exhaustion exact remainder")
    check_eq(holder[0].sent, [(BNES_PACKET, GOOD)],
             "oserror exhaustion: only BNES sent")
    check_fake_done(holder[0], "oserror exhaustion")


def main():
    test_harness_self_check()
    test_packet_builders_exact()
    test_invalid_bner_shapes_each_earn_no_bnxi()
    test_bner_only_partials_exact()
    test_tool_who_shapes_exact()
    test_bnxr_fixed_header_every_byte()
    test_name_and_module_refusals()
    test_version_record_matrix()
    test_timeout_validation_matrix()
    test_identity_validation_matrix()
    test_host_port_validation_matrix()
    test_multi_address_and_send_failure()
    test_flood_cap_exact()
    test_recv_oserror_matrix()
    if EXPECTED_CHECKS:
        check_eq(CHECKS[0], EXPECTED_CHECKS,
                 "exact check count")
    print(f"poll 300 residual OK ({CHECKS[0]} checks)")


if __name__ == "__main__":
    main()
