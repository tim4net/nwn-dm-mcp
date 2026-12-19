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

from nwn_dm_mcp.protocol import (build_character_select,  # noqa: E402
                                 build_login_load_character)
from nwn_dm_mcp.session import (DM_LOGIN_IFO, DMSession,  # noqa: E402
                                SessionError)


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

    # Configured resref not in the list: the character is
    # loaded directly from the server vault with (02, 11) -
    # the DM list is empty by construction on this build,
    # so a configured DM character is normally not listed
    # at all (INWORLD.md).
    s = FakeSession()
    s._want_character = "nosuchdm"
    s._handle_data_payload(lst)
    assert s.sent == [
        (0x4A, build_login_load_character("nosuchdm"))], s.sent
    assert s.selected_character == "nosuchdm"

    # Empty list, nothing configured: nothing is sent.
    s = FakeSession()
    s._handle_data_payload(char_list([]))
    assert s.sent == [] and s.characters == []

    # Empty list with a configured character: direct load.
    s = FakeSession()
    s._want_character = "testdm"
    s._handle_data_payload(char_list([]))
    assert s.sent == [
        (0x4A, build_login_load_character("testdm"))], s.sent
    assert s.selected_character == "testdm"
    assert s.status()["phase"] == "entry-requested"

    # The direct-load body is the 16-byte resref field with
    # the 0x0d type tag trailing (value-first typed field).
    msg = build_login_load_character("testdm")
    assert msg[:3] == b"p\x02\x11"
    assert msg[7:] == b"testdm".ljust(16, b"\x00") + b"\x0d"

    # Status surfaces the entry state.
    s = FakeSession()
    s._handle_data_payload(lst)
    st = s.status()
    assert st["selected_character"] == "testdm"
    assert st["phase"] == "entry-requested", st["phase"]
    assert st["characters"][0]["resref"] == "testdm"

    # Fail fast (Dec 3, 2026): connect with no character
    # configured raises before any network activity - the
    # DM list is empty by construction, so the direct load
    # would never be sent and the session would idle in
    # the lobby until the in-world timeout.
    s = DMSession()
    try:
        s.connect("127.0.0.1", 51220, "dm", "PUBLICID", "pw",
                  "cdkey", [], character=None)
    except SessionError as e:
        assert "character resref" in str(e), e
    else:
        raise AssertionError(
            "connect without a character must fail fast")

    # Status carries the entry diagnostics.
    s = FakeSession()
    st = s.status()
    assert st["want_character"] is None
    assert st["character_list_received"] is False
    assert st["direct_load_sent"] is False
    s._want_character = "testdm"
    s._handle_data_payload(char_list([]))
    st = s.status()
    assert st["want_character"] == "testdm"
    assert st["character_list_received"] is True
    assert st["direct_load_sent"] is True

    print("test_dm_select: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
