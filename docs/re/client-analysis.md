# Workstream D — CLIENT binary send-side analysis (NWN:EE 8193.37)

Date: 2026-12-09 CT. Analyst: RE subagent (Saskia).
Binary analyzed: `nwmain-linux` (GOG, linux-x86), copy at `~/workspace/nwn-re/nwmain-linux`,
sha256 `6d19c39bc646af5ddbc333ff31797a4acd9019506bcb45ef1b93b1bd5925e700`, **not stripped** (full symbols).
`nwmain.exe` (win32, sha256 `3b7cb125…bec73a`) copied alongside, not needed — Linux symbols sufficed.
Originals on corsair untouched; analysis on VM copies only. No client was launched.

Note: the client binary also embeds the full server classes (`CNWSMessage::*`), so every
client send below is cross-paired IN THE SAME BINARY against its server handler — same code
workstream B is reading in `nwserver`. Addresses are client-binary VAs (PIE, file offsets = VA
for these sections in practice via objdump).

Labels: **[E]** = directly evidenced in disassembly. **[I]** = inferred from call sites/semantics.

## 0. Framing (applies to all three targets) [E]

- Core send: `CNWCMessage::SendPlayerToServerMessage(uchar major, uchar minor, uchar* buf, uint len)`
  @ **0x7f98d0**. It writes `buf[0]=0x70 'p'`, `buf[1]=major`, `buf[2]=minor`, then hands the
  buffer to `CNetLayer::SendMessageToPlayer(PLAYERID_SERVER, …)` @0x7f9a00.
- Body building: `CNWMessage::CreateWriteMessage(size_hint, 1, -1)`, a sequence of
  `Write*` calls, `CNWMessage::GetWriteMessage(&ptr,&len)`, then the send above.
  Send happens only when GetWriteMessage returns non-zero (all senders checked).
- `CNWCMessage::WriteOBJECTIDClient(uint)` @ **0x7d78a0** = append raw **little-endian u32**
  to the MAIN byte stream. [E]
- `WriteFLOAT(f, range_const, 32)` = full 32-bit float in main stream. [E]
- **`WriteBOOL` does NOT write into the main stream** — booleans accumulate in a separate
  bit region that GetWriteMessage appends after the main bytes (the seats' known
  "trailing bit-region byte"; first-read BOOL = bit 0x80, second = 0x40 per the
  ground-truthed UseObject model). [E for the split; bit order I, from UseObject]
- Server handlers require `MessageReadOverflow()==0 && MessageReadUnderflow()==0`:
  the counted body must be consumed EXACTLY, bit-region byte included. A body with
  BOOLs inlined as bytes desynchronises and is dropped whole. [E]

## 1. ATTACK — PRIORITY DELIVERABLE (complete, builder-ready) [E throughout]

### Client send function
`CNWCMessage::SendPlayerToServerInput_Attack(unsigned int targetOID)` @ **0x7ff5f0**.

### Wire construction (single target — the form a player seat must use)
```
message:  'p'  major=0x06  minor=0x02
body:     OBJECTID  targetOID        (4 bytes, LE u32, WriteOBJECTIDClient)
          — nothing else. No bit-region byte (no BOOLs are written).
```
- Buffer size hint at CreateWriteMessage = 4. [E @0x7ff603/0x7ff710]
- Caller: `CClientExoAppInternal::PerformDefaultActionOnCreature(CNWCCreature*)` @0x65e220,
  call site 0x65e358: `esi = [targetCreature + 0x8]` — i.e. **targetOID is the target
  creature's game ObjectID** (the full OID as the server issued it in the object stream),
  passed when the creature's default-action disposition check selects attack
  (creature +0x3a8 > 1 branch). [E]
- There is NO action-type constant, NO position, NO mode field in the message.
  Attack is not an action-queue node on the wire; the server creates the actions.

### Group variant (do NOT use from a normal player seat)
If Shift is held (`IsModalKeyDown_Shift()`) and the module's CObjectGroup
(module+0x190) has members, the same function instead sends
**major=0x26, minor=0x02**: body = OBJECTID target, then
`CObjectGroup::WriteToMessage(msg, 1)`, then `WriteBits(0,1)` (one trailing 0 bit). [E @0x7ff626-0x7ff775]
Server gate [E]: `HandlePlayerToServerGroupInputMessage` @0xb1db60 returns without
acting unless the player **is DM or** `CNWSModule::GetPlayerPartyControl()` is true
(@0xb1dbc4-0xb1dbed). A non-DM seat on a normal module gets silence — use (6,2).

### Server pairing (same binary; B should find identical code in nwserver)
`CNWSMessage::HandlePlayerToServerInputMessage(CNWSPlayer*, uchar minor)` @ **0xb275c0**,
jump table @0x134ad8c (minor ≤ 0x26). **Minor 0x02 → case @0xb288b0** [E]:
```
target = ReadOBJECTIDServer()
require !overflow && !underflow && creature != null
creature->AddAttackActions(target, 0, 1, 0)        // (oid, int=0, int=1, int=0)
creature->CombatRound->ClearAllSpecialAttacks()
```
Group minor 0x02 → case @0xb1f050 in the group dispatcher (table @0x134ab60):
reads a group list (DWORD count + OBJECTIDs), then per member creature
`GetTakesCommandsFromPlayer()` check → same `AddAttackActions(target, …)` +
`ClearAllSpecialAttacks()`. [E]

### Implementation recipe for player_attack (PR #37)
1. Build body = `struct.pack("<I", target_oid)`.
2. Send with the seats' existing message framing as major 6, minor 2
   (same length-fielded form as the working Examine (6,5) / UseObject (6,11) builders —
   both verified to follow this exact sender pattern: Examine @0x7ffce0 = (6,5)+OBJECTID;
   UseObject @0x7ffe50 = (6,11)+OBJECTID+2 BOOL bits).
3. Expect: server walks the PC to the target and attacks (AddAttackActions creates the
   move+attack actions server-side). No follow-up message needed; combat proceeds via
   the normal (5,1) object-update stream.
4. target_oid must be the creature OID exactly as received (roster/wire form as in
   chat/object-stream tails — do not invent or renumber).

## 2. MOVEMENT

Two distinct client paths exist. Both are major 6 (Input). Neither is an
action-queue node sent by the client — but note the server walk handler DOES create
a queue node (AddMoveToPointAction), see pairing below.

### 2a. Click-to-move: WalkToWayPoint (6, 1)
Send fn: `CNWCMessage::SendPlayerToServerInput_WalkToWayPoint(uint, float, float, float, uchar, int, int, uchar, uint)` @ **0x800390**. [E]
Body write order [E]:
```
OBJECTID  A                  (main stream)
FLOAT     x                  (full f32)
FLOAT     y
FLOAT     z
BYTE      B1                 (8 bits, main stream)
BOOL      F1                 (bit region)
BOOL      F2                 (bit region)
BYTE      B2                 (8 bits, main stream)
OBJECTID  C                  (main stream)
```
Main stream = 22 bytes; bit region = 1 byte (2 BOOLs) → **counted body = 23 bytes**.
⚠️ **Discrepancy vs the seats' current builder** (`protocol.py build_input_walk_to`):
it inlines FOUR "mid" bytes and appends a trailing zero → 25-byte counted body with the
BOOLs in the wrong stream. Under the exact-consumption rule (§0) the server handler
reads B1(main), F1(bits), F2(bits), B2(main), C(main) — the current builder's byte 17-18
are consumed as B2+C's first bytes, shifting C by 2 and leaving 2 unread bytes →
underflow check fails → **message dropped whole**. This is a concrete, evidenced
candidate root cause for "movement never executes" independent of any queue starvation.
Correct layout: `OID_A | f32 x,y,z | B1 | B2 | OID_C` (18…22 main bytes) + one
bit-region byte `(F1?0x80:0)|(F2?0x40:0)`.

Field semantics:
- A = an OID resolved inside `CClientExoAppInternal::WalkPlayerToPoint` @0x663950
  (call site 0x663c1c) from module/area state; server stores it in local later passed
  as AddMoveToPointAction arg3 and compares it against the creature's
  `CPathfindInformation +0x60` cache field. **[I: current AREA object id]** — matches
  the seats' design read ("area oid, validated against where the creature stands").
- x,y,z = destination (client pathfinds locally first; WalkPlayerToPoint runs
  `CNWCArea::TestDirectLine` and may substitute an intermediate waypoint). [E]
- C = WalkPlayerToPoint's own int parameter, passed as AddMoveToPointAction arg4 and
  compared server-side against `CPathfindInformation +0x28`. For a plain ground click
  the seats' OBJECT_INVALID (0x7F000000) is the plausible value. **[I: walk-to object /
  final waypoint object id; INVALID = plain ground walk]**
- B1, F1, F2, B2 = path/mode flags. Server: B2==1 sets `pathfind +0x19c = 1`;
  F1→AddMoveToPointAction arg5, F2→arg6, B1 and B2→trailing int args. Client call
  sites pass: B1 = a mode byte derived in WalkPlayerToPoint, F1 = (mode==2),
  F2/B2 from client drive/run state (app-internal +0x140 byte). **[I: gait/run and
  path-cache flags; all-zero except B2=0 is the safe plain-click construction —
  the flags tune pathfinding, they do not gate acceptance]**.
- Group form: `…WalkToWayPointGroup` @0x8004f0 = same body + object-group list,
  sent as **(0x26, 1)** — subject to the DM/party-control gate in §1. Don't use. [E]

Server pairing [E]: dispatcher minor 0x01 → `HandlePlayerToServerInputWalkToWaypoint`
@ **0xb1c950** (also a standalone symbol). Read order exactly mirrors the write order
(OBJECTID, FLOAT×3, BYTE, BOOL, BOOL, BYTE, OBJECTID @0xb1c99f-0xb1ca3f). Then:
creature's combat mode reset, `ActionManager(8)`, and
`AddMoveToPointAction(combatMode, Vector(x,y,z), A, C, F1, F2, …, B1, …, B2, …)`
@0xb1ce32. So a correctly-formed (6,1) DOES enqueue a move action server-side;
if seats see nodes "starve", check (i) the body layout bug above, (ii) A: if A does
not match the server's cached pathfind +0x60 / creature's area, the handler takes
the re-path branch (b1cb33/b1cd35) rather than the direct branch — a wrong A
degrades but the read-level drop is total only on size/stream mismatch.

Callers/triggers [E]: `WalkPlayerToPoint` (click-to-move, door default action
@0x65f1ba), `PerformLButtonDownAction` (group variant), and — importantly —
`UpdateDriveMode` (see 2b): drive mode ALSO emits (6,1) for its computed target point.

### 2b. WASD / DriveMode: DriveControl (6, 29=0x1D)
Send fn: `CNWCMessage::SendPlayerToServerInput_DriveControl(Vector const&, uint, ushort, uchar, uchar)` @ **0x800230**. [E]
Body [E]:
```
FLOAT   dir.x        (facing/move direction vector, x)
FLOAT   dir.y        (only x,y of the Vector are written)
OBJECTID areaOID
WORD    heading      (12 bits — quantized heading: caller computes
                      round(atan2(dir) in degrees × 10) @0x65fc1d-0x65fc5b [I on ×10 scale])
BYTE    driveFlags1
BYTE    driveFlags2
```
Caller: `CClientExoAppInternal::UpdateDriveMode()` @0x65f780, call site 0x65fcb5.
Args at the call [E]: Vector = player creature's orientation (creature+0x38..0x40);
areaOID = `creature's area object +0x118` (0x7F000000 if none); heading from current
facing; flag bytes from current key/drive state (values 1..3 derived from key combos).
Cadence [E]: UpdateDriveMode throttles re-sends — elapsed-time gate
`now - last < 0x3D08F µs (250 ms) → skip` @0x65f9e9, i.e. **≈4 Hz while driving**,
plus immediate sends on state change; a second 0x7A11F µs (500 ms) timer exists in
the same function for a related update.
Stop: `SendPlayerToServerInput_AbortDriveControl()` @0x800350 = **(6, 33=0x21)**,
empty body [E]; sent from `HandleInputEvent` and `TurnOffKeyboardModal` when drive
mode ends. A seat implementing WASD must send AbortDriveControl to stop, or the
server-side drive action persists.
Server pairing [E]: dispatcher minor 0x1D → case @0xb29220 →
`HandlePlayerToServerInputDriveControl` @ **0xb1c3c0**: reads FLOAT,FLOAT,OBJECTID,
WORD,BYTE,BYTE (mirror order @0xb1c41c-0xb1c47e), verifies the area OID against the
creature's current area, then `ClearAllActions()` + `AddDriveAction(heading, Vector, …)`
@0xb1c6cc. Minor 0x21 → case @0xb28870 → `HandlePlayerToServerInputAbortDriveControl`
@0xb27350.

**Movement summary for the parent:** native walking = (6,1) WalkToWayPoint for
click-to-move (one message per click/waypoint leg, not a stream) and (6,29)
DriveControl at ~4 Hz + (6,33) abort for WASD. There is NO periodic
position-update message from the client; the server owns position and streams it
back in (5,1). Nothing at area entry "arms" movement beyond being placed in an
area (AreaLoaded, §3) — no movement-specific handshake exists in the send catalogue.

## 3. APPEARANCE / PERCEPTION (post-entry spawns)

Findings [E unless noted]:
- **The client never asks for objects.** The complete `CNWCMessage::SendPlayerToServer*`
  catalogue (40k-symbol dump, grepped) contains no per-object appearance/perception
  request from a player. The only object-list request is DM-only
  (`SendPlayerToServerDungeonMaster_RequestObjectList`). Object appearance is
  **server-push only**.
- Receive path: server→player **major 5, minor 1** GameObjectUpdate
  (`CNWCMessage::HandleServerToPlayerGameObjectUpdate(uchar)` @0x7b6920, minor ≤ 8),
  with per-type Add handlers, e.g. `HandleServerToPlayerCreatureUpdate_Add` @0x79aae0.
  A post-entry spawn arrives as an Add record inside (5,1) for an OID the client
  has never seen; the client creates the CNWCObject on the spot. **Bookkeeping a
  seat must replicate: an OID-keyed object table that accepts Add records for
  unknown OIDs at any time, and parses EVERY (5,1) message (including compressed
  frames — cf. the earlier seat bug where compressed frames were discarded).**
- The arming sends are session-level, not per-object:
  - ModuleLoaded (3,2) — gates the (5,1) stream start (per seats' session notes).
  - **AreaLoaded: `SendPlayerToServerArea_AreaLoaded()` @0x7fa0c0 = major 4, minor 3,
    EMPTY body** (tail-call to core send with buf=NULL, len=0). [E] This is the
    message that tells the server the client has finished loading the area; the
    server's per-player update loop (B's lane: ComputeUpdateRequired /
    SendServerToPlayerGameObjUpdate) keys off the player's area state. Re-sending
    (4,3) after each area transition is already proven necessary by the seats'
    T3/locpersist work — consistent with what the real client does on every
    area entry. [I for the server-side keying; the send itself is E]
  - Echo: the only other periodic client send is the Device echo response
    (`SendPlayerToServerDevice_EchoResponse` @0x806f90) answering server echo
    requests — keepalive, unrelated to perception. [E]
- Therefore: if post-entry spawns never appear at a seat, the cause is on the
  receive/parse side or in the server's update-list state for that player
  (e.g. player not registered as area-loaded after a transition, or Add records
  in (5,1) being dropped by the seat's parser/compression handling) — **not** a
  missing client request. There is no request to add.

## Appendix — quick (major, minor) table, Input family (major 6) [E]
1 WalkToWayPoint · 2 Attack · 5 Examine · 6 CastSpell(group form; plain form 19=0x13
also seen in CastSpell sender) · 11 UseObject · 27 FollowMe · 28 TurnOnSpot ·
29 DriveControl · 33 AbortDriveControl · 34 CancelGuiTimingEvent.
Group mirrors of 1/2 ride major 0x26 (DM/party-control gated server-side).
AreaLoaded = (4,3) empty. Core send @0x7f98d0; header 'p',major,minor written there.

Disassembly extracts: `~/workspace/nwn-re/cdis/` (attack.txt, walkwp.txt, drive.txt,
srv_input_dispatch.txt, srv_walk.txt, srv_drive.txt, srv_group_dispatch.txt,
update_drive_mode.txt, callsites.txt). Server-side equivalents for B to pair:
nwserver `HandlePlayerToServerInputMessage` dispatcher + `AddAttackActions`,
`AddMoveToPointAction`, `AddDriveAction`.
