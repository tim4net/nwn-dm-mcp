# The NWN:EE CD-key algorithm

Reversed from the EE client binary (build 8193.37) by static
analysis of its `CDUtil` routines, proven against a real key, and
verified live against test servers. Implemented in
`tools/cdkey_gen.py` (generate / validate / public-id /
unscramble / self-test). This document is the algorithm in our
own words, plus what actually enforces it at login — which turns
out to be two different layers.

## Key structure

A stored key is 41 characters: a 35-character payload written as
seven dash-separated groups of five. The payload is an interleave
("scramble") of three parts:

| Part | Length | Meaning |
|------|--------|---------|
| A    | 8      | the public CD key id |
| B    | 20     | the private body |
| C    | 7      | checksum over A and B (below) |

Unscrambling ignores dashes wherever they appear (the stored
form's dash positions carry no information) and walks a small
selector state machine. Reading the payload left to right, the
part sequence is:

```
B A B A B A B A B A B A B A B A B B B B B C B C B C B C B C B C B
```

That is: B and A alternate while both last (16 payload chars),
B finishes its run (5 more), then B and C alternate to the end.
Equivalently: A sits at payload positions 2, 4, …, 16 (1-based),
so the public id can also be read straight off the payload as
every second character of the first sixteen — matching the
community-documented public-key derivation.

## The checksum

`C = EncodeBase(CRC32(A ‖ B))`:

* The CRC is the reflected CRC-32 (polynomial `0xEDB88320`) with
  initial value 0 and **no final XOR**, computed over the 28
  bytes of A concatenated with B. (Same CRC family as the
  network frame checksum in `AUTH.md`, which also uses init 0.)
* The 32-bit result is written as exactly 7 base-26 digits,
  most significant first, in the client's own digit alphabet
  (index 0 first):

  ```
  UANPXTFWCQ9DVLE3GYJHK74R6M
  ```

Validation is: uppercase the key, unscramble, recompute C from
A and B, compare all 7 characters. Nothing else is checked — in
particular the algorithm imposes no character-set constraint on
A or B beyond what the checksum covers. The generator draws A
and B from the checksum alphabet anyway, as the provably safe
subset (every key the game ever issued lives in it).

## Where this was found

Client binary, `CDUtil` (addresses in build 8193.37):

* `ValidateKey` — uppercase, unscramble, recompute, compare.
* `UnScrambleKey` / `ScrambleKey` — the interleave above
  (requires the 41-char stored length; skips `-` anywhere).
* `CalculateCRC` — CRC + base-26 encode, over two buffers.
* `EncodeBase` / `InitializeBaseConvert` — base 26,
  most-significant-first, alphabet above.
* `CConnectionLib::GetPublicPartFromCDKey` — returns part A as
  the public id, confirming the A = public-id relation.

## Proof

* The implementation validates a real, working key; scrambling
  its unscrambled parts reproduces it exactly; and the derived
  public id equals the public id that key's live sessions
  present. (Key and id values are not reproduced here.)
* The self-test generates 500 keys that all round-trip and
  validate, and confirms single-character mutations are
  rejected.

## The second layer: master-server key authentication

The algorithmic check is **not** what refuses a fabricated key
at login. Empirically, on a server running with master-server
key authentication in force:

* a real registered key is accepted;
* a generated key with a perfect checksum is refused at BNVR
  with code 12, exactly like a random string — the engine log
  records it as a rejected *key authentication*, a separate
  factor from the community-name (password-hash) factor, which
  passes.

The server setting is
`masterserver.key-authentication.mode` (`always` /
`last-known` / `if-reachable`; the legacy "Master Server
Authentication Required" option). With mode `if-reachable` and
the master service unreachable, key authentication is skipped
entirely. Verified on a throwaway server (same build, demo
module, master hostnames pointed at loopback):

* two distinct generated keys completed full logins — the
  engine log shows both joining and later leaving cleanly;
* a deliberately bad-checksum control key also joined, i.e.
  with the master layer off there is no server-side algorithmic
  gate at all. The algorithm's real home is the client (key
  entry/validation) and the master service's registry.

## Per-bot identity recipe

Each automated player/DM bot needs, per identity:

1. **An account name** (presented at login; distinct per bot).
2. **A CD key**, as one of:
   * a *generated* key from `tools/cdkey_gen.py` — works on
     test servers where key authentication is not enforced
     (e.g. mode `if-reachable` with the master unreachable, or
     authentication otherwise disabled). This is the intended
     setup for playtest rigs; or
   * a *real registered* key — required on any server where
     master key authentication is enforced. One key per bot.
3. **A `cdkey.ini`** holding that key (the client's stored
   form), kept with the bot's runtime config on the test rig.
   Generated keys are test material, but treat the files as
   credentials anyway: never commit them.
4. **The derived public id** — `cdkey_gen.py public-id` on the
   bot's key; the login needs it (see `AUTH.md`: it prefixes
   the key-proof response).
5. **The class credential**: the server/DM password for the
   bot's login class, supplied at runtime, never stored in the
   repo.
6. **A pre-made character** (`.bic`) for player-path bots, in
   the vault the server is configured to use. DM-path bots do
   not need one.

One operational note from the live tests: a bot's *first* join
on a fresh server auto-creates its DM avatar; a returning bot
can be offered character selection instead, which changes the
post-login message flow — playtest harnesses should not assume
the first-join flow repeats verbatim.

## Spike tester roster

Player-path test bots stood up on the spike rig by the recipe
above (generated keys; identity dirs under `botwork/` on the
test machine — full keys never leave the rig). Public ids only:

| Account  | Public id | Character             |
|----------|-----------|-----------------------|
| playbot1 | 33G34LGF  | Legal1                |
| playbot2 | 67MX9UHJ  | Eltharion Moonwatcher |
| playbot3 | N6DCP6YA  | Tharivol Ironhelm     |

The playbot2/playbot3 characters are the ELC-legal level-1
fixture build (`fixtures/bic/legalplayer1.bic`) with item
owner stamps rewritten to each bot's own public id and roster
names set on the character; the underlying race/class remain
the fixture's. All three bots are verified in-world on the
spike (engine log `Joined as Player`), on demand — they are
not parked in-world between tests.
