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

# ------------------------------------------------------------ CRC

_CRC_TABLE = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _CRC_TABLE.append(_c)


def crc32_raw(data: bytes) -> int:
    """CDUtil::CalculateCRC: reflected CRC-32 (poly 0xEDB88320),
    init 0, no final XOR, over the concatenated buffers."""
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

def _emission_order() -> list:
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
    return order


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
    s = key.upper()
    if len(s) != STORED_LEN:
        raise ValueError(f"stored key must be {STORED_LEN} chars")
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


def generate(rng: random.Random) -> str:
    """A fresh algorithmically valid key: random A and B drawn
    from the checksum alphabet, C computed, scrambled into the
    stored dashed form."""
    a = "".join(rng.choice(ALPHABET) for _ in range(PART_A_LEN))
    b = "".join(rng.choice(ALPHABET) for _ in range(PART_B_LEN))
    return scramble(a, b, checksum_part(a, b))


# ------------------------------------------------------------ CLI

def _self_test() -> int:
    rng = random.Random(20261201)
    for _ in range(500):
        key = generate(rng)
        assert len(key) == STORED_LEN and key.count("-") == 6
        assert validate(key), key
        a, b, c = unscramble(key)
        assert scramble(a, b, c) == key
        assert public_id(key) == a
        # the wiki relation: public id = every 2nd payload char
        # of the first 16
        payload = key.replace("-", "")
        assert a == payload[1:16:2], (a, payload)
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
            assert not validate(dashed), dashed
    # known-structure vector: fixed parts, checksum derived
    a, b = "UANPXTFW", "CQ9DVLE3GYJHK74R6MUA"
    key = scramble(a, b, checksum_part(a, b))
    assert validate(key) and public_id(key) == a
    print("self-test: PASS (500 generated keys round-trip and "
          "validate; mutations rejected; public-id relation "
          "holds)")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="NWN:EE CD-key generator / validator "
                    "(test tooling; see CDKEY.md)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("generate")
    g.add_argument("--count", type=int, default=1,
                   help=f"keys to generate "
                        f"(1..{MAX_GENERATE_COUNT})")
    g.add_argument("--seed", type=int, default=None,
                   help="seed for reproducible test keys "
                        "(default: system randomness)")
    v = sub.add_parser("validate")
    v.add_argument("key")
    p = sub.add_parser("public-id")
    p.add_argument("key")
    u = sub.add_parser("unscramble")
    u.add_argument("key")
    sub.add_parser("self-test")
    args = ap.parse_args(argv)

    if args.cmd == "generate":
        if not 1 <= args.count <= MAX_GENERATE_COUNT:
            print(f"cdkey_gen: --count must be in "
                  f"1..{MAX_GENERATE_COUNT}, got {args.count}",
                  file=sys.stderr)
            return 2
        rng = random.Random(args.seed) if args.seed is not None \
            else random.SystemRandom()
        for _ in range(args.count):
            print(generate(rng))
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
        print(public_id(args.key))
        return 0
    if args.cmd == "unscramble":
        try:
            a, b, c = unscramble(args.key)
        except ValueError as exc:
            print(f"cdkey_gen: {exc}", file=sys.stderr)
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
