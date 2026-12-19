#!/usr/bin/env python3
"""#324 residual: movement/input builder slice audit.

Each defect class gets a refusal pin; legal forms stay
byte-identical (walk 23B, drive 16B, dialog-reply 14B,
use forms, counterspell oid branch, feat Vec3 branch).
Run: python3 tests/test_movement_input_324_residual.py
"""
import math
import os
import struct
import sys

sys.path.insert(0, os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "src"))

from nwn_dm_mcp import protocol as P  # noqa: E402

OID = 0x11223344


def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False


def main():
    # Legal forms unchanged in shape.
    assert len(P.build_input_walk_to(OID, 1.0, 2.0)[7:]) == 23
    assert len(P.build_input_drive_control(
        1.0, 0.0, OID, word=0xABC, byte1=1, byte2=2)[7:]) == 16
    assert len(P.build_dialog_reply(OID, 4, 7)[7:]) == 14
    for bits in (0xA0, 0xA8, 0xB0, 0xB8):
        assert P.build_input_use_object(OID, bits)[11] == bits
    assert P.build_input_toggle_mode(5, OID)
    assert P.build_input_toggle_mode(12)
    assert P.build_input_use_feat(
        P.FEAT_DISARM, P.OBJECT_INVALID, position=(1.0, 2.0, 3.0))
    assert P.build_input_change_door_state(OID, 21)
    assert P.build_input_change_door_state(OID, 2)

    # 1. drive masks -> validate.
    for kw in ({"word": 4096}, {"word": True}, {"word": -1},
               {"byte1": 256}, {"byte2": 257}, {"byte1": True}):
        assert raises(P.build_input_drive_control,
                      1.0, 0.0, OID, **kw), kw

    # 2. float coords finite real numbers everywhere.
    for bad in (math.nan, math.inf, -math.inf, True, "1", 1e100):
        assert raises(P.build_input_walk_to, OID, bad, 2.0), bad
        assert raises(P.build_input_turn_on_spot, bad, 2.0), bad
        assert raises(P.build_input_drive_control,
                      bad, 0.0, OID), bad
        assert raises(P.build_input_use_skill, 14, OID,
                      position=(bad, 0.0, 0.0)), bad

    # 3. dialog indices/flag bounded, no bool alias.
    assert raises(P.build_dialog_reply, OID, 2**32, 0)
    assert raises(P.build_dialog_reply, OID, 0, 2**32 + 3)
    assert raises(P.build_dialog_reply, OID, True, 0)
    assert raises(P.build_dialog_reply, OID, 0, 0, flag=256)
    assert raises(P.build_dialog_reply, OID, -1, 0)

    # 4. use bit_byte only the four fragment forms.
    for bad in (0x00, 0x40, 0x80, 0xC0, 0xA1, True, 256):
        assert raises(P.build_input_use_object, OID, bad), bad

    # 5. oid aliasing refused across slice; -1 pinned form.
    for fn in (P.build_input_follow, P.build_input_attack,
               P.build_input_examine, P.build_input_dialog,
               P.build_input_unlock_object,
               P.build_input_lock_object):
        assert raises(fn, 0x1_0000_0005), fn
        assert raises(fn, True), fn
        assert raises(fn, 1.5), fn
        assert raises(fn, "5"), fn
    assert raises(P.build_input_walk_to, True, 1.0, 2.0)
    assert raises(P.build_input_walk_to, OID, 1.0, 2.0,
                  target_oid=0x1_0000_0005)

    # 6. Vec3 shape + feat origin trap.
    assert raises(P.build_input_use_feat, P.FEAT_DISARM,
                  P.OBJECT_INVALID)
    assert raises(P.build_input_use_feat, P.FEAT_DISARM,
                  P.OBJECT_INVALID, position=(1.0, 2.0))
    assert raises(P.build_input_use_feat, P.FEAT_DISARM,
                  P.OBJECT_INVALID, position="abc")
    assert raises(P.build_input_use_skill, 14, OID, position=None)
    assert raises(P.build_input_use_skill, 14, OID,
                  position=(1.0, 2.0, 3.0, 4.0))
    # -1 invalid target canonicalises + still needs position.
    assert raises(P.build_input_use_feat, P.FEAT_DISARM, -1)
    m = P.build_input_use_feat(P.FEAT_DISARM, -1,
                               position=(1.0, 2.0, 3.0))
    (packed,) = struct.unpack_from("<I", m, 11)
    assert packed == P.OBJECT_INVALID, hex(packed)

    # 7. enum fields bounded.
    for bad in (22, 210, 65535, True):
        assert raises(P.build_input_change_door_state,
                      OID, bad), bad
    for bad in (13, 255, True):
        assert raises(P.build_input_toggle_mode, bad), bad
    for bad in (0x01, 0x3F, 0x41, True):
        assert raises(P.build_input_walk_to, OID, 1.0, 2.0,
                      bool_bits=bad), bad
    assert P.build_input_walk_to(OID, 1.0, 2.0, bool_bits=0xC0)

    print("test_movement_input_324_residual: PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
