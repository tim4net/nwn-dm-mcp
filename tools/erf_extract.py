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
short file reported as a full-size extraction. Duplicate
(resref, restype) keys, structural regions that overlap each
other, and payloads aliasing the header / localized strings /
key list / resource list are likewise refused: each is a route
to extracting the wrong bytes with exit 0. The payload is
streamed to a temp file beside the outfile and renamed into
place only after its full declared size has been copied, and
the outfile may not resolve to the archive itself.
"""
import os
import re
import struct
import sys
import tempfile

HEADER = struct.Struct("<8s9I")
KEY = struct.Struct("<16sIHH")
RES = struct.Struct("<II")
HEADER_SIZE = 160
CHUNK = 65536
RESREF_RE = re.compile(r"[A-Za-z0-9_]{1,16}\Z")
RESTYPE_RE = re.compile(r"[0-9]+\Z")


def fail(message):
    sys.exit("erf_extract: " + message)


def read_exact(f, size, what):
    data = f.read(size)
    if len(data) != size:
        fail("truncated %s: wanted %d bytes, got %d"
             % (what, size, len(data)))
    return data


def check_regions(regions, archive_size):
    """regions: list of (name, offset, size). Refuse any region
    overrunning the archive and any pair that overlaps."""
    for name, off, size in regions:
        if size > 0 and off + size > archive_size:
            fail("%s (%d bytes at offset %d) overruns the "
                 "%d-byte archive" % (name, size, off, archive_size))
    live = sorted((off, off + size, name)
                  for name, off, size in regions if size > 0)
    for (start, end, name), (nstart, _nend, nname) in zip(
            live, live[1:]):
        if nstart < end:
            fail("structural regions overlap: %s [%d, %d) and "
                 "%s starting at %d; refusing to guess the layout"
                 % (name, start, end, nname, nstart))
    return live


def extract_payload(f, resref, restype, offset, size, outfile):
    """Stream size bytes from f at offset to outfile via a temp
    file in the outfile directory, renamed only on full copy."""
    outdir = os.path.dirname(os.path.abspath(outfile))
    try:
        tmp = tempfile.NamedTemporaryFile(
            dir=outdir, prefix=".erf_extract-", delete=False)
    except OSError as exc:
        fail("cannot create outfile %s: %s" % (outfile, exc))
    tmp_path = tmp.name
    try:
        f.seek(offset)
        remaining = size
        while remaining > 0:
            chunk = f.read(min(CHUNK, remaining))
            if not chunk:
                fail("truncated resource %s: wanted %d bytes, "
                     "got %d" % (resref, size, size - remaining))
            tmp.write(chunk)
            remaining -= len(chunk)
        tmp.close()
        os.replace(tmp_path, outfile)
    except OSError as exc:
        fail("cannot write outfile %s: %s" % (outfile, exc))
    finally:
        if not tmp.closed:
            tmp.close()
        if os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
    print("extracted %s type %d: %d bytes -> %s"
          % (resref, restype, size, outfile))


def main(argv):
    if len(argv) not in (4, 5):
        fail("usage: erf_extract.py <archive> <resref> <outfile> "
             "[restype]")
    archive, resref_want, outfile = argv[1], argv[2], argv[3]
    if not RESREF_RE.match(resref_want):
        fail("resref %r is not 1-16 ASCII letters, digits, or "
             "underscores" % resref_want)
    resref_want = resref_want.lower()
    if len(argv) == 5:
        if not RESTYPE_RE.match(argv[4]):
            fail("restype %r is not a plain decimal integer"
                 % argv[4])
        # Strip leading zeros before int(): an argv restype with
        # thousands of digits otherwise trips the interpreter
        # int-string conversion limit and tracebacks instead of
        # failing cleanly. More than five significant digits is
        # necessarily outside 0..65535.
        significant = argv[4].lstrip("0") or "0"
        if len(significant) > 5:
            fail("restype outside 0..65535")
        restype_want = int(significant)
        if not 0 <= restype_want <= 0xFFFF:
            fail("restype %d outside 0..65535" % restype_want)
    else:
        restype_want = 2014

    try:
        archive_size = os.path.getsize(archive)
    except OSError as exc:
        fail("cannot stat %s: %s" % (archive, exc))
    if os.path.realpath(outfile) == os.path.realpath(archive):
        fail("outfile %s resolves to the archive %s; refusing "
             "to clobber it" % (outfile, archive))
    try:
        if os.path.exists(outfile) and os.path.samefile(
                outfile, archive):
            fail("outfile %s is the archive %s; refusing to "
                 "clobber it" % (outfile, archive))
    except OSError as exc:
        fail("cannot stat outfile %s: %s" % (outfile, exc))

    try:
        f = open(archive, "rb")
    except OSError as exc:
        fail("cannot open %s: %s" % (archive, exc))
    with f:
        if archive_size < HEADER_SIZE:
            fail("truncated header: wanted %d bytes, archive is "
                 "%d bytes" % (HEADER_SIZE, archive_size))
        fields = HEADER.unpack(read_exact(f, HEADER.size, "header"))
        filetype = fields[0].rstrip(b"\x00")
        if filetype not in (b"ERF V1.0", b"MOD V1.0", b"HAK V1.0",
                            b"NWM V1.0"):
            fail("not an ERF/MOD V1.0 archive: %r" % filetype)
        (_langcount, locstrsize, entrycount, offloc,
         offkey, offres, _year, _day, _strref) = fields[1:]
        regions = check_regions([
            ("header", 0, HEADER_SIZE),
            ("localized strings", offloc, locstrsize),
            ("key list", offkey, entrycount * KEY.size),
            ("resource list", offres, entrycount * RES.size),
        ], archive_size)
        try:
            f.seek(offkey)
            keys = [KEY.unpack(read_exact(f, KEY.size, "key list"))
                    for _ in range(entrycount)]
            f.seek(offres)
            ress = [RES.unpack(
                read_exact(f, RES.size, "resource list"))
                for _ in range(entrycount)]
        except OSError as exc:
            fail("cannot read %s: %s" % (archive, exc))

        matches = []
        for index, ((resref_b, resid, restype, _unused),
                    (offset, size)) in enumerate(zip(keys, ress)):
            try:
                resref = resref_b.split(b"\x00")[0].decode(
                    "ascii").lower()
            except UnicodeDecodeError:
                fail("key %d carries non-ASCII resref bytes %r; "
                     "corrupt archive, refusing to guess"
                     % (index, resref_b.split(b"\x00")[0]))
            if resref == resref_want and restype == restype_want:
                matches.append((index, resref, resid, offset, size))

        if not matches:
            fail("resource %s type %d not found (%d entries)"
                 % (resref_want, restype_want, entrycount))
        if len(matches) > 1:
            fail("duplicate keys for %s type %d at indices %s; "
                 "refusing to guess which payload is the resource"
                 % (resref_want, restype_want,
                    ", ".join(str(m[0]) for m in matches)))
        index, resref, resid, offset, size = matches[0]
        if resid != index:
            fail("key %d (%s) carries resid %d; key and "
                 "resource lists disagree, refusing to guess "
                 "which resource is %s"
                 % (index, resref, resid, resref))
        if offset + size > archive_size:
            fail("resource %s declares %d bytes at offset %d, "
                 "overrunning the %d-byte archive"
                 % (resref, size, offset, archive_size))
        for start, end, name in regions:
            if size > 0 and offset < end and start < offset + size:
                fail("resource %s payload [%d, %d) overlaps the "
                     "%s [%d, %d); refusing to extract structural "
                     "bytes as the resource"
                     % (resref, offset, offset + size, name,
                        start, end))
        try:
            extract_payload(f, resref, restype_want, offset, size,
                            outfile)
        except OSError as exc:
            fail("cannot read %s: %s" % (archive, exc))
        return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
