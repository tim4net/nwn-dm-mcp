import os
import sys

for _p in ("/home/saskia/nwn-dm-mcp/tools",
           "/home/hatch/workspace/nwn-dm-mcp/tools"):
    if os.path.isdir(_p) and _p not in sys.path:
        sys.path.insert(0, _p)
from gff_dump import GFF

FT_LIST = 15


def fields_of(g, sidx):
    out = {}
    for fi in g.struct_field_indices(sidx):
        ftype, label_idx, doff = g.fields[fi]
        out[g.labels[label_idx]] = (ftype, doff)
    return out


def scalar(g, f):
    ftype, doff = f
    return g.scalar_value(ftype, doff)


def main():
    g = GFF(open(sys.argv[1], "rb").read())
    root = fields_of(g, 0)
    print("HitPoints =", scalar(g, root["HitPoints"]))
    cl = g.list_struct_indices(root["ClassList"][1])
    for sidx in cl:
        f = fields_of(g, sidx)
        print("Class entry: Class=%s ClassLevel=%s"
              % (scalar(g, f["Class"]), scalar(g, f["ClassLevel"])))
        for lname in ("KnownList0", "KnownList1",
                      "MemorizedList0", "MemorizedList1"):
            if lname not in f:
                continue
            ftype, doff = f[lname]
            entries = g.list_struct_indices(doff)
            spells = []
            for e in entries:
                ef = fields_of(g, e)
                row = {}
                for k in ("Spell", "Ready", "MetaMagic"):
                    if k in ef:
                        row[k] = scalar(g, ef[k])
                spells.append(row)
            print(lname, "count=%d" % len(entries), spells)


if __name__ == "__main__":
    main()
