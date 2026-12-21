"""#452 prototype dm_client/kx_selftest second-residual (desk/static)."""
import os, socket, struct, sys, tempfile, types
sys.path.insert(0, "prototype")
import dm_client as D

def raises(fn, *a, **k):
    try:
        fn(*a, **k)
    except (ValueError, SystemExit):
        return True
    return False

# 1 ack/echo witness binding
assert D.is_ack_witness({"type": 0x4A, "ack": 5}, [5], 5)
assert D.is_ack_witness({"type": 0x0A, "ack": 7}, [5], 9)
assert not D.is_ack_witness({"type": 0x10, "ack": 5}, [5], 5)   # control
assert not D.is_ack_witness({"type": 0x4A, "ack": 100}, [5], 9)  # beyond sent
assert not D.is_ack_witness({"type": 0x4A, "ack": 4}, [5], 9)    # before chat
assert not D.is_ack_witness({"type": 0x4A, "ack": True}, [5], 9)
echo = b"P\x09\x0e" + struct.pack("<I", 5) + b"hello"
assert D.is_chat_witness(echo, "hello")
assert D.is_chat_witness(b"P\x09\x01" + struct.pack("<I", 5) + b"hello", "hello")
assert not D.is_chat_witness(b"P\x09\x0ehello", "hello")          # substring only
assert not D.is_chat_witness(b"P\x31\x03" + struct.pack("<I", 5) + b"hello", "hello")
assert not D.is_chat_witness(echo, "hell")

# 2 parser/builders structural
fr = D.build_frame(1, 0xFFFF, 0x4A, b"p\x09\x0ehi")
assert D.parse_frame(fr)["payload"] == b"p\x09\x0ehi"
def reframe(mut):
    b = bytearray(fr); mut(b)
    c = D.frame_checksum(bytes(b)); b[1] = c >> 8; b[2] = c & 0xFF
    return bytes(b)
assert raises(D.parse_frame, reframe(lambda b: b.__setitem__(11, 99)))  # declared len
assert raises(D.parse_frame, reframe(lambda b: b.__setitem__(9, 2)))    # header bytes
assert raises(D.parse_frame, reframe(lambda b: b.__setitem__(7, 0x77)))  # type
ctl = D.build_frame(0, 0xFFFF, 0x10)
assert D.parse_frame(ctl)["type"] == 0x10
assert raises(D.parse_frame, ctl + b"x")  # control payload (checksum also off)
assert raises(D.build_frame, 0, 0, 0x10, b"payload")  # silently dropped before
assert raises(D.build_frame, 0, 0, 0x77, b"")
assert raises(D.build_frame, True, 0, 0x4A, b"x")
assert raises(D.build_message, 1, 2, "not-bytes")
assert raises(D.build_message, True, 2, b"")

# 3 AckTracker window/prune/nonzero-start
assert raises(D.AckTracker, 0)
assert raises(D.AckTracker, -1)
assert raises(D.AckTracker, True)
t = D.AckTracker(window=2)
assert raises(t.observe, 65536, 0x4A)  # alias refused
t.observe(5, 0x4A)
assert t.nonzero_start == 5 and t.last_ack == 0xFFFF
t.observe(6, 0x4A)
assert raises(t.observe, 7, 0x4A)  # window exceeded, named not silent prune
assert t.seen == {5, 6}
t2 = D.AckTracker()
for i in range(4):
    t2.observe(i, 0x4A)
assert t2.last_ack == 3

# 4 session resolve-once, stray ignore, handshake reset
sess = D.NWNSession("localhost", 5122, timeout=1.0)
try:
    assert sess.addr[0] == "127.0.0.1" and sess.stray_datagrams == 0
    assert raises(D.NWNSession, "127.0.0.1", 0)
    assert raises(D.NWNSession, "127.0.0.1", 5122, True)
    # stray datagram ignored, real one delivered (fake socket)
    class FakeSock:
        def __init__(self):
            self.queue = [(b"stray", ("127.0.0.1", 9999)),
                          (b"real", ("127.0.0.1", 5122))]
            self.timeout = 1.0
        def gettimeout(self):
            return self.timeout
        def settimeout(self, v):
            self.timeout = v
        def recvfrom(self, n):
            return self.queue.pop(0)
    real_sock = sess.sock
    sess.sock = FakeSock()
    try:
        assert sess._recv() == b"real" and sess.stray_datagrams == 1
    finally:
        sess.sock = real_sock
    # failed handshake leaves no partial state
    sess2 = D.NWNSession("127.0.0.1", 9, timeout=0.2)
    class DeadSock(FakeSock):
        def sendto(self, data, addr):
            pass
        def recvfrom(self, n):
            raise socket.timeout("dead")
        def close(self):
            pass
    sess2.sock.close(); sess2.sock = DeadSock()
    try:
        try:
            sess2.handshake()
        except Exception:
            pass
        assert sess2.kx is None and sess2.session_id is None
    finally:
        sess2.close()
finally:
    sess.close()

# 5 gate wrapper stamps FAIL instead of traceback/leak
args = types.SimpleNamespace(gate=True, pair_test=False, replay_bncs=None,
    chat_sweep=False, chat_f=False, flood=None, hold=0, port=5122,
    host="127.0.0.1", account="dm", chat_text="hi", public_id="GOOD1",
    pass_file="/nonexistent/pass", cdkey_ini="/nonexistent/cdkey.ini")
assert D.run_gate(args) == 1

# 6 input/mode/flood validation
assert raises(D.validate_hold, True)
assert raises(D.validate_hold, 10 ** 9)
assert raises(D.validate_account, "bad acct")
assert raises(D.validate_account, "")
assert raises(D.validate_password, "")
assert raises(D.validate_chat_text, "x" * 249)
assert D.validate_chat_text("x" * 248)
bad = types.SimpleNamespace(**{**vars(args), "pair_test": True})
assert raises(D.validate_modes, bad)
bad2 = types.SimpleNamespace(**{**vars(args), "chat_sweep": True, "chat_f": True})
assert raises(D.validate_modes, bad2)
with tempfile.TemporaryDirectory() as td:
    fp = os.path.join(td, "flood.txt")
    f10 = D.build_frame(10, 0xFFFF, 0x4A, b"p\x01\x00")
    f11 = D.build_frame(11, 0xFFFF, 0x4A, b"p\x11\x01")
    with open(fp, "w") as f:
        f.write(f10.hex() + "\n" + f11.hex() + "\n")
    frames = D.load_flood_frames(fp)
    assert D.flood_next_id(frames) == 12  # from ids, not len()==2
    with open(fp, "w") as f:
        f.write(f10.hex() + "\n" + f10.hex() + "\n")
    assert raises(D.load_flood_frames, fp)  # duplicate ids
    f13 = D.build_frame(13, 0xFFFF, 0x4A, b"p\x31\x01")
    with open(fp, "w") as f:
        f.write(f10.hex() + "\n" + f13.hex() + "\n")
    assert raises(D.load_flood_frames, fp)  # non-contiguous
    with open(fp, "w") as f:
        f.write(f10.hex()[:8] + " " + f10.hex()[8:] + "\n")
    assert raises(D.load_flood_frames, fp)  # space-separated hex

# 7 control rate limiter + pair verdict ordering source shape
lim = D.ControlRateLimiter(min_interval=10)
assert lim.allow(now=100.0) and not lim.allow(now=101.0)
assert lim.suppressed == 1 and lim.allow(now=111.0)
src = open(os.path.join("prototype", "dm_client.py")).read()
assert src.index("if state[\"chat_seen\"]:") < src.index("if wt.is_alive():")
assert "PAIR_HOLD_SECONDS + 30" in src
assert src.count("too many parse errors") == 2

# 8 self-test secretbox witness + shim identity-before-import shape
kx = open(os.path.join("prototype", "kx_selftest.py")).read()
assert "secretbox_encrypt" in kx and "tamper" in kx
assert "XX self-test FAIL" in kx
shim = open(os.path.join("prototype", "hydrogen.py")).read()
assert shim.index("already loaded") < shim.index("from nwn_dm_mcp.hydrogen import")
assert "sys.path.remove(_SRC)" in shim
print("test_prototype_dm_client_452 PASS")
