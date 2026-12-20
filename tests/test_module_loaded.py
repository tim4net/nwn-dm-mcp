#!/usr/bin/env python3
"""ModuleLoaded elicitation test: after a (02, 11) direct
load - and only after one - the session sends the bare
(3, 2) ModuleLoaded message once, MODULE_LOADED_DELAY_S
later, from the hold-loop tick. Live probes (2026-12-04,
PLAYER.md Perception): the server's major-5 object-update
stream to a seat stays shut until this message follows the
load; the same message sent in the character-list lobby
changed nothing, so the choreography never sends it there.
The creation (upload) path does not arm it - that entry
route was not part of the probed variants.

Run: python3 tests/test_module_loaded.py
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.session import (MODULE_LOADED, DMSession,  # noqa: E402
                                PlayerSession)


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def char_list(entries):
    body = struct.pack("<H", len(entries))
    for name, resref in entries:
        body += struct.pack("<I", len(name)) + name.encode()
        body += b"\x00" * 4
        body += resref.encode().ljust(16, b"\x00")[:16]
        body += (b"\x11\xff\xff"
                 + b"po_hu_m_01".ljust(16, b"\x00")
                 + b"\x01\x03\x00\x00\x00\x01")  # real tail
    return server_msg(0x11, 0x02, body)


class FakePlayer(PlayerSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


class FakeDM(DMSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


def main():
    # The wire form is the bare 3-byte message.
    assert MODULE_LOADED == b"p\x03\x02"

    # Player path: list -> select + load arms the timer;
    # nothing before the delay, the message at the delay,
    # exactly once.
    s = FakePlayer()
    s._want_character = "legalplayer2"
    s._handle_data_payload(char_list(
        [("Legal Two", "legalplayer2")]))
    assert len(s.sent) == 2, s.sent
    assert s._module_loaded_due_at is not None
    due = s._module_loaded_due_at
    s._tick(due - 0.1)
    assert len(s.sent) == 2, "ModuleLoaded sent early"
    s._tick(due + 0.1)
    assert s.sent[2] == (0x4A, MODULE_LOADED), s.sent
    assert s._module_loaded_sent
    s._tick(due + 5.0)
    assert len(s.sent) == 3, "ModuleLoaded sent twice"
    assert s.status()["module_loaded_sent"] is True

    # Lobby: no load, no ModuleLoaded, ever.
    s = FakePlayer()
    s._tick(time.time() + 1000)
    assert s.sent == []
    assert s.status()["module_loaded_sent"] is False

    # DM path: the direct load (empty list + configured
    # character) arms the same timer.
    s = FakeDM()
    s._want_character = "testdm"
    s._handle_data_payload(char_list([]))
    assert len(s.sent) == 1, s.sent
    assert s._module_loaded_due_at is not None
    due = s._module_loaded_due_at
    s._tick(due - 0.1)
    assert len(s.sent) == 1, "ModuleLoaded sent early (DM)"
    s._tick(due + 0.1)
    assert s.sent[1] == (0x4A, MODULE_LOADED), s.sent
    s._tick(due + 10.0)
    assert len(s.sent) == 2, "ModuleLoaded sent twice (DM)"

    # DM select path (listed character, IFO entry): no
    # (02, 11) load goes out, so nothing is armed.
    s = FakeDM()
    s._handle_data_payload(char_list([("Test DM", "testdm")]))
    assert len(s.sent) == 2, s.sent
    assert s._module_loaded_due_at is None
    s._tick(time.time() + 1000)
    assert len(s.sent) == 2

    # Creation path: the upload does not arm ModuleLoaded
    # (unprobed route; conservative).
    s = FakePlayer()
    s._want_upload = b"BIC V3.2" + b"\x00" * 64
    s._handle_data_payload(char_list([]))
    assert s._upload_sent
    assert s._module_loaded_due_at is None
    s._tick(time.time() + 1000)
    assert all(p != MODULE_LOADED for _f, p in s.sent), s.sent

    print("module loaded: ok")


if __name__ == "__main__":
    main()
