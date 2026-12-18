# Flee — composition verdict + break-combat witness (#279)

Date: 2026-12-18 (15:10 CT open-loops Lane A, Batch 0
desk only; no seat driven, nothing deployed).
Census: flee stays PARTIAL at 55 = 40 works /
11 partial / 2 missing / 2 not exercised. This pin
flips nothing; the live break-combat witness is owed.

## Verdict: composition, not a distinct verb

Already desk-pinned 2026-12-16 (#129 comment
7761248079); #279 as filed still said UNKNOWN, which
was stale. Re-verified at main cae5413:

- No flee builder, session method, or MCP tool exists.
  The pinned (6, x) input builders are walk, follow,
  turn, DriveControl, abort-drive, attack, examine,
  dialog, use, door, lock/unlock, toggle-mode, feat,
  skill, use-item, rest, cast, memorize — no flee,
  disengage, or clear-actions verb.
- The only flee-named send is QuickChat (22, 0)
  voice_id 7 (VOICE_CHAT_FLEE), live-verified
  2026-12-16 by observer bark (#129 comment
  7776267852). That is a voice line, not locomotion,
  and does not witness this row
  (docs/quickchat-builder-spec.md).
- Break combat + move away is one DriveControl
  (6, 0x1D) leg: the handler
  (HandlePlayerToServerInputDriveControl @0x65a3b0)
  ClearAllActions on pass, then queues action 51,
  which the server executes itself (SetPosition at
  walk/run rate). ClearAllActions is what drops the
  queued attack node. AbortDriveControl (6, 0x21)
  only removes the Drive node; it is not a combat
  break by itself. Wire WalkTo (6, 1) starves on
  client locomotion and bridge player_move is
  serialized/minutes-late, so neither is the flee
  witness leg.

## Witness surface gap found and closed desk-side

The break-combat read is: position moves away from
the attacker, actor attack action-state records
stop, and no re-engage record naming the attacker
appears during/after the drive. That was not
readable from the tool surface:

- `object_update_events` (mask-0x40 / unknown-mask
  (5, 1) action-state records, retained since #278
  with record_hex / ff_group_hex) were exposed in
  neither `perception_snapshot` nor the
  `player_perception` / DM perception tool text.
- `drive_to` returned no before/after markers, so a
  record seen after a drive could not be told apart
  from one that predated it.

Now: perception snapshot carries
`stream.object_update_events` (last 20 summaries:
actor, mask, action_target_id, candidate bytes,
age) plus `object_update_events_total`
(connection-wide, so deque eviction is
gap-detectable); both perception tools render the
last 10 as action-state witness lines. `drive_to`
results carry `witness`: action-event and
server-text totals before/after, the action events
that arrived during the drive, and a truncated flag
if eviction shrank that list. `player_drive` tool
text reports the markers. Pins:
tests/test_flee_witness_surface.py (fails pre,
passes post).

Stale text corrected in the same pass:
`player_drive` description claimed the area oid
resolves from the area_object stream record and
word/byte defaults were zeroed/unpinned; the
live-proven form resolves the (4, 1) ClientArea oid
masked, word is heading degrees x10, byte2 1
engages locomotion. The DriveControl builder
docstring said not yet live-fired; it has been
since 2026-12-12.

## Live witness recipe (owed, hostile staging)

Batching unchanged: after knockdown/disarm staging
exists (#282), hostile batch last, single driver.

1. Stage actor in melee with a hostile; combat
   traffic flowing. Baseline: `player_perception`
   both seats (actor/attacker positions, action-state
   total, server-text total), HP noted.
2. Fire one `player_drive` to a point at least
   15 m away from the attacker. No stacked moves;
   abort + drain first if any prior drive queued.
3. Pass read, all from tool output: drive outcome
   arrived (or end position materially farther from
   the attacker than start), witness
   action_events_during contains no actor event
   naming the attacker, server texts show no new
   actor attack line after the drive start, and a
   post-arrival `player_perception` 10-20 s later
   still shows no new actor action event naming the
   attacker (no re-engage without input). Attacker
   pursuit is recorded separately; it does not fail
   the actor break-combat read.
4. Fail shapes: stuck drive with correct area oid
   is a drive/gate defect, not a flee verdict; a
   during/after actor event naming the attacker, or
   actor attack text resuming after arrival, is
   re-engage — row stays PARTIAL and that fact gets
   pinned instead.

Flip rule: on the pass read, census row flips
partial -> works as a documented composition
(ClearAllActions via DriveControl + server-executed
drive-away), contract stated in the row, recount
arithmetic stated in the flip PR. Until then flee
stays PARTIAL and #279 stays open.
