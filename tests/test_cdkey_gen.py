#!/usr/bin/env python3
"""cdkey_gen regression tests (#267): clean CLI errors,
count/part/encode validation, validate() on non-str input,
and public-id refusing checksum-invalid keys. Dash-skipping
and charset-free validation semantics (CDUtil, per CDKEY.md)
are pinned as intentional.

Run: python3 tests/test_cdkey_gen.py
"""
import contextlib
import io
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

import cdkey_gen  # noqa: E402
from cdkey_gen import (  # noqa: E402
    ALPHABET, _ORDER, checksum_part, crc32_raw, encode_base,
    generate, main, public_id, scramble, unscramble, validate)

A = "UANPXTFW"
B = "CQ9DVLE3GYJHK74R6MUA"
C = checksum_part(A, B)
KEY = scramble(A, B, C)
WRONG_C = "UUUUUUU" if C != "UUUUUUU" else "AAAAAAA"
BAD_CHECKSUM_KEY = scramble(A, B, WRONG_C)


def expect_value_error(fn, *args):
    try:
        fn(*args)
    except ValueError:
        return
    raise AssertionError(
        "%s%r did not raise ValueError" % (fn.__name__, args))


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def test_happy_path_round_trip():
    assert validate(KEY)
    assert unscramble(KEY) == (A, B, C)
    assert public_id(KEY) == A
    rng = random.Random(7)
    for _ in range(50):
        key = generate(rng)
        assert validate(key)
        assert scramble(*unscramble(key)) == key


def test_dash_skipping_and_charset_free_validation_kept():
    payload = KEY.replace("-", "")
    assert validate("------" + payload)
    # A/B chars outside the alphabet still validate when the
    # checksum matches (CDUtil imposes no charset constraint);
    # build the stored form directly since scramble() is the
    # strict constructor.
    a, b = "UANPXTF!", "CQ9DVLE3GYJHK74R6MU "
    c = checksum_part(a, b)
    parts = {"A": a, "B": b, "C": c}
    raw = "".join(parts[name][idx] for name, idx in _ORDER)
    dashed = "-".join(raw[i:i + 5] for i in range(0, 35, 5))
    assert validate(dashed)


def test_cli_malformed_key_clean_error():
    for cmd in ("public-id", "unscramble"):
        for bad in ("short", KEY + "U", "U" * 41, "-" * 41):
            rc, out, err = run_cli([cmd, "--", bad])
            assert rc != 0, (cmd, bad, rc, out)
            assert "Traceback" not in err
            assert err.strip(), (cmd, bad)
            assert out.strip() == "", (cmd, bad, out)


def test_cli_generate_count_bounds():
    for count in ("0", "-5", "10001"):
        rc, out, err = run_cli(
            ["generate", "--count", count, "--seed", "1"])
        assert rc != 0, (count, rc)
        assert out == "", (count, out[:80])
        assert "count" in err.lower(), (count, err)
    rc, out, err = run_cli(
        ["generate", "--count", "2", "--seed", "1"])
    assert rc == 0 and err == ""
    keys = out.splitlines()
    assert len(keys) == 2 and all(validate(k) for k in keys)


def test_scramble_refuses_non_alphabet_parts():
    expect_value_error(scramble, "--------", B, C)
    expect_value_error(scramble, A, B[:19] + " ", C)
    expect_value_error(scramble, A.lower(), B, C)
    expect_value_error(scramble, "UANPXTFé", B, C)
    expect_value_error(scramble, A, B, "UUUUUU-")
    expect_value_error(scramble, A.encode(), B, C)
    expect_value_error(scramble, None, B, C)
    expect_value_error(scramble, A[:-1], B, C)


def test_checksum_part_validates_parts():
    assert checksum_part(A, B) == C
    expect_value_error(checksum_part, A[:-1], B)
    expect_value_error(checksum_part, A, B + "U")
    expect_value_error(checksum_part, "UANPXTFé", B)
    expect_value_error(checksum_part, A.encode(), B)
    expect_value_error(checksum_part, None, B)


def test_encode_base_range():
    assert encode_base(0) == ALPHABET[0] * 7
    assert encode_base(26 ** 7 - 1) == ALPHABET[-1] * 7
    assert encode_base(25, 1) == ALPHABET[25]
    expect_value_error(encode_base, 26 ** 7)
    expect_value_error(encode_base, -1)
    expect_value_error(encode_base, 0, 0)
    expect_value_error(encode_base, 0, -3)
    for bad in ("5", 1.5, None, True):
        try:
            encode_base(bad)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError("encode_base(%r) accepted" % (bad,))


def test_validate_and_unscramble_non_str():
    for bad in (KEY.encode(), None, 41, [KEY]):
        assert validate(bad) is False, bad
        expect_value_error(unscramble, bad)


def test_public_id_cli_refuses_bad_checksum():
    assert not validate(BAD_CHECKSUM_KEY)
    rc, out, err = run_cli(["public-id", BAD_CHECKSUM_KEY])
    assert rc != 0, (rc, out)
    assert A not in out
    assert err.strip()
    rc, out, err = run_cli(["public-id", KEY])
    assert rc == 0 and out.strip() == A and err == ""
    # unscramble stays a diagnostic: parts of a checksum-invalid
    # but structurally sound key still print.
    rc, out, err = run_cli(["unscramble", BAD_CHECKSUM_KEY])
    assert rc == 0 and WRONG_C in out


def test_validate_cli():
    rc, out, _err = run_cli(["validate", KEY])
    assert rc == 0 and out.strip() == "valid"
    rc, out, _err = run_cli(["validate", BAD_CHECKSUM_KEY])
    assert rc == 1 and out.strip() == "invalid"


def dashed_from_parts(a, b, c):
    parts = {"A": a, "B": b, "C": c}
    raw = "".join(parts[name][idx] for name, idx in _ORDER)
    return "-".join(raw[i:i + 5] for i in range(0, 35, 5))


def test_unscramble_raw_length_and_ascii_before_folding():
    # Lowercase ASCII stays accepted (pinned policy).
    assert validate(KEY.lower())
    assert unscramble(KEY.lower()) == (A, B, C)
    # 40 raw chars whose upper() expands to 41 must refuse.
    expanding = KEY[:-2] + "ß"
    assert len(expanding) == 40 and len(expanding.upper()) == 41
    expect_value_error(unscramble, expanding)
    assert validate(expanding) is False
    # A genuine 41-char string with a non-ASCII char refuses
    # for content, and a ligature expander likewise.
    expect_value_error(unscramble, KEY[:-1] + "ß")
    expect_value_error(unscramble, KEY[:-2] + "ﬀ")
    assert validate(KEY[:-1] + "é") is False


def test_self_test_checks_run_under_dash_O():
    script = (
        "import sys; sys.path.insert(0, %r);"
        "import cdkey_gen;"
        "cdkey_gen.generate = lambda rng: " + repr(BAD_CHECKSUM_KEY) + ";"
        "print(cdkey_gen._self_test())"
    ) % (os.path.join(HERE, "..", "tools"),)
    proc = subprocess.run(
        [sys.executable, "-O", "-c", script],
        capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip().splitlines()[-1] != "0", proc.stdout
    assert "PASS" not in proc.stdout, proc.stdout


def test_cli_refuses_control_chars_at_print_boundary():
    for a, b in (("UANPXT\nW", B), (A, "CQ9DVLE3GY\nHK74R6MUA"),
                 ("UANPXT\rW", B), (A, B[:19] + "\x7f")):
        key = dashed_from_parts(a, b, checksum_part(a, b))
        assert validate(key), (a, b)  # validation stays charset-free
        # unscramble prints every part, so any control char in
        # A or B refuses the whole print.
        rc, out, err = run_cli(["unscramble", key])
        assert rc != 0, (a, b, rc, out)
        assert out == "", out
        assert "control" in err.lower(), err
        # public-id prints only A: a control char in A refuses;
        # one in B cannot forge its single output line.
        rc, out, err = run_cli(["public-id", key])
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in a):
            assert rc != 0 and out == "", (a, rc, out)
            assert "control" in err.lower(), err
        else:
            assert rc == 0 and out == a + "\n", (a, rc, out)


def test_crc32_raw_bytes_like_only():
    assert crc32_raw(b"abc") == crc32_raw(bytearray(b"abc"))
    assert crc32_raw(b"abc") == crc32_raw(memoryview(b"abc"))
    assert crc32_raw(b"") == 0
    for bad in ("abc", [256], [0], [-1], [255], 123, None, 1.5):
        try:
            crc32_raw(bad)
        except TypeError:
            pass
        else:
            raise AssertionError("crc32_raw(%r) accepted" % (bad,))


def test_encode_base_length_capped():
    expect_value_error(encode_base, 0, 10 ** 9)
    expect_value_error(encode_base, 0, 65)
    assert len(encode_base(0, 64)) == 64


def test_generate_validates_rng():
    for bad_rng in (None, object(), 42):
        try:
            generate(bad_rng)
        except TypeError as exc:
            assert "rng" in str(exc), exc
        else:
            raise AssertionError("generate(%r) accepted" % (bad_rng,))

    class BadChoice:
        def __init__(self, value):
            self.value = value

        def choice(self, seq):
            return self.value

    for value in ("UU", "", "!", 5, None):
        try:
            generate(BadChoice(value))
        except ValueError as exc:
            assert "rng" in str(exc), exc
        else:
            raise AssertionError(
                "generate with choice %r accepted" % (value,))


def test_generate_batch_dedupes_keys_and_public_ids():
    generate_batch = getattr(cdkey_gen, "generate_batch", None)
    assert generate_batch is not None, "generate_batch missing"
    rng = random.Random(11)
    keys = generate_batch(rng, 25)
    assert len(keys) == 25
    assert len(set(keys)) == 25
    assert len({public_id(k) for k in keys}) == 25
    assert all(validate(k) for k in keys)

    class Repeating:
        def choice(self, seq):
            return seq[0]

    try:
        generate_batch(Repeating(), 3)
    except ValueError as exc:
        assert "duplicate" in str(exc).lower(), exc
    else:
        raise AssertionError("repeating rng batch accepted")

    # A duplicate draw followed by distinct draws is retried,
    # not emitted twice. Cycle through per-key choice streams:
    # key1 all index0, key2 all index0 (dup), key3 all index1.
    class Scripted:
        def __init__(self):
            self.calls = 0

        def choice(self, seq):
            block = self.calls // 28
            self.calls += 1
            return seq[0] if block < 2 else seq[1]

    keys = generate_batch(Scripted(), 2)
    assert len(set(keys)) == 2
    assert len({public_id(k) for k in keys}) == 2
    for bad_count in (0, -1, 10001, True, "3"):
        try:
            generate_batch(random.Random(1), bad_count)
        except (TypeError, ValueError):
            pass
        else:
            raise AssertionError(
                "generate_batch count %r accepted" % (bad_count,))


def test_order_is_frozen_tuple():
    assert isinstance(_ORDER, tuple), type(_ORDER)
    assert len(_ORDER) == 35
    try:
        _ORDER.append(("A", 0))
    except AttributeError:
        pass
    else:
        raise AssertionError("_ORDER is appendable")
    try:
        _ORDER[0] = ("A", 0)
    except TypeError:
        pass
    else:
        raise AssertionError("_ORDER item assignment accepted")


def test_cli_hygiene_abbrev_argv_broken_pipe():
    for argv in (["generate", "--cou", "2"],
                 ["generate", "--see", "1"]):
        try:
            rc, out, _err = run_cli(argv)
        except SystemExit as exc:
            assert exc.code != 0, argv
        else:
            raise AssertionError(
                "abbreviated %r accepted rc=%r out=%r"
                % (argv, rc, out[:80]))
    for bad_argv in ("generate", b"generate", 42, ["validate", 42]):
        rc, out, err = run_cli(bad_argv)
        assert rc != 0, (bad_argv, rc, out)
        assert out == "", (bad_argv, out)
        assert "argv" in err.lower(), (bad_argv, err)

    class BrokenPipe(io.StringIO):
        def write(self, text):
            raise BrokenPipeError("closed")

    err = io.StringIO()
    with contextlib.redirect_stdout(BrokenPipe()), \
            contextlib.redirect_stderr(err):
        rc = main(["generate", "--count", "5", "--seed", "1"])
    assert rc == 0, (rc, err.getvalue())
    assert "Traceback" not in err.getvalue()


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
