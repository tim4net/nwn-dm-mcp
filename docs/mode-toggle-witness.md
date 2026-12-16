# Mode-toggle witness contract — combat modes, search (detect), stealth acceptance

Census rows in scope (#129): **combat modes**, **search mode**,
and the acceptance leg of **stealth**. All three stay PARTIAL
until the effect witnesses below land live; this doc plus
`toggle_mode_witnessed` close the desk gap that was actually
open: the demonstrated acceptance discriminator was not in
code, and the tool text still claimed no witness exists.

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
absent-target witness limit. Authored, not run in the
landing sessions (fetched-code execution gate); run with
the deploy-window test gate.

## Flip bars (effect witnesses still owed, staging-gated)

Staging constraint (#129 comment 7765139578): held seats
carry none of the required feats/ranks and no vault
character carries knockdown/disarm; these legs piggyback
only when a feat/ranks seat is staged before the window.
Abort conditions from that comment apply unchanged.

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

No census flip on this landing: census stays 36 works /
13 partial / 4 missing / 2 not exercised until an effect
witness above lands, flipping one row at a time with the
recount stated in that PR.
