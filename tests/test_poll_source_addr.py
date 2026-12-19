#!/usr/bin/env python3
"""poll_server source-address verification (#107): poll.py used to
discard the UDP source address from recvfrom, so a BNER or BNXR
datagram from any sender was accepted as the polled server reply.
Replies now must come from the polled host and port; mismatched
datagrams are ignored and the wait continues until the timeout
budget for that phase expires.

Run: python3 tests/test_poll_source_addr.py
"""
import os
import socket as real_socket
import struct
import sys
import types

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))

from nwn_dm_mcp import poll  # noqa: E402

HOST = "192.0.2.10"
PORT = 5121
GOOD = (HOST, PORT)
WRONG_IP = ("192.0.2.99", PORT)
WRONG_PORT = (HOST, PORT + 1)


def bner(name):
    raw = name.encode()
    return b"BNER" + b"\x55" + struct.pack("<I", len(raw)) + raw


def bnxr(module, count=1):
    header = b"BNXR" + b"\x02\x14\xfd\x00\x01\x28"
    header += bytes([count]) + b"\x06\x00\x01\x01\x00\x01\x01\x00"
    assert len(header) == 19
    raw = module.encode()
    return header + bytes([len(raw)]) + raw


class FakeSocket:
    """Scripted UDP socket: each recvfrom pops one queued item,
    raising socket.timeout when the queue runs dry."""

    def __init__(self, queue, on_recv=None, fail_addrs=()):
        self.queue = list(queue)
        self.sent = []
        self.closed = False
        self.timeouts = []
        self.on_recv = on_recv
        self.fail_addrs = set(fail_addrs)

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendto(self, data, addr):
        if addr in self.fail_addrs:
            raise OSError(f"no route to {addr}")
        self.sent.append((data, addr))

    def recvfrom(self, bufsize):
        if not self.queue:
            raise real_socket.timeout("queue empty")
        item = self.queue.pop(0)
        if self.on_recv is not None:
            self.on_recv()
        return item

    def close(self):
        self.closed = True


def run_poll(queue, resolved=None, timeout=3.0, host=HOST,
             resolutions=None, clock=None, on_recv=None,
             holder=None, fail_addrs=()):
    fake = FakeSocket(queue, on_recv=on_recv,
                      fail_addrs=fail_addrs)
    if holder is not None:
        holder.append(fake)
    addrs = resolved if resolved is not None else [GOOD]
    calls = []

    def fake_getaddrinfo(h, port, family, socktype):
        calls.append(h)
        seq = resolutions[len(calls) - 1] if resolutions else addrs
        return [(real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
                 "", addr) for addr in seq]

    namespace = types.SimpleNamespace(
        socket=lambda family, socktype: fake,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=fake_getaddrinfo,
    )
    real = poll.socket
    real_time = poll.time
    poll.socket = namespace
    if clock is not None:
        poll.time = types.SimpleNamespace(
            monotonic=lambda: clock[0])
    try:
        result = poll.poll_server(host, PORT, timeout=timeout)
    finally:
        poll.socket = real
        poll.time = real_time
    fake.resolve_calls = calls
    return result, fake


def test_spoofed_replies_ignored_both_phases():
    queue = [
        (bner("Spoofed Name"), WRONG_IP),
        (bner("Wrong Port Name"), WRONG_PORT),
        (bner("Real Name"), GOOD),
        (bnxr("SpoofedModule"), WRONG_IP),
        (bnxr("WrongPortModule"), WRONG_PORT),
        (bnxr("RealModule", count=2), GOOD),
    ]
    result, fake = run_poll(queue)
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert result["count_byte"] == 2, result
    assert fake.closed
    assert len(fake.sent) == 2, fake.sent


def test_only_spoofed_replies_time_out():
    queue = [
        (bner("Spoofed Name"), WRONG_IP),
        (bner("Wrong Port Name"), WRONG_PORT),
    ]
    try:
        run_poll(queue)
    except real_socket.timeout:
        pass
    else:
        raise AssertionError("timeout not raised")


def test_hostname_second_resolved_addr_accepted():
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), second),
        (bnxr("RealModule"), second),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second])
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert fake.closed


def test_timeout_budget_not_extended_by_spoofs():
    # A zero budget is refused before anything is sent (#300:
    # timeout is validated up front, not after BNES leaves), so
    # a stream of spoofed datagrams cannot hold the poll open.
    queue = [(bner("Spoofed Name"), WRONG_IP)] * 5
    holder = []
    try:
        run_poll(queue, timeout=0.0, holder=holder)
    except ValueError:
        pass
    else:
        raise AssertionError("zero timeout not refused")
    assert holder[0].sent == [], holder[0].sent


def test_single_resolution_survives_dns_flip():
    # Glimmer minor on #205: the expected set came from one
    # getaddrinfo while sendto re-resolved the hostname, so a DNS
    # flip between them sent to an address outside the expected
    # set and the genuine reply failed closed. One resolution must
    # now feed both: a second lookup (which here would flip to a
    # different address) must never happen, and both sends must go
    # to the resolved IP, not the hostname.
    flipped = ("192.0.2.77", PORT)
    queue = [
        (bner("Real Name"), GOOD),
        (bnxr("RealModule"), GOOD),
    ]
    result, fake = run_poll(
        queue, host="poll.example.invalid",
        resolutions=[[GOOD], [flipped], [flipped]])
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert fake.resolve_calls == ["poll.example.invalid"], \
        fake.resolve_calls
    assert [addr for _data, addr in fake.sent] == [GOOD, GOOD], \
        fake.sent


def test_nonzero_budget_not_extended_by_spoofs():
    # Glimmer minor on #205: the zero-budget case does not prove a
    # nonzero budget holds. Fake clock: each spoofed datagram
    # arrives 0.4 s after the previous wait started, against a
    # 1.0 s budget. The per-recv timeout must shrink with the
    # remaining budget (never reset to 1.0), and once the deadline
    # passes the poll must raise without consuming the genuine
    # reply queued behind the spoofs.
    clock = [100.0]

    def advance():
        clock[0] += 0.4

    queue = [(bner("Spoofed Name"), WRONG_IP)] * 3 + [
        (bner("Real Name"), GOOD)]
    holder = []
    try:
        run_poll(queue, timeout=1.0, clock=clock, on_recv=advance,
                 holder=holder)
    except real_socket.timeout:
        pass
    else:
        raise AssertionError("timeout not raised")
    fake = holder[0]
    # Waits shrink with the remaining budget, never reset: a
    # budget-extending implementation would re-arm 1.0 s per spoof.
    assert len(fake.timeouts) == 3, fake.timeouts
    for got, want in zip(fake.timeouts, [1.0, 0.6, 0.2]):
        assert abs(got - want) < 1e-9, fake.timeouts
    # Exactly the three spoofs were consumed; the genuine reply
    # queued behind them arrived after the deadline and was not
    # accepted.
    assert fake.queue == [(bner("Real Name"), GOOD)], fake.queue
    assert abs(clock[0] - 101.2) < 1e-9, clock


def test_fallback_when_first_resolved_silent():
    # Glimmer minor on #207-#209: BNES went only to resolved[0],
    # so a dead first address meant no poll even when a later
    # resolved address was the live server (whose replies were
    # already accepted). BNES must go to every resolved address,
    # and BNXI - carrying account/public_id - only to the
    # address that answered.
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), second),
        (bnxr("RealModule"), second),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second])
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    bnes_addrs = [addr for data, addr in fake.sent
                  if data[:4] == b"BNES"]
    bnxi_addrs = [addr for data, addr in fake.sent
                  if data[:4] == b"BNXI"]
    assert bnes_addrs == [GOOD, second], fake.sent
    assert bnxi_addrs == [second], fake.sent
    assert fake.closed


def test_send_error_on_first_addr_falls_back():
    # A send error (no route) on the first resolved address must
    # not kill the poll when a later address answers.
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), second),
        (bnxr("RealModule"), second),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second],
                            fail_addrs={GOOD})
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert [addr for _data, addr in fake.sent] == \
        [second, second], fake.sent
    assert fake.closed


def test_all_bnes_sends_fail_raises():
    # Fallback tolerance ends when nothing was sent: the send
    # error propagates instead of waiting out a timeout for
    # replies to probes that never left.
    second = ("192.0.2.11", PORT)
    holder = []
    try:
        run_poll([], resolved=[GOOD, second],
                 fail_addrs={GOOD, second}, holder=holder)
    except OSError:
        pass
    else:
        raise AssertionError("send error not raised")
    assert holder[0].sent == [], holder[0].sent
    assert holder[0].closed


def test_duplicate_bner_not_consumed_as_bnxi_reply():
    # BNES goes to every resolved address (#210), so a second
    # address may also answer: its BNER sits in the receive queue
    # ahead of the BNXR reply to BNXI. Phase waits must match on
    # magic, not just source, or the duplicate BNER is consumed
    # as the BNXR reply and the module fields are lost.
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), GOOD),
        (bner("Real Name"), second),
        (bnxr("RealModule", count=2), GOOD),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second])
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert result["count_byte"] == 2, result
    assert "error" not in result, result
    assert fake.closed


def test_wrong_magic_from_expected_source_ignored():
    # Junk or wrong-phase datagrams from the polled address
    # itself must not end either phase wait early: a stray BNXR
    # before the BNER, and a retransmitted BNER before the BNXR,
    # are dropped within the same budget.
    queue = [
        (bnxr("StaleModule"), GOOD),
        (b"JUNK" + b"\x00" * 20, GOOD),
        (bner("Real Name"), GOOD),
        (bner("Real Name"), GOOD),
        (bnxr("RealModule", count=2), GOOD),
    ]
    result, fake = run_poll(queue)
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert result["count_byte"] == 2, result
    assert len(fake.sent) == 2, fake.sent
    assert fake.closed


def test_only_wrong_magic_times_out():
    queue = [
        (bnxr("StaleModule"), GOOD),
        (b"JUNK" + b"\x00" * 20, GOOD),
    ]
    try:
        run_poll(queue)
    except real_socket.timeout:
        pass
    else:
        raise AssertionError("timeout not raised")


def test_bnxr_from_other_resolved_addr_ignored():
    # BNXI goes only to the BNER responder, so the BNXR wait is
    # pinned to that address: a BNXR from another resolved
    # address (second server behind the hostname, or a spoof
    # from it) must not supply the module fields ahead of the
    # responder own BNXR.
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), GOOD),
        (bnxr("OtherModule", count=9), second),
        (bnxr("RealModule", count=2), GOOD),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second])
    assert result["server_name"] == "Real Name", result
    assert result["module"] == "RealModule", result
    assert result["count_byte"] == 2, result
    assert fake.closed


def test_only_bnxr_from_other_resolved_addr_times_out():
    # Pinning is fail-closed: if only the other resolved address
    # sends a BNXR, that module is never reported as the
    # responder. The valid BNER answer is returned as a partial
    # with a bnxr timeout error instead of being discarded
    # (#300).
    second = ("192.0.2.11", PORT)
    queue = [
        (bner("Real Name"), GOOD),
        (bnxr("OtherModule"), second),
    ]
    result, fake = run_poll(queue, resolved=[GOOD, second])
    assert result["server_name"] == "Real Name", result
    assert result["error"] == "bnxr timeout", result
    assert "module" not in result, result
    assert "count_byte" not in result, result
    assert fake.closed


def main():
    test_spoofed_replies_ignored_both_phases()
    test_only_spoofed_replies_time_out()
    test_hostname_second_resolved_addr_accepted()
    test_timeout_budget_not_extended_by_spoofs()
    test_single_resolution_survives_dns_flip()
    test_nonzero_budget_not_extended_by_spoofs()
    test_fallback_when_first_resolved_silent()
    test_send_error_on_first_addr_falls_back()
    test_all_bnes_sends_fail_raises()
    test_duplicate_bner_not_consumed_as_bnxi_reply()
    test_wrong_magic_from_expected_source_ignored()
    test_only_wrong_magic_times_out()
    test_bnxr_from_other_resolved_addr_ignored()
    test_only_bnxr_from_other_resolved_addr_times_out()
    print("poll source addr OK")


if __name__ == "__main__":
    main()
