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

    def __init__(self, queue):
        self.queue = list(queue)
        self.sent = []
        self.closed = False
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendto(self, data, addr):
        self.sent.append((data, addr))

    def recvfrom(self, bufsize):
        if not self.queue:
            raise real_socket.timeout("queue empty")
        return self.queue.pop(0)

    def close(self):
        self.closed = True


def run_poll(queue, resolved=None, timeout=3.0):
    fake = FakeSocket(queue)
    addrs = resolved if resolved is not None else [GOOD]

    def fake_getaddrinfo(host, port, family, socktype):
        return [(real_socket.AF_INET, real_socket.SOCK_DGRAM, 17,
                 "", addr) for addr in addrs]

    namespace = types.SimpleNamespace(
        socket=lambda family, socktype: fake,
        AF_INET=real_socket.AF_INET,
        SOCK_DGRAM=real_socket.SOCK_DGRAM,
        timeout=real_socket.timeout,
        getaddrinfo=fake_getaddrinfo,
    )
    real = poll.socket
    poll.socket = namespace
    try:
        result = poll.poll_server(HOST, PORT, timeout=timeout)
    finally:
        poll.socket = real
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
    # A zero budget expires before any receive is attempted, so a
    # stream of spoofed datagrams cannot hold the poll open.
    queue = [(bner("Spoofed Name"), WRONG_IP)] * 5
    try:
        run_poll(queue, timeout=0.0)
    except real_socket.timeout:
        pass
    else:
        raise AssertionError("timeout not raised")


def main():
    test_spoofed_replies_ignored_both_phases()
    test_only_spoofed_replies_time_out()
    test_hostname_second_resolved_addr_accepted()
    test_timeout_budget_not_extended_by_spoofs()
    print("poll source addr OK")


if __name__ == "__main__":
    main()
