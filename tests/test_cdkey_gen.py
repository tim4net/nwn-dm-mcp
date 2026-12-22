#!/usr/bin/env python3
"""cdkey_gen regression tests (#267, hardened per #489 audit).

Every verdict goes through the explicit check() counter below
so the result survives python3 -O (bare assert statements
would be stripped and the runner would still print PASS).
Golden vectors are independent literals, never derived by
calling the code under test, so a wrong alphabet order, CRC
table, or scramble permutation cannot round-trip to green.
Dash-skipping and charset-free validation semantics (CDUtil,
per CDKEY.md) are pinned as intentional.

Run: python3 tests/test_cdkey_gen.py
     python3 -O tests/test_cdkey_gen.py   (same check count)
"""
import array
import ast
import contextlib
import io
import os
import random
import subprocess
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
TOOLS = os.path.realpath(os.path.join(HERE, "..", "tools"))
sys.path.insert(0, TOOLS)

import cdkey_gen  # noqa: E402
from cdkey_gen import (  # noqa: E402
    ALPHABET, _ORDER, checksum_part, crc32_raw, encode_base,
    generate, generate_batch, main, public_id, scramble,
    unscramble, validate)

# ------------------------------------------------------------ verdict
CHECKS = [0]
FAILURES = []


def check(condition, label):
    CHECKS[0] += 1
    if not condition:
        FAILURES.append(label)
        print("FAIL check:", label)
    return bool(condition)


def expect_raises(exc_type, fn, args, label, msg_part=None):
    try:
        fn(*args)
    except exc_type as exc:
        check(True, label)
        if msg_part is not None:
            check(msg_part in str(exc),
                  label + " message %r lacks %r" % (str(exc), msg_part))
        return exc
    except Exception as exc:  # noqa: BLE001 - wrong type is a fail
        check(False, label + " raised %s not %s"
              % (type(exc).__name__, exc_type.__name__))
        return None
    check(False, label + " did not raise " + exc_type.__name__)
    return None


def expect_value_error(fn, *args):
    return expect_raises(ValueError, fn, args,
                         "%s%r ValueError" % (fn.__name__, args))


# ------------------------------------------------------------ goldens
# Independent literals for the fixed parts. A/B are the
# known-structure vector from the source self-test; C, KEY,
# the CRC answers and the seeded keys were recorded once and
# are pinned here so the code under test cannot redefine
# its own expected output.
A = "UANPXTFW"
B = "CQ9DVLE3GYJHK74R6MUA"
C = "9RPL7Y3"
KEY = "CUQA9-NDPVX-LTEF3-WGYJH-K97R4-PRL67-MYU3A"
PAYLOAD = "CUQA9NDPVXLTEF3WGYJHK97R4PRL67MYU3A"
WRONG_C = "UUUUUUU"
BAD_CHECKSUM_KEY = "CUQA9-NDPVX-LTEF3-WGYJH-KU7U4-URU6U-MUUUA"
GOLDEN_ALPHABET = "UANPXTFWCQ9DVLE3GYJHK74R6M"
GOLDEN_ORDER = (
    ("B", 0), ("A", 0), ("B", 1), ("A", 1), ("B", 2), ("A", 2),
    ("B", 3), ("A", 3), ("B", 4), ("A", 4), ("B", 5), ("A", 5),
    ("B", 6), ("A", 6), ("B", 7), ("A", 7), ("B", 8), ("B", 9),
    ("B", 10), ("B", 11), ("B", 12), ("C", 0), ("B", 13),
    ("C", 1), ("B", 14), ("C", 2), ("B", 15), ("C", 3),
    ("B", 16), ("C", 4), ("B", 17), ("C", 5), ("B", 18),
    ("C", 6), ("B", 19))
SEEDED_SEED1 = [
    "6XEJ3-MK6VN-MCFPP-33UVL-HN6F6-9UK4A-ENCXR",
    "KMYWU-JVP79-FULUR-UUGW6-EC3CY-MWWDK-WK7VW"]
SEEDED_SEED42 = [
    "RKPP7-URRYC-NWJWL-XAUNF-WDGWH-DUAYU-FD4VK",
    "U46YM-LTW4E-LJ9CC-MXF69-PANQV-GPDDF-DXHXC"]


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, out.getvalue(), err.getvalue()


def run_subprocess(argv):
    proc = subprocess.run(
        [sys.executable, os.path.join(TOOLS, "cdkey_gen.py")] + argv,
        capture_output=True, text=True, timeout=120)
    return proc.returncode, proc.stdout, proc.stderr


def dashed_from_parts(a, b, c):
    parts = {"A": a, "B": b, "C": c}
    raw = "".join(parts[name][idx] for name, idx in GOLDEN_ORDER)
    return "-".join(raw[i:i + 5] for i in range(0, 35, 5))


# ------------------------------------------------------------ tests

def test_module_identity_and_no_bare_asserts():
    check(os.path.realpath(cdkey_gen.__file__)
          == os.path.join(TOOLS, "cdkey_gen.py"),
          "module identity realpath %r" % (cdkey_gen.__file__,))
    with open(os.path.realpath(__file__), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    asserts = [n for n in ast.walk(tree)
               if isinstance(n, ast.Assert)]
    check(asserts == [],
          "zero bare assert statements, found %d" % len(asserts))


def test_golden_vectors():
    check(ALPHABET == GOLDEN_ALPHABET, "alphabet golden")
    check(len(ALPHABET) == 26 and len(set(ALPHABET)) == 26,
          "alphabet 26 unique")
    check(_ORDER == GOLDEN_ORDER, "exact 35-entry _ORDER golden")
    check(checksum_part(A, B) == C, "golden C for fixed A/B")
    check(scramble(A, B, C) == KEY, "golden stored KEY")
    check(KEY.replace("-", "") == PAYLOAD, "golden payload")
    check(len(KEY) == 41 and KEY.count("-") == 6, "stored shape")
    check(validate(KEY) is True, "golden KEY validates")
    check(unscramble(KEY) == (A, B, C), "golden unscramble")
    check(public_id(KEY) == A, "golden public id")
    # Public-id payload relation: every 2nd char of first 16.
    check(PAYLOAD[1:16:2] == A, "public-id relation golden")
    check(scramble(A, B, WRONG_C) == BAD_CHECKSUM_KEY,
          "golden bad-checksum key")
    check(validate(BAD_CHECKSUM_KEY) is False,
          "bad-checksum key invalid")
    # Constants pinned numerically.
    check(cdkey_gen.BASE == 26, "BASE 26")
    check(cdkey_gen.PART_A_LEN == 8, "PART_A_LEN 8")
    check(cdkey_gen.PART_B_LEN == 20, "PART_B_LEN 20")
    check(cdkey_gen.PART_C_LEN == 7, "PART_C_LEN 7")
    check(cdkey_gen.PAYLOAD_LEN == 35, "PAYLOAD_LEN 35")
    check(cdkey_gen.STORED_LEN == 41, "STORED_LEN 41")
    check(cdkey_gen.MAX_GENERATE_COUNT == 10000, "MAX count")
    check(cdkey_gen.MAX_ENCODE_LENGTH == 64, "MAX encode length")


def test_happy_path_round_trip():
    rng = random.Random(7)
    for i in range(50):
        key = generate(rng)
        check(validate(key) is True, "generated %d validates" % i)
        check(scramble(*unscramble(key)) == key,
              "generated %d round-trips" % i)
        payload = key.replace("-", "")
        check(public_id(key) == payload[1:16:2],
              "generated %d public-id relation" % i)
        check(len(key) == 41 and key.count("-") == 6,
              "generated %d stored shape" % i)


def test_dash_skipping_and_charset_free_validation_kept():
    check(validate("------" + PAYLOAD) is True, "dashes skipped")
    check(unscramble("------" + PAYLOAD) == (A, B, C),
          "dash-skipped unscramble")
    # A/B chars outside the alphabet still validate when the
    # checksum matches (CDUtil imposes no charset constraint);
    # build the stored form from the GOLDEN order so this leg
    # cannot mask a permutation error in the module order.
    a, b = "UANPXTF!", "CQ9DVLE3GYJHK74R6MU "
    dashed = dashed_from_parts(a, b, checksum_part(a, b))
    check(validate(dashed) is True, "charset-free validation")
    check(unscramble(dashed)[:2] == (a, b), "charset-free parts")


def test_cli_malformed_key_clean_error():
    for cmd in ("public-id", "unscramble"):
        for bad in ("short", KEY + "U", "U" * 41, "-" * 41,
                    KEY[:-1] + "é", "U" * 40 + "\n"):
            rc, out, err = run_cli([cmd, "--", bad])
            check(rc == 1, "%s malformed rc %r" % (cmd, bad))
            check("Traceback" not in err, "%s no traceback" % cmd)
            check(err.strip() != "", "%s stderr present" % cmd)
            check(out == "", "%s stdout empty" % cmd)


def test_cli_generate_count_bounds_and_shape():
    for count in ("0", "-5", "10001"):
        rc, out, err = run_cli(
            ["generate", "--count", count, "--seed", "1"])
        check(rc == 2, "count %s rc2" % count)
        check(out == "", "count %s stdout empty" % count)
        check("count" in err.lower(), "count %s stderr" % count)
    rc, out, err = run_cli(["generate", "--count", "1",
                            "--seed", "1"])
    check(rc == 0 and err == "", "count 1 rc0 clean stderr")
    check(out == SEEDED_SEED1[0] + "\n", "count 1 exact seeded key")
    rc, out, err = run_cli(["generate", "--count", "2",
                            "--seed", "1"])
    check(rc == 0 and err == "", "count 2 rc0")
    check(out == "\n".join(SEEDED_SEED1) + "\n",
          "count 2 exact seeded keys, one per line, trailing NL")
    for key in out.splitlines():
        check(len(key) == 41 and key.count("-") == 6,
              "generated line shape %r" % key)
    rc, out, err = run_cli(["generate", "--count", "10000",
                            "--seed", "1"])
    lines = out.splitlines()
    check(rc == 0 and err == "", "count 10000 rc0")
    check(len(lines) == 10000, "count 10000 line count")
    check(lines[:2] == SEEDED_SEED1, "count 10000 seeded head")
    check(len(set(lines)) == 10000, "count 10000 unique keys")
    check(len({public_id(k) for k in lines}) == 10000,
          "count 10000 unique public ids")
    check(all(validate(k) for k in lines),
          "count 10000 all validate")


def test_cli_seed_matrix():
    for seed, golden in (("1", SEEDED_SEED1), ("42", SEEDED_SEED42),
                         ("-1", SEEDED_SEED1)):
        rc, out, err = run_cli(["generate", "--count", "2",
                                "--seed", seed])
        check(rc == 0 and err == "", "seed %s rc0" % seed)
        check(out.splitlines() == golden,
              "seed %s exact keys" % seed)
        rc2, out2, _ = run_cli(["generate", "--count", "2",
                                "--seed", seed])
        check(out2 == out, "seed %s deterministic" % seed)
    rc, out, err = run_cli(
        ["generate", "--count", "2", "--seed",
         "100000000000000000000"])
    check(rc == 0, "huge seed rc0")
    check(out.splitlines() == [
        "6U4EN-YMK6J-RLM4F-6ACPM-LTXWH-CEFK7-VJTVM",
        "7P4AG-RW4UK-MVLVC-9XT34-MQGTY-99M3L-6PLTH"],
        "huge seed exact keys")


def test_scramble_refusal_matrix_symmetric():
    good = {"A": A, "B": B, "C": C}
    bad_parts = {
        "A": ["--------", A.lower(), "UANPXTFé", A.encode(),
              None, A[:-1], A + "U", "", 12345678, True,
              ["U"] * 8],
        "B": [B[:19] + " ", B.lower(), B[:19] + "é", B.encode(),
              None, B[:-1], B + "U", "", 42, False, (B,)],
        "C": ["UUUUUU-", C.lower(), C[:6] + "é", C.encode(),
              None, C[:-1], C + "U", "", 7, True, {"c": C}],
    }
    for name in ("A", "B", "C"):
        for bad in bad_parts[name]:
            parts = dict(good)
            parts[name] = bad
            expect_raises(
                ValueError, scramble,
                (parts["A"], parts["B"], parts["C"]),
                "scramble bad %s %r" % (name, bad),
                msg_part="part " + name)


def test_checksum_part_refusal_matrix():
    check(checksum_part(A, B) == C, "checksum golden again")
    cases = [
        (A[:-1], B), (A + "U", B), ("", B), (A.encode(), B),
        (None, B), (12345678, B), ("UANPXTFé", B),
        (A, B[:-1]), (A, B + "U"), (A, ""), (A, B.encode()),
        (A, None), (A, 42), (A, B[:19] + "é"),
        # swapped-length shapes: 20-char A, 8-char B
        (B, A), (B, B), (A, A),
    ]
    for a, b in cases:
        expect_value_error(checksum_part, a, b)
    # Charset-free: punctuation/space/control ASCII accepted.
    check(isinstance(checksum_part("UANPXTF!", B), str),
          "checksum charset-free A")
    check(len(checksum_part(A, B[:19] + "\n")) == 7,
          "checksum control-char B length")


def test_encode_base_goldens_and_boundaries():
    goldens = [
        (0, 7, "UUUUUUU"), (1, 7, "UUUUUUA"), (25, 7, "UUUUUUM"),
        (26, 7, "UUUUUAU"), (26 ** 7 - 1, 7, "MMMMMMM"),
        (5, 1, "T"), (25, 1, "M"), (0, 1, "U"),
        (12345, 4, "UJF7"), (26 ** 4 - 1, 4, "MMMM"),
        (26 ** 2 - 1, 2, "MM"), (26 ** 13 - 1, 13, "M" * 13),
        (0, 64, "U" * 64), (26 ** 64 - 1, 64, "M" * 64),
        (1, 64, "U" * 63 + "A"),
    ]
    for value, length, want in goldens:
        check(encode_base(value, length) == want,
              "encode_base(%d,%d) golden" % (value, length))
    check(encode_base(0) == "UUUUUUU", "encode_base default length")
    for args in [(26 ** 7,), (-1,), (0, 0), (0, -3), (0, 65),
                 (0, 10 ** 9), (26 ** 64, 64), (-1, 64)]:
        expect_value_error(encode_base, *args)
    for bad in ("5", 1.5, None, True, False, [5], (5,)):
        expect_raises(TypeError, encode_base, (bad,),
                      "encode_base value %r TypeError" % (bad,),
                      msg_part="value must be an int")
    for bad_len in (True, False, 7.0, "7", None, [7]):
        expect_raises(TypeError, encode_base, (0, bad_len),
                      "encode_base length %r TypeError" % (bad_len,),
                      msg_part="length must be an int")


def test_crc32_raw_known_answers_and_types():
    # Known answers for reflected poly 0xEDB88320, init 0,
    # no final XOR (differs from binascii.crc32 init/xor).
    check(crc32_raw(b"") == 0x00000000, "crc empty golden")
    check(crc32_raw(b"\x01") == 0x77073096, "crc 0x01 golden")
    check(crc32_raw(b"\xff") == 0x2D02EF8D, "crc 0xff golden")
    check(crc32_raw(b"abc") == 0xCA6598D0, "crc abc golden")
    check(crc32_raw(b"123456789") == 0x2DFD2D88,
          "crc check-string golden")
    check(crc32_raw(bytes(range(256))) == 0x2493092B,
          "crc all-256-bytes golden")
    check(crc32_raw((A + B).encode("ascii")) == 0xC8833AD5,
          "crc A||B golden")
    check(crc32_raw(b"abc") == crc32_raw(bytearray(b"abc")),
          "crc bytearray equal")
    check(crc32_raw(b"abc") == crc32_raw(memoryview(b"abc")),
          "crc memoryview equal")
    check(crc32_raw(memoryview(bytearray(b"aXbXc"))[::2])
          == 0xCA6598D0, "crc strided memoryview")
    expect_raises(
        TypeError, crc32_raw,
        (memoryview(array.array("H", [1, 2])),),
        "crc memoryview itemsize 2 refused",
        msg_part="bytes-like")
    expect_raises(
        TypeError, crc32_raw,
        (memoryview(array.array("I", [1])),),
        "crc memoryview itemsize 4 refused",
        msg_part="bytes-like")
    for bad in ("abc", [256], [0], [-1], [255], 123, None, 1.5,
                True, {"a": 1}):
        expect_raises(TypeError, crc32_raw, (bad,),
                      "crc32_raw %r TypeError" % (bad,),
                      msg_part="bytes-like")


def test_validate_unscramble_public_id_non_str():
    class KeyStr(str):
        pass
    for bad in (KEY.encode(), None, 41, [KEY], True, (KEY,),
                {"k": KEY}, 41.0):
        check(validate(bad) is False, "validate non-str %r" % (bad,))
        expect_value_error(unscramble, bad)
        expect_value_error(public_id, bad)
    # str subclass is a str: accepted, pinned.
    check(validate(KeyStr(KEY)) is True, "validate str subclass")
    check(unscramble(KeyStr(KEY)) == (A, B, C),
          "unscramble str subclass")
    check(public_id(KeyStr(KEY)) == A, "public_id str subclass")
    # public_id direct API: pure extraction, bad checksum
    # still extracts (CLI is the refusing layer, pinned below).
    check(public_id(BAD_CHECKSUM_KEY) == A,
          "public_id bad-checksum extracts A")
    for bad in ("short", KEY + "U", "U" * 41, "-" * 41,
                KEY[:-1] + "é"):
        expect_value_error(public_id, bad)
        check(validate(bad) is False, "validate malformed %r" % bad)


def test_public_id_cli_and_unscramble_exact_output():
    rc, out, err = run_cli(["public-id", BAD_CHECKSUM_KEY])
    check(rc == 1, "public-id bad checksum rc1")
    check(out == "", "public-id bad checksum stdout empty")
    check("does not validate" in err, "public-id refusal message")
    rc, out, err = run_cli(["public-id", KEY])
    check(rc == 0 and out == A + "\n" and err == "",
          "public-id exact output")
    rc, out, err = run_cli(["unscramble", KEY])
    check(rc == 0 and err == "", "unscramble rc0 clean stderr")
    check(out == "A (public id): %s\nB (payload):   %s\n"
          "C (checksum):  %s\n" % (A, B, C),
          "unscramble exact three-line output")
    rc, out, err = run_cli(["unscramble", BAD_CHECKSUM_KEY])
    check(rc == 0, "unscramble diagnostic rc0 on bad checksum")
    check(out == "A (public id): %s\nB (payload):   %s\n"
          "C (checksum):  %s\n" % (A, B, WRONG_C),
          "unscramble bad-checksum exact output")


def test_validate_cli_matrix():
    cases = [
        (KEY, 0, "valid\n"), (BAD_CHECKSUM_KEY, 1, "invalid\n"),
        ("short", 1, "invalid\n"), ("U" * 41, 1, "invalid\n"),
        ("-" * 41, 1, "invalid\n"), (KEY[:-1] + "é", 1, "invalid\n"),
        (KEY[:20] + "\n" + KEY[21:], 1, "invalid\n"),
        ("", 1, "invalid\n"), (KEY.lower(), 0, "valid\n"),
    ]
    for key, want_rc, want_out in cases:
        rc, out, err = run_cli(["validate", "--", key])
        check(rc == want_rc, "validate CLI rc %r" % key)
        check(out == want_out, "validate CLI out %r" % key)
        check(err == "", "validate CLI stderr empty %r" % key)


def test_unscramble_raw_length_and_ascii_before_folding():
    check(validate(KEY.lower()) is True, "lowercase validates")
    check(unscramble(KEY.lower()) == (A, B, C),
          "lowercase unscramble folds")
    expanding = KEY[:-2] + "ß"
    check(len(expanding) == 40 and len(expanding.upper()) == 41,
          "expanding fixture shape")
    expect_value_error(unscramble, expanding)
    check(validate(expanding) is False, "expanding invalid")
    expect_value_error(unscramble, KEY[:-1] + "ß")
    expect_value_error(unscramble, KEY[:-2] + "ﬀ")
    check(validate(KEY[:-1] + "é") is False, "non-ascii invalid")


def test_self_test_under_dash_O_exact_failure():
    script = (
        "import sys; sys.path.insert(0, %r);"
        "import cdkey_gen;"
        "cdkey_gen.generate = lambda rng: %r;"
        "print(cdkey_gen._self_test())"
    ) % (TOOLS, BAD_CHECKSUM_KEY)
    for opt in ([], ["-O"]):
        proc = subprocess.run(
            [sys.executable] + opt + ["-c", script],
            capture_output=True, text=True, timeout=60)
        check(proc.returncode == 0, "self-test leg rc %r" % opt)
        check(proc.stdout == "1\n",
              "self-test leg exact stdout %r" % opt)
        check(proc.stderr == "self-test: FAIL (500 checks failed; "
              "first: validate: %r)\n" % BAD_CHECKSUM_KEY,
              "self-test leg exact stderr %r: %r"
              % (opt, proc.stderr))
    rc, out, err = run_cli(["self-test"])
    check(rc == 0 and err == "", "self-test CLI rc0")
    check(out == "self-test: PASS (500 generated keys round-trip "
          "and validate; mutations rejected; public-id relation "
          "holds)\n", "self-test CLI exact output")


def test_control_chars_at_print_boundary_all_parts():
    fixtures = [
        ("UANPXT\nW", B, C), ("UANPXT\tW", B, C),
        ("UANPXT\x1bW", B, C), ("UANPXT\rW", B, C),
        (A, "CQ9DVLE3GY\nHK74R6MUA", C), (A, B[:19] + "\x7f", C),
        (A, B[:10] + "\t" + B[11:], C),
        (A, B, "UU\nUUUU"), (A, B, "UU\tUUUU"),
        (A, B, "UU\x1bUUUU"), (A, B, "UUUUUU\x7f"),
    ]
    for a, b, c in fixtures:
        # C fixtures need not validate: unscramble is the
        # diagnostic print boundary for every part.
        key = dashed_from_parts(a, b, c)
        rc, out, err = run_cli(["unscramble", key])
        check(rc == 1, "control unscramble rc %r %r %r" % (a, b, c))
        check(out == "", "control unscramble stdout empty")
        check("control" in err.lower(),
              "control unscramble message")
        bad_name = ("A" if any(ord(ch) < 32 or ord(ch) == 127
                               for ch in a)
                    else "B" if any(ord(ch) < 32 or ord(ch) == 127
                                    for ch in b) else "C")
        check("part %s " % bad_name in err,
              "control names part %s: %r" % (bad_name, err))
    # public-id prints only A: control in B (valid checksum)
    # cannot forge its line; control in A refuses.
    key_b = dashed_from_parts(A, B[:19] + "\n",
                              checksum_part(A, B[:19] + "\n"))
    check(validate(key_b) is True, "control-B key validates")
    rc, out, err = run_cli(["public-id", key_b])
    check(rc == 0 and out == A + "\n" and err == "",
          "public-id control-B allowed")
    a_bad = "UANPXT\nW"
    key_a = dashed_from_parts(a_bad, B, checksum_part(a_bad, B))
    check(validate(key_a) is True, "control-A key validates")
    rc, out, err = run_cli(["public-id", key_a])
    check(rc == 1 and out == "" and "control" in err.lower(),
          "public-id control-A refused")


def test_generate_validates_rng_and_draws():
    for bad_rng in (None, object(), 42, "rng"):
        expect_raises(TypeError, generate, (bad_rng,),
                      "generate rng %r" % (bad_rng,),
                      msg_part="rng")

    class BadChoice:
        def __init__(self, value):
            self.value = value

        def choice(self, seq):
            return self.value

    for value in ("UU", "", "!", 5, None, b"U", True):
        expect_raises(ValueError, generate, (BadChoice(value),),
                      "generate choice %r" % (value,),
                      msg_part="rng choice")

    # Bad choice mid-B (after a clean A) and at the last draw.
    class BadAt:
        def __init__(self, pos):
            self.pos = pos
            self.calls = 0

        def choice(self, seq):
            self.calls += 1
            return "!" if self.calls == self.pos else seq[0]

    for pos in (1, 8, 9, 20, 28):
        rng = BadAt(pos)
        expect_raises(ValueError, generate, (rng,),
                      "generate bad choice at draw %d" % pos,
                      msg_part="rng choice")
        check(rng.calls == pos,
              "bad choice stops at draw %d" % pos)

    # Draw contract: exactly 28 choices, each over the exact
    # golden alphabet, A draws first then B draws.
    class Recording:
        def __init__(self):
            self.seqs = []

        def choice(self, seq):
            self.seqs.append(seq)
            return seq[len(self.seqs) % 26]

    rng = Recording()
    key = generate(rng)
    check(len(rng.seqs) == 28, "generate draws exactly 28")
    check(all(seq == GOLDEN_ALPHABET for seq in rng.seqs),
          "every draw over golden alphabet")
    check(validate(key) is True, "recording-rng key validates")


def test_generate_batch_semantics():
    rng = random.Random(11)
    keys = generate_batch(rng, 25)
    check(len(keys) == 25, "batch 25 length")
    check(len(set(keys)) == 25, "batch 25 unique keys")
    check(len({public_id(k) for k in keys}) == 25,
          "batch 25 unique public ids")
    check(all(validate(k) for k in keys), "batch 25 validate")
    check(generate_batch(random.Random(1), 1) == [SEEDED_SEED1[0]],
          "batch count 1 seeded golden")
    check(generate_batch(random.Random(1), 2) == SEEDED_SEED1,
          "batch count 2 seeded golden")
    for bad_count in (0, -1, 10001, True, False, "3", 3.0, None):
        try:
            generate_batch(random.Random(1), bad_count)
        except (TypeError, ValueError):
            check(True, "batch count %r refused" % (bad_count,))
        else:
            check(False, "batch count %r accepted" % (bad_count,))
    for bad_rng in (None, object(), 42):
        expect_raises(TypeError, generate_batch, (bad_rng, 2),
                      "batch rng %r" % (bad_rng,), msg_part="rng")

    class Repeating:
        def __init__(self):
            self.calls = 0

        def choice(self, seq):
            self.calls += 1
            return seq[0]

    # Count 1 with a repeating rng succeeds on the first draw.
    rep = Repeating()
    one = generate_batch(rep, 1)
    check(len(one) == 1 and rep.calls == 28,
          "batch count1 repeating rng 28 draws")
    # Attempts bound exact: count 3 -> 400 attempts, each a
    # full 28-draw generate, exact refusal message.
    rep = Repeating()
    exc = expect_raises(ValueError, generate_batch, (rep, 3),
                        "batch repeating refused",
                        msg_part="after 400 attempts")
    check(exc is not None and str(exc) ==
          "rng kept producing duplicate keys or public ids; "
          "refusing a batch of 3 after 400 attempts",
          "batch attempts exact message")
    check(rep.calls == 400 * 28,
          "batch attempts exact draw count %d" % rep.calls)

    # Public-id-only collision (same A, different B) is
    # retried, distinct from a full-key duplicate.
    class ScriptedAB:
        def __init__(self, blocks):
            self.blocks = blocks
            self.calls = 0

        def choice(self, seq):
            block = self.calls // 28
            pos = self.calls % 28
            self.calls += 1
            a_idx, b_idx = self.blocks[min(block,
                                           len(self.blocks) - 1)]
            return seq[a_idx] if pos < 8 else seq[b_idx]

    scripted = ScriptedAB([(0, 0), (0, 1), (2, 2)])
    keys = generate_batch(scripted, 2)
    check([public_id(k) for k in keys] == ["UUUUUUUU", "NNNNNNNN"],
          "pid-only collision retried, exact ids")
    check(scripted.calls == 84,
          "pid-only collision exact draws %d" % scripted.calls)
    # Full-key duplicate then distinct (original leg, counted).
    scripted = ScriptedAB([(0, 0), (0, 0), (1, 1)])
    keys = generate_batch(scripted, 2)
    check(len(set(keys)) == 2, "full-key duplicate retried")
    check(scripted.calls == 84, "full-key duplicate exact draws")

    # Mid-batch failure: no partial batch escapes, the error
    # propagates after exactly the failing draw.
    class FailSecondKey:
        def __init__(self):
            self.calls = 0

        def choice(self, seq):
            self.calls += 1
            if self.calls == 28 + 9:  # mid-B of second key
                return "!"
            return seq[(self.calls // 28) % 26]

    rng = FailSecondKey()
    expect_raises(ValueError, generate_batch, (rng, 5),
                  "batch mid-B bad choice propagates",
                  msg_part="rng choice")
    check(rng.calls == 37, "batch failure draw count")

    class Exploding:
        def __init__(self):
            self.calls = 0

        def choice(self, seq):
            self.calls += 1
            if self.calls > 28:
                raise RuntimeError("rng exploded")
            return seq[0]

    rng = Exploding()
    expect_raises(RuntimeError, generate_batch, (rng, 2),
                  "batch rng exception propagates",
                  msg_part="rng exploded")
    check(rng.calls == 29, "batch explosion draw count")


def test_order_is_frozen_tuple():
    check(isinstance(_ORDER, tuple), "_ORDER tuple type")
    check(len(_ORDER) == 35, "_ORDER length 35")
    expect_raises(AttributeError, lambda: _ORDER.append(("A", 0)),
                  (), "_ORDER append refused")
    def assign():
        _ORDER[0] = ("A", 0)
    expect_raises(TypeError, assign, (), "_ORDER assign refused")
    check(_ORDER == GOLDEN_ORDER, "_ORDER unchanged after attacks")


def test_cli_hygiene_abbrev_argv_broken_pipe():
    abbrev_cases = [
        ["generate", "--cou", "2"], ["generate", "--see", "1"],
        ["generate", "--hel"], ["validate", "--hel", KEY],
        ["public-id", "--hel", KEY], ["unscramble", "--hel", KEY],
        ["self-test", "--hel"], ["--hel"],
    ]
    for argv in abbrev_cases:
        try:
            rc, out, err = run_cli(argv)
        except SystemExit as exc:
            check(exc.code == 2, "abbrev %r exit 2" % (argv,))
        else:
            check(False, "abbrev %r accepted rc=%r" % (argv, rc))
    for bad_argv in ("generate", b"generate", 42, ["validate", 42],
                     ["validate", None], [42]):
        rc, out, err = run_cli(bad_argv)
        check(rc == 2, "bad argv %r rc2" % (bad_argv,))
        check(out == "", "bad argv %r stdout empty" % (bad_argv,))
        check("argv" in err.lower(), "bad argv %r message"
              % (bad_argv,))
    # Tuple argv accepted, pinned.
    rc, out, err = run_cli(("validate", KEY))
    check(rc == 0 and out == "valid\n", "tuple argv accepted")

    class BrokenPipe(io.StringIO):
        def write(self, text):
            raise BrokenPipeError("closed")

    for argv in (["generate", "--count", "5", "--seed", "1"],
                 ["validate", KEY], ["public-id", KEY],
                 ["unscramble", KEY], ["self-test"]):
        err = io.StringIO()
        with contextlib.redirect_stdout(BrokenPipe()), \
                contextlib.redirect_stderr(err):
            rc = main(argv)
        check(rc == 0, "broken pipe stdout %r rc0" % (argv,))
        check("Traceback" not in err.getvalue(),
              "broken pipe stdout %r no traceback" % (argv,))
    # Broken pipe on stderr (refusal message) also exits 0.
    out = io.StringIO()
    with contextlib.redirect_stdout(out), \
            contextlib.redirect_stderr(BrokenPipe()):
        rc = main(["generate", "--count", "0"])
    check(rc == 0, "broken pipe stderr rc0")
    check(out.getvalue() == "", "broken pipe stderr stdout empty")


def test_subprocess_cli_entrypoint_matrix():
    rc, out, err = run_subprocess(
        ["generate", "--count", "2", "--seed", "1"])
    check(rc == 0 and err == "", "subprocess generate rc0")
    check(out == "\n".join(SEEDED_SEED1) + "\n",
          "subprocess generate exact seeded output")
    rc, out, err = run_subprocess(["validate", KEY])
    check((rc, out, err) == (0, "valid\n", ""),
          "subprocess validate valid")
    rc, out, err = run_subprocess(["validate", BAD_CHECKSUM_KEY])
    check((rc, out, err) == (1, "invalid\n", ""),
          "subprocess validate invalid exact, stderr empty")
    rc, out, err = run_subprocess(["public-id", KEY])
    check((rc, out, err) == (0, A + "\n", ""),
          "subprocess public-id exact")
    rc, out, err = run_subprocess(["unscramble", KEY])
    check(rc == 0 and out.startswith("A (public id): " + A),
          "subprocess unscramble")
    rc, out, err = run_subprocess(["self-test"])
    check(rc == 0 and "self-test: PASS" in out and err == "",
          "subprocess self-test")
    rc, out, err = run_subprocess(["--help"])
    check(rc == 0 and "usage:" in out and err == "",
          "subprocess --help rc0")
    for argv in (["bogus"], [], ["validate"], ["validate", "x", "y"],
                 ["generate", "--seed", "abc"],
                 ["generate", "--count", "x"],
                 ["generate", "--bogus"], ["self-test", "extra"],
                 ["public-id"], ["unscramble", KEY, KEY]):
        rc, out, err = run_subprocess(argv)
        check(rc == 2, "subprocess %r exit 2" % (argv,))
        check(out == "", "subprocess %r stdout empty" % (argv,))
        check("usage:" in err, "subprocess %r usage on stderr"
              % (argv,))


EXPECTED_TESTS = [
    "test_checksum_part_refusal_matrix",
    "test_cli_generate_count_bounds_and_shape",
    "test_cli_hygiene_abbrev_argv_broken_pipe",
    "test_cli_malformed_key_clean_error",
    "test_cli_seed_matrix",
    "test_control_chars_at_print_boundary_all_parts",
    "test_crc32_raw_known_answers_and_types",
    "test_dash_skipping_and_charset_free_validation_kept",
    "test_encode_base_goldens_and_boundaries",
    "test_generate_batch_semantics",
    "test_generate_validates_rng_and_draws",
    "test_golden_vectors",
    "test_happy_path_round_trip",
    "test_module_identity_and_no_bare_asserts",
    "test_order_is_frozen_tuple",
    "test_public_id_cli_and_unscramble_exact_output",
    "test_scramble_refusal_matrix_symmetric",
    "test_self_test_under_dash_O_exact_failure",
    "test_subprocess_cli_entrypoint_matrix",
    "test_unscramble_raw_length_and_ascii_before_folding",
    "test_validate_cli_matrix",
    "test_validate_unscramble_public_id_non_str",
]

if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    names = [n for n, _ in tests]
    check(names == EXPECTED_TESTS,
          "discovered tests exact: %r" % (names,))
    check(len(tests) >= 20, "minimum discovered test count")
    crashed = 0
    for name, fn in tests:
        before = len(FAILURES)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - report all
            crashed += 1
            FAILURES.append("%s crashed %s: %s"
                            % (name, type(exc).__name__, exc))
            print("FAIL", name, type(exc).__name__, exc)
            continue
        print(("PASS " if len(FAILURES) == before else "FAIL ")
              + name)
    print("%d checks, %d failures, %d/%d tests passed"
          % (CHECKS[0], len(FAILURES),
             len(tests) - crashed, len(tests)))
    sys.exit(1 if FAILURES else 0)
