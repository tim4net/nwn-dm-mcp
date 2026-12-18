#!/usr/bin/env python3
"""Extract one resource from a NWN ERF archive (.mod/.erf/.hak).

Usage: erf_extract.py <archive> <resref> <outfile> [restype]
ResRef match is case-insensitive; restype defaults to 2014 (IFO).
ERF v1.0 layout: 160-byte header, localized strings, 24-byte key
entries (16 resref + 4 resid + 2 restype + 2 unused), 8-byte
resource entries (4 offset + 4 size).

Integrity: the key ResID is redundant per the BioWare ERF spec
(it must equal the key position), so a mismatch means the key
and resource lists disagree and positional pairing could hand
back the wrong resource; refuse instead. Declared offsets and
sizes are verified against the actual archive bytes before the
outfile is written, so a truncated archive cannot produce a
short file reported as a full-size extraction.
"""
import os
import struct
import sys

HEADER = struct.Struct("<8s9I")
KEY = struct.Struct("<16sIHH")
RES = struct.Struct("<II")


def fail(message):
    sys.exit("erf_extract: " + message)


def read_exact(f, size, what):
    data = f.read(size)
    if len(data) != size:
        fail("truncated %s: wanted %d bytes, got %d"
             % (what, size, len(data)))
    return data


def main(argv):
    if len(argv) not in (4, 5):
        fail("usage: erf_extract.py <archive> <resref> <outfile> "
             "[restype]")
    archive, resref_want, outfile = argv[1], argv[2].lower(), argv[3]
    if len(argv) == 5:
        try:
            restype_want = int(argv[4])
        except ValueError:
            fail("restype %r is not an integer" % argv[4])
        if not 0 <= restype_want <= 0xFFFF:
            fail("restype %d outside 0..65535" % restype_want)
    else:
        restype_want = 2014

    try:
        archive_size = os.path.getsize(archive)
    except OSError as exc:
        fail("cannot stat %s: %s" % (archive, exc))
    with open(archive, "rb") as f:
        fields = HEADER.unpack(read_exact(f, HEADER.size, "header"))
        filetype = fields[0].rstrip(b"\x00")
        if filetype not in (b"ERF V1.0", b"MOD V1.0", b"HAK V1.0",
                            b"NWM V1.0"):
            fail("not an ERF/MOD V1.0 archive: %r" % filetype)
        (_langcount, _locstrsize, entrycount, _offloc,
         offkey, offres, _year, _day, _strref) = fields[1:]
        for what, off, entry_size in (
                ("key list", offkey, KEY.size),
                ("resource list", offres, RES.size)):
            if off + entrycount * entry_size > archive_size:
                fail("%s (%d entries at offset %d) overruns the "
                     "%d-byte archive"
                     % (what, entrycount, off, archive_size))
        f.seek(offkey)
        keys = [KEY.unpack(read_exact(f, KEY.size, "key list"))
                for _ in range(entrycount)]
        f.seek(offres)
        ress = [RES.unpack(read_exact(f, RES.size, "resource list"))
                for _ in range(entrycount)]

        for index, ((resref_b, resid, restype, _unused),
                    (offset, size)) in enumerate(zip(keys, ress)):
            resref = resref_b.split(b"\x00")[0].decode(
                "ascii", "replace").lower()
            if resref != resref_want or restype != restype_want:
                continue
            if resid != index:
                fail("key %d (%s) carries resid %d; key and "
                     "resource lists disagree, refusing to guess "
                     "which resource is %s"
                     % (index, resref, resid, resref))
            if offset + size > archive_size:
                fail("resource %s declares %d bytes at offset %d, "
                     "overrunning the %d-byte archive"
                     % (resref, size, offset, archive_size))
            f.seek(offset)
            data = read_exact(f, size, "resource %s" % resref)
            with open(outfile, "wb") as out:
                out.write(data)
            print("extracted %s type %d: %d bytes -> %s"
                  % (resref, restype, size, outfile))
            return 0

    fail("resource %s type %d not found (%d entries)"
         % (resref_want, restype_want, entrycount))


if __name__ == "__main__":
    sys.exit(main(sys.argv))
