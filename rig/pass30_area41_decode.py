"""Pass 30: decode the (4,1) ClientArea bodies from run94_t3_43.json.

Glimmer's ask 1 (13:53 CT #dev): a raw (4,1) body from the probe witness,
so she can parse it into perception and the seat stops reporting area
'unknown' after a jump. This script decodes the header of all three
(4,1) frames in the witness and prints the layout.
"""
import json
import struct

w = json.load(open("/home/saskia/tapwork/run94_t3_43.json"))
frames = []
for label in ("census_entry", "census_after_jump1", "census_after_jump2"):
    for f in w[label]["major4"]:
        frames.append((label, f))

seen = set()
for label, f in frames:
    body = bytes.fromhex(f["body_hex"])
    if body in seen:
        continue
    seen.add(body)
    # NOTE: the witness caps body_hex at 64 bytes; f["body_len"] is the true
    # length. Name tails past byte 64 are reconstructed from the length
    # prefix, not read from the witness.
    print("=== (4,1) at_s=%s body_len=%d (hex capped at %d bytes) from %s ==="
          % (f["at_s"], f["body_len"], len(body), label))
    d0, = struct.unpack_from("<I", body, 0)
    x, y, z, facing = struct.unpack_from("<ffff", body, 4)
    oid, = struct.unpack_from("<I", body, 20)
    resref = body[24:40].split(b"\x00")[0].decode()
    nlen, = struct.unpack_from("<I", body, 40)
    name = body[44:44 + nlen].decode("latin-1")
    print("  +0  dword: 0x%08x (%d)" % (d0, d0))
    print("  +4  x=%.2f y=%.2f z=%.2f facing=%.4f" % (x, y, z, facing))
    print("  +20 oid-ish dword: 0x%08x" % oid)
    print("  +24 resref16: %r" % resref)
    print("  +40 name_len=%d name=%r" % (nlen, name))
    print("  +44+nlen next bytes in witness: %s"
          % body[44 + nlen:44 + nlen + 32].hex())
    print("  witness hex bytes=%d, true body_len=%d"
          % (len(body), f["body_len"]))
