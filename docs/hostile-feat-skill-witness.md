# Hostile feat/skill witness contract — knockdown/disarm, taunt

Census rows in scope (#282, split from #129):
**knockdown/disarm** (refusal-path only) and **taunt**
(refusal feedback only). Both stay PARTIAL at 55 =
40 works / 11 partial / 2 missing / 2 not exercised
until the effect witnesses below land live; this doc
plus the effect-window surface close the desk gaps.

## Verdict: distinct verbs, already built

- Knockdown/disarm = UseFeat (6, 0x06) WORD feat
  (knockdown 23, improved 17, disarm 9, improved 16),
  WORD subfeat 0, OBJECTID target; Vec3 only on the
  OBJECT_INVALID ground form, so a targeted send must
  not carry one. Handler + feat table pinned in
  protocol.py (disarm branch cmp $0x9 in UseFeat).
- Taunt = UseSkill (6, 0x07) BYTE skill 18, BYTE
  subskill 0, OBJECTID target, Vec3 always. Same verb
  family as search/pickpocket/open-lock; no separate
  taunt verb exists to build.
- QuickChat voices are voice lines, not these verbs
  (docs/quickchat-builder-spec.md).

## What live evidence already showed

- Lane-4 live-fire (INTERACT.md, 2026-12-15), self
  target refusal path: taunt drew immediate feedback
  id 0; knockdown/disarm silent (feat absent on that
  seat and/or self-target refusal). No hostile-target
  leg has run; refusal feedback alone flips neither
  row.
- Staging unknowns named in #282 stand: feat presence
  (23/9) and Taunt ranks on the placed seat, hostile
  staging route. Check the sheet before firing; do
  not fire at held tester seats.

## Desk gaps closed (#282 pin, 2026-12-18)

The queue witness returned on the first (5, 1) action
record naming the target — queueing, before the combat
round resolves — so effect traffic landed after the
result and was unattributable; a taunt refusal feedback
read the same as silence; and major-18 minors other
than 0x0B (the "(18, x) combat-chat" the flip bars
name) were not recorded at all. Now:

- `use_feat_witnessed` / `use_skill_witnessed` wait
  the full timeout as the **effect window** (default
  6 s = one combat round; pass a longer timeout when
  the seat must walk into range first) and bracket it:
  queue witness, `target_entry_before` /
  `target_entry_records` / `target_entry_after`
  (mask/opaque/ff/record diff, poll-truncation named),
  `appeared_object_ids` / `disappeared_object_ids`
  (disarmed weapon appearing; target vanishing),
  `server_texts_new` with parsed feedback ids,
  `chat_new`, major-18 census delta by minor, Delete
  totals, and an explicit `witness_limit` when the
  target entry is absent at baseline.
  `player_use_feat` / `player_use_skill` text renders
  the bracket.
- Session retains a bounded major-18 census
  (total, by-minor, last-10 body samples capped at
  128 bytes), exposed on the perception snapshot as
  `stream.major18_*`. No parser is claimed for
  unpinned minors; arrival + body bytes are the
  witness until a live capture pins a shape.
- Pins: `tests/test_hostile_feat_skill_witness_surface.py`
  (fails pre, passes post).

Candidate effect carriers, in order: feedback id/text
in window (taunt success vs the id-0 refusal shape —
id 0 alone is not success proof), a major-18 minor
burst bracketing the round, target-entry record diff
(prone-shape candidate bytes), appeared item oid
(disarm weapon), Delete tombstone if the target dies
or leaves the stream. Queue witness alone, or a flat
refusal read, flips nothing.

## Flip bars (effect witnesses still owed, staging-gated)

Order inside the hostile batch (#282): **taunt first,
knockdown/disarm last** — target state changes
(prone/weapon-dropped), so nothing after it may depend
on that target. Raw (5, 1) logging on throughout.
Per leg: baseline perception (target entry + major-18
totals), fire with an effect window covering walk +
one round, read the bracket, confirm target state by
bridge inspect / second seat where the bracket is
ambiguous.

- **Taunt**: Taunt-rank seat vs valid hostile.
  Witness = success feedback distinct from the id-0
  refusal shape, plus target behaviour/AC effect in
  the following round (major-18 burst / attack delta),
  not refusal and not queue witness alone.
- **Knockdown/disarm**: feat-bearing seat (23/9, or
  improved 17/16 named as such) vs valid hostile.
  Witness = combat traffic in window plus target
  prone (entry diff + inspect/second-seat confirm) or
  weapon-dropped (appeared item oid + inspect). A
  missed/resisted attempt with combat traffic but no
  state change proves the verb fired; record it as
  such and re-fire for the state leg before flipping.

No census flip on this landing: census stays 40 works /
11 partial / 2 missing / 2 not exercised until an
effect witness above lands, flipping one row at a time
with the recount stated in that PR (each row alone
from the current floor: 40/11 -> 41/10; both: 42/9).
