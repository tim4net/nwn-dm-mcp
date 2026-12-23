#!/usr/bin/env python3
"""Staleness detection for the DM driver daemon (#23).

The daemon rewrites a heartbeat file (pid + epoch) every
HEARTBEAT_EVERY seconds from its own thread. stale-check
reads only that file -- no socket I/O, never starts a
daemon -- so a wedged daemon is detectable by the seat
supervisor instead of stalling its status call silently.

Exit contract: 0 fresh, 3 stale, 4 missing. Missing is
never stale: no daemon yet, or a daemon predating
heartbeat support, must not be killed on that evidence.

Audit #589 hardening: counted check() verdict that
survives -O with a standalone runner; shipped cadence,
default max age, skew allowance and read cap pinned by
value (and the 12-missed-beats ratio) before any
patching, constants snapshot/restore asserted; classify
matrix both sides of the max-age and skew boundaries,
age 0, fractional ages, pid ignored, malformed-dict
failure mode; explicit max_age legs and the invalid-
bound refusal matrix (nan/inf/negative/bool/non-numeric
raise DriverError, even for a missing heartbeat);
read_heartbeat parse/refusal matrix (empty, one field,
extra field, exact 128-byte cap and cap+1, nan/inf
epoch, pid 0/negative/float-form, CRLF/whitespace forms,
heartbeat-as-directory, missing state dir) and the
ready-file cross-check (match, mismatch, corrupt ready
ignored); writer format, write-temp-then-rename
atomicity with tmp cleanup, and the heartbeat thread
cadence/OSError-swallowing against a fake clock; CLI
legs with exact stdout/stderr/exit pins, --max-age
wiring, invalid --max-age exits, corrupt-evidence and
ready-mismatch rc 4 (never rc 3), no-start side-effect
snapshot on every leg, bounded subprocess with
controlled env/cwd and printed-age windows; module
loaded under a unique name so neighbour tests sharing
the bare dm_remote name cannot share mutated globals,
load-failure modes pinned.

Residuals pinned, not endorsed: classify_staleness
alone reads a nan epoch fresh (read_heartbeat refuses
nan/inf epochs, so the CLI never sees one); a heartbeat
dict missing the epoch key raises KeyError; pid
spellings int() accepts (+4242, 04242) and epoch
spellings float() accepts (1e3, negative finite) parse;
a corrupt/empty/oversize ready file is ignored rather
than refusing; the initial heartbeat at daemon start
(serve path) is witnessed by
test_dm_remote_297_residual.py, not re-driven here.

Run: python3 tests/test_dm_remote_staleness.py
(plain and -O must report the identical check count)
"""
import importlib.util
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(
    os.path.realpath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "dm_remote.py")

CHECKS = [0]
SHIPPED = {
    "HEARTBEAT_EVERY": 15.0,
    "DEFAULT_MAX_HEARTBEAT_AGE": 180.0,
    "HEARTBEAT_MAX_SKEW": 60.0,
    "MAX_HEARTBEAT_BYTES": 128,
}
NOW = 1_000_000.0
MISSING_LINE = ("heartbeat: missing (no daemon, or daemon "
                "predates heartbeat support)\n")


def check(cond, msg):
    CHECKS[0] += 1
    if not cond:
        raise AssertionError(
            "check %d failed: %s" % (CHECKS[0], msg))


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Unique module name: neighbours loading the bare
# dm_remote name must not share this module's globals.
dm_remote = load("dm_remote_staleness_under_test", SCRIPT)

# Shipped constants pinned before any patching.
for _name, _value in SHIPPED.items():
    check(getattr(dm_remote, _name) == _value,
          "shipped %s %r" % (_name,
                             getattr(dm_remote, _name)))
check(dm_remote.DEFAULT_MAX_HEARTBEAT_AGE
      == 12 * dm_remote.HEARTBEAT_EVERY,
      "default max age is not 12 missed beats")


def expect_driver_error(fn, label, needle):
    try:
        fn()
    except dm_remote.DriverError as e:
        check(needle in str(e),
              "%s error %r lacks %r" % (label, e, needle))
        return
    check(False, "%s did not raise DriverError" % label)


def test_load_harness():
    check("dm_remote_staleness_under_test"
          not in sys.modules,
          "load polluted sys.modules")
    check(dm_remote.__name__
          == "dm_remote_staleness_under_test",
          "module name %r" % dm_remote.__name__)
    # A second load is a distinct module object with
    # its own globals (no shared-constant mutation).
    again = load("dm_remote_staleness_second", SCRIPT)
    check(again is not dm_remote, "second load aliased")
    again.HEARTBEAT_EVERY = 999.0
    check(dm_remote.HEARTBEAT_EVERY
          == SHIPPED["HEARTBEAT_EVERY"],
          "neighbour mutation leaked into this module")
    # Load failure modes: missing file raises on exec,
    # unknown suffix yields no spec at all.
    spec = importlib.util.spec_from_file_location(
        "dm_remote_missing",
        os.path.join(ROOT, "tools", "no_such_file.py"))
    check(spec is not None and spec.loader is not None,
          "missing-file spec shape %r" % (spec,))
    try:
        spec.loader.exec_module(
            importlib.util.module_from_spec(spec))
        check(False, "missing file loaded cleanly")
    except FileNotFoundError:
        check(True, "missing file FileNotFoundError")
    spec = importlib.util.spec_from_file_location(
        "dm_remote_md", os.path.join(ROOT, "README.md"))
    check(spec is None, "unknown-suffix spec %r" % (spec,))


def classify(epoch, now=NOW, pid=7, **kw):
    return dm_remote.classify_staleness(
        {"pid": pid, "epoch": epoch}, now, **kw)


def test_classify_matrix():
    check(dm_remote.classify_staleness(None, NOW)
          == ("missing", None), "missing verdict")
    cases = [
        # (epoch offset from now, verdict, exact age)
        (0, "fresh", 0.0),
        (-10, "fresh", 10.0),
        (-10.25, "fresh", 10.25),
        (-179.5, "fresh", 179.5),
        (-180, "fresh", 180.0),   # exactly max-age: fresh
        (-180.5, "stale", 180.5),
        (-181, "stale", 181.0),
        (-3600, "stale", 3600.0),
        (5, "fresh", -5.0),       # inside skew allowance
        (60, "fresh", -60.0),     # exactly at allowance
        (60.5, "stale", -60.5),
        (61, "stale", -61.0),     # beyond allowance
        (3600, "stale", -3600.0),
    ]
    for offset, verdict, age in cases:
        got_v, got_age = classify(NOW + offset)
        check(got_v == verdict and got_age == age,
              "offset %r -> %r %r, want %r %r"
              % (offset, got_v, got_age, verdict, age))
    # Pid is ignored by classify: any pid classifies
    # purely on epoch (ready cross-check is read work).
    for pid in (1, 4242, 999999):
        check(classify(NOW - 10, pid=pid) == ("fresh", 10.0),
              "pid %r changed verdict" % pid)
    check(dm_remote.classify_staleness(
        {"epoch": NOW - 10}, NOW) == ("fresh", 10.0),
        "pid-less dict classified")
    # Malformed dict failure mode is a bare KeyError.
    try:
        dm_remote.classify_staleness({"pid": 7}, NOW)
        check(False, "epoch-less dict classified")
    except KeyError as e:
        check(e.args == ("epoch",),
              "epoch-less KeyError %r" % (e,))
    # Residual: classify alone reads a nan epoch fresh;
    # read_heartbeat refuses it (matrix below).
    verdict, age = classify(float("nan"))
    check(verdict == "fresh" and math.isnan(age),
          "nan epoch residual %r %r" % (verdict, age))
    verdict, age = classify(float("-inf"))
    check(verdict == "stale" and age == float("inf"),
          "-inf epoch %r %r" % (verdict, age))


def test_max_age_surface():
    # Explicit bound, both sides and exactly on it.
    check(classify(NOW - 10, max_age=10) == ("fresh", 10.0),
          "custom bound exact")
    check(classify(NOW - 10.5, max_age=10)[0] == "stale",
          "custom bound over")
    check(classify(NOW - 3600, max_age=7200)
          == ("fresh", 3600.0), "custom bound wide")
    check(classify(NOW, max_age=0) == ("fresh", 0.0),
          "zero bound age 0")
    check(classify(NOW - 0.5, max_age=0)[0] == "stale",
          "zero bound positive age")
    check(classify(NOW - 10, max_age=30) == ("fresh", 10.0),
          "int bound accepted")
    # Invalid bounds refuse instead of silently
    # disabling (nan/inf) or inverting (negative) the
    # check -- including when the heartbeat is missing,
    # so the bound is validated first.
    for bad in (float("nan"), float("inf"), float("-inf"),
                -1, -0.001, True, False, "10", None, [10]):
        expect_driver_error(
            lambda bad=bad: classify(NOW - 10, max_age=bad),
            "max_age %r" % (bad,),
            "max heartbeat age must be finite and >= 0")
        expect_driver_error(
            lambda bad=bad: dm_remote.classify_staleness(
                None, NOW, bad),
            "missing max_age %r" % (bad,),
            "max heartbeat age must be finite and >= 0")


def write_file(state, name, text):
    with open(os.path.join(state, name), "w") as f:
        f.write(text)


def test_read_heartbeat_matrix():
    with tempfile.TemporaryDirectory() as state:
        read = lambda: dm_remote.read_heartbeat(state)
        check(read() is None, "absent heartbeat")
        accepted = [
            ("4242 1234.5\n", {"pid": 4242, "epoch": 1234.5}),
            ("4242 1234.5", {"pid": 4242, "epoch": 1234.5}),
            ("4242 1234.5\r\n", {"pid": 4242, "epoch": 1234.5}),
            ("  4242\t1234.5  \n",
             {"pid": 4242, "epoch": 1234.5}),
            ("4242 1e3\n", {"pid": 4242, "epoch": 1000.0}),
            ("+4242 1234.5\n", {"pid": 4242, "epoch": 1234.5}),
            ("04242 1234.5\n", {"pid": 4242, "epoch": 1234.5}),
            ("4242 -5\n", {"pid": 4242, "epoch": -5.0}),
            ("1 0\n", {"pid": 1, "epoch": 0.0}),
        ]
        for raw, want in accepted:
            write_file(state, "heartbeat", raw)
            check(read() == want,
                  "accept %r -> %r" % (raw, read()))
        refused = [
            "", "\n", "   \n", "4242\n", "4242 1234.5 extra\n",
            "not a heartbeat\n", "4242 abc\n", "abc 1234.5\n",
            "4242 nan\n", "4242 inf\n", "4242 -inf\n",
            "0 1234.5\n", "-1 1234.5\n", "4242.0 1234.5\n",
            "4242 1234.5\n4242 1234.5\n",
        ]
        for raw in refused:
            write_file(state, "heartbeat", raw)
            check(read() is None,
                  "refuse %r -> %r" % (raw, read()))
        # Exact read cap: 128 bytes parses, 129 refuses.
        for total, want_none in ((128, False), (129, True)):
            base = "4242 1234."
            raw = base + "5" * (total - len(base) - 1) + "\n"
            check(len(raw) == total, "cap fixture length")
            write_file(state, "heartbeat", raw)
            got = read()
            check((got is None) == want_none,
                  "%d-byte heartbeat -> %r" % (total, got))
            if not want_none:
                check(got["pid"] == 4242
                      and abs(got["epoch"] - 1234.5556) < 0.001,
                      "cap-boundary parse %r" % (got,))
        # Ready-file cross-check.
        write_file(state, "heartbeat", "4242 1234.5\n")
        for ready, want_none in [
                ("4242", False), ("4242\n", False),
                (" 4242 ", False), ("9999", True),
                ("0", True), ("garbage", False),
                ("", False), ("4242.0", False),
                ("4242 extra", False),
                ("4242" + " " * 200, False)]:
            write_file(state, "ready", ready)
            got = read()
            check((got is None) == want_none,
                  "ready %r -> %r" % (ready, got))
        os.unlink(os.path.join(state, "ready"))
        check(read() == {"pid": 4242, "epoch": 1234.5},
              "ready removed reads again")
        # Heartbeat path as a directory, missing state
        # dir: None, never an exception, never stale.
        os.unlink(os.path.join(state, "heartbeat"))
        os.mkdir(os.path.join(state, "heartbeat"))
        check(read() is None, "heartbeat directory")
    check(dm_remote.read_heartbeat(
        os.path.join(state, "gone")) is None,
        "missing state dir")


def test_writer_and_cadence():
    with tempfile.TemporaryDirectory() as state:
        d = dm_remote.Daemon({"state_dir": state})
        before = time.time()
        d._write_heartbeat()
        after = time.time()
        with open(os.path.join(state, "heartbeat")) as f:
            raw = f.read()
        m = re.fullmatch(r"(\d+) (\d+\.\d{3})\n", raw)
        check(m is not None, "writer format %r" % raw)
        check(int(m.group(1)) == os.getpid(),
              "writer pid %r" % raw)
        check(before - 0.001 <= float(m.group(2))
              <= after + 0.001,
              "writer epoch %r outside window" % raw)
        check(os.listdir(state) == ["heartbeat"],
              "tmp left behind %r" % os.listdir(state))
        check(dm_remote.read_heartbeat(state)
              == {"pid": os.getpid(),
                  "epoch": float(m.group(2))},
              "writer round-trips through reader")
        # Atomicity: the rename source is the tmp file
        # holding the new content while the destination
        # still holds the old; no in-place truncation.
        write_file(state, "heartbeat", "111 1000.000\n")
        seen = {}
        real_replace = os.replace

        def recording_replace(src, dst):
            with open(src) as f:
                seen["src"] = f.read()
            with open(dst) as f:
                seen["dst_before"] = f.read()
            seen["src_name"] = os.path.basename(src)
            seen["dst_name"] = os.path.basename(dst)
            return real_replace(src, dst)

        os.replace = recording_replace
        try:
            d._write_heartbeat()
        finally:
            os.replace = real_replace
        check(seen["dst_before"] == "111 1000.000\n",
              "destination truncated in place %r" % seen)
        check(seen["src_name"]
              == "heartbeat.tmp%d" % os.getpid(),
              "tmp name %r" % seen)
        check(seen["dst_name"] == "heartbeat",
              "rename dst %r" % seen)
        check(re.fullmatch(r"%d \d+\.\d{3}\n" % os.getpid(),
                           seen["src"]) is not None,
              "tmp content %r" % seen)
        check(os.listdir(state) == ["heartbeat"],
              "tmp left after rename %r" % os.listdir(state))
        # Writer into a missing state dir raises OSError
        # (the thread loop below swallows it).
        d2 = dm_remote.Daemon(
            {"state_dir": os.path.join(state, "gone")})
        try:
            d2._write_heartbeat()
            check(False, "writer into missing dir succeeded")
        except OSError:
            check(True, "writer missing-dir OSError")

    # Cadence: fake clock pins the sleep argument to the
    # shipped HEARTBEAT_EVERY, OSError from a write is
    # swallowed and the loop keeps beating.
    with tempfile.TemporaryDirectory() as state:
        d = dm_remote.Daemon({"state_dir": state})
        writes = []
        sleeps = []

        def flaky_write():
            writes.append(1)
            if len(writes) == 1:
                raise OSError("disk gone")

        class StopLoop(Exception):
            pass

        class FakeTime:
            @staticmethod
            def time():
                return NOW

            @staticmethod
            def sleep(seconds):
                sleeps.append(seconds)
                if len(sleeps) >= 3:
                    raise StopLoop()

        d._write_heartbeat = flaky_write
        real_time = dm_remote.time
        dm_remote.time = FakeTime
        try:
            d._heartbeat()
            check(False, "heartbeat loop returned")
        except StopLoop:
            check(True, "heartbeat loop ran until stopped")
        finally:
            dm_remote.time = real_time
        check(len(writes) == 3,
              "heartbeat writes %d" % len(writes))
        check(sleeps == [SHIPPED["HEARTBEAT_EVERY"]] * 3,
              "heartbeat cadence %r" % sleeps)
        check(dm_remote.time is real_time,
              "fake clock not restored")


def snapshot(state):
    snap = {}
    for name in sorted(os.listdir(state)):
        path = os.path.join(state, name)
        if os.path.isfile(path):
            with open(path, "rb") as f:
                snap[name] = f.read()
        else:
            snap[name] = None
    return snap


def stale_check(tmp, state, *extra):
    cfg = os.path.join(tmp, "driver.json")
    with open(cfg, "w") as f:
        json.dump({
            # /bin/false: any daemon-start attempt would
            # fail loudly instead of being masked.
            "ssh_command": ["/bin/false"],
            "remote_launcher": "true",
            "state_dir": state,
        }, f)
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"),
           "HOME": tmp, "PYTHONDONTWRITEBYTECODE": "1"}
    start = time.monotonic()
    out = subprocess.run(
        [sys.executable, SCRIPT, "--config", cfg,
         "stale-check"] + list(extra),
        capture_output=True, text=True, timeout=10,
        env=env, cwd=tmp)
    elapsed = time.monotonic() - start
    check(elapsed < 5.0,
          "stale-check took %.2fs" % elapsed)
    return out


def cli_leg(tmp, state, label, want_rc, want_stdout,
            want_stderr, *extra):
    before = snapshot(state)
    out = stale_check(tmp, state, *extra)
    check(out.returncode == want_rc,
          "%s rc %r want %r (stderr %r)"
          % (label, out.returncode, want_rc, out.stderr))
    if isinstance(want_stdout, str):
        check(out.stdout == want_stdout,
              "%s stdout %r want %r"
              % (label, out.stdout, want_stdout))
    else:  # (regex, age_low, age_high)
        pattern, low, high = want_stdout
        m = re.fullmatch(pattern, out.stdout)
        check(m is not None,
              "%s stdout %r !~ %r" % (label, out.stdout,
                                      pattern))
        if m is not None:
            age = float(m.group(1))
            check(low <= age <= high,
                  "%s age %r outside [%r, %r]"
                  % (label, age, low, high))
    check(out.stderr == want_stderr,
          "%s stderr %r want %r"
          % (label, out.stderr, want_stderr))
    # No-start proof on every leg: state dir byte-for-
    # byte unchanged, no socket, no ready/heartbeat
    # rewrite.
    check(snapshot(state) == before,
          "%s mutated state dir" % label)
    check(not os.path.exists(
        os.path.join(state, "driver.sock")),
        "%s created driver.sock" % label)
    return out


def test_stale_check_cli():
    with tempfile.TemporaryDirectory() as tmp:
        state = os.path.join(tmp, "state")
        os.mkdir(state)
        cli_leg(tmp, state, "missing", 4, MISSING_LINE, "")
        # Corrupt evidence is missing (rc 4), never stale.
        write_file(state, "heartbeat", "not a heartbeat\n")
        cli_leg(tmp, state, "corrupt", 4, MISSING_LINE, "")
        write_file(state, "heartbeat", "4242 nan\n")
        cli_leg(tmp, state, "nan epoch", 4, MISSING_LINE, "")
        # Ready mismatch is missing, never stale.
        write_file(state, "heartbeat",
                   "4242 %.3f\n" % (time.time() - 3600))
        write_file(state, "ready", "9999")
        cli_leg(tmp, state, "ready mismatch", 4,
                MISSING_LINE, "")
        os.unlink(os.path.join(state, "ready"))
        # Fresh / stale with exact rendering + age window.
        write_file(state, "heartbeat",
                   "4242 %.3f\n" % (time.time() - 10))
        cli_leg(tmp, state, "fresh", 0,
                (r"heartbeat: fresh pid=4242 "
                 r"age=(\d+\.\d)s max-age=180\.0s\n",
                 9.0, 12.0), "")
        write_file(state, "heartbeat",
                   "4242 %.3f\n" % (time.time() - 3600))
        cli_leg(tmp, state, "stale", 3,
                (r"heartbeat: stale pid=4242 "
                 r"age=(\d+\.\d)s max-age=180\.0s\n",
                 3599.0, 3602.0), "")
        # --max-age wiring both directions.
        cli_leg(tmp, state, "wide max-age", 0,
                (r"heartbeat: fresh pid=4242 "
                 r"age=(\d+\.\d)s max-age=7200\.0s\n",
                 3599.0, 3602.0), "", "--max-age", "7200")
        write_file(state, "heartbeat",
                   "4242 %.3f\n" % (time.time() - 10))
        cli_leg(tmp, state, "tight max-age", 3,
                (r"heartbeat: stale pid=4242 "
                 r"age=(\d+\.\d)s max-age=5\.0s\n",
                 9.0, 12.0), "", "--max-age", "5")
        # Invalid --max-age: DriverError exit 2, exact
        # stderr, empty stdout -- even with no heartbeat
        # (bound validated before the missing verdict).
        for bad, rendered in (("nan", "nan"), ("inf", "inf"),
                              ("-1", "-1.0")):
            cli_leg(
                tmp, state, "max-age %s" % bad, 2, "",
                "dm_remote: max heartbeat age must be "
                "finite and >= 0, got %s\n" % rendered,
                "--max-age", bad)
        os.unlink(os.path.join(state, "heartbeat"))
        cli_leg(tmp, state, "missing + nan max-age", 2, "",
                "dm_remote: max heartbeat age must be "
                "finite and >= 0, got nan\n",
                "--max-age", "nan")
        # Non-numeric --max-age is an argparse refusal.
        before = snapshot(state)
        out = stale_check(tmp, state, "--max-age", "abc")
        check(out.returncode == 2,
              "abc max-age rc %r" % out.returncode)
        check(out.stdout == "",
              "abc max-age stdout %r" % out.stdout)
        check("invalid float value" in out.stderr
              and "abc" in out.stderr,
              "abc max-age stderr %r" % out.stderr)
        check(snapshot(state) == before,
              "abc max-age mutated state dir")


def main():
    try:
        test_load_harness()
        test_classify_matrix()
        test_max_age_surface()
        test_read_heartbeat_matrix()
        test_writer_and_cadence()
        test_stale_check_cli()
    finally:
        for name, value in SHIPPED.items():
            setattr(dm_remote, name, value)
    for name, value in SHIPPED.items():
        check(getattr(dm_remote, name) == value,
              "%s not restored at end" % name)
    print("dm_remote staleness OK (%d checks)" % CHECKS[0])


if __name__ == "__main__":
    main()
