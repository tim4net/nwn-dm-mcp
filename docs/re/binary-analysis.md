# NWN:EE 8193.37 — nwserver binary analysis (Workstream B)

Target: `/home/saskia/binwork/nwserver` on xps-1 (15 MB, ELF64 PIE, **not stripped**, 18,792 symbols).
Method: `nm -C`, `objdump -d -C -M intel` in batch mode against the file only. **No gdb attach to the live server was used or attempted.**
All addresses are virtual addresses of the PIE as linked (add load base at runtime).
Evidence labels: **[DIS]** = directly shown in disassembly. **[INF]** = inference from structure/naming. **[OPEN]** = unresolved.

## 0. Common framing (applies to all three targets)

`CNWSMessage::HandlePlayerToServerMessage(unsigned int playerId, unsigned char* buf, unsigned int len)` @ **0x677bc0** [DIS]

- Byte 0 of the buffer is compared against `0x70` ('p') at 0x677bec.
- Major type = byte 1, minor type = byte 2 (held in r14d/r13d, passed to `CNWMessage::LookupMajorMinorName(major, minor)` and `GetMajorMinorExists(major, minor)`; unknown major/minor pairs are dropped).
- `CNWMessage::SetReadMessage(buf+3, len-3, -1, 1)` at 0x677e3f — handlers read the payload starting at **byte offset 3**.
- Player object resolved via `CServerExoApp::GetClientObjectByPlayerId(playerId)`; null → drop.
- Dispatch is a jump table at **0xb4d8e0**, major range 0x00–0x37. Relevant majors [DIS, table decoded from .rodata]:

| major | handler | addr |
|---|---|---|
| 0x01 | HandlePlayerToServerServerStatusMessage | 0x6600c0 |
| 0x02 | HandlePlayerToServerLoginMessage | 0x65ec20 |
| 0x05 | HandlePlayerToServerGameObjectUpdate | 0x674a70 |
| **0x06** | **HandlePlayerToServerInputMessage** | **0x6655b0** |
| **0x26** | **HandlePlayerToServerGroupInputMessage** | **0x65bb50** |
| 0x37 | HandlePlayerToServerNuiEvent | 0x675de0 |

- After each handler returns, the dispatcher checks `CNWMessage::MessageReadOverflow()` / `MessageReadUnderflow()` — a handler that under-reads or over-reads the payload is flagged. **Field-exact packing matters: trailing/short payloads are detectable server-side.** [DIS]

### Action-id constants (internal)

`CNWSObject::AddAction(unsigned int id, unsigned short group, unsigned int numParams, void* p1, unsigned int t1, …)` @ 0x55de60 is the single queue-insert used by all action paths. First-arg constants observed immediately before `AddAction` calls [DIS]:

| action | AddAction id (arg1) | group | source |
|---|---|---|---|
| MoveToPoint | **1** | (from caller) | `CNWSCreature::AddMoveToPointAction` 0x452540 → esi=1, 2 params |
| AttackObject | **12** | 0xFFFF | `CNWSCreature::AddAttackActions` 0x4648c0 → esi=0xc, edx=0xffff, ecx=3 |
| CastSpell | **15** | 0xFFFF | `CNWSCreature::AddCastSpellActions` 0x462e80 → esi=0xf, ecx=1 (other branches use ids 16, 19) |
| UseObject | **40** | 0xFFFF | `CNWSObject::AddUseObjectAction` 0x571d40 → esi=0x28, edx=0xffff, ecx=3 |

Conversion tables in .rodata [DIS, extracted]:
- `CNWSObject::GetIDByAQActionID(aq)` @ 0x571d20 reads WORD table @ **0xb42be0** (aq 0..0x2a): aq0→1, aq1→7, aq2→9, **aq3→12**, aq4→15, aq5→20, aq15→40 …
- `CNWSObject::GetAQActionIDByID(id, flag)` @ 0x571ba0: for flag==0, id 1..0x3b via signed-byte table @ **0xb42c40**: id1→aq0, id7→aq1, id9→aq2, **id12→aq3**, id15→aq4, id20→aq5, id40→aq15 …; for flag!=0 a compare-tree covers large ids (0x10→21, 0x11→23, 0x17→22, 0x1f→25, 0x27→26, 0xcc→27, 0x128→28, 0xfde8→29, 0xfde9→30 …).
- So in AQ (queue-node) numbering: **MoveToPoint AQ 0, Attack AQ 3, CastSpell AQ 4, UseObject AQ 15** [DIS via both tables].

---

## 1. MOVEMENT

### 1.1 Handlers

There is **no single "movement message"**. Client movement reaches the action queue through three distinct Input minors, plus the group-input mirror:

| path | major/minor | handler | addr |
|---|---|---|---|
| Walk-to-point (click/waypoint move) | 0x06 / **0x01** | `CNWSMessage::HandlePlayerToServerInputMessage` case 0x01 → `HandlePlayerToServerInputWalkToWaypoint(CNWSPlayer*)` | 0x6655b0 case @0x665ac8; subhandler **0x65a940** |
| Drive control (WASD-style) | 0x06 / **0x1d** | case 0x1d → `HandlePlayerToServerInputDriveControl(CNWSPlayer*)` | case @0x667210; subhandler **0x65a3b0** |
| Abort drive control | 0x06 / **0x21** | case 0x21 → `HandlePlayerToServerInputAbortDriveControl` | case @0x666860; subhandler 0x665340 |
| Queued move/interact pair | 0x06 / **0x04** | inline in InputMessage | case @0x666970 |
| Group walk-to-point | 0x26 / **0x06** | `HandlePlayerToServerGroupInputMessage` case 0x06 → `HandlePlayerToServerGroupInputWalkToWaypoint(player, creature, uint, float, float, float, uchar, int, int, uint)` | case @0x65cfa0; subhandler **0x658890** |

Input minor dispatch: jump table @ **0xb4d76c**, minors 0x00–0x26, `cmp minor,0x26; ja → drop` at 0x665677 [DIS].
GroupInput minor dispatch: jump table @ **0xb4d540**, minors 0x00–0x23 [DIS].

### 1.2 Pairing spec — WalkToWaypoint (Input 0x06/0x01) — for Workstream D

Subhandler reads, **in order** (payload starts after the 3-byte major/minor header) [DIS, 0x65a98f–0x65aa37]:

| # | read | bits | stored | meaning [INF except where noted] |
|---|---|---|---|---|
| 1 | `ReadOBJECTIDServer()` | 32 | [rbp-0x78] | target/waypoint object id #1 (compared against pathfind-info +0x60) |
| 2 | `ReadFLOAT` | 32 | [rbp-0x68] | target x |
| 3 | `ReadFLOAT` | 32 | [rbp-0x70] | target y |
| 4 | `ReadFLOAT` | 32 | [rbp-0x74] | target z |
| 5 | `ReadBYTE(8,1)` | 8 | r15d | flag byte A (later written to pathfind-info +0x20 in the no-op branch) |
| 6 | `ReadBOOL()` | 1 byte | [rbp-0x84] | bool B (→ AddMoveToPointAction arg5) |
| 7 | `ReadBOOL()` | 1 byte | [rbp-0x88] | bool C (→ AddMoveToPointAction arg6 via r9d) |
| 8 | `ReadBYTE(8,1)` | 8 | [rbp-0x79] | flag byte D (==1 → sets pathfind-info +0x19c=1; → AddMoveToPointAction stack arg) |
| 9 | `ReadOBJECTIDServer()` | 32 | [rbp-0x80] | object id #2 (compared against pathfind-info +0x28) |

Total payload = 4+12+1+1+1+1+4 = **24 bytes** (+3 header = 27 on the wire) [DIS by read sequence].

On success it calls `CNWSCreature::AddMoveToPointAction(unsigned short group, Vector(x,y,z), unsigned int oid1, unsigned int oid2, int boolB, float 0, float 0, int byteD, int boolC, int 0, int r15flag, int 0, int 0)` @ 0x452540, call site 0x65ae22, with group taken from a WORD field of the acting creature (`movzx esi, r14w`, computed from creature byte +0x8ce: group = (byte!=1) − 2, i.e. 0xFFFE/0xFFFF family) [DIS].

### 1.3 Preconditions the WalkToWaypoint handler checks before a movement node executes [DIS]

Common Input prologue (all minors, 0x66561e–0x665664):
1. `CNWSPlayer::GetGameObject()` non-null, else drop.
2. Creature = game-object vcall +0x68; null → drop.
3. **Creature DWORD +0x8a4**: if non-zero, the acting-creature pointer used by the action cases (r14) is forced to null (`cmovne`), and those cases then drop the message. Field identity [OPEN] — it is *not* the stats pointer (stats = +0xb08, used for `CNWSCreatureStats::GetClass/GetIsDM`). Every action case (move, attack, use, cast) shares this gate, so it does **not** by itself explain a move-only failure.

WalkToWaypoint-specific gates (0x65aa78–0x65ae22), in order:
4. No read overflow/underflow.
5. Player game object non-null (re-fetched); `CNWSObject::GetArea()` of the creature non-null.
6. Creature +0x8a4 == 0 (checked again explicitly at 0x65aae0).
7. Pathfind object `CPathfindInformation*` at creature **+0x528** non-null; its DWORD **+0x74 == 0** (else drop at 0x65ab0b → alternate branch).
8. **Same-target shortcut**: if read oid1 == pathfind +0x60 **and** oid2 == pathfind +0x28 (i.e. the message repeats the creature's *current* pathfind target):
   - and distance²(creature pos +0xa4/+0xa8/+0xac → target xyz) < **0.01** (float @0xb3a708; ≈0.1 m): the handler only writes flag byte A into pathfind +0x20 and returns — **no action is queued** (0x65b007).
   - otherwise it falls into `CPathfindInformation::ResetAtEndOfPath()` and continues below.
9. **Distance gate**: distance² from creature position to target is compared against **2.25** (float @0xb3d300; 1.5 m):
   - Inside that radius (and creature DWORD +0xec != 1): the handler does **not** queue MoveToPoint; it calls `CNWSCreature::DoCombatStep(unsigned char 3, int 0x1f4, unsigned int group)` @ 0x4ca440 (call sites 0x65afb4, 0x65b04a, 0x65b064) — an immediate step, after a facing/normalize computation against constants ±0.707 (@0xb3bd44/0xb3bd4c).
   - The queue path (0x65ad3c → 0x65ae22) is reached when creature +0xec == 1, or via the far branch (0x65ad05: creature byte +0x8ce == 2 → sub-branch at 0x65ae30 using target-object +0x8d0 as group). On the queue path the handler first runs `ComputeAIState()`, combat-mode clearing (`SetCombatMode(0,1)` unless sticky modes, `CNWSCombatRound::ClearAllSpecialAttacks()` on creature +0x878), and `CNWSCreature::ActionManager(8)` @ 0x4542f0, then `AddMoveToPointAction`.

**Consequence for a protocol client [INF, grounded in the branches above]:** a client that repeatedly sends WalkToWaypoint for the *same* (oid1, oid2) pair it is already pathing to, or only ever sends targets within 1.5 m, will see **zero queued MoveToPoint nodes** — movement happens (if at all) as immediate `DoCombatStep` steps or as the no-op pathfind-byte update. Use/cast have no equivalent same-target/distance shortcut, which fits the observed asymmetry (Use/cast execute, movement appears not to).

### 1.4 Pairing spec — DriveControl (Input 0x06/0x1d) — for Workstream D

Subhandler 0x65a3b0 reads, in order [DIS, 0x65a3fc–0x65a476]:

| # | read | bits | meaning [INF] |
|---|---|---|---|
| 1 | `ReadFLOAT` | 32 | direction/heading x component |
| 2 | `ReadFLOAT` | 32 | direction/heading y component |
| 3 | `ReadOBJECTIDServer()` | 32 | area/target object id |
| 4 | `ReadWORD(12)` | 12 | packed field (12-bit read) |
| 5 | `ReadBYTE(8,1)` | 8 | flag byte |
| 6 | `ReadBYTE(8,1)` | 8 | flag byte |

Then (after overflow check, game-object/area checks): `CNWSObject::ClearAllActions()`, `ActionManager(4)`, and `CNWSCreature::AddDriveAction(unsigned short group, Vector const&, int, int, int, int)` @ 0x452390, call site 0x65a6bc [DIS]. Note this path **clears the existing queue** — a client mixing drive messages with queued actions will destroy its own queue [DIS].

### 1.5 Pairing spec — Input minor 0x04 (queued pair) — for Workstream D

Reads [DIS, case @0x666970]: `ReadWORD(16)`, `ReadOBJECTIDServer()`, `ReadFLOAT` ×4 (x, y, z + one more float [INF: orientation]).
Then two queue inserts [DIS, 0x666ac3 / 0x666b22]:
- `AddAction(id=19, group=0xFFFF, …)`
- `AddAction(id=6, group=0xFFFE, …)`
[OPEN] Semantic names for ids 19/6: neither appears in the flag==0 AQ table (both map to −1 there), so these ids are consumed by a different AddAction path than the id→AQ conversion used for ids 1/12/15/40. Do not assume 19/6 are AQ ids.

### 1.6 GroupInput gate (applies to group movement AND group attack)

`HandlePlayerToServerGroupInputMessage` @ 0x65bb50, before any minor dispatch [DIS, 0x65bbb4–0x65bbdf]:
- If `CNWSPlayer::GetIsDM()` is false **and** `CNWSModule::GetPlayerPartyControl()` is false → **the entire message is silently dropped**.
Group walk (minor 0x06) then calls the group subhandler with the commanded creature explicitly; group cases additionally check `CNWSCreature::GetTakesCommandsFromPlayer(player)` before acting on a creature [DIS, call site 0x65d0ea in the attack case].

---

## 2. ATTACK

### 2.1 Handler — single-player form

`CNWSMessage::HandlePlayerToServerInputMessage` (major **0x06**), minor **0x02**, case @ **0x6668a0** [DIS via jump table @0xb4d76c].

### 2.2 Pairing spec — Attack (Input 0x06/0x02) — for Workstream D

The case reads **exactly one field** [DIS, 0x6668a3–0x6668e2]:

| # | read | bits | meaning |
|---|---|---|---|
| 1 | `ReadOBJECTIDServer()` | 32 | **target object id** (ebx) |

Total payload = **4 bytes** (+3 header = 7 on the wire). No position, no mode byte, no second id.
Checks: no overflow/underflow; acting creature (r14, after the common +0x8a4 gate) non-null.
Then [DIS]:
- `CNWSCreature::AddAttackActions(unsigned int targetOid, int 0, int 1, int 0)` @ **0x4648c0**, call site 0x6668e2 (args: esi=target, edx=0, ecx=1, r8d=0).
- `CNWSCombatRound::ClearAllSpecialAttacks()` on the creature's combat round (creature +0x878), call site 0x6668ee.

Inside `AddAttackActions` @ 0x4648c0 [DIS]:
- `ComputeAIState()`; target looked up in the attacker's visible list (`GetVisibleListElement(targetOid)` @ 0x48b4b0), as door (`GetDoorByGameObjectID`), and as game object; `GetAIStateReaction(targetOid)` and target `GetDead()` are consulted; a feedback message (id 7) is sent on one rejection branch (0x46499c).
- `ActionManager(4)` @ 0x464a60, then the queue insert: `AddAction(id=12, group=0xFFFF, numParams=3, …)` call site 0x464ab5; a second insert via `AddActionToFront(id=12, group=0xFFFF, 3, …)` @ 0x55fe70, call site 0x464bcf, on the alternate branch [INF: already-in-combat / target-switch path]. The target OID is stored to creature +0x720 (current attack target) at 0x464b4d, and `ClearAllActions()` + `BroadcastCombatStateToParty()` / `ResolveInitiative()` run on that branch.
- Execution side: `CNWSCreature::AIActionAttackObject(CNWSObjectActionNode*)` @ **0x4d78a0** is the queue-node executor [DIS symbol].

**Action-id summary [DIS]: attack = AddAction id 12 = AQ 3; move = id 1 = AQ 0; cast = id 15 = AQ 4; use = id 40 = AQ 15** (tables in §0).

### 2.3 Pairing spec — Group attack (GroupInput 0x26/0x02) — for Workstream D

Case @ **0x65d040** in `HandlePlayerToServerGroupInputMessage` [DIS]:
Reads, in order: `ReadOBJECTIDServer()` (commanded-creature selector), `ReadDWORD(32)` [OPEN: purpose — possibly a command/queue id], `ReadOBJECTIDServer()` (**target object id**).
Then: target creature resolved via `GetGameObject(commandedOid)` → vcall +0x68; `CNWSCreature::GetTakesCommandsFromPlayer(player)` @ 0x4763a0 must pass; then the same `AddAttackActions(targetOid, …)` @ 0x4648c0 (call site 0x65d106) + `ClearAllSpecialAttacks()`.
Plus the §1.6 DM-or-party-control gate applies to the whole major-0x26 message.

### 2.4 Reference — Use and Cast cases (for contrast; both are Input major 0x06)

- **UseObject: minor 0x0b**, case @0x6661f0 [DIS]: reads `ReadOBJECTIDServer()`, `ReadBOOL()`, `ReadBOOL()`; then `ActionManager(…)` and `CNWSObject::AddUseObjectAction(targetOid)` @ 0x571d40 (call site 0x666279) → `AddAction(id=40, group=0xFFFF, 3 params)`.
- **CastSpell: minor 0x12**, case @0x6656a0 [DIS]: reads `ReadDWORD` (spell id), `ReadBYTE` ×4 (class/slot-related bytes + a flags byte). Flags byte: bit0 (0x1) → object-target continuation @0x66759f; bit1 (0x2) → location form: `ReadFLOAT` ×3 + `ReadWORD` (target location); bit2 (0x4) → class/spellbook validation via creature stats +0xb08 (`CNWSCreatureStats::GetClass`). Rejection sends `CNWSCreature::SendFeedbackMessage(0x16, …)`. Success reaches `CNWSCreature::AddCastSpellActions(…)` @ 0x462e80 (call site 0x6677ee) → `AddAction(id=15, …)`.
- Neither Use nor Cast has a same-target shortcut or a distance gate in its message handler — unlike WalkToWaypoint (§1.3 gates 8–9). [DIS by absence in the respective case bodies]

---

## 3. SPAWN STREAMING (creature appearance → player)

### 3.1 There is no spawn-time broadcast

`CNWSCreature::AddToArea(CNWSArea*, float, float, float, int, int)` @ **0x47b030** [DIS]:
- If the creature is itself a player character (`CServerExoApp::GetClientObjectByObjectId(oid)` non-null at entry), it sends **that player** `CNWSMessage::SendServerToPlayerArea_ClientArea(player, area, …)` @ 0x5af250 (call site 0x47b325) — the area-load message for the entering player, not an appearance broadcast to others.
- `CNWSArea::AddObjectToArea(unsigned int oid, int)` @ **0x63a450** (call site 0x47b3cb) inserts the OID into the area's object lists (two `CExoArrayList<unsigned int>::Add` calls, one X-sorted via `GetFirstObjectIndiceByX`), calls `CNWSArea::IncrementPlayersInArea()` if the object is a player (via `GetClientObjectByObjectId`), and queues a script event (`CServerAIMaster::AddEventDeltaTime`).
- **No per-player appearance/perception message is sent from AddToArea.** Notification is entirely deferred to the per-player update tick below. [DIS]

### 3.2 The notify path (server tick, per player)

```
CServerExoAppInternal::UpdateClientsForObject(oid)            0x6036f0   (object-driven)
CServerExoAppInternal::MarkUpdateClientsForObject(oid)        0x603660   (forced variant)
        └─► CServerExoAppInternal::UpdateClientGameObjectsForPlayer(player, force, now)  0x603400
                └─► CNWSMessage::SendServerToPlayerGameObjUpdate(player, oid|0x7f000000, limit)  0x5cc940
                        ├─► DeleteLastUpdateObjectsInOtherAreas(player)
                        ├─► SortObjectsForGameObjectUpdate(player, playerObj, objectArray, &n)  0x5a4950
                        │       iterates the player's CURRENT AREA object list
                        │       (CNWSArea::GetFirstObjectInArea / GetNextObjectInArea),
                        │       distance-sorts (magnitude), SelectCategoryForGameObject per object
                        ├─► ComputeGameObjectUpdateForCategory(...) ×N categories  0x5cc7f0
                        │       └─► ComputeGameObjectUpdateForObject(player, obj, array, oid)  0x5cc6a0
                        │               ├─► TestObjectVisible(obj, playerObj) == 1 ?
                        │               │     no  → DeleteLastUpdateObjectsForObject(player, oid); done
                        │               │     yes → TestObjectUpdateDifferences(...)  0x5cc5b0
                        │               │           → WriteGameObjUpdate_UpdateObject(...)  0x5c7510  (the appearance/update bytes)
                        │               │           → StoreValuesInLastUpdateObject(...)  0x5cb970
                        └─► WriteGameObjUpdate_MajorGUIPanels / MinorGUIPanels, PartyAIState (DM: DungeonMasterAIState)
```
All links [DIS] from call sites listed in the disassembly dumps.

### 3.3 The gates that can exclude a protocol-client player [DIS]

**Gate A — player state byte (the login/area-entry flag).**
`UpdateClientGameObjectsForPlayer` @ 0x603400, entry:
- `BYTE [player+0x50]` must be **1 or 2**; any other value returns immediately — the player receives **no GameObjUpdate at all** (0x60342b–0x603450).
- State **2**: proceeds straight to `SendServerToPlayerGameObjUpdate(player, 0x7f000000, limit)` (0x603480–0x6034c3).
- State **1**: additionally requires `DWORD [player+0xcc] == 1` (0x603578), the player's creature non-null, and creature DWORD **+0x4ec != 0x7f000000** (INVALID_OID; [INF: the creature's current-area id]); then an interval throttle: `(now − [player+0x58]) >= GetGameObjectUpdateInterval(playerObj)` @ 0x603260, **or** the caller passed force==1, else the update is skipped this tick (0x6035d7–0x6035e5).
- [OPEN] Which client message sets [player+0x50] to 1/2 and [player+0xcc] to 1 was not traced in this pass. These two fields are the prime suspects for "a flag set by a specific client message during login/area entry": a player stuck in state 0, or in state 1 with +0xcc != 1, is **categorically excluded** from spawn streaming regardless of perception. This is the first thing to check against Workstream C's tap (does the protocol client's login/area-entry sequence produce the same server-side state as a real client's?).

**Gate B — LUO existence for object-driven updates.**
`UpdateClientsForObject(oid)` @ 0x6036f0 and `MarkUpdateClientsForObject(oid)` @ 0x603660 iterate the **global player list** (`CServerExoAppInternal +0x100d8`, count +0x100e0) and, per player, call `SendServerToPlayerGameObjUpdate` **only if `CNWSPlayer::GetLastUpdateObject(oid)` @ 0x592780 returns non-null** (0x603731–0x60375d). A creature that spawned after the player's last full/category update has no LUO for that player yet, so object-driven updates skip that player until a per-player update (Gate A path) creates the LUO via `TestObjectUpdateDifferences`/`CreateNewLastUpdateObject` @ 0x5cb9b0. [DIS]

**Gate C — area membership.**
`SortObjectsForGameObjectUpdate` builds the candidate set **only from the player's current area's object list** (`GetFirstObjectInArea/GetNextObjectInArea` on `playerObj->GetArea()`), and `SendServerToPlayerGameObjUpdate` first calls `DeleteLastUpdateObjectsInOtherAreas(player)`. A creature in a different area object list is never a candidate. [DIS]

**Gate D — TestObjectVisible (per-object).**
`CNWSMessage::TestObjectVisible(CNWSObject* observerObj, CNWSObject* targetObj)` @ **0x5a8c10**, called from `ComputeGameObjectUpdateForObject` (0x5cc723); result must be exactly 1, else the object's LUO is deleted and nothing is sent [DIS]. Decision logic, in order:
1. Positions from object +0xa4/+0xa8 (x, y). If the observer has no area, the target creature's stored position (+0x4f0/+0x4f4) is used as reference.
2. If the target is a player-controlled object (`GetClientObjectByObjectId(targetOid)`), the cached object at that player +0x1a0 is used if its area id (+0xa0) matches the target's +0xa0; otherwise the cache is reset to 0x7f000000.
3. Type/range: observer type WAYPOINT → 0; STORE-type checks → 0; distance²(observer, target) vs (observer float +0x260)² + const @0xb3a6f8 (=0.0): for a CREATURE target inside range → LOS path (step 4); outside range → 0 (TRIGGER targets take a separate reputation/clickable branch @0x5a9068).
4. LOS path: self → 1; DM shortcuts via either creature's stats (`CNWSCreatureStats::GetIsDM`, stats ptr at creature +0xb08); observer creature byte **+0x6e5 == 1 → 0**; `CNWSCreature::GetInvisible(observer, target)` @ 0x46e7f0 != 0 → 0; finally `CNWSArea::ClearLineOfSight(...)` @ 0x63a920 must return 1.
5. Visibility-list branch (taken when the player-cache path set the result flag, or area is null): the **target creature's** perception visibility list is consulted — `CNWSCreature::GetVisibleListElement(observerOid)` @ 0x48b4b0 must return a node, else 0; node flag byte bit0 set → visible=1, else result = bit1 (0x5a91be–0x5a91f1).

The visibility list in step 5 is maintained creature-side by `CNWSCreature::UpdateVisibleList()` @ **0x491d00** (called from `CNWSCreature::SpawnInHeartbeatPerception(int)` @ 0x47a750 at 0x47aa63, from `CNWSCreature::AddToArea` tail @0x47b5d8 via `RealizeAssociateList`, and from `CServerExoAppInternal::MovePlayerToArea` @0x5fcdbe) and by `CNWSCreature::DoPerceptionUpdateOnCreature(CNWSCreature*, int)` @ **0x46ec10**, which does spot/listen distance checks (`GetSpotCheckDistance`/`GetListenCheckDistance`), `DoStealthDetection`, LOS, and `AddToVisibleList(oid, …)` @ 0x4c6270 / `RemoveFromVisibleList(oid)` @ 0x48b360, firing perception script events via `CServerAIMaster::AddEventDeltaTime`. [DIS]

**Gate E — per-player LUO visibility diff.**
Even when visible, an appearance is only *written* if `TestObjectUpdateDifferences` finds a diff against the player's LUO; `CNWSMessage::ComputeVisibilityLists(creature, playerLUO)` @ 0x5a37f0 returns "changed" iff the creature's visibility-node array (creature +0x7c0, count +0x7c8; node = {DWORD oid, BYTE flags}) differs from the LUO copy (LUO +0x180, count +0x188) in count, oid, or flag bits 0/1/4; `UpdateLastUpdateVisibilityList` @ 0x5c5b20 re-copies it. [DIS]

### 3.4 Pairing spec — spawn streaming (for Workstream D)

- Server→client appearance is **server-initiated** from the tick path in §3.2. There is **no client "request appearance" message** in the server handlers: the client→server GameObjectUpdate major (0x05) handler @ 0x674a70 accepts **only minor 0x01** (all other minors drop at 0x674ac7); minor 0x01 reads a `ReadCHAR` sub-subtype (jump table @0xb4d888, dispatch at 0x674e38) and handles client→server object notifications (visual-transform map operations, `CNWSPlayer::SatisfiesBuild`, `SetMovementRate`, `UpdatePersonalSpace` appear in its cases) — it does **not** trigger appearance sends. [DIS]
- Therefore, if D finds the real client sending something during login/area entry that the protocol client omits, the server-side fields to correlate are **[player+0x50] (must become 1 or 2)** and **[player+0xcc] (must become 1 in state 1)** in `UpdateClientGameObjectsForPlayer` — plus, for Gate B, whether the client does anything that causes a first full `SendServerToPlayerGameObjUpdate(player, 0x7f000000, …)` (the 0x7f000000 argument is the "all objects" form used on the state-2 path). [DIS for the fields/values; INF for the correlation advice]
- Client ack behaviour cannot gate the *first* appearance: nothing in the §3.2 path reads a client ack before `WriteGameObjUpdate_UpdateObject`. Acks/state only matter insofar as they move the player between the Gate-A states. [DIS by absence in the traced path]

---

## 4. What remains unresolved

1. Identity of creature DWORD +0x8a4 (common action-case gate; must be 0) and creature DWORD +0xec / byte +0x8ce (WalkToWaypoint branch selectors), and CNWSPlayer fields +0x50 (state), +0xcc (state-1 flag), +0x58 (last-update timestamp), +0x60 (ObjControl id). Offsets and test values are [DIS]; names are [OPEN]. Tracing the *writers* of player +0x50/+0xcc (login and area-entry handlers) is the highest-value follow-up for the spawn question.
2. Input minor 0x04's AddAction ids 19/6 semantics; Input minor 0x07 (large case @0x667228 with 6 floats, 4 object ids, OpenDoor/Lock/CastSpell calls) not fully attributed — its tail overlaps the CastSpell continuation region.
3. GroupInput attack's middle `ReadDWORD` purpose.
4. `GetGameObjectUpdateInterval` / `GetGameObjectUpdateMessageLimit` @ 0x603260 / 0x603390 values (loading vs in-game variants exist: `SetGameObjectUpdateIntervalTarget{,Loading}`, `SetGameObjectUpdateMessageLimit{,Loading}` @ 0x603780–0x6037c0) — the message limit caps objects per GameObjUpdate packet (`PeekAtWriteMessageSize` checks in 0x5cc940), so a large spawn burst can be split across ticks; exact numbers not extracted.
5. Whether `DoCombatStep` steps (WalkToWaypoint near path) produce the same wire movement updates as a queued MoveToPoint node — execution-side (`AIActionMoveToPoint` @ 0x4b4ad0 vs `DoCombatStep` @ 0x4ca440) not compared in this pass.

## Appendix — key symbol/address index

| symbol | addr |
|---|---|
| CNWSMessage::HandlePlayerToServerMessage | 0x677bc0 |
| CNWSMessage::HandlePlayerToServerInputMessage | 0x6655b0 |
| CNWSMessage::HandlePlayerToServerGroupInputMessage | 0x65bb50 |
| CNWSMessage::HandlePlayerToServerInputWalkToWaypoint | 0x65a940 |
| CNWSMessage::HandlePlayerToServerGroupInputWalkToWaypoint | 0x658890 |
| CNWSMessage::HandlePlayerToServerInputDriveControl | 0x65a3b0 |
| CNWSMessage::HandlePlayerToServerInputAbortDriveControl | 0x665340 |
| CNWSMessage::HandlePlayerToServerGameObjectUpdate | 0x674a70 |
| CNWSCreature::AddAttackActions | 0x4648c0 |
| CNWSCreature::AIActionAttackObject | 0x4d78a0 |
| CNWSCreature::AddMoveToPointAction | 0x452540 |
| CNWSCreature::AddDriveAction | 0x452390 |
| CNWSCreature::AddCastSpellActions | 0x462e80 |
| CNWSObject::AddUseObjectAction | 0x571d40 |
| CNWSObject::AddAction / AddActionToFront | 0x55de60 / 0x55fe70 |
| CNWSObject::GetAQActionIDByID / GetIDByAQActionID | 0x571ba0 / 0x571d20 |
| CNWSCreature::AddToArea | 0x47b030 |
| CNWSArea::AddObjectToArea | 0x63a450 |
| CNWSCreature::SpawnInHeartbeatPerception | 0x47a750 |
| CNWSCreature::DoPerceptionUpdateOnCreature | 0x46ec10 |
| CNWSCreature::UpdateVisibleList | 0x491d00 |
| CNWSCreature::GetVisibleListElement | 0x48b4b0 |
| CServerExoAppInternal::UpdateClientGameObjectsForPlayer | 0x603400 |
| CServerExoAppInternal::UpdateClientsForObject | 0x6036f0 |
| CServerExoAppInternal::MarkUpdateClientsForObject | 0x603660 |
| CNWSMessage::SendServerToPlayerGameObjUpdate | 0x5cc940 |
| CNWSMessage::SortObjectsForGameObjectUpdate | 0x5a4950 |
| CNWSMessage::ComputeGameObjectUpdateForObject | 0x5cc6a0 |
| CNWSMessage::TestObjectVisible | 0x5a8c10 |
| CNWSMessage::ComputeVisibilityLists | 0x5a37f0 |
| CNWSMessage::UpdateLastUpdateVisibilityList | 0x5c5b20 |
| CNWSPlayer::GetLastUpdateObject | 0x592780 |

Disassembly dumps used: `~/workspace/nwn-re/dis/*.txt`; symbol tables: `~/workspace/nwn-re/nm_dem.txt`, `nm_raw.txt`.
