# Mode-toggle witness contract — combat modes, search (detect), stealth acceptance

Census rows in scope (#281, split from #129): **combat
modes**, **search mode**, and **stealth**. All three stay
PARTIAL at 55 = 40 works / 11 partial / 2 missing /
2 not exercised until the effect witnesses below land
live; this doc plus `toggle_mode_witnessed` close the
desk gaps: first the demonstrated acceptance
discriminator was not in code, then (#281 desk pin,
2026-12-18) the mode-state diff surface was not
readable from the tool result (see below).

## Verdict: distinct verbs, search contract is detect

- Combat modes / stealth / search-detect are one
  distinct verb, ToggleMode (6, 0x0A) BYTE mode:
  0 detect, 1 stealth (Hide/Move Silently gated),
  2 parry (ungated), 3/4 power attack (feats 28/19),
  5 counterspell (only mode carrying an OBJECTID),
  6 flurry (204), 7 rapid shot (30), 8/9 expertise
  (389/390), 10 defensive cast, 11 dirty fighting
  (425) — handler + CNWSCreature::ToggleMode pinned
  in protocol.py. Not a composition; no other builder
  toggles a mode.
- UseSkill search (6, 0x07, skill 14, ground
  OBJECT_INVALID + Vec3) is a separate verb that
  stayed silent in both live legs. GUI search is
  detect mode, so the search row contract is detect
  (mode 0); the skill leg is the negative control
  that settles no-op vs effect at the same staging,
  never the flip leg alone.
- QuickChat voices 27 SEARCH / 28 HIDE are voice
  lines, not mode verbs (docs/quickchat-builder-
  spec.md), same as flee voice 7.

## What live evidence already showed

- Lane-4 live-fire (INTERACT.md, 2026-12-15): toggle
  detect/stealth/parry on+off, three runs — every toggle
  window drew (5, 1) stream updates (1–4 per 6 s window vs 0
  in search/unlock windows); acceptance-consistent flips, no
  feedback refusal. Mode state itself was not read back.
- #129 batch 2/3 (comment 7760225980, 2026-12-15 23:15 CT):
  detect, stealth, and parry toggles each drew +1 (5, 1)
  object message with the own position record refreshed
  ~1.5 s; **power_attack and expertise left the stream
  flat** — the feat-gated silent refusal on a character
  without those feats. That flat-vs-refresh pair is the
  discriminating control.
- Stealth confound closed (#129 comment 7762444874): both
  toggling seats had Hide/Move Silently rank 0, so no
  disappear witness was possible from them; the toggle
  acceptance read was never the blocker, staging is.
- Search skill (6/07, skill 14, ground OBJECT_INVALID) was
  silent in both live legs (INTERACT.md lane-4;
  7760225980 search at a fixture chest under detect: no
  queue witness, no feedback). Recorded unproven, not
  failed: GUI search is detect mode, so UseSkill search may
  be a no-op verb. The search row therefore cannot flip on
  the skill send alone; see the flip bar below.

## Acceptance witness, now in code

`PlayerSession.toggle_mode_witnessed(mode, object_id=None,
timeout=6.0)`; `player_toggle_mode` uses it (new optional
`timeout` arg) and reports the read instead of send-only.

- Baseline before send: (5, 1) message count and the own
  object-stream entry update count.
- **Witnessed (basis `own_entry`)**: self toggle, the own
  entry refreshes within the timeout. A bare stream delta
  with no own-entry refresh is contamination (another
  creature moving) and is reported as stream delta, not
  witnessed.
- **Witnessed (basis `target_entry`)**: targeted toggle
  (counterspell on another caster), the `object_id` entry
  refreshes. The watched entry is always the toggle
  target, never the own entry for a targeted toggle - an
  own-entry refresh during a targeted toggle is
  contamination, and `own_updates_delta` is None in that
  case so it cannot be misread as the watched entry. If
  the target entry is absent from the stream at baseline,
  the result carries an explicit `witness_limit`: only
  its appearance/refresh can witness, and a flat read
  does not distinguish refusal from an unwatched target.
  `target_updates_delta` is a true window delta:
  appearance-anchored (1 for the appearance plus refreshes
  after first sight) when the entry was absent at
  baseline, never its lifetime update total.
- **Witnessed (basis `stream_only`)**: own oid unknown
  (self toggle), so a stream delta is the weaker
  fallback; the basis names it.
- **Not witnessed**: flat watched entry. Consistent with
  the silent feat/skill-gate refusal (power_attack /
  expertise pattern); not proof the send was dropped at
  the wire gate.
- **Timeout**: seconds to watch, default 6, capped at
  60; `timeout=0` checks once without waiting.
  Non-numeric, negative, bool, non-finite, or over-cap
  timeouts are refused (ToolError at the tool layer,
  ValueError in session) before anything is sent.
- Acceptance is **not** mode-state proof (state is unparsed;
  no mode-state parser exists) and **not** effect proof. It
  separates "server took the toggle" from "server silently
  refused it" in one call, which is what the seat batch
  previously did by manual snapshot diffing.

Tests: `tests/test_missing_verbs.py` pins silence,
contamination (stream moves, own entry does not), own-entry
acceptance, the stream-only fallback, timeout=0 /
bad-timeout refusal, targeted target-entry witnessing
(own refresh alone does not witness), and the
absent-target witness limit.

## Mode-state diff surface (#281 desk pin)

Acceptance counts alone could not pin mode state: the
accepted refresh live was the own position record, and
position-only (mask 0x07) records are excluded from
`object_update_events` (anti-flood), the stream entry
retained no `record_hex`, and the toggle result
returned counts only — so the on/off record diff was
lost to the next movement update, a detectable
appearing during a detect toggle left no attributable
marker, a stealth perceiver saw only a silently popped
entry, and a PlayerUpdate riding the toggle could not
be told from one that predated it. Now:

- Stream entries retain `last_record_hex` beside
  `last_mask` / `position_opaque_hex` / `ff_group_hex`.
- `toggle_mode_witnessed` results carry
  `entry_before` / `entry_after` / `entry_records`
  (each watched-entry state observed in the window;
  `entry_records_truncated` names poll-cadence loss),
  `appeared_object_ids` / `disappeared_object_ids`,
  and Delete / PlayerUpdate totals bracketing the
  send. `player_toggle_mode` text renders the
  before/after mask/opaque/ff/record diff.
- Delete tombstones: perception snapshot carries
  `stream.object_stream_deletes` (last 20: oid,
  was_present, age) plus
  `object_stream_deletes_total`; both perception
  tools render them. Stealth lose = tombstone for
  the stealthed oid on the perceiver seat; reacquire
  = the entry returning.
- Pins: `tests/test_mode_toggle_witness_surface.py`
  (fails pre, passes post).

Candidate mode-state carriers in the diff, in order:
position-group opaque 3 bytes, mask bits outside
0x47, ff group, a PlayerUpdate mask/rest change
(samples total brackets the send). A byte that flips
on toggle-on, flips back on toggle-off, and stays
flat through the feat-gated refusal control is the
parse pin; anything else is movement noise.

## Flip bars (effect witnesses still owed, staging-gated)

Staging (deploy-window step 11b): rogue/trap rig
Hide/MS/Search 4 staged for stealth/search, parry
ungated; power_attack/expertise feats are on no seat,
so a combat-modes flip on parry effect alone is a
coordinator/census call named in the recount. Abort
conditions from #129 comment 7765139578 apply
unchanged. Exact order per mode: baseline perception
(entry record + deletes/PlayerUpdate totals), toggle
on (acceptance + entry diff + appeared/disappeared),
effect read, toggle off (acceptance + diff reverts),
effect reverts. One mode at a time; do not walk
between on and off (movement overwrites the position
record and confounds the opaque-byte diff).

- **Combat modes**: feat-bearing seat (parry is ungated;
  power_attack feat 28, expertise feat 389 per protocol.py
  mode table). Per mode: acceptance witness on, then effect
  — parry/expertise AC or attack delta in (18, x)
  combat-chat against a valid hostile, power_attack damage
  delta — then toggle off, acceptance witness again, effect
  reverts. Capture raw (5, 1) frames in the same window so
  a mode-state parse can be pinned from the evidence.
  Acceptance alone, or a flat refusal read, does not flip.
- **Search mode**: staged detectable trap/secret in range
  of a Search-rank seat. Leg 1 detect mode on: acceptance
  witness plus detection feedback or the detectable
  appearing in perception. Leg 2 UseSkill search (14) at
  the same staging, detect off: if it stays silent while
  leg 1 detects, record search skill as no-op and flip the
  row as documented contract (detect mode is the search
  verb), census row stating that contract. If leg 2
  detects, flip on that effect. Neither leg alone without
  the detectable staged flips anything.
- **Stealth** (acceptance leg only here): Hide/Move
  Silently seat plus a perceiver seat; acceptance witness
  on, perceiver lose/reacquire is the flip witness per
  #129. Toggle acceptance on a rank-0 seat proves nothing
  about stealth and must not be quoted as progress on the
  row beyond the send path.

No census flip on this landing: census stays 40 works /
11 partial / 2 missing / 2 not exercised until an effect
witness above lands, flipping one row at a time with the
recount stated in that PR (each row alone from the
current floor: 40/11 -> 41/10; all three: 43/8).
