#!/usr/bin/env python3
"""NWN:EE CD-key generator / validator (test tooling).

Implements the CD-key algorithm reversed from the EE client
binary's CDUtil routines (see CDKEY.md for the full write-up):

  * A stored key is 41 chars: 35 payload chars in 7 groups of 5
    separated by dashes.
  * The payload is a scramble (interleave) of three parts:
    A (8 chars), B (20 chars), C (7 chars).
  * C is a checksum: the CRC-32 (reflected, poly 0xEDB88320,
    init 0, no final XOR - CDUtil::CalculateCRC) of the 28 bytes
    A||B, encoded as 7 base-26 digits (most significant first)
    in the client's 26-symbol alphabet (CDUtil::EncodeBase).
  * The public CD key id is part A (CConnectionLib::
    GetPublicPartFromCDKey returns the first unscrambled part).

Generation draws A and B from the same 26-symbol alphabet;
validation imposes no further constraint on payload characters.

This is test tooling for local servers (bot identities for
automated playtesting). It contains no real key material.

Usage:
  cdkey_gen.py generate [--count N] [--seed S]
  cdkey_gen.py validate KEY        (prints only valid/invalid)
  cdkey_gen.py public-id KEY       (prints the 8-char public id)
  cdkey_gen.py unscramble KEY      (prints parts A/B/C)
  cdkey_gen.py self-test
"""
import argparse
import random
import sys

# CDUtil::g_base - the base-26 digit alphabet (index = digit).
ALPHABET = "UANPXTFWCQ9DVLE3GYJHK74R6M"
BASE = len(ALPHABET)  # 26

PART_A_LEN = 8
PART_B_LEN = 20
PART_C_LEN = 7
PAYLOAD_LEN = PART_A_LEN + PART_B_LEN + PART_C_LEN  # 35
STORED_LEN = 41  # 35 payload + 6 dashes
MAX_GENERATE_COUNT = 10000  # CLI bound; keys are test identities
MAX_ENCODE_LENGTH = 64  # encode_base bound; the tool needs 7

# ------------------------------------------------------------ CRC

_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def crc32_raw(data: bytes) -> int:
    """CDUtil::CalculateCRC: reflected CRC-32 (poly 0xEDB88320),
    init 0, no final XOR, over the concatenated buffers.
    Bytes-like input only: a str or a sequence of ints is
    refused rather than masked into an aliasing checksum."""
    if isinstance(data, memoryview):
        if data.itemsize != 1:
            raise TypeError("data must be bytes-like")
        data = data.tobytes()
    elif isinstance(data, (bytes, bytearray)):
        data = bytes(data)
    else:
        raise TypeError("data must be bytes-like")
    crc = 0
    for byte in data:
        crc = (crc >> 8) ^ _CRC_TABLE[(crc ^ byte) & 0xFF]
    return crc


def encode_base(value: int, length: int = PART_C_LEN) -> str:
    """CDUtil::EncodeBase: value as `length` base-26 digits,
    most significant first, in ALPHABET. Out-of-range values
    are refused rather than silently truncated/wrapped."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError("value must be an int")
    if isinstance(length, bool) or not isinstance(length, int):
        raise TypeError("length must be an int")
    if length < 1:
        raise ValueError("length must be at least 1")
    if length > MAX_ENCODE_LENGTH:
        raise ValueError(
            f"length must be at most {MAX_ENCODE_LENGTH}")
    if not 0 <= value < BASE ** length:
        raise ValueError(
            f"value must be in 0..{BASE ** length - 1} "
            f"for length {length}")
    chars = [ALPHABET[0]] * length
    v = value
    for i in range(length - 1, -1, -1):
        chars[i] = ALPHABET[v % BASE]
        v //= BASE
    return "".join(chars)


def _check_part(name: str, part, length: int,
                alphabet_only: bool) -> None:
    if not isinstance(part, str):
        raise ValueError(f"part {name} must be a string")
    if len(part) != length:
        raise ValueError(f"part {name} must be {length} chars")
    if alphabet_only:
        bad = sorted(set(part) - set(ALPHABET))
        if bad:
            raise ValueError(
                f"part {name} chars outside the key alphabet: "
                + "".join(bad))
    elif not part.isascii():
        raise ValueError(f"part {name} must be ASCII")


def checksum_part(a: str, b: str) -> str:
    """Part C for payload parts A and B. Lengths are enforced
    (8/20); content only has to be ASCII, mirroring the
    charset-free validation in CDUtil."""
    _check_part("A", a, PART_A_LEN, alphabet_only=False)
    _check_part("B", b, PART_B_LEN, alphabet_only=False)
    return encode_base(crc32_raw((a + b).encode("ascii")))


# ------------------------------------------------------------ scramble

def _emission_order() -> tuple:
    """The ScrambleKey interleave: the sequence of part names
    (with per-part indices) in which payload chars are emitted.

    A direct transcription of the selector state machine in
    CDUtil::ScrambleKey / ::UnScrambleKey:
      selector 0 -> take from B (20), then selector 1
      selector 1 -> take from A while B-count <= 12, else from C
                    while C-count <= 6, else from A; A redirects
                    to selector 0 when A is exhausted
      selector 2 -> take from A (8), then selector 0
      C (7) sets selector 2; A sets selector 0.
    """
    ia = ib = ic = 0
    sel = 0
    order = []

    def take_a():
        nonlocal ia, sel
        order.append(("A", ia))
        ia += 1
        sel = 0

    def a_branch():
        # The shared A block: emit A if any remain, else redirect
        # to selector 0 without emitting.
        nonlocal sel
        if ia <= 7:
            take_a()
        else:
            sel = 0

    while len(order) < PAYLOAD_LEN:
        if sel == 0:
            if ib <= 19:
                order.append(("B", ib))
                ib += 1
                sel = 1
                continue
            # B exhausted: fall into the selector-1 block.
            if ib <= 12:
                a_branch()
            elif ic <= 6:
                order.append(("C", ic))
                ic += 1
                sel = 2
            else:
                a_branch()
        elif sel == 1:
            if ib <= 12:
                a_branch()
            elif ic <= 6:
                order.append(("C", ic))
                ic += 1
                sel = 2
            else:
                a_branch()
        else:  # sel == 2
            a_branch()
    # Frozen: scramble/unscramble zip against this shared state
    # live, so a mutable list would let any caller corrupt
    # every later key in the process.
    return tuple(order)


_ORDER = _emission_order()


def scramble(a: str, b: str, c: str) -> str:
    """Assemble the stored 41-char key from parts A, B, C
    (dashes inserted every 5 payload chars). Parts must be
    8/20/7 chars drawn from ALPHABET, so the result always
    round-trips through unscramble()."""
    _check_part("A", a, PART_A_LEN, alphabet_only=True)
    _check_part("B", b, PART_B_LEN, alphabet_only=True)
    _check_part("C", c, PART_C_LEN, alphabet_only=True)
    parts = {"A": a, "B": b, "C": c}
    payload = "".join(parts[name][idx] for name, idx in _ORDER)
    return "-".join(payload[i:i + 5]
                    for i in range(0, PAYLOAD_LEN, 5))


def unscramble(key: str):
    """Split a stored key into its (A, B, C) parts. Dashes are
    skipped wherever they appear (as in CDUtil::UnScrambleKey);
    the stored form must be 41 chars with 35 payload chars."""
    if not isinstance(key, str):
        raise ValueError("stored key must be a string")
    # Raw length and ASCII-ness before any case folding:
    # characters whose upper() expands (sharp s, ligatures)
    # must not let a shorter string reach the stored length.
    # Lowercase ASCII is accepted and folded (pinned policy);
    # scramble() remains the strict uppercase constructor.
    if len(key) != STORED_LEN:
        raise ValueError(f"stored key must be {STORED_LEN} chars")
    if not key.isascii():
        raise ValueError("stored key must be ASCII")
    s = key.upper()
    payload = [ch for ch in s if ch != "-"]
    if len(payload) != PAYLOAD_LEN:
        raise ValueError(f"payload must be {PAYLOAD_LEN} chars")
    parts = {"A": [""] * PART_A_LEN, "B": [""] * PART_B_LEN,
             "C": [""] * PART_C_LEN}
    for ch, (name, idx) in zip(payload, _ORDER):
        parts[name][idx] = ch
    return ("".join(parts["A"]), "".join(parts["B"]),
            "".join(parts["C"]))


# ------------------------------------------------------------ public API

def validate(key: str) -> bool:
    """CDUtil::ValidateKey: unscramble, recompute the checksum
    part from A||B, compare with C. Non-str input is simply
    invalid, never an exception."""
    if not isinstance(key, str):
        return False
    try:
        a, b, c = unscramble(key)
        return c == checksum_part(a, b)
    except ValueError:
        return False


def public_id(key: str) -> str:
    """The public CD key id: part A of the unscrambled key
    (equivalently, every 2nd char of the first 16 payload
    chars). Pure extraction, like CDUtil; the CLI refuses
    checksum-invalid keys so a typo cannot silently become
    a wrong identity."""
    a, _b, _c = unscramble(key)
    return a


def _draw_part(rng, length: int) -> str:
    chars = []
    for _ in range(length):
        ch = rng.choice(ALPHABET)
        if not isinstance(ch, str) or len(ch) != 1 \
                or ch not in ALPHABET:
            raise ValueError(
                "rng choice must return a single character "
                f"from the key alphabet, got {ch!r}")
        chars.append(ch)
    return "".join(chars)


def generate(rng: random.Random) -> str:
    """A fresh algorithmically valid key: random A and B drawn
    from the checksum alphabet, C computed, scrambled into the
    stored dashed form. The rng interface is validated up
    front so a bad rng fails by name, not as a traceback or a
    downstream part error."""
    if not callable(getattr(rng, "choice", None)):
        raise TypeError("rng must provide a callable choice")
    a = _draw_part(rng, PART_A_LEN)
    b = _draw_part(rng, PART_B_LEN)
    return scramble(a, b, checksum_part(a, b))


def generate_batch(rng: random.Random, count: int) -> list:
    """`count` distinct keys: no duplicate full key and no
    duplicate public id within the batch, so a repeating or
    weak rng cannot silently emit duplicate bot identities.
    Duplicate draws are retried a bounded number of times,
    then the batch refuses whole rather than emitting a
    partial or colliding set."""
    if isinstance(count, bool) or not isinstance(count, int):
        raise TypeError("count must be an int")
    if not 1 <= count <= MAX_GENERATE_COUNT:
        raise ValueError(
            f"count must be in 1..{MAX_GENERATE_COUNT}")
    keys = []
    seen_keys = set()
    seen_ids = set()
    max_attempts = count * 100 + 100
    attempts = 0
    while len(keys) < count:
        attempts += 1
        if attempts > max_attempts:
            raise ValueError(
                "rng kept producing duplicate keys or public "
                f"ids; refusing a batch of {count} after "
                f"{max_attempts} attempts")
        key = generate(rng)
        pid = public_id(key)
        if key in seen_keys or pid in seen_ids:
            continue
        seen_keys.add(key)
        seen_ids.add(pid)
        keys.append(key)
    return keys


# ------------------------------------------------------------ CLI

def _self_test() -> int:
    # Explicit checks, never bare assert: under python3 -O the
    # asserts would be stripped and PASS printed having
    # verified nothing.
    failures = []

    def check(condition, label):
        if not condition:
            failures.append(label)

    rng = random.Random(20261201)
    for _ in range(500):
        key = generate(rng)
        check(len(key) == STORED_LEN and key.count("-") == 6,
              f"stored form: {key!r}")
        check(validate(key), f"validate: {key!r}")
        a, b, c = unscramble(key)
        check(scramble(a, b, c) == key, f"round-trip: {key!r}")
        check(public_id(key) == a, f"public id: {key!r}")
        # the wiki relation: public id = every 2nd payload char
        # of the first 16
        payload = key.replace("-", "")
        check(a == payload[1:16:2],
              f"public-id relation: {a!r} {payload!r}")
        # single-char mutation anywhere breaks the checksum
        # (payload positions; a mutation in C breaks equality,
        # in A/B breaks the CRC with overwhelming probability -
        # check a sample of positions)
        for pos in (0, 5, 17, 34):
            orig = payload[pos]
            repl = "U" if orig != "U" else "A"
            mutated = payload[:pos] + repl + payload[pos + 1:]
            dashed = "-".join(
                mutated[i:i + 5] for i in range(0, PAYLOAD_LEN, 5))
            check(not validate(dashed), f"mutation: {dashed!r}")
    # known-structure vector: fixed parts, checksum derived
    a, b = "UANPXTFW", "CQ9DVLE3GYJHK74R6MUA"
    key = scramble(a, b, checksum_part(a, b))
    check(validate(key) and public_id(key) == a,
          "known-structure vector")
    if failures:
        print(f"self-test: FAIL ({len(failures)} checks failed; "
              f"first: {failures[0]})", file=sys.stderr)
        return 1
    print("self-test: PASS (500 generated keys round-trip and "
          "validate; mutations rejected; public-id relation "
          "holds)")
    return 0


def _control_char_part(parts):
    """Name of the first part carrying a control character, or
    None. Validation stays charset-free (CDUtil), but parts
    are refused at the line-oriented printing boundary so a
    newline in A/B cannot forge output lines."""
    for name, part in parts:
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in part):
            return name
    return None


def main(argv=None) -> int:
    if argv is not None and (
            not isinstance(argv, (list, tuple))
            or not all(isinstance(item, str) for item in argv)):
        print("cdkey_gen: argv must be a list or tuple of "
              "strings", file=sys.stderr)
        return 2
    ap = argparse.ArgumentParser(
        allow_abbrev=False,
        description="NWN:EE CD-key generator / validator "
                    "(test tooling; see CDKEY.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate", allow_abbrev=False)
    g.add_argument("--count", type=int, default=1,
                   help=f"keys to generate "
                        f"(1..{MAX_GENERATE_COUNT})")
    g.add_argument("--seed", type=int, default=None,
                   help="seed for reproducible test keys "
                        "(default: system randomness)")
    v = sub.add_parser("validate", allow_abbrev=False)
    v.add_argument("key")
    p = sub.add_parser("public-id", allow_abbrev=False)
    p.add_argument("key")
    u = sub.add_parser("unscramble", allow_abbrev=False)
    u.add_argument("key")
    sub.add_parser("self-test", allow_abbrev=False)
    args = ap.parse_args(argv)
    try:
        return _dispatch(args)
    except BrokenPipeError:
        # Downstream closed (generate | head): exit cleanly
        # instead of a traceback, and point stdout at devnull
        # so the interpreter shutdown flush stays quiet too.
        try:
            import os
            devnull = os.open(os.devnull, os.O_WRONLY)
            os.dup2(devnull, sys.stdout.fileno())
        except (OSError, ValueError, AttributeError):
            pass
        return 0


def _dispatch(args) -> int:

    if args.cmd == "generate":
        if not 1 <= args.count <= MAX_GENERATE_COUNT:
            print(f"cdkey_gen: --count must be in "
                  f"1..{MAX_GENERATE_COUNT}, got {args.count}",
                  file=sys.stderr)
            return 2
        rng = random.Random(args.seed) if args.seed is not None \
            else random.SystemRandom()
        try:
            keys = generate_batch(rng, args.count)
        except (TypeError, ValueError) as exc:
            print(f"cdkey_gen: {exc}", file=sys.stderr)
            return 1
        for key in keys:
            print(key)
        return 0
    if args.cmd == "validate":
        ok = validate(args.key)
        print("valid" if ok else "invalid")
        return 0 if ok else 1
    if args.cmd == "public-id":
        if not validate(args.key):
            print("cdkey_gen: key does not validate "
                  "(malformed or bad checksum); refusing to "
                  "derive a public id", file=sys.stderr)
            return 1
        pid = public_id(args.key)
        if _control_char_part((("A", pid),)) is not None:
            print("cdkey_gen: public id contains control "
                  "characters; refusing to print it",
                  file=sys.stderr)
            return 1
        print(pid)
        return 0
    if args.cmd == "unscramble":
        try:
            a, b, c = unscramble(args.key)
        except ValueError as exc:
            print(f"cdkey_gen: {exc}", file=sys.stderr)
            return 1
        bad = _control_char_part(
            (("A", a), ("B", b), ("C", c)))
        if bad is not None:
            print(f"cdkey_gen: part {bad} contains control "
                  "characters; refusing to print parts",
                  file=sys.stderr)
            return 1
        print(f"A (public id): {a}")
        print(f"B (payload):   {b}")
        print(f"C (checksum):  {c}")
        return 0
    if args.cmd == "self-test":
        return _self_test()
    return 2


if __name__ == "__main__":
    sys.exit(main())
