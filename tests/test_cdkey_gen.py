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
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "tools"))

from cdkey_gen import (  # noqa: E402
    ALPHABET, _ORDER, checksum_part, encode_base, generate,
    main, public_id, scramble, unscramble, validate)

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
