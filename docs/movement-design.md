# Movement design pass: how a protocol seat walks

**Date:** 2026-12-03. **Status:** design only — implementation
is gated on the chat-frame witness re-test (build order step 1)
and on the perception slice (step 2). Written for the MCP
workstream build order Saskia posted 2026-12-03 (witness
re-test → perception → movement → DM calibration against the
5121 module). Builds on the Dec 1 protocol survey
(`COMMANDS.md`, rougaroux `docs/nwn-dm-client-research.md`).

**Method:** static analysis of the same symbol-rich client
binary the Dec 1 survey used (`nwmain-linux`, build 8193.37):
the `CNWCMessage::SendPlayerToServerInput_*` senders, their
callers, and the matching server handlers linked into the same
binary (`CNWSMessage::HandlePlayerToServerInput*`). Plus
behavioral evidence from the Cycle #1 paired run on the spike
(2026-12-03, GUI client): click-to-move around the entry-hall
archway, walk-through area transitions, the Entry Portal
dialog jump, and party movement led by hand. Constructions are
described in our own words; no decompiled code is reproduced.
Everything wire-shaped below is **construction-verified against
the binary, not yet live-verified** — the verification plan in
§7 is how each claim gets its live proof.

## 1. The headline: the client sends destinations, the server walks

Player movement is **major 6 (Input)**. The real client does
not stream positions or path steps. A ground click becomes one
message — *walk to this point* — and the server computes the
path and moves the creature. The server handler
(`HandlePlayerToServerInputWalkToWaypoint`) reads the body,
fetches the player's game object and its area, and drives the
server pathfinder (`CPathfindInformation`); the creature's
motion then reaches every client through the ordinary object
update stream.

Three consequences for a protocol seat:

- **No client-side pathfinding is required for v1.** We send
  destinations; the engine's pathfinder handles doors,
  walkmesh, and dynamic obstacles exactly as it does for a
  human click. This is the single biggest scope saver in the
  movement slice.
- **Movement is asynchronous.** Sending the verb starts a
  server-side action; arrival, blockage, and interruption are
  observed after the fact through perception (own position
  over time), not acknowledged by a reply message. The MCP
  verb must therefore be *send + watch + report*, with a
  timeout and a stuck detector (§5).
- **The action queue is real.** Movement competes with dialog,
  combat, and use actions in the creature's server-side action
  queue. The wire carries queue flags (below), and
  `CancelAction` exists precisely because queued actions need
  recalling.

## 2. The movement family (major 6)

Wire forms are body fields in write order, per the survey's
conventions (`COMMANDS.md` "How to read this document").
`FLOAT` writes here are 32-bit; `BYTE`/`WORD` widths are the
bit counts passed to the write helpers.

| Message | Sender | Body | What it does |
|---|---|---|---|
| (6, 1) | `Input_WalkToWayPoint` | OBJECTID, FLOAT×3 (x, y, z), BYTE(8), BOOL, BOOL, BYTE(8), OBJECTID | Click-to-move: walk to a point (or to an object, see below). The primary movement verb. |
| (6, 1) group form | `Input_WalkToWayPointGroup` | same head + object-group list | Same walk issued for a controlled group (party/possession). Out of scope for v1. |
| (6, 29) | `Input_DriveControl` | FLOAT×2, OBJECTID, WORD(12), BYTE(8), BYTE(8) | Held-key direct drive: a heading vector plus drive state, resent while keys are held. |
| (6, 33) + (6, 34) | `Input_AbortDriveControl` | — (pair of empty-body sends) | Ends a drive-control session. |
| (6, 27) | `Input_FollowMe` | OBJECTID, INT −5 (constant) | Follow a creature. The constant is part of the wire form, not a parameter. |
| (6, 28) | `Input_TurnOnSpot` | FLOAT×2 (x, y) | Face a point without moving. |
| (6, 38) | `Input_TileAction` | OBJECTID, FLOAT×3, INT(32) | Act on a tile/point (the ground-targeted action path). |
| (6, 20) | `Input_CancelAction` | WORD(16), WORD(16) | Cancel queued action(s) by action id pair. |
| (6, 8) | `Input_Dialog` | OBJECTID | Start dialog with a creature — the server walks the PC into talk range first. |
| (6, 11) | `Input_UseObject` | OBJECTID, BOOL, BOOL | Use a placeable/door — likewise approach-then-act server-side. |
| (6, 5) | `Input_Examine` | OBJECTID | Examine (already mapped in the survey §7). |
| (6, 2) | `Input_Attack` | OBJECTID | Attack a creature — approach-then-act. (A group form rides major 38 with an object-group list.) `Input_UseFeat`/`UseSkill`/`CastSpell` are siblings; combat is not v1 movement scope. |
| (6, 26) | `Input_AlwaysRun` | BOOL | Run/walk preference toggle. |

Field semantics that are **strongly indicated but not yet
live-proven**:

- WalkToWayPoint's first OBJECTID is read by the server
  handler immediately before it fetches the creature's current
  area — consistent with an **area oid** the server validates
  against where the creature actually stands. The trailing
  OBJECTID is the **walk-to-object target** (invalid/none for
  a plain ground click); the door default-action caller
  (`PerformDefaultActionOnDoor`) drives the same sender with a
  door's position, which is the walk-then-use pattern.
- The BYTE/BOOL/BYTE flag triple in (6, 1) carries the queue
  and gait options the GUI offers (replace vs append to the
  action queue; run vs walk). That queueing is a real input
  dimension is corroborated next door: `Input_Attack` reads
  the shift key (`IsModalKeyDown_Shift`) before sending.
  Exact bit meanings are indeterminate from the sender
  alone; §7 pins them by diffing GUI captures (plain click
  vs shift-click queue vs run toggle) against spike
  behavior.
- DriveControl's FLOAT×2 is a heading (x, y), not a position;
  the WORD(12) and BYTE pair carry drive state (speed/keys).
  Direct drive is a *held state*, not a destination: it needs
  periodic resend and an explicit abort. **Recommendation:
  v1 ships destination movement only** (§5); DriveControl is
  a later slice for fine positioning if a test ever needs it.

## 3. Approach-then-act: dialog and use are movement too

`Dialog`, `UseObject`, `Attack`, and their kin do not require
the PC to already be in range: the server queues *move into
range, then act*. Cycle #1 showed the human version of this
constantly (click the stone, click Ironhelm, click the
portal — the client walks, then the dialog opens).

For the protocol seat this means **talk and use verbs inherit
movement for free**, provided perception can supply the target
oid. `pc_talk_to` (the paired-run unblock) is therefore:
resolve target oid from perception → send (6, 8) → watch for
the dialog stream (major 13) or a stuck/timeout report. No
separate "walk to NPC" step should be hand-rolled in v1;
hand-rolling it would fight the server's own approach logic.

## 4. Crossing areas

Area changes are server-driven. The PC walks into a transition
trigger (or a script jumps it — the Entry Portal dialog, the
DM `jump` verb, a portal placeable), and the server streams
the new area: `HandleServerToPlayerArea` (major 4) on the
client, `SendServerToPlayerArea_ClientArea` on the server,
carrying the area identity and the entry position. The client
answers **(4, 3) `Area_AreaLoaded`** (empty body) once it has
the area, and object updates for the new area follow.

What the protocol seat must do:

1. **Detect the area change in the stream** (major 4), record
   the new area oid/resref and the streamed entry position.
2. **Send (4, 3)** promptly; the server treats the client as
   loading until it does.
3. **Re-acquire perception** for the new area (object list,
   own position) before issuing further movement — oids and
   positions from the old area are void.
4. **Treat script jumps and walk transitions identically.**
   Cycle #1's portal misclick (Eltharion jumped to the
   riverbank by the Entry Portal dialog) produced the same
   area-change stream as a walked transition. A
   `pc_cross_transition` verb is therefore *move to the
   transition object/point, then wait for the area-change
   stream*, never *assume the crossing happened*.

Movement orders issued against the wrong area (stale area oid
after a crossing) are expected to be dropped or refused
server-side; the verb layer must re-read current area from
perception at send time, not cache it.

## 5. Proposed MCP verbs (v1)

All verbs are **send + watch + report**: they return when the
watch concludes (arrived / blocked / interrupted / timed out),
with the observed end position. Defaults below are proposals
for Saskia's call, not settled values.

- `pc_move_to(x, y, z=0, run=false, queue=false, timeout=30s,
  arrive_radius=1.0m)` — sends (6, 1) with the current area
  oid and no target object. Watches own position: *arrived*
  when within radius of the destination; *stuck* when
  position stops changing for ~3 s while still outside the
  radius (path failed or body-blocked); *interrupted* when
  an area change or combat state intervenes. `queue=true`
  appends instead of replacing the current action (flag
  mapping per §7).
- `pc_move_to_object(oid, ...)` — (6, 1) with the target oid
  set; arrival radius is the object's interaction range as
  observed, not a fixed distance. Prefer the approach-verbs
  (§3) when the goal is talk/use rather than proximity.
- `pc_follow(oid)` / `pc_stop()` — (6, 27) to follow;
  `pc_stop` sends `CancelAction` for the current movement
  action (action-id source: the action feedback stream,
  pinned in §7). Follow is a standing order: the verb returns
  once following is observed (distance closing/holding), and
  a later `pc_stop` or any new movement verb supersedes it.
- `pc_turn_to(x, y)` — (6, 28). Cheap, immediate; useful
  before screenshots and talk.
- `pc_cross_transition(oid_or_point, timeout=60s)` —
  `pc_move_to_object`/`pc_move_to` into the transition, then
  wait for the major-4 area-change stream + send (4, 3) +
  confirm new-area position. Reports the destination area
  resref and entry position; *failed* if the walk completes
  without an area change (transition not actually entered).

Explicitly **not** in v1: DriveControl steering, group walks,
combat positioning, path preview. The server pathfinder is
the path preview.

## 6. The perception contract (step 2 dependency)

Movement cannot be built before perception supplies, at
minimum:

- **Own identity:** the PC's oid and current area oid/resref,
  maintained across area changes (§4).
- **Own position, streamed:** position updates for the PC at
  a cadence tight enough for arrival/stuck detection (~2 Hz
  or better while moving). The chat parser already surfaces
  speaker positions; movement needs the creature/object update
  stream parsed for the PC and nearby objects.
- **Object directory:** oid → (resref/tag, position, kind)
  for creatures, doors, placeables, and transition triggers
  in the current area — the target space for
  `pc_move_to_object`, `pc_follow`, and the approach-verbs.
  The DM seat's `area_snapshot` is the calibration reference
  (build step 4), not a substitute: the player seat must see
  what a player sees.
- **Action feedback:** whatever stream reports queued/current
  actions and their ids, so `CancelAction` and interruption
  detection have something to read.

If perception lands thinner than this, movement v1 degrades
gracefully: `pc_move_to` needs only own position + area oid;
object verbs wait for the directory.

## 7. Verification plan (spike, DM-witnessed)

Preconditions: witness re-test (step 1) green; spike free or
Saskia's explicit call to test alongside a crew session; DM
seat connected as witness (`area_snapshot` / `inspect` for
ground-truth positions). Each step records the wire bytes
sent and the DM-observed result; a step passes only when the
DM witness and the player seat's own perception agree.

1. **Flag pinning (GUI diff).** With the GUI client on the
   spike, capture (6, 1) bodies for: plain click, shift-click
   (queue), run-mode click, click on a door, click on a
   creature. Diff the flag triple and trailing oid. This
   settles §2's indeterminate fields from the real client's
   own mouth.
2. **First walk.** Protocol seat sends (6, 1) to a point 5 m
   away in the entry hall. Pass: DM snapshot shows the PC at
   the destination (± arrival radius); seat perception agrees.
   Negative control: same send with a deliberately wrong area
   oid — expect no movement (proves the area validation).
3. **Stuck honesty.** Walk to a point inside a wall/closed
   door line. Pass: verb reports *stuck* with the end
   position, does not hang, does not claim arrival.
4. **Approach-then-act.** From 10 m away, (6, 8) Dialog on a
   talkable NPC. Pass: PC walks into range and the dialog
   stream opens — the `pc_talk_to` proof.
5. **Follow + stop.** `pc_follow` a walking party member for
   ~15 s, then `pc_stop`. Pass: distance holds while
   following; PC halts within a step of the stop.
6. **Crossing.** `pc_cross_transition` through the Entry
   Portal arch to Market Square and back. Pass: area-change
   stream observed, (4, 3) sent, new-area perception live,
   DM confirms area + position on both sides. Also confirm
   location persistence saves the new area (the save-on-
   transition fix rides the same test).
7. **Queue + cancel.** Queue two walks (`queue=true`), cancel
   mid-first-leg. Pass: second leg never starts; PC stops at
   the cancel point.

Failure at any step stops the ladder; the failing step's
bytes + DM witness go back into this document as a correction,
per the house rule that live results outrank constructions.

## 8. Open questions for Saskia

1. **Run default:** walk or run for `pc_move_to`? (GUI
   default is walk with run on toggle; test walks read better
   at walk speed, party movement wants run.)
2. **Arrival radius:** 1.0 m proposed. Tighter reads as
   fussy against server pathing; looser risks "arrived"
   reports that leave the PC short of a trigger.
3. **DriveControl in v1?** Recommendation: no (§2). It buys
   fine positioning at the cost of a held-state loop; nothing
   in the Arc 1 test script needs it yet.
4. **Blocking vs async verbs:** §5 proposes blocking-with-
   timeout. If the paired-run harness wants fire-and-forget
   with a separate `pc_wait_arrived`, say so and the verbs
   split.

## 9. What this design deliberately does not claim

- No live movement has been sent by the protocol seat yet;
  every wire form above is binary-verified only.
- The (6, 1) flag triple and DriveControl state fields are
  mapped by position, not by meaning, until §7 step 1 runs.
- Client-side prediction (the GUI client visibly starts
  moving before the server confirms) is a rendering concern
  the protocol seat does not need: perception reads the
  server's own position stream, which is the truth the DM
  witness also sees.
