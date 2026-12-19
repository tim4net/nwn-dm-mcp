#!/usr/bin/env python3
"""chat_listen_spike regression tests (#270): import must be
side-effect free, --help/unknown args must not connect, the
exit code must tell the truth about the witness (never
in-world / left early / chat gap all fail), disconnect and
the payload dump happen on error paths too, and flood-file
parsing errors are clean.

Run: python3 tests/test_chat_listen_spike.py
"""
import contextlib
import io
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import chat_listen_spike as spike  # noqa: E402


class FakeSession:
    """Scripted stand-in for the recording player session."""

    def __init__(self, state="in-world", tails=(),
                 connect_exc=None, poll_exc=None):
        self.state = state
        self.tails = list(tails)
        self.connect_exc = connect_exc
        self.poll_exc = poll_exc
        self.payloads = [b"\x50\x09\x01\xaa", b"\x50\x09\x02"]
        self.kinds = {(0x50, 9, 1): 1, (0x50, 9, 2): 1}
        self.disconnects = 0
        self.snapshot_limits = []
        self.connect_args = None

    def connect(self, host, port, account, public_id,
                password, cdkey, flood, in_world_timeout=None,
                character=None):
        self.connect_args = (host, port, account, public_id,
                             character, list(flood))
        if self.connect_exc is not None:
            raise self.connect_exc
        return {"state": self.state, "phase": self.state,
                "server_name": "spike", "module": "mod",
                "selected_character": character}

    def chat_snapshot(self, limit=20, since_seq=None):
        self.snapshot_limits.append(limit)
        if self.poll_exc is not None:
            raise self.poll_exc
        if self.tails:
            return self.tails.pop(0)
        return []

    def status(self):
        return {"state": self.state}

    def disconnect(self):
        self.disconnects += 1
        self.state = "disconnected"
        return True


class Clock:
    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def run_fake(sess, hold=4.0, dump=None):
    clock = Clock()
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = spike.run_listen(
            sess, hold_s=hold, dump_path=dump,
            flood=[b"\x01"], cdkey="not-printed",
            sleep=clock.sleep, monotonic=clock.monotonic)
    return rc, out.getvalue(), err.getvalue()


def tmp_dump():
    fd, path = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    os.unlink(path)
    return path


def test_import_has_no_side_effects():
    assert spike.PORT == 5122
    assert callable(spike.main)
    assert callable(spike.parse_args)
    # Fresh interpreter: import must not touch the
    # environment, sys.path beyond the tools dir we add,
    # or pull in the hydrogen/session stack.
    import subprocess
    code = (
        "import os, sys\n"
        "sys.path.insert(0, %r)\n"
        "before_env = dict(os.environ)\n"
        "before_path = list(sys.path)\n"
        "import chat_listen_spike\n"
        "assert dict(os.environ) == before_env\n"
        "assert list(sys.path) == before_path\n"
        "assert not any(m.startswith('nwn_dm_mcp')\n"
        "               for m in sys.modules)\n"
        "print('clean')\n"
        % os.path.join(HERE, "..", "tools"))
    proc = subprocess.run(
        [sys.executable, "-c", code],
        capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert "clean" in proc.stdout


def test_help_and_unknown_args_do_not_connect():
    for argv, want_rc in ((["--help"], 0), (["--bogus"], 2),
                          (["extra"], 2)):
        out, err = io.StringIO(), io.StringIO()
        try:
            with contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                spike.parse_args(argv)
        except SystemExit as exc:
            assert exc.code == want_rc, (argv, exc.code)
        else:
            raise AssertionError(
                "parse_args(%r) did not exit" % (argv,))


def test_hold_validation():
    for bad in ("0", "-5", "nan", "inf", "3601", "abc"):
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                spike.parse_args(["--hold", bad])
        except SystemExit as exc:
            assert exc.code == 2, (bad, exc.code)
        else:
            raise AssertionError("--hold %r accepted" % bad)
    args = spike.parse_args(["--hold", "30"])
    assert args.hold == 30.0
    assert spike.parse_args([]).hold == spike.HOLD_S


def test_parse_flood_frames():
    assert spike.parse_flood_frames(
        ["50 09 01\n", "\n", "  aabb \n"]) == [
            b"\x50\x09\x01", b"\xaa\xbb"]
    for lines, needle in (
            (["zz\n"], "line 1"),
            (["aabb\n", "abc\n"], "line 2"),
            (["\n", "  \n"], "empty"),
            ([], "empty")):
        try:
            spike.parse_flood_frames(lines)
        except ValueError as exc:
            assert needle in str(exc), (lines, exc)
        else:
            raise AssertionError(
                "flood %r accepted" % (lines,))


def test_chat_tail_lines_dedupe_gap_and_bad_seq():
    entries = [{"seq": 3, "text": "c"},
               {"seq": 2, "text": "b"},
               {"seq": 2, "text": "b"},
               {"seq": 1, "text": "old"}]
    lines, seen, missed = spike.chat_tail_lines(entries, 1)
    assert seen == 3 and missed == 0
    assert len(lines) == 2
    assert lines[0].index('"b"') >= 0
    # Gap: first new seq jumps past seen+1.
    lines, seen, missed = spike.chat_tail_lines(
        [{"seq": 10, "text": "x"}], 3)
    assert (seen, missed) == (10, 6)
    # Bytes values render as hex, not a crash.
    lines, seen, missed = spike.chat_tail_lines(
        [{"seq": 1, "raw": b"\xde\xad"}], 0)
    assert "dead" in lines[0]
    for bad in ({"text": "no seq"}, {"seq": "4"},
                {"seq": True}, {"seq": 0}, {"seq": -1},
                "not-a-dict"):
        try:
            spike.chat_tail_lines([bad], 0)
        except ValueError:
            pass
        else:
            raise AssertionError("entry %r accepted" % (bad,))


def test_format_kinds_sorted():
    got = spike.format_kinds({(0x50, 9, 2): 1, (0x50, 4, 1): 3})
    assert list(got.items()) == [("50 4 1", 3), ("50 9 2", 1)]


def test_recording_player_hook_never_blocks_session():
    handled = []

    class Base:
        def _handle_data_payload(self, payload):
            handled.append(bytes(payload))

    def bad_kinds(payload):
        raise RuntimeError("walk exploded")

    cls = spike.make_recording_player(Base, bad_kinds)
    sess = cls()
    buf = bytearray(b"\x50\x09\x01")
    sess._handle_data_payload(buf)
    buf[0] = 0x00  # later mutation must not corrupt record
    assert handled == [b"\x50\x09\x01"]
    assert sess.payloads == [b"\x50\x09\x01"]

    cls = spike.make_recording_player(
        Base, lambda p: [(0x50, 9, 1), (0x50, 9, 1)])
    sess = cls()
    sess._handle_data_payload(b"\x50\x09\x01")
    assert sess.kinds[(0x50, 9, 1)] == 2


def test_happy_path_exit_zero_dump_and_disconnect():
    dump = tmp_dump()
    sess = FakeSession(tails=[[{"seq": 1, "text": "hi"}], []])
    rc, out, err = run_fake(sess, dump=dump)
    assert rc == 0, (rc, out, err)
    assert "CHAT:" in out and "hi" in out
    assert "not-printed" not in out + err
    assert sess.disconnects == 1
    # Snapshot limit must cover both 200-entry rings.
    assert sess.snapshot_limits
    assert all(limit >= 400 for limit in sess.snapshot_limits)
    with open(dump) as f:
        assert f.read().splitlines() == [
            p.hex() for p in sess.payloads]
    os.unlink(dump)


def test_never_in_world_is_failure_not_success():
    dump = tmp_dump()
    sess = FakeSession(state="connected")
    rc, out, err = run_fake(sess, dump=dump)
    assert rc != 0, (rc, out)
    assert sess.disconnects == 1
    assert os.path.exists(dump)  # evidence still dumped
    os.unlink(dump)


def test_left_in_world_early_is_failure():
    dump = tmp_dump()
    sess = FakeSession(tails=[[{"seq": 1, "text": "hi"}]])

    orig_sleep_tails = sess.chat_snapshot

    def snapshot(limit=20, since_seq=None):
        sess.state = "disconnected"
        return orig_sleep_tails(limit=limit,
                                since_seq=since_seq)
    sess.chat_snapshot = snapshot
    rc, out, err = run_fake(sess, hold=60.0, dump=dump)
    assert rc != 0, (rc, out)
    assert sess.disconnects == 1
    os.unlink(dump)


def test_chat_gap_is_failure():
    dump = tmp_dump()
    sess = FakeSession(tails=[[{"seq": 5, "text": "late"}], []])
    rc, out, err = run_fake(sess, dump=dump)
    assert rc != 0, (rc, out)
    assert "GAP" in out + err
    assert sess.disconnects == 1
    os.unlink(dump)


def test_connect_and_poll_errors_clean_and_disconnect():
    for sess in (
            FakeSession(connect_exc=RuntimeError("refused")),
            FakeSession(poll_exc=RuntimeError("poll died"))):
        dump = tmp_dump()
        rc, out, err = run_fake(sess, dump=dump)
        assert rc != 0, (rc, out)
        assert "Traceback" not in err
        assert err.strip()
        assert sess.disconnects == 1
        assert os.path.exists(dump)
        os.unlink(dump)


def test_unwritable_dump_is_failure_but_disconnects():
    sess = FakeSession(tails=[[], []])
    bad = os.path.join(tempfile.gettempdir(),
                       "no-such-dir-270", "dump.txt")
    rc, out, err = run_fake(sess, dump=bad)
    assert rc != 0, (rc, out)
    assert "Traceback" not in err
    assert sess.disconnects == 1


def test_main_clean_errors_no_traceback():
    # Missing flood file: clean stderr, nonzero, no connect.
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = spike.main(
            ["--flood", "/nonexistent-270/flood.txt"],
            session_factory=lambda: FakeSession(),
            load_cdkey=lambda path: "not-printed",
            hydrogen_load=lambda: None)
    assert rc != 0
    assert "Traceback" not in err.getvalue()
    assert "not-printed" not in out.getvalue() + err.getvalue()


def test_chat_tail_middle_gap_and_conflicting_duplicate():
    # #317 class 1: gap in the middle of the tail counts.
    lines, seen, missed = spike.chat_tail_lines(
        [{"seq": 5, "text": "a"}, {"seq": 7, "text": "c"}], 4)
    assert (seen, missed) == (7, 1), (seen, missed)
    assert len(lines) == 2
    # Gaps accumulate across several steps.
    lines, seen, missed = spike.chat_tail_lines(
        [{"seq": 2}, {"seq": 4}, {"seq": 8}], 1)
    assert (seen, missed) == (8, 4), (seen, missed)
    # Conflicting duplicate seq is refused, not deduped.
    try:
        spike.chat_tail_lines(
            [{"seq": 2, "text": "b"},
             {"seq": 2, "text": "b-dup"}], 1)
    except ValueError as exc:
        assert "duplicate" in str(exc), exc
    else:
        raise AssertionError("conflicting duplicate accepted")


def test_chat_tail_recursive_lossless_rendering():
    # #317 class 8: nested bytes render as hex, non-string
    # keys are marked, no Python repr leaks into the line.
    lines, seen, missed = spike.chat_tail_lines(
        [{"seq": 1, "nested": {"raw": [b"\xde\xad"]},
          7: "int-key"}], 0)
    assert "dead" in lines[0], lines[0]
    assert "\\\\xde" not in lines[0], lines[0]
    assert "nonstring" in lines[0], lines[0]
    assert '"7": "int-key"' not in lines[0], lines[0]


def test_run_listen_rejects_bad_hold_without_connecting():
    # #317 class 3.
    for bad in (float("nan"), float("inf"), 0, -1, 3601,
                True, "60", None):
        sess = FakeSession()
        dump = tmp_dump()
        rc, out, err = run_fake(sess, hold=bad, dump=dump)
        assert rc == 1, (bad, rc, out, err)
        assert sess.connect_args is None, bad
        assert sess.disconnects == 0, bad
        assert not os.path.exists(dump), bad


def test_wrong_character_or_status_state_fails():
    # #317 class 2.
    class WrongChar(FakeSession):
        def connect(self, *a, **kw):
            status = super().connect(*a, **kw)
            status["selected_character"] = "someoneelse"
            return status

    class StateMismatch(FakeSession):
        def connect(self, *a, **kw):
            status = super().connect(*a, **kw)
            status["state"] = "connected"
            return status

    for cls in (WrongChar, StateMismatch):
        sess = cls(tails=[[{"seq": 1, "text": "hi"}]])
        dump = tmp_dump()
        rc, out, err = run_fake(sess, dump=dump)
        assert rc == 1, (cls, rc, out, err)
        assert sess.disconnects == 1
        os.unlink(dump)


def test_recording_hook_bad_payload_and_cap():
    # #317 class 4: None/int payloads must not block the
    # handler or fabricate zero bytes; the cap flips a flag.
    handled = []

    class Base:
        def _handle_data_payload(self, payload):
            handled.append(payload)

    cls = spike.make_recording_player(Base, lambda p: [])
    sess = cls()
    sess._handle_data_payload(None)
    sess._handle_data_payload(5)
    assert handled == [None, 5]
    assert sess.payloads == []
    assert sess.recording_error

    old = spike.MAX_PAYLOAD_COUNT
    spike.MAX_PAYLOAD_COUNT = 2
    try:
        sess = cls()
        for i in range(4):
            sess._handle_data_payload(bytes([i]))
    finally:
        spike.MAX_PAYLOAD_COUNT = old
    assert len(sess.payloads) == 2
    assert sess.payload_overflow
    assert handled[-4:] == [b"\x00", b"\x01", b"\x02", b"\x03"]


def test_dump_atomic_and_refuses_input_paths():
    # #317 class 5: a failed dump leaves the prior witness
    # intact; --dump == flood path is refused in main.
    dump = tmp_dump()
    with open(dump, "w") as f:
        f.write("prior-witness\n")

    class BadPayload(FakeSession):
        pass

    sess = BadPayload(tails=[[], []])
    sess.payloads = [object()]  # hex() fails mid-dump
    rc, out, err = run_fake(sess, dump=dump)
    assert rc == 1, (rc, out, err)
    with open(dump) as f:
        assert f.read() == "prior-witness\n"
    os.unlink(dump)

    with tempfile.TemporaryDirectory() as td:
        flood = os.path.join(td, "flood.txt")
        with open(flood, "w") as f:
            f.write("aabb\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = spike.main(
                ["--flood", flood, "--dump", flood],
                session_factory=lambda: FakeSession(),
                load_cdkey=lambda path: "not-printed",
                hydrogen_load=lambda: None)
        assert rc == 1, (rc, out.getvalue(), err.getvalue())
        with open(flood) as f:
            assert f.read() == "aabb\n"


def test_flood_caps():
    # #317 class 6, caps monkeypatched small.
    saved = (spike.MAX_FLOOD_FRAMES,
             spike.MAX_FLOOD_FRAME_BYTES,
             spike.MAX_FLOOD_TOTAL_BYTES)
    spike.MAX_FLOOD_FRAMES = 2
    spike.MAX_FLOOD_FRAME_BYTES = 3
    spike.MAX_FLOOD_TOTAL_BYTES = 5
    try:
        for lines, needle in (
                (["aa", "bb", "cc"], "line 3"),
                (["aabbccdd"], "line 1"),
                (["aabbcc", "ddeeff"], "line 2")):
            try:
                spike.parse_flood_frames(lines)
            except ValueError as exc:
                assert needle in str(exc), (lines, exc)
            else:
                raise AssertionError(
                    "oversized flood %r accepted" % (lines,))
    finally:
        (spike.MAX_FLOOD_FRAMES,
         spike.MAX_FLOOD_FRAME_BYTES,
         spike.MAX_FLOOD_TOTAL_BYTES) = saved


def test_loader_selection_announced_and_hydrogen_refused():
    # #317 class 7.
    with tempfile.TemporaryDirectory() as td:
        local = os.path.join(td, "local")
        repo = os.path.join(td, "repo")
        os.makedirs(os.path.join(repo, "nwn_dm_mcp"))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            chosen, fallback = spike._select_src_tree(
                local, repo)
        assert chosen == os.path.abspath(repo)
        assert fallback is True
        assert "fallback" in (out.getvalue()
                              + err.getvalue()).lower()
        os.makedirs(os.path.join(local, "nwn_dm_mcp"))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            chosen, fallback = spike._select_src_tree(
                local, repo)
        assert chosen == os.path.abspath(local)
        assert fallback is False
        assert local in out.getvalue() + err.getvalue()

    # Injected hydrogen_load with real loading needed is
    # refused loudly, not silently dropped. Flood file
    # must exist so setup reaches the loader branch; the
    # refusal must fire before any real import/connect.
    with tempfile.TemporaryDirectory() as td:
        flood = os.path.join(td, "flood.txt")
        with open(flood, "w") as f:
            f.write("aabb\n")
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = spike.main(
                ["--flood", flood],
                hydrogen_load=lambda: None)
        assert rc == 1, (rc, out.getvalue(), err.getvalue())
        assert "hydrogen_load" in err.getvalue(), err.getvalue()


if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_")]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print("PASS", name)
        except Exception as exc:  # noqa: BLE001 - report all
            failed += 1
            print("FAIL", name, type(exc).__name__, exc)
    print("%d/%d passed" % (len(tests) - failed, len(tests)))
    sys.exit(1 if failed else 0)
