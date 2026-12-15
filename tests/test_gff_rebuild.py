"""gff_rebuild: no-op roundtrip + SpecAbilityList/feat adds.

Run: python3 tests/test_gff_rebuild.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gff_dump import GFF  # noqa: E402
from gff_edit import Editor  # noqa: E402
from gff_rebuild import Rebuilder  # noqa: E402

data = open(os.path.join(ROOT, "fixtures/bic/legalplayer1.bic"), "rb").read()

# No-op rebuild: same counts, same root labels.
out = Rebuilder(data).build()
g0, g1 = GFF(data), GFF(out)
assert (g0.struct_count, g0.field_count, g0.label_count) == \
       (g1.struct_count, g1.field_count, g1.label_count)

# Add spec abilities + feats + alignment; re-parse and read back.
rb = Rebuilder(data)
rb.set_scalar_root("GoodEvil", 85)
rb.add_feat(441)
rb.add_spec_ability(480, 1, 1)
rb.add_spec_ability(481, 1, 5)
out = rb.build()
ed = Editor(out)
g = ed.gff
root = ed._fields(0)
assert "SpecAbilityList" in root
fi, ft, doo = root["SpecAbilityList"]
specs = []
for s in g.list_struct_indices(doo):
    assert g.structs[s][0] == 4
    f = ed._fields(s)
    specs.append(tuple(g.scalar_value(f[k][1], f[k][2])
                       for k in ("Spell", "SpellFlags", "SpellCasterLevel")))
assert specs == [(480, 1, 1), (481, 1, 5)], specs
fi, ft, doo = root["FeatList"]
feats = [g.scalar_value(*ed._fields(s)["Feat"][1:])
         for s in g.list_struct_indices(doo)]
assert feats[-1] == 441, feats
fi, ft, doo = root["GoodEvil"]
assert g.scalar_value(ft, doo) == 85
print("test_gff_rebuild: PASS")
