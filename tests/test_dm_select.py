#!/usr/bin/env python3
"""DM character-select test: when the server sends a vault
character list (P 11 02), the DM session must select the
configured (or first) character with (11, 03) and send the
empty-body entry request (02, 0f); the server's bare
P 02 10 confirmation must be recorded. With an empty list,
or a configured resref that is not listed, nothing is sent.

Run: python3 tests/test_dm_select.py
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp.protocol import build_character_select  # noqa: E402
from nwn_dm_mcp.session import DM_LOGIN_IFO, DMSession  # noqa: E402


def server_msg(major, minor, body):
    return (b"P" + bytes([major, minor])
            + struct.pack("<I", 2 + 4 + len(body)) + body)


def char_list(entries):
    body = struct.pack("<H", len(entries))
    for name, resref in entries:
        body += struct.pack("<I", len(name)) + name.encode()
        body += b"\x00" * 4
        body += resref.encode().ljust(16, b"\x00")[:16]
        body += b"\x00" * 25  # per-entry tail
    return server_msg(0x11, 0x02, body)


class FakeSession(DMSession):
    def __init__(self):
        super().__init__()
        self.sent = []

    def _send_data(self, ftype, payload):
        self.sent.append((ftype, payload))
        return 0.0


def main():
    lst = char_list([("Test DM", "testdm"),
                     ("Second DM", "seconddm")])

    # Default: first listed character is selected, then the
    # bare entry request goes out.
    s = FakeSession()
    s._handle_data_payload(lst)
    assert s.characters == [("Test DM",
                             "testdm"),
                            ("Second DM", "seconddm")], s.characters
    assert s.selected_character == "testdm"
    assert s.sent == [
        (0x4A, build_character_select(0, "testdm")),
        (0x4A, DM_LOGIN_IFO)], s.sent
    # The DM entry request is the bare 3-byte message
    # (INWORLD.md: the length-fielded form is dropped by
    # the server handler's underflow check).
    assert DM_LOGIN_IFO == b"p\x02\x0f"
    # The bare confirmation is recorded.
    assert not s._ifo_confirmed
    s._handle_data_payload(b"P\x02\x10")
    assert s._ifo_confirmed

    # Configured preference wins over list order.
    s = FakeSession()
    s._want_character = "seconddm"
    s._handle_data_payload(lst)
    assert s.selected_character == "seconddm", s.selected_character

    # Configured resref not in the list: nothing is sent.
    s = FakeSession()
    s._want_character = "nosuchdm"
    s._handle_data_payload(lst)
    assert s.sent == [] and s.selected_character is None

    # Empty list: nothing is sent.
    s = FakeSession()
    s._handle_data_payload(char_list([]))
    assert s.sent == [] and s.characters == []

    # Status surfaces the entry state.
    s = FakeSession()
    s._handle_data_payload(lst)
    st = s.status()
    assert st["selected_character"] == "testdm"
    assert st["phase"] == "entry-requested", st["phase"]
    assert st["characters"][0]["resref"] == "testdm"

    print("test_dm_select: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
