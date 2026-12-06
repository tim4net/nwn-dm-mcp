# Interaction verbs: examine / use / open — first pass

**Date:** 2026-12-06
**Status:** wire map derived from the server binary and
cross-checked against the published message registry; **no
builder is implemented yet** and nothing here has been sent
live. This is the first pass for the lane TESTING.md lists
as a known gap ("Interaction verbs (examine / use / open)
… have no protocol path yet").

**Method** (the level-up lane's, reused): the dispatcher
and case bodies were read out of the spike's `nwserver`
binary (build 8193.37, symbols intact) — jump-table decode
plus per-case read sequences — and every identification
was then cross-checked against niv's published
`nwn-message.py` registry (`src/nwn_message/messages/
input.py`), whose field lists are an independent read of
the same protocol. The two agree on every verb below.
The production tap was not touched; no traffic was
generated.

## What exists today

Nothing. The client's major-6 (Input) builders are the
movement trio only — WalkTo (6, 0x01), Follow (6, 0x1B),
TurnOnSpot (6, 0x1C) — and no session method or MCP tool
sends an interaction verb. COMMANDS.md §7 had already
found the client-side examine sender
(`SendPlayerToServerInput_Examine`, (6, 5), OBJECTID);
this pass adds the server half and the rest of the
family.

## The dispatcher

`CNWSMessage::HandlePlayerToServerInputMessage`
@0x6655b0 dispatches minors 0x00–0x26 through a
relative-offset jump table at 0xb4d76c. Decoded in full;
the entries this lane verified by read sequence (and
which the published registry names identically):

| Minor | Verb (registry name) | Handler evidence |
|---|---|---|
| 0x01 | WalkToWayPoint | delegates to `HandlePlayerToServerInputWalkToWaypoint` @0x65a940 |
| 0x02 | Attack | OBJECTID |
| 0x03 | ChangeDoorState | OBJECTID + WORD → `AddCloseDoorAction` (see Open) |
| 0x05 | **Examine** | OBJECTID only (see below) |
| 0x06 | UseFeat | WORD + WORD + OBJECTID (+Vec3 if target invalid) |
| 0x07 | UseSkill | BYTE + BYTE + OBJECTID + Vec3 |
| 0x08 | Dialog | OBJECTID only — direct conversation start |
| 0x09 | UseItem | item OBJECTID + BYTE-prefixed optional fields |
| 0x0A | ToggleMode | BYTE mode (+OBJECTID when counterspell); handler calls `CNWSCreature::ToggleMode` |
| 0x0B | **UseObject** | OBJECTID + BOOL + BOOL (see below) |
| 0x0C | UnlockObject | OBJECTID only |
| 0x0D | Rest | empty body |
| 0x0E | LockObject | OBJECTID only (the lock path calls `CNWSObject::AddLockObjectAction`) |
| 0x12 | CastSpell | DWORD spell + 4 BYTEs + conditional target/Vec3 + WORD (block @0x6656a0) |
| 0x16 / 0x17 | MergeItem / SplitItem | OBJECTID pairs / OBJECTID + WORD |
| 0x1B | AssociateCommand | OBJECTID + INT (the project's "FollowMe" is this verb with command −5) |
| 0x1C | TurnOnSpot | FLOAT + FLOAT |
| 0x25 | TargetSelected | OBJECTID + Vec3 |

Every case the handler implements follows the family
pattern the shipped verbs already taught us: reads from
the byte stream, then `MessageReadOverflow()` and
`MessageReadUnderflow()` must both return 0 or the
message dies silently — so the counted body must be
exactly consumed, bit-region byte included.

## Examine — (6, 0x05)

Handler case @0x666b38:

1. `ReadOBJECTIDServer()` — the target. Nothing else is
   read from the byte stream.
2. Overflow and underflow must both be 0.
3. The object is resolved through the game-object array
   and the handler dispatches on its **internal type
   byte** (object + 0x0c), values 5–10 via a second jump
   table at 0xb4d824:
   - 5 (creature) → `SendServerToPlayerExamineGui_
     CreatureData`
   - 6 (item) → `CNWSCreature::UseLoreOnItem(target)`
     (the lore/identify roll), then `…_ItemData`
   - 7 → a `CNWSCreature::UseSkill(2, 102, target, …)`
     path — the trap-flavoured examine; no ExamineGui
     sender on this branch
   - 8 → the answer is composed as two strings and sent
     back as a channel-5 chat message
     (`SendServerToPlayerChatMessage`) — the fallback
     for types with no examine panel
   - 9 (placeable) → `…_PlaceableData`
   - 10 (door) → `…_DoorData`

The reply is **immediate** — no action is queued and the
creature does not walk anywhere. All five ExamineGui
senders ride major **0x1B** with a per-type minor
(constants read at each sender's `SendServerToPlayer
Message` call):

| Reply | (major, minor) |
|---|---|
| ItemData | (0x1B, 0x02) |
| CreatureData | (0x1B, 0x03) |
| PlaceableData | (0x1B, 0x04) |
| TrapData | (0x1B, 0x05) |
| DoorData | (0x1B, 0x06) |

Each reply body opens with `WriteOBJECTIDServer(target)`
and a `WriteBOOL`, then per-type fields (names,
descriptions, state) — the per-type layouts are **not**
decoded yet; that is parse work for the build pass, and
the frame census a probe produces is the fixture source.
(The same senders are also called from
`CNWSCreature::AIActionExamine` — the queued/script
examine path — so a (0x1B, x) frame is an examine answer
whichever door produced it.)

**Wire form (hypothesis, family-consistent):**
`build_message(0x06, 0x05, OBJECTID + b"\x00")` — the
length-fielded form with the trailing bit-region byte,
exactly like the party and movement builders. The byte
is structural (the boundary rule leaves the last counted
byte to the bit region); examine reads no bits from it.

## Use — (6, 0x0B)

Handler case @0x6661f0. Read sequence, in order:

1. `ReadOBJECTIDServer()` — the target.
2. `ReadBOOL()` — first bit.
3. `ReadBOOL()` — second bit.
4. Overflow and underflow must both be 0.

The published registry names the two bools, in read
order: **`close_inventory`**, then **`left_click`**. The
handler's behaviour matches those names:

- If **left_click** is set, the server first builds a
  `CScriptEvent` of type **0x2a** and signals it on the
  target through `CServerAIMaster::AddEventDeltaTime`
  (target oid + the actor's oid) — the module-visible
  click event — and *then* falls through to the plain
  path below. A radial/keyboard use (left_click clear)
  skips the signal.
- If **close_inventory** is set, a flag DWORD in the
  creature's UI-state chain is set to 1 before queueing
  (client bookkeeping the server tracks; immaterial to
  a protocol seat, but the bit must still be placed
  correctly).
- Plain path: `CNWSCreature::ActionManager(2)`, then
  `CNWSObject::AddUseObjectAction(target_oid)`
  @0x571d40. The queued action (`AIActionUseObject`
  @0x582130) is what walks the creature to the object
  and fires its used/open behaviour — conversations,
  placeable OnUsed, door open — exactly the machinery
  a GUI click drives.

Two properties make this verb friendlier than WalkTo:
the case performs **no area-object validation** (the
WalkTo blocker — nothing in the read path needs an
area oid or any other state a protocol seat lacks), and
it never resolves the target itself, so a stale or
invalid oid degrades to a queued action that no-ops,
not a handler fault.

**Wire form (hypothesis):** `build_message(0x06, 0x0B,
OBJECTID + bit byte)`, the two bools riding the trailing
bit-region byte under the ReadBOOL model the tell lane
ground-truthed (first-read bit at mask 0x80, second at
0x40):

| Intent | Bit byte |
|---|---|
| radial-style use, inventory untouched | 0x00 |
| **plain left-click use** (the GUI default) | **0x40** |
| close_inventory only | 0x80 |
| both | 0xC0 |

The bit *assignment* is the one unproven link in the
chain — read order is certain, the masks follow the
established bit-cursor model, and the probe below
settles it by witness, not by argument.

## Open

There is no separate open verb. A door is a Use target
(internal type 10, above): `AddUseObjectAction` on a
door is the GUI's open path. The dedicated door verb is
**ChangeDoorState (6, 0x03)**: handler case @0x666900
reads OBJECTID + a WORD animation selector, checks
overflow/underflow, and queues
`CNWSObject::AddCloseDoorAction(target, animation)`
@0x666965 after an `ActionManager` call. Which WORD
values mean open vs close (vs the door's other
animations) is unknown — the registry carries the field
but not the enum. Use-on-door is therefore the primary
route; ChangeDoorState is a refinement for when a seat
must drive a door *without* the use semantics (no
OnUsed, no click event).

Neighbours worth knowing: UnlockObject (6, 0x0C) and
LockObject (6, 0x0E) take a bare OBJECTID each, and
Dialog (6, 0x08) starts a conversation with a bare
OBJECTID — the direct route if a Use-driven
conversation ever needs a sibling.

## Captures: the negative result

No GUI interaction wire bytes survive anywhere checked:

- The production tap was armed 2026-12-04T02:21:56Z —
  **after** cycle #1 (Dec 3), when Lueur's Radial Use
  opened the Heroes' Stone conversation. Its hook list
  (rig/tap_prod.py) covers the chat, level-up, login and
  character-list handlers, the dispatcher, and
  `LoadCharacterStart` — never the Input handler. The
  capture log's handler census (chat 33, levelup 37,
  login 118, plus charlist/module entries) contains
  **zero** Input dispatches.
- The Dec 3–4 tapwork probe logs are protocol-seat frame
  probes; none records a GUI client's Input traffic.
- The only packet capture in the repo is the Dec 1 DM
  login spike.

So the layouts above rest on the server binary's read
sequences plus the published registry — the same
evidence class that solved tell by-id, which also had
no GUI capture. A genuine GUI Use/Examine capture is
still worth taking opportunistically (a tapped GUI seat
clicking the stone would pin the bit byte in one shot),
but the lane is not blocked on it.

## Still unknown

1. The Use bit-byte assignment (0x80/0x40 order) —
   hypothesis only, probe-settled.
2. The ExamineGui reply layouts per type (fields after
   the leading OBJECTID + BOOL).
3. ChangeDoorState's animation WORD enum.
4. Whether a protocol seat's Use inherits the WalkTo
   placement caveat in any form: the handler does not
   check placement, and `AddUseObjectAction` is
   placement-agnostic in its read path — but the queued
   action's walk-to-the-object leg runs through the
   same action machinery whose wire-walk half never
   answered. The seat must be **placed** (the shipped
   choreography) for the probe to mean anything.
5. What a Use-driven conversation looks like on the
   wire for a protocol seat (the dialog family was
   never recorded by our sessions; the frame census
   will show its major/minor whether or not we parse
   it yet).

## Probe plan (next pass)

All on the spike, from a placed throwaway protocol
seat, one variable at a time, server health watched
(the Dec 4 lesson: no raw-address breakpoints; the
production tap stays as it is — these probes witness
from the client side and the engine log):

1. **Examine first** (read-only, self-verifying):
   send (6, 0x05) at three targets in the Hall of
   Heroes — the Heroes' Stone (placeable), a creature,
   a door — taking each target's **live** oid from the
   seat's (5, 1) object stream, not the static
   directory. Witness: a (0x1B, 0x04/0x03/0x06) frame
   in the seat's census per target. Any reply at all
   proves the construction; the captured bodies become
   the parse fixtures.
2. **Use, bit sweep**: (6, 0x0B) on the stone with bit
   bytes 0x00, 0x40, 0x80, 0xC0 in separate attempts.
   Witnesses, in strength order: the conversation
   opening (dialog-family frames in the census), the
   module's journal grant for the stone conversation,
   and the creature's position closing on the stone in
   the location record (the action's walk leg). The
   variant that produces the conversation identifies
   left_click's mask; whether 0x80 changes anything
   observable separates close_inventory's effect.
3. **Use on a door**: same construction on a door oid;
   witness is the door's state change in the (5, 1)
   stream / a re-examine. Only then probe
   ChangeDoorState WORD values (small sweep: 0, 1, 2)
   against the same door.
4. Whatever the probes return, pin the byte fixtures
   in tests (the test_chat_captured.py pattern) before
   building `player_examine` / `player_use` on top.

Recommended build order when the probes land: examine
(reply parse is the only real work), then use (no reply
parse — fire and witness), then door state only if a
campaign need asks for it.
