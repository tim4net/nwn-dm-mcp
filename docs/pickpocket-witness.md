# Pick-pocket transfer witness (#105)

Census row: `pick pocket` PARTIAL — queue witness +
feedback 150 (detected) observed 2026-12-16, no
successful transfer yet. This doc is the desk pin for
the bracket; it flips nothing. The row flips only on a
live successful transfer.

## Surface

`player_use_skill {skill: pickpocket, object_id,
x/y/z}` (wire 6/07, skill 13) routes through
`pickpocket_witnessed` (session.py), a wrapper over the
generic `_effect_witnessed` bracket (#282):

- Own-inventory bracket: R/I repository union snapshot
  by oid before the send, diffed after the effect
  window — `inventory_gained` / `inventory_lost` with
  name and tag before/after. Diff is by oid across the
  union, so an R->I equip move is neither gain nor
  loss. C/M/c/m tags are excluded (own inventory is
  R/I only).
- Unseen baseline is not empty baseline: if R/I never
  streamed before the fire, gained/lost read `None`
  (unknown) with a `witness_limit`, never every post
  item as gained. Fire order: `player_inventory
  {action: read, refresh: true}` before firing, again
  after as a separate caller step; never gui-refresh
  inside the effect window.
- Feedback classification per new server text:
  `observed` (57 `SKILL_PICKPOCKET_TARGET_BROKE`, 150
  `SKILL_PICKPOCKET_ATTEMPT_DETECTED`, pinned in
  `FEEDBACK_NAMES`), `predicted` (4/5/46/47/48 in
  `PICKPOCKET_PREDICTED_FEEDBACK`, protocol.py; the
  staging_specs literal must agree, test-asserted), or
  `other`. A predicted name never overwrites
  `feedback_name` — an id is promoted into
  `FEEDBACK_NAMES` only when observed live.
- `success` is always `None`. Queue witness + feedback
  prove send/attempt only, not a transfer. A repository
  gain inside the window is the in-session hint; the
  saved `.bic` after logout (item + gold — no surface
  reads own gold) is the hard witness.

Other skills keep the generic bracket unchanged.

## Live legs still owed

Successful transfer vs a lower-Spot non-hostile target
carrying a known pickpocketable item + gold: baseline
refresh, bracket recorded, post refresh, logout `.bic`
diff for item and gold, raw (18, 0x0B) payloads every
attempt, pin 4/5/46/47/48 only when observed. Rig and
fire order: `docs/pickpocket-rogue-rig.md`,
`tools/staging_specs.py` `PICKPOCKET_FIRE_ORDER`.
Store-identify control leg (the other half of #105)
still owed; its bracket landed earlier
(`docs/identify-witness.md`).
