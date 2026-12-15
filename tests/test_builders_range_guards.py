"""Builders audit (2026-12-12): BYTE/WORD wire fields raise
out of range instead of masking (& 0xFF wrapped grid x=300
to 44 silently). In-range wire bytes are unchanged."""
import sys
sys.path.insert(0, "src")
from nwn_dm_mcp import protocol as P

def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except ValueError:
        return True
    return False

# grid / byte fields wrap no longer
assert raises(P.build_inventory_pickup, 1, x=300)
assert raises(P.build_inventory_pickup, 1, y=-1)
assert raises(P.build_store_buy, 1, x=256)
assert raises(P.build_store_panel, 4, 256)
assert raises(P.build_inventory_unequip, 1, y=999)
assert raises(P.build_inventory_repository_move, 1, 2, x=-2)
assert raises(P.build_gui_inventory_panel, 300)
assert raises(P.build_input_use_item, 1, property_index=256,
              position=(0.0, 0.0, 0.0))
assert raises(P.build_input_use_item, 1, subproperty=256,
              position=(0.0, 0.0, 0.0))
assert raises(P.build_input_cast_spell, 24, 0, flags=256)
assert raises(P.build_input_cast_spell, 24, 300)
assert raises(P.build_input_cast_spell, 24, 0,
              spell_target_type=65536)
assert raises(P.build_input_cast_spell_like_ability, 32, 256)
assert raises(P.build_input_memorize_spell, 0, 24, 256)
assert raises(P.build_input_unmemorize_spell, 0, 1, -1)
assert raises(P.build_input_change_door_state, 1, 65536)
assert raises(P.build_input_use_object, 1, bit_byte=256)
# bool is not a byte field value
assert raises(P.build_store_buy, 1, x=True)
# in-range still builds, defaults unchanged
assert P.build_inventory_pickup(1)
assert P.build_store_buy(1)
assert P.build_input_use_item(1, position=(1.0, 2.0, 0.0))
assert P.build_input_cast_spell(24, 0)
assert P.build_input_change_door_state(1, 21)
print("test_builders_range_guards PASS")
