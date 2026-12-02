#!/usr/bin/env python3
"""Extract one resource from a NWN ERF archive (.mod/.erf/.hak).

Usage: erf_extract.py <archive> <resref> <outfile> [restype]
ResRef match is case-insensitive; restype defaults to 2014 (IFO).
ERF v1.0 layout: 160-byte header, localized strings, 24-byte key
entries (16 resref + 4 resid + 2 restype + 2 unused), 8-byte
resource entries (4 offset + 4 size).
"""
import struct
import sys

HEADER = struct.Struct("<8s9I")
KEY = struct.Struct("<16sIHH")
RES = struct.Struct("<II")

ARCHIVE, RESREF, OUTFILE = sys.argv[1], sys.argv[2].lower(), sys.argv[3]
RESTYPE = int(sys.argv[4]) if len(sys.argv) > 4 else 2014

with open(ARCHIVE, "rb") as f:
    raw = f.read(HEADER.size)
    fields = HEADER.unpack(raw)
    filetype = fields[0].rstrip(b"\x00")
    if filetype not in (b"ERF V1.0", b"MOD V1.0", b"HAK V1.0"):
        sys.exit("not an ERF/MOD V1.0 archive: %r" % filetype)
    (_langcount, _locstrsize, entrycount, _offloc,
     offkey, offres, _year, _day, _strref) = fields[1:]
    f.seek(offkey)
    keys = [KEY.unpack(f.read(KEY.size)) for _ in range(entrycount)]
    f.seek(offres)
    ress = [RES.unpack(f.read(RES.size)) for _ in range(entrycount)]

for (resref_b, resid, restype, _unused), (offset, size) in zip(keys, ress):
    resref = resref_b.split(b"\x00")[0].decode("ascii", "replace").lower()
    if resref == RESREF and (RESTYPE is None or restype == RESTYPE):
        with open(ARCHIVE, "rb") as f:
            f.seek(offset)
            data = f.read(size)
        with open(OUTFILE, "wb") as out:
            out.write(data)
        print("extracted %s type %d: %d bytes -> %s" % (resref, restype, size, OUTFILE))
        sys.exit(0)

sys.exit("resource %s type %d not found (%d entries)" % (RESREF, RESTYPE, entrycount))
