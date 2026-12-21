"""#382 prototype dm_client/kx_selftest hardening (desk/static)."""
import os, sys, tempfile
sys.path.insert(0, "prototype")
import dm_client as D

def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except (ValueError, SystemExit):
        return True
    return False

# frame length/checksum gate + builder cap
fr = D.build_frame(1, 0xFFFF, 0x4A, b"p\x09\x0ehi")
assert D.parse_frame(fr)["frame_id"] == 1
bad = bytearray(fr); bad[-1] ^= 1
assert raises(D.parse_frame, bytes(bad))
assert raises(D.parse_frame, b"\x4d\x00")
assert raises(D.build_frame, 1, 0, 0x4A, b"x" * 256)
assert raises(D.build_frame, 65536, 0, 0x4A, b"x")
assert raises(D.build_chat, 256, 1, "hi")
assert raises(D.build_message, 1, -1, b"")

# ack: control frames do not mint, gap resumes, wrap works
t = D.AckTracker(); assert t.observe(0, 0x10) == 0xFFFF
t.observe(1, 0x4A); assert t.last_ack == 0xFFFF
t.observe(0, 0x4A); assert t.last_ack == 1
t2 = D.AckTracker(); t2.last_ack = 0xFFFE
t2.observe(0, 0x4A); assert t2.last_ack == 0xFFFE
t2.observe(0xFFFF, 0x4A); assert t2.last_ack == 0

# BNCR structural + BNVS/public-id
ch = ["a" * 32, "b" * 32, "c" * 32]
pkt = b"BNCR" + b" " + ch[0].encode() + b" " + ch[1].encode() + b" " + ch[2].encode()
assert D.parse_bncr(pkt) == ch
assert raises(D.parse_bncr, b"BNCR " + b"a" * 64)  # longer hex, no phantom split
assert raises(D.parse_bncr, b"BNCR " + ch[0].encode())
assert raises(D.bnvs_strings, "k", "bad id", "pw", ch)
assert raises(D.bnvs_strings, "k", "GOOD1", "pw", ch[:2])
assert raises(D.build_bnvs, "a b", "c", "d")
assert D.build_bnvs("a", "b", "c").startswith(b"BNVS")

# BNCS byte-length / bounds (psi needs hydrogen lib; only refusal paths before psi)
assert raises(D.build_bncs, "acct", "bad id", 1234, 1)
assert raises(D.build_bncs, "acct", "GOOD1", 70000, 1)
assert raises(D.build_bncs, "acct", "GOOD1", 1234, -1)

# cdkey structured parse: comment token must not win
with tempfile.TemporaryDirectory() as td:
    ini = os.path.join(td, "cdkey.ini")
    with open(ini, "w") as f:
        f.write("; COMMENTTOKEN123456789\n[CDKEY]\nKey1=ABCDE-12345-FGHIJ-67890-KLMNP-QRSTU-VWXYZ\n")
    assert D.load_cdkey_token(ini) == "ABCDE-12345-FGHIJ-67890-KLMNP-QRSTU-VWXYZ"
    with open(ini, "w") as f:
        f.write("[Other]\nPath=C:\\SomeLongPathToken123\n")
    assert raises(D.load_cdkey_token, ini)

# hold / flood / witness binding
assert raises(D.validate_hold, -1)
assert raises(D.validate_hold, float("nan"))
assert D.validate_hold(0) == 0.0
with tempfile.TemporaryDirectory() as td:
    fp = os.path.join(td, "flood.txt")
    with open(fp, "w") as f: f.write(fr.hex() + "\n")
    assert D.load_flood_frames(fp) == [fr]
    with open(fp, "w") as f: f.write((bytes(bad)).hex() + "\n")
    assert raises(D.load_flood_frames, fp)
import struct as _struct
_echo = b"P\x09\x0e" + _struct.pack("<I", 25) + b"gatewitness dm chat check"
assert D.is_chat_witness(_echo, "gatewitness dm chat check")
assert not D.is_chat_witness(b"xx gatewitness dm chat check", "gatewitness dm chat check")
assert not D.is_chat_witness(b"Pxx other", "gatewitness dm chat check")

# session state guards + source binding (no network peer needed)
sess = D.NWNSession("127.0.0.1", 5122)
try:
    assert raises(sess.send_plaintext, b"x")
    assert raises(sess.recv_plaintext)
finally:
    sess.close()

# no asserts remain in prototype verdict paths
for name in ("dm_client.py", "kx_selftest.py"):
    src = open(os.path.join("prototype", name)).read()
    assert "\n    assert " not in src and "\n        assert " not in src, name
print("test_prototype_dm_client_382 PASS")
