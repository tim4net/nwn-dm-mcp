# Cast contract + fresh-login witness recipe (#129 cast row)

Desk consolidation, 2026-12-16 (Lane A, open-loops 02:40 CT run).
No seat driven, no code executed, no census flip. This doc pins the
supported cast contract from evidence already in the repo
(CAST_REST_RESEARCH.md, session.py, server.py, tests/test_player_cast.py)
so the remaining live leg is one shot. It supersedes the cast sketch
in issue #129, which is stale in three ways: the settle is not 45 s,
the early-cast failure leg cannot be fired through the tool (by
design, see below), and the memorize-fresh rule is missing.

## The contract (decided: tool-side wait, not a retry/oid fix)

Batch 0 item 3 in #129 asked whether the flip contract is fixing the
settle requirement or documenting it with a tool-side wait. The code
already decided: documenting it, with the wait inside the tool.

- Root cause: for the first seconds after a protocol-seat login,
  GetGameObject returns NULL for the seat own oid and
  AddCastSpellActions dies at TGTNULL — silent, no queue, no
  feedback, no slot spend. Bisected 2026-12-07 (aq5 series, Mage
  Armor 102, flags=1, self-target, fresh login each): casts at
  10 s and 12 s after entry fail deterministically; 15 s and 20 s
  queue, execute, and spend the slot. Threshold is (12, 15] s.
- `PlayerSession.cast_spell` holds the send until
  `CAST_SETTLE_SECONDS = 20.0` s after in-world entry, anchored on
  `in_world_at` (fallback `connected_at`; a session with neither
  stamp sends immediately — test sessions only). The same hold
  applies to `cast_spell_like_ability`. Rest, use, and memorize do
  not wait; the settle is cast-family only.
- Operator consequences: a `player_cast` call made immediately
  after login BLOCKS for up to ~20 s before the frame goes out.
  Do not pre-wait manually and do not read the block as a hang.
  The tool reports `waited_s` and `age_s` in its reply text
  ("Post-login settle: waited X s ... cast went out Y s after
  in-world entry") whenever it held the send. The `timeout` arg is
  only the post-send server-text watch window; refusals on this
  path are silent or feedback-only, so no text is not failure.
- There is deliberately no bypass flag. The early-cast failure leg
  in the #129 sketch (cast at t+~5 s, expect fail) is un-fireable
  through the tool and does not need re-firing: aq5-10/aq5-12 are
  that leg, already witnessed with tap + .bic. A raw-frame early
  cast would only re-prove TGTNULL.

## The form that executes

- Wire (6, 0x12): DWORD spell_id, BYTE multi_class, BYTE
  domain_level, BYTE meta_type, BYTE flags (0x1 HAS_TARGET,
  0x2 HAS_POSITION, 0x4 SPONTANEOUS), OBJECTID target iff flags
  has 0x1, Vector position iff flags has 0x2, WORD
  spell_target_type, trailing zero byte.
- Proven executor form: `flags=1`, `target` = own oid,
  `spell_target_type=43` (0x2B). Mage Armor 102 in this form spent
  the slot in 4/4 fresh logins through the deployed tool
  (2026-12-07 lane 1, logout .bic Ready 1->0 each time), with the
  settle report firing in every cast.
- `flags=0` (no target) reaches AddCastSpellActions but produces
  no executing cast action (2026-12-07 15:05 CT: settle hold and
  TGTNULL clearance proven live, slot not spent, zero
  AIActionCastSpell in 6 min). Do not witness with flags=0 and do
  not read a flags=0 no-spend as a settle failure.
- Target or position supplied without its flag raises in the
  builder instead of being silently dropped. Keep it that way.
- Out of flip scope, unexercised: flags=2 ground casts as a
  success form, SPONTANEOUS (0x4), metamagic meta_type, domain
  casts, multi_class nonzero. The census row flips on the
  memorized-spell contract below, not on these.

## The memorize-fresh rule (the part the census row omits)

Settle alone does not make every memorized spell execute:

- Color Spray 24 plain casts (login-loaded Ready=1 entry) never
  executed: 0/6 logins, across flags=1 self, flags=2 ground, and
  flags=0, all sent post-settle, while 102 executed in the same
  logins. Not a form problem, not settle, not cast order.
- With a same-login `player_memorize` of the spell before the
  cast, 24 spent the slot 2/2. The effect does not persist across
  logins: a fresh login after a memorize-written logout .bic (and
  an intervening rest) failed plain again. Same-login only.
- Rest re-readies spent slots (.bic Ready 0->1, proven) but a
  rest-restored entry does not execute for 24 either. Rest is not
  a substitute for the memorize step.
- Side effect to plan around: `player_memorize` appears to mark
  the whole memorized list ready in the saved state (the other
  spell flipped Ready 0->1 in both memorize logins, no rest, no
  cast of it). Treat memorize as a full-list refresh, not a
  single-slot edit — it contaminates any other Ready baseline in
  the same login, so witness ordering below isolates it.
- Mechanism (why the login-loaded entry for some spells never
  executes, and why a same-login memorize rebuild fixes it) is
  still open and is a tap question. The client rule is what the
  contract states; the flip does not wait on the mechanism.

Supported client rule, stated once: **cast through `player_cast`
with flags=1 + own oid + spell_target_type=43; the tool holds the
send to 20 s after entry; if a spell does not execute plain,
`player_memorize` it in the same login first, then cast.**

## Witness recipe (two fresh logins, logout-last)

Preconditions: caster seat with Mage Armor 102 memorized Ready=1
and, for login B, Color Spray 24 (or another known memorize-rule
spell) memorized Ready=1; own oid obtainable from own perception;
baseline vault .bic copied and dumped (MemorizedList entries +
Ready flags) before login A. Single driver only. The disconnect
is the last player verb of each login; wait out the reap
(~75-95 s) before reading the vault .bic or reconnecting with the
same key (see docs/save-export-logout-last.md). A cast with no
.bic leg is not evidence either way — the 2026-12-15 23:18 CT
settled-seat cast of 102 (flags=1, self) had no slot witness and
counts for nothing here.

Login A — settle contract, immediate call:

1. Fresh login. As soon as the seat is in-world (target under
   5 s), call `player_cast {spell_id: 102, flags: 1, target:
   <own oid>, spell_target_type: 43}`. Do not wait first; the
   immediate call is the leg under test.
2. Expect the reply to report the hold: waited_s roughly
   20 minus the age at call time, age_s at send >= 20.0. If no
   settle line appears and the call returned instantly, the
   deployed build predates the settle — stop; that is a deploy
   finding, not a cast verdict.
3. Effect witness: buff/AC change in stream or perception if
   available, then `player_disconnect` last, reap wait, vault
   .bic diff: 102 Ready 1->0, no other memorized entry changed.

Login B — memorize-fresh rule, control then treatment:

1. Fresh login, let the seat settle naturally (past 20 s).
   Baseline .bic already shows 24 Ready=1.
2. Control: `player_cast {spell_id: 24, flags: 1, target:
   <own oid>, spell_target_type: 43}` with no memorize this
   login. Expect silent no-execute (no feedback is consistent;
   the .bic at the end is the read, not the wire).
3. Treatment: `player_memorize {spell_id: 24, spell_slot: <slot
   index within its level>}`, then the same `player_cast` 24
   call again.
4. `player_disconnect` last, reap wait, vault .bic diff: 24
   Ready 1->0 (spent by the treatment cast; the control cast
   cannot have spent it, or step 3 would have had nothing to
   re-ready — if the diff is ambiguous, split control and
   treatment into separate logins and re-run). Record any other
   entry flipped Ready by the memorize full-list refresh; that
   flip is expected, named above, and is not a failure.

## Flip bar

- Both logins pass as written: cast flips partial->works as a
  documented contract (tool-side 20 s settle + flags=1 form +
  memorize-fresh rule). This flip moves one row
  partial->works; the resulting census depends on any other
  flips landed in the same window (from the 36/13 floor:
  36/13 -> 37/12 if this flip lands alone, 37/12 -> 38/11 if
  it is the second flip in the window, and so on
  cumulatively, order-independent). Recount arithmetic is
  stated in the flip PR, contract stated in the census
  row replacing "settle-wait only".
- Login A passes, login B treatment fails: row stays PARTIAL,
  narrowed in census to the memorize-rule spells; settle contract
  itself is then proven and stops being the named gap.
- Login A fails with the settle line present (age_s >= 20, slot
  unspent): row stays PARTIAL and the aq5/lane-1 evidence is
  contradicted on current main — that is a regression finding,
  escalate with the .bic diff, do not just re-fire.
- No flip on send-ok, server text, or stream delta alone. The
  .bic Ready transition is the witness; everything else is
  corroboration.
