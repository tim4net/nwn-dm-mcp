#!/usr/bin/env python3
"""Port: area-oid resolution for DriveControl (2026-12-12).

Two fixes, both pinned against live evidence:

1. protocol.parse_object_update leading records were
   misaligned by two bytes. A leading record is
   [type 0x41 'A' / 0x44 'D'][subtype][wire oid u32 LE],
   not an (oid, 0x8000) pair: the live Hall sync
   41 0a 89 19 00 80 is the merchants door, wire oid
   0x80001989, object 0x1989 - the door Eltharion
   opened/closed with WORD 21/0 on 2026-12-11. The old
   parse reported 0x19890a41, which is why every
   perception "area record" failed the DriveControl
   area gate on 2026-12-12 (tap: actual_oid=0x1987).
   Records now carry record_type/subtype/wire_oid and
   object_id is the roster form (high bit cleared).

2. session.drive_to defaults area_oid from the (4, 1)
   ClientArea header dword at +20, already parsed by
   parse_client_area into current_area["area_oid"]
   (wire form 0x80001987 Hall; tap-confirmed gate value
   0x1987). Explicit area_oid still overrides; with no
   (4, 1) seen it still refuses rather than guess.
   _current_area_oid (Glimmer PR #59) read the garbage
   area_object oids and is replaced by the (4, 1) read.
   server player_drive description corrected to match
   (it claimed the area_object default + not live-fired).

Usage: port_area_oid_drive.py <dir-with-protocol/session/server.py>
Patches in place; every anchor must occur exactly once.
"""
import os
import sys


def replace_once(text, old, new, name):
    n = text.count(old)
    if n != 1:
        raise SystemExit(
            "port %s: anchor occurs %d times, want 1"
            % (name, n))
    return text.replace(old, new)


def patch_protocol(text):
    text = replace_once(
        text,
        '''        {"kind": "area_object", "object_id"}''',
        '''        {"kind": "area_object", "object_id",
         "wire_oid", "record_type", "subtype"}''',
        "protocol docstring record shape")
    old = """    # Leading (oid, 0x8000) area-object pairs.
    while pos + 6 <= end:
        (oid,) = struct.unpack_from("<I", body, pos)
        (word,) = struct.unpack_from("<H", body, pos + 4)
        if word != 0x8000 or oid & 0x80000000 or oid == 0:
            break
        records.append({"kind": "area_object",
                        "object_id": oid})
        pos += 6"""
    new = """    # Leading area-object sync records: [type][subtype]
    # [wire oid u32 LE], 6 bytes each. Type 0x41 'A'
    # (add) / 0x44 'D' (delete); subtype is the engine
    # object class (9/10 seen live in the Hall, 10 the
    # merchants door 0x1989, 5 in the 2026-12-04 entry
    # sync). The wire oid carries the high bit
    # (0x80001989); object_id is the roster form. An
    # earlier parse read the oid two bytes early and
    # reported garbage like 0x19890a41 (2026-12-12).
    while pos + 6 <= end:
        rtype = body[pos]
        if rtype not in (0x41, 0x44):
            break
        (wire,) = struct.unpack_from("<I", body, pos + 2)
        if not wire & 0x80000000 or wire == 0x80000000:
            break
        records.append({"kind": "area_object",
                        "object_id": wire & 0x7FFFFFFF,
                        "wire_oid": wire,
                        "record_type": rtype,
                        "subtype": body[pos + 1]})
        pos += 6"""
    return replace_once(text, old, new,
                        "protocol leading records")


def patch_session(text):
    old = '''    def _current_area_oid(self):
        """Latest area_object oid from the object stream,
        or None. The entry sync carries one per area
        entry, so latest seen_at is the current area;
        older entries are areas already left."""
        areas = [e for e in self.object_stream.values()
                 if e.get("kind") == "area"]
        if not areas:
            return None, 0
        latest = max(areas,
                     key=lambda e: e.get("seen_at") or 0)
        return latest["object_id"], len(areas)'''
    new = '''    def _current_area_oid(self):
        """Current area oid from the latest (4, 1)
        ClientArea header (+20 dword, wire form
        0x80001987 for the Hall; the DriveControl gate
        wants the roster form 0x1987, tap-confirmed
        2026-12-12), or None when no (4, 1) has been
        parsed on this session. The (5, 1) leading
        sync records are objects IN the area (doors,
        placeables), never the area itself."""
        area = self.current_area
        if not area or not area.get("area_oid"):
            return None
        return area["area_oid"] & 0x7FFFFFFF'''
    text = replace_once(text, old, new,
                        "session _current_area_oid")
    old = """            self._check_in_world("drive")
            if area_oid is None:
                raise SessionError(
                    "drive: area_oid is required - the "
                    "DriveControl gate needs the exact current "
                    "area oid (small server oid, area+0x140); "
                    "perception area records are not wire oids "
                    "and a wrong oid queues nothing silently")"""
    new = """            self._check_in_world("drive")
            if area_oid is None:
                area_oid = self._current_area_oid()
            if area_oid is None:
                raise SessionError(
                    "drive: no area oid known - pass "
                    "area_oid or wait for a (4, 1) "
                    "ClientArea on this session; the "
                    "DriveControl gate needs the exact "
                    "current area oid (small server oid, "
                    "area+0x140) and a wrong oid queues "
                    "nothing silently")"""
    text = replace_once(text, old, new,
                        "session drive_to default")
    old = """            queues NOTHING, silently, so area_oid is
            required until the parser learns the real area
            oid from the entry sync; never guess one."""
    new = """            queues NOTHING, silently. area_oid defaults
            to the latest (4, 1) ClientArea header oid
            (current_area, roster form); pass it only to
            override. Never guess one."""
    return replace_once(text, old, new,
                        "session drive_to docstring")


def patch_server(text):
    old = """                       "The handler gate requires the "
                       "exact current area oid; by "
                       "default it resolves from the "
                       "latest area_object stream "
                       "record and refuses to fire if "
                       "none has been seen (a wrong oid "
                       "queues nothing, silently). Pass "
                       "'area_oid' to override. 'word' "
                       "(12-bit) / 'byte1' / 'byte2' "
                       "meanings are unpinned; zeroed "
                       "defaults are the first live "
                       "discriminator. Watches position "
                       "to arrived / stuck / timeout / "
                       "unverifiable like player_move. "
                       "Not yet live-fired "
                       "(handler-pinned 2026-12-11, "
                       "INTERACT.md).","""
    new = """                       "The handler gate requires the "
                       "exact current area oid; by "
                       "default it resolves from the "
                       "latest (4, 1) ClientArea header "
                       "on the session and refuses to "
                       "fire if none has been seen (a "
                       "wrong oid queues nothing, "
                       "silently). Pass 'area_oid' to "
                       "override. Watches position "
                       "to arrived / stuck / timeout / "
                       "unverifiable like player_move. "
                       "Live-proven 2026-12-12 "
                       "(INTERACT.md).","""
    return replace_once(text, old, new,
                        "server player_drive description")


def main():
    d = sys.argv[1]
    for name, fn in [("protocol.py", patch_protocol),
                     ("session.py", patch_session),
                     ("server.py", patch_server)]:
        p = os.path.join(d, name)
        with open(p) as f:
            text = f.read()
        with open(p, "w") as f:
            f.write(fn(text))
        print("patched", p)


if __name__ == "__main__":
    main()
