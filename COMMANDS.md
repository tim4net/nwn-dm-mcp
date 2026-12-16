# NWN:EE DM Command Surface — Decompile Survey

**Date:** 2026-12-01
**Source:** static analysis of the GOG NWN:EE Linux client binary
(`nwmain-linux`, build 8193.37.17, non-stripped, ~40,500 symbols).
No server traffic was generated for this survey; everything below
comes from the symbol table and disassembly of the client's
message-send functions, cross-checked against the server-side
handler and sender functions linked into the same binary
(`CNWSMessage::*`). Constructions are described in our own words;
no decompiled code is reproduced.

## How to read this document

Client→server messages in the `CNWCMessage` family are built with
`CreateWriteMessage`, filled by ordered `Write*` calls, and sent
through `CNWCMessage::SendPlayerToServerMessage` (@ 0x7f98d0),
which stamps the header `'p'` (0x70) + **major** + **minor** and
hands the body to the framed, encrypted session layer (framing:
SPIKE.md §7; session: AUTH.md). Payload sketches below list the
body fields in write order:

- `OBJECTID` — u32 game object id (`WriteOBJECTIDClient`)
- `FLOAT` — the client's compressed float write
  (`CNWMessage::WriteFLOAT`); a `Vector` is 3 × FLOAT
- `INT` / `DWORD` / `WORD` / `BYTE` / `BOOL` — the corresponding
  `Write*` primitives (BOOL is a single bit in this write layer)
- `CExoString` — u32 LE length + bytes
- `CResRef` — 16-byte padded template name + u8 length

Field order and types are as written by the client; bit-level
packing of individual fields must be confirmed against the write
helpers when implementing. Server→client messages mirror this
with `'P'` (0x50) and the `Read*` primitives.

**Already implemented in the MCP server** (for contrast): session
login/presence, DM chat send (9, 14), a poll-based player count,
and bridge-queue versions of jump/spawn/freeze/inspect. Everything
below is **not** implemented yet. Roughly 100 distinct messages
and commands were mapped.

## 1. DM action family — major 31, dedicated senders

Each of these is a dedicated `CNWCMessage::SendPlayerToServer
DungeonMaster_*` function sending major **31** with a fixed minor.

| Minor | Sender (@ address) | Payload (in order) | Action |
|---|---|---|---|
| 0x01 | `…_RequestObjectList` (0x7fc8c0) | OBJECTID area, INT type filter | Request the object list of an area (reply: §6) |
| 0x03 | `…_SearchByTag` (0x7fca70) | CExoString tag, INT type | Find objects by tag (reply: §6) |
| 0x08 | `…_AreaListSorted` (0x7fc970) | INT, OBJECTID | Request the sorted area list (reply: §6) |
| 0x0a | `…_SpawnCreature` (0x7fdaa0) | OBJECTID area, Vector, CResRef | Spawn a creature from a template |
| 0x0b | `…_SpawnItem` (0x7fdbc0) | OBJECTID area, Vector, CResRef | Spawn an item |
| 0x0c | `…_SpawnTrigger` (0x7fddb0) | OBJECTID area, Vector, CResRef | Spawn a trigger |
| 0x0d | `…_SpawnWaypoint` (0x7fded0) | OBJECTID area, Vector, CExoString tag | Spawn a waypoint |
| 0x0e | `…_SpawnEncounter` (0x7fe020) | OBJECTID area, Vector, CResRef | Spawn an encounter |
| 0x0f | `…_SpawnPortal` (0x7fe140) | OBJECTID area, Vector, CExoString | Spawn a portal |
| 0x10 | `…_SpawnPlaceable` (0x7fe290) | OBJECTID area, Vector, Vector (facing), CResRef | Spawn a placeable (6 floats: position + facing) |
| 0x11 | `…_Difficulty` (0x7fd230) | INT | Set game difficulty |
| 0x13 | `…_SpawnTrapOnObject` (0x7fdce0) | OBJECTID, OBJECTID, CResRef | Place a trap on an object |
| 0x14 | `…_Login` (0x7fc670) | CExoString password | In-session DM elevation (distinct from the BNCS login; our gate-verified flow did not need it on the test server) |
| 0x15 | `…_Logout` (0x7fc870) | — (empty) | Leave DM mode (tail-call straight to the send helper) |
| 0x50 | `…_GotoPoint` (0x7fe490) | OBJECTID area, Vector | Jump the DM to a point in an area |
| 0x82 | `…_GotoPointTarget` (0x7fe670) | OBJECTID area, Vector, OBJECTID target | Jump the DM to a point near a target object |
| 0x83 | `…_GotoPointAllPlayers` (0x7fe580) | OBJECTID area, Vector | Jump **all players** to a point |
| 0x84 | `…_StatMod` (0x7fd090) | INT stat id, FLOAT amount, BOOL, OBJECTID target | Modify a creature stat (the `dm_modify*` console family: abilities, age, saves, …; the stat-id table was not enumerated) |
| 0x85 | `…_GetVar` (0x7fea20) | BYTE type, OBJECTID, CExoString name | Read a local variable off an object |
| 0x86 | `…_SetVar*` (0x7feb30…) | BYTE type, OBJECTID, CExoString name, value | Set a local variable; one sender per type, all on minor 0x86 — type tags: 0 INT, 1 FLOAT, 2 CExoString, 3 OBJECTID, 4 Vector |
| 0x87 | `…_SetTime` (0x7ff170) | INT × 4 | Set the module clock (four time components) |
| 0x89 | `…_SetFactionReputation` (0x7fd2c0) | CExoString, CExoString, INT | Set reputation between two factions |
| 0x8a | `…_GetFactionReputation` (0x7fd6c0) | CExoString, CExoString | Query reputation between two factions |

## 2. DM targeted verbs — major 31 via generic helpers

Three generic helpers take the minor as a parameter, so their
callers (DM chooser panel, radial menus, quickbar, console
command handlers) define the verb set. All were recovered by
scanning every call site for the constant minor argument.

### 2a. `SendPlayerToServerDungeonMaster(minor, oid)` (0x7fcb70)

Payload: `OBJECTID` only. Single-target creature/object verbs:

| Minor | Verb | Source callers |
|---|---|---|
| 0x20 | Heal | chooser Heal button, radial, quickbar |
| 0x21 | Kill | chooser Kill button, radial, quickbar |
| 0x22 | Goto (DM jumps to the object) | chooser Goto, radial, quickbar |
| 0x23 | Possess / unpossess (toggle) | chooser Possess, radial, quickbar |
| 0x24 | Toggle invulnerable | chooser, radial, quickbar |
| 0x25 | Force rest | chooser, radial, quickbar |
| 0x26 | Limbo (remove creature from play) | chooser, radial, quickbar |
| 0x27 | Search next | chooser search |
| 0x28 | Select object | chooser selection |
| 0x29 | Impersonate (speak/act as the creature) | chooser, radial |
| 0x2b | Toggle AI | chooser, radial, quickbar |
| 0x30 / 0x31 | Manifest off / on (DM avatar visibility; which is which not distinguished) | DM task bar |
| 0x32 | Toggle immortal | chooser |

### 2b. `SendPlayerToServerDungeonMaster_INT(minor, oid, value)` (0x7fcde0)

Payload: `INT value, OBJECTID` (value first).

| Minor | Verb | Source |
|---|---|---|
| 0x60 | Give XP (value = amount) | console action target |
| 0x61 | Give level (value = levels) | console action target |
| 0x62 | Give gold (value = amount) | console action target |
| 0x63 | Set faction (value = faction id) | console action target |
| 0x8b | Dump locals (value selects area vs module) | `dm_dumparealocals` / `dm_dumpmodulelocals` |

### 2c. `SendPlayerToServerDungeonMaster_CResRef(minor, oid, resref)` (0x7fd170)

Payload: `OBJECTID, CResRef`.

| Minor | Verb |
|---|---|
| 0x80 | Create object from template / give item (creator panel and quickbar use it for create; the creature-menu give-item path uses the same minor with the target creature as the object) |
| 0x81 | Take item (creature-menu take-item path) |

A fourth helper, `…_String(minor, oid, CExoString)` (0x7fcf90,
payload OBJECTID + CExoString), exists but no caller passing a
constant minor was found.

## 3. Group variants — major 39

`SendPlayerToServerDungeonMasterGroup` (0x7fccd0 / 0x7fcc00)
repeats the §2a targeted verbs against the DM's current selection
group instead of a single object, on major **39** with the same
minor values (observed: 0x20 heal, 0x21 kill, 0x24 invulnerable,
0x25 rest, 0x26 limbo, 0x2b toggle AI). Body: the group object
list — either serialized from the client's group state, or an
explicit `DWORD count, OBJECTID × count`. The group jump is
`…_GotoPointTargetGroup` = (39, 0x82): OBJECTID area, Vector,
group list.

## 4. Cheat family — major 15

The `dm_*` console commands send on major **15**
(`SendPlayerToServerCheat_*`). These are the legacy cheat
transports; a server can gate them independently of DM login.

| Minor | Sender | Payload | Action |
|---|---|---|---|
| 0x01 | Cheat_MoveToArea | CExoString area tag, Vector | Move self to an area |
| 0x02 | Cheat_Resurrect | — | Resurrect self |
| 0x03 | Cheat_CastSpell | DWORD spell, BYTE × 4, OBJECTID target, Vector | Cast a spell by id |
| 0x04 | Cheat_Invulnerability | — | Toggle self invulnerability |
| 0x07 | Cheat_Kill | OBJECTID, OBJECTID | Kill (target, source) |
| 0x08 | Cheat_RunScript | CExoString script, OBJECTID target | Run a module script |
| 0x09 | Cheat_ToggleCombatDebugging | BOOL | Debug toggle |
| 0x0a | Cheat_PlayVisualEffect | OBJECTID, WORD effect, FLOAT duration, Vector | Play a visual effect |
| 0x0c | Cheat_PonyRide | BOOL | Joke toggle (`dm_mylittlepony`) |
| 0x0d | Cheat_RainOfCows | BOOL | Joke toggle (`dm_cowsfromhell`) |
| 0x0f | Cheat_ToggleFloatyEffects | — | Debug toggle |
| 0x10 | Cheat_ToggleNetworkProfiler | — | Debug toggle |
| 0x11 | Cheat_ShowServerMem | — | Ask server for memory stats |
| 0x12 | CheatLevelUp | — | Level up self |
| 0x14 | Cheat_TimeStopTest | — | Debug |
| 0x15 | Cheat_DebugMode | BOOL | Toggle debug mode |
| 0x16 | Cheat_ToggleMovementSpeedDebugging | BOOL | Debug toggle |
| 0x17 | Cheat_LoadQuickBar | CExoString | Quickbar persistence |
| 0x18 | Cheat_SaveQuickBar | CExoString | Quickbar persistence |
| 0x19 | Cheat_PlayerPathfindRule | BYTE | Pathfinding rule |
| 0x1a | Cheat_ComputeSafeLocation | — | Debug |
| 0x1b | Cheat_EnableScriptDebugger | BYTE | Script debugger |
| 0x1c | Cheat_ToggleHitDieDebugging | BOOL | Debug toggle |
| 0x1d | Cheat_RunScriptChunk | CExoString, OBJECTID, BOOL | Run a script chunk |

Several cheat verbs duplicate §2 DM verbs (kill, invulnerability,
level-up). The (31, x) forms are the DM client's primary path;
the (15, x) forms are what the text console emits.

## 5. Chat — major 9

Send side (`SendPlayerToServerChat_*`), body is the string unless
noted. Minor 14 is the already-implemented DM channel.

| Minor | Channel | Payload |
|---|---|---|
| 1 | Talk | CExoString |
| 2 | Shout | CExoString |
| 3 | Whisper | CExoString |
| 4 | Tell | The by-name BOOL is a BIT in the trailing bit region (last body byte, 0x80 mask), not a byte in the stream. By-id (bit clear): DWORD server player id + CExoString. By-name (bit set): CExoString target first name + CExoString — server resolver matched no offered name form on the spike; by-id is the shipped form (`build_chat_tell`, live-verified 2026-12-03) |
| 6 | Party | CExoString |
| 14 | Dungeon Master | CExoString (**implemented** as `dm_say`) |

### SysAdmin channel — player administration

Boot and ban do **not** ride the framed message layer at all.
`CClientMsgSysAdmin::SendSysAdminToServerMessage` (0x667a20)
prefixes a text command with `'s'` (0x73) and sends it unframed
inside the encrypted session, the same stratum as the BN*
login messages. Grammar: `Control.<Verb>. <arg>` —

| Command | Arg | Action |
|---|---|---|
| `Control.Boot. %08i` | player id, zero-padded | Boot a player |
| `Control.Ban. %08i` | player id | Ban by session |
| `Control.BanName. %s` | account name | Ban by name |
| `Control.BanCD. %s` | public key id | Ban by CD key |
| `Control.BanIP. %s` | address | Ban by IP |
| `Control.UnBanName. %s` / `UnBanCD` / `UnBanIP` | as above | Lift a ban |
| `Control.GMPass. %s` | new password | Change the DM password |
| `Control.SAPass. %s` | new password | Change the sysadmin password |
| `ServerStatus.GetBannedList` | — | Request the ban list (note: `ServerStatus` prefix, not `Control`) |

Replies arrive as `'s'` messages at
`CClientMsgSysAdmin::HandleServerToSysAdminMessage` (0x668bb0).

## 6. Server → client

### DM messages (major 31) — client handler `HandleServerToPlayerDungeonMasterMessage` (0x76d930)

The handler dispatches exactly the minors the server senders
(`CNWSMessage::SendServerToPlayerDungeonMaster*`) emit:

| Minor | Message | Payload sketch |
|---|---|---|
| 0x02 | Object list — DM-handler reply (decompile dispatch table; **not** the wire answer to the bare PlayModule (31, 0x01) request — that is (31, 0x03), see roster note) | OBJECTID area, INT, INT, then per object: OBJECTID, LocString name, LocString, SHORT, SHORT, BOOL × 6 |
| 0x04 | Search-by-id result | OBJECTID, OBJECTID, INT |
| 0x05 | Search-by-tag result | OBJECTID, OBJECTID, INT |
| 0x06 | Creator lists | BYTE list kind, then per entry DWORD + serialized blob — the DM creator palette data; bulky and version-sensitive |
| 0x07 | Area list (reply to (31, 0x08)) | INT count, then per area: OBJECTID, BOOL, LocString name, CExoString tag, BOOL, CExoString |
| 0x09 | Party list update | **empty body** — a nudge only (see roster note) |
| 0x11 | Difficulty change | INT |
| 0x16 | DM login state | BOOL, BOOL, INT |

**Roster note.** The party-list message carries no data: the
server sends (31, 9) empty and the client rebuilds its roster
from the replicated game-object stream. A named player roster
therefore rides the object-replication channel, not a
request/response pair — this is why `dm_who` is still a
poll-based count. On the wire, the bare PlayModule (31, 0x01)
request is answered by (31, 0x03) join pushes carrying the
full roster (live spike capture, 2026-12-02) — distinct from
the 0x02 DM-handler object-list reply in the table above.

**PlayModule roster pair (implemented as `dm_roster`,
2026-12-02).** Outside the client DM handler's dispatch
table, the server also emits (31, 0x03)
`SendServerToPlayerPlayModuleCharacterListResponse`, one
message per in-world character: OBJECTID (PC ids descend
from 0x7fffffff), CExoString first name, CExoString last
name, WORD 0xffff (opaque), CResRef portrait (fixed 16-byte
field), and a 4-byte tail `01 <class id> 01 d1` (second byte
ground-truthed as the first class against fixture .bics).
No area or position. The set travels as join pushes (full
set to the joiner, the new arrival to existing sessions);
the (31, 0x01) request — the bare schema-less form only;
the §1 object-list body and the length-fielded form are
silently dropped, and the answering handler is the
PlayModule Start of INWORLD.md, not RequestObjectList — is
answered with a single entry, the most recently joined
character's. There is no leave message; entries ghost
through the ~75–95 s reap window.

### Chat (major 9) — client handler `HandleServerToPlayerChat` (0x75b280)

Receive minors mirror the channels: 1 talk, 2 shout, 3 whisper,
4 tell, 5 server tell, 6 party, 0x0e silent shout, 0x11 DM talk,
0x13 DM whisper, 0x1e DM silent shout. (Minor 0x0e means
*dungeon master* on the send side and *silent shout* on the
receive side — direction-dependent.)

Two payload shapes, from the server senders:

- **Short form** (talk, whisper): OBJECTID speaker, CExoString text.
- **Full form** (shout, tell, party, DM talk/whisper/shouts):
  OBJECTID speaker, CExoString text, Vector speaker position,
  BOOL, LocString, LocString, BOOL, CExoString. The two
  LocStrings carry the speaker's name forms; the exact role of
  the two BOOLs and the trailing string was not pinned down.
- Server tell (5) is a bare CExoString (no speaker).

**Live correction (2026-12-03, spike captures):** the
full-form tail as actually written by the server is
Vector position, then the two name forms as plain
**CExoStrings** (first, last), then ONE trailing byte
(0xd1; a seat's own shout echo carries 0xd0) - no BOOLs,
no LocStrings. The speaker position is genuine (a GUI
tell's tail matched the server's location record for
that player to the centimetre). Chat speaker ids are
the roster object ids with the high bit set. The parser
accepts the live form first and the decompile layout as
fallback; captures are pinned in
tests/test_chat_captured.py.

## 7. Adjacent families (not DM-specific, listed for completeness)

| Message | Sender | Payload | Notes |
|---|---|---|---|
| (6, 5) | `SendPlayerToServerInput_Examine` (0x7ffce0) | OBJECTID | The standard examine request, players and DMs alike; the reply rides the GUI/object update stream. **Protocol status 2026-12-06: builder built and byte-verified, but ~470 live sends drew zero replies even against a guaranteed-valid target — no `player_examine` tool ships; see INTERACT.md pass 3** |
| (6, 0x0B) | `SendPlayerToServerInput_UseObject` (client sender not separately surveyed; server case @0x6661f0) | OBJECTID + BOOL + BOOL (fragment byte: radial 0xA0, left_click 0xA8, close_inventory 0xB0) | The standard use request: the server queues `AddUseObjectAction` (walk-to + OnUsed / conversation / door open). **SHIPPED 2026-12-06 as `player_use`** on queue-level proof (the (5, 1) mask-0x42 action-state record naming the target). Fragment forms pinned desk-side 2026-12-15 (#11): the old 0x40 / 0x00 / 0x80 bytes all read both-BOOLs-false and 0xC0 bailed on underflow; the tool refuses every byte but the three named forms. Live CScriptEvent 0x2a witness for the 0xA8 form still owed. See INTERACT.md |
| (6, 0x0D) | `SendPlayerToServerInput_Rest` (server case @0x6674d3) | empty | Rest. **SHIPPED as `player_rest`; live-proven 2026-12-06** (the spike answered "You have begun to rest"). See INTERACT.md / CAST_REST_RESEARCH.md |
| (14, 2/6–0x0d) | `SendPlayerToServerParty_Action` (0x802930) | OBJECTID | Party family; the action argument selects the minor. Mapped 2026-12-02 from both binaries' jump tables + the server handler, with the reply modes pinned live by feedback: 2 = party-list request (no body read), 9 = invite (`InviteMember`), 10 = ignore inviter (`ReplyToInvitation` reply 2), 11 = accept (reply 0), 12 = decline (reply 1), 7 = remove attempt, 8 = transfer leadership, 13 = remove associate. Wire form is length-fielded with a trailing zero byte in the counted body — the bare form is dropped by `SetReadMessage` (see PLAYER.md). Invite/accept implemented and live-verified — see PLAYER.md |
| (41, 1/2) | `SendPlayerToServerPVP_UpdateList` (0x806970) | DWORD | PvP like/dislike list updates |
| (22, 0) | `SendPlayerToServerQuickChat` (0x8038c0) | WORD | Voice-command emotes |
| (47, 0) | `SendPlayerToServerShutDownServer` (0x806c50) | BOOL | Server shutdown request |

## 8. Classification and recommended build order

**Wire-implementable** = a single request message (plus at most
a defined reply parse) on the existing session.
**Wire-hard** = needs object-replication state or bulky
version-sensitive payloads. **Bridge-better** = the server-side
queue executes it more simply or more safely than the wire form.

Top 10, in recommended order:

1. **Incoming chat parser** (major 9 receive, short + full form).
   Hearing is the largest functional gap; parse-only, no new
   send risk. *Wire-implementable.* **BUILT 2026-12-02:**
   `parse_chat_message` (short + full form + server tell),
   per-session ring buffers on both session classes, MCP
   tools `dm_chat` / `player_chat`. **SOLVED 2026-12-03:**
   the decisive re-test (a GUI player's tell to a listening
   protocol seat) was DELIVERED and parsed, as were GUI and
   protocol shouts both ways; the parser's tail now matches
   the live form (see the SS6 correction). Talk delivery was
   live-verified 2026-12-02 once the send form was fixed
   (full length-fielded form + trailing zero byte; the short
   send form is silently dropped) - recorded frames pinned
   in tests/test_chat_captured.py. The Dec 2 negative witness
   is superseded - PLAYER.md, Chat. DM talk (9, 14) live
   confirmation is still owed.
2. **Chat channels shout (9, 2) and tell (9, 4).** Trivial
   extensions of the proven (9, 14) send path. *Wire-implementable.*
   **Shout BUILT + VERIFIED 2026-12-03** (`build_chat_shout`,
   `player_shout`): delivered to protocol and GUI seats;
   whisper (9, 3) sends verified the same day. **Tell SOLVED
   2026-12-03** (`build_chat_tell`, `player_tell`): the
   by-name BOOL is a bit in the trailing bit region, not a
   byte in the stream - the twenty earlier constructions
   all carried a flag byte and died pre-relay. By-id form
   live-verified (target census + CHAT [ch 4] log);
   by-name reaches the resolver but matched no name form
   offered. Talk (9, 1) sends still die before the
   handler. See PLAYER.md, Chat.
3. **Targeted verb pack** (31, 0x20 heal / 0x21 kill / 0x22 goto /
   0x23 possess / 0x24 invulnerable / 0x25 rest / 0x26 limbo /
   0x2b toggle AI). One OBJECTID body each; replaces most of
   what the bridge verbs were faking. *Wire-implementable.*
4. **Give XP / level / gold** (31, 0x60–0x62 via the INT helper).
   *Wire-implementable.*
5. **DM jump** (31, 0x50 GotoPoint; 0x82 GotoPointTarget;
   0x83 all-players variant). Supersedes bridge `dm_jump`.
   *Wire-implementable.*
6. **Spawn pack** (31, 0x0a creature / 0x0b item / 0x10 placeable;
   later 0x0c–0x0f, 0x13). Supersedes bridge `dm_spawn`.
   *Wire-implementable.*
7. **Boot + ban via the SysAdmin `'s'` channel**
   (`Control.Boot. %08i` first). A different stratum than the
   framed messages, but our session layer already speaks
   unframed plaintext (the BN* login). *Wire-implementable.*
8. **Area list + object list** (request (31, 0x08)/(31, 0x01),
   replies (31, 0x07)/(31, 0x02)). Gives a real `dm_inspect`
   and area/object discovery. *Wire-implementable* (reply parse
   is the work).
9. **Get/set local variables** (31, 0x85 / 0x86). High utility
   for scripted scenes and quest state. *Wire-implementable.*
10. **Set time + difficulty** (31, 0x87 / 0x11, with the (31, 0x11)
    difficulty broadcast on receive). *Wire-implementable.*

Classified but not in the top 10:

- **Named player roster** — *split*: a presence roster
  (name, first class, portrait, object id) is
  *wire-implementable* via the PlayModule (31, 0x01)/(31, 0x03)
  pair and is built as `dm_roster` (see §6); a roster with
  area/position stays *wire-hard* — (31, 9) is an empty
  nudge and positions ride object replication.
- **Creator lists** (31, 0x06 reply) — *wire-hard*: serialized
  palette blobs.
- **Impersonate** (31, 0x29) — *wire-hard*: one OBJECTID to send,
  but behaving as the creature needs the possession/replication
  state behind it.
- **Group verbs** (major 39) — *wire-hard*: needs the client's
  group-selection state modelled.
- **Freeze** — *bridge-better*: no wire verb exists; the
  heartbeat-safe paralyze is module-side by design.
- **RunScript / RunScriptChunk** (15, 0x08 / 0x1d) —
  *bridge-better*: the queue gives the same execution with an
  audit trail.
- **Cheat debug toggles** (most of major 15) — low value;
  *wire-implementable* but not worth early slots.
- **StatMod** (31, 0x84) — *wire-implementable* once the stat-id
  table is enumerated; blocked on that table, not the message.

## 9. What stayed indeterminate

- Server handler cases for (31, 0x2a), (31, 0x2c–0x2f): targeted
  object verbs (the server reads an OBJECTID and fetches the
  object, like §2a), but no client caller passes them as a
  constant, so their semantics are unknown. Likewise (31, 0x64)
  is an INT-helper verb with no constant caller found, and the
  server accepts (31, 0x02), (31, 0x04), (31, 0x12) with no
  client sender identified (possibly legacy).
- The `…_String` DM helper (0x7fcf90): no constant-minor caller
  found.
- StatMod (31, 0x84) stat-id enumeration (which INT means which
  ability/save/age).
- Manifest pair (31, 0x30 / 0x31): which value is on vs off.
- Full-form chat BOOLs and trailing CExoString: exact roles.
- SetTime (31, 0x87): which of the four INTs is which clock
  component.
- Whether the (31, 0x14) DM Login elevation is required on
  servers with a separate DM password when joining directly as
  a DM (our test-server flow joined as DM without it).

## 10. Login-layer packets — BNCS / BNVR / BNVS

Documentation only. This section records the public-documentation
picture of the CD-key login packets and the spike's EE observations
against it; it does not revise AUTH.md §6 or `BNVR_CODES` in
`src/nwn_dm_mcp/protocol.py`.

Sequence (NWN1-era documentation, Luigi EDB 671): BNES/BNER
discovery, then BNCS, then BNVR, then one further server packet
(uninspected in the source), then BNVS, then accept or BNVRR
("not accepted", the NWN1 master-auth stage). In EE the whole
exchange rides inside Noise frames; BNCS is rejected unencrypted.
neverwinter.nim implements the BN** discovery packets but none of
BNCS/BNVR/BNVS.

Packet shapes as documented:

- **BNCS**: `"BNCS"` + `\x00\x14` + `\x10` + version dword +
  `\x03\x00` + `\x01` + random dword + size-prefixed nickname +
  size-prefixed 8-char public key. The public key derives from the
  full CD key (every second character, chars 2–16); the full key is
  35 alphanumeric chars, stored as 7 groups of 5 in `nwncdkey.ini`.
- **BNVR**: EDB documents only bytes 6/7 — accept marker `0x56` at
  byte 6, response code at byte 7. The spike's parse reads the code
  at BNVR+5 after the `R` verdict byte, with success at byte 4 =
  `0x41` (verified live many times); EDB's 6/7 numbering most likely
  counts a 2-byte NWN1 framing prefix. Fields beyond the verdict
  byte and code are undocumented.
- **BNVS**: `"BNVS"` + `\x50\x03` + five size-prefixed strings
  (40, 40, 40, 32, 32). Semantics unlabelled in the source;
  inference (labelled): three full CD keys + two credential fields.

Caution: the shapes above are EDB's NWN1-era documentation, **not**
the verified EE wire shapes. The EE client's BNVS sends
`0x50 0x01 0x28` + three space-separated strings, and `build_bncs`
in `src/nwn_dm_mcp/protocol.py` carries the EE BNCS layout. Do not
copy the EDB shapes into client code; they are recorded here as the
public-documentation baseline the EE observations were checked
against.

### BNVR response codes

EDB 671 (NWN1 era, 2004, Auriemma) is the only public code table.
EE status from spike observation (2026-12-01):

| BNVR code | Meaning (EDB 671, NWN1 era) | EE status |
|---|---|---|
| (accept) | byte 6 = `0x56` (EDB numbering; spike parse: byte 4 = `0x41`) | verified live |
| 2 | wrong version | unverified in EE |
| 3 | (not in EDB table) | spike-observed: bad password |
| 5 | server full | unverified in EE |
| 6 | same name already exists | unverified in EE |
| 10 | banned | unverified in EE |
| 12 | nickname contains wrong chars | RESOLVED 2026-12-01: single-variable retest (known-good account, checksum-valid generated key) rejected code 12 at BNVS — in EE, 12 tracks key-auth rejection; the EDB mapping is NWN1-era, renumbered or not carried over |
| 32 | password protection | unverified in EE |
| other | generic not-accepted | — |

Retest record (spike, 2026-12-01): same account and password as the
known-good DM login; only the key changed (generated,
checksum-valid, public id KDXPRCYJ). BNVR rejected, code 12;
handshake, BNCS and BNCR clean; rejection lands at BNVS; engine log
silent (key-auth refusing before join). The nickname reading of
code 12 is dead — the identical account logs in fine with the real
key. The local validity algorithm is stricter than checksum; its
RE remains the open piece for player-bot keys.

### Key-auth modes (settings.tml)

- `always` (default): master required.
- `last-known`: local last-known record check; new players rejected.
- `if-reachable`: master used when available; keys not checked if
  the master is unavailable.
- `enforce-on-private-networks = false` (default): on LAN the
  server lets clients in regardless when the master is down, but
  logs a message.

Open mechanism question: the spike runs `if-reachable` with
`enforce-on-private-networks = false`, and a localhost client was
still key-auth enforced. The documented exemption is conditioned
on the master being down, so it may never have engaged; the
stronger candidate (inference) is that the BNVS-stage local check
runs regardless of master-auth mode, which governs master
verification only. Discriminators: (1) grep the spike log for the
exemption's log line; (2) same key under `always` vs
`if-reachable` (12 in both = local check is mode-independent);
(3) same login from a LAN peer instead of localhost (loopback may
classify separately from private networks).

Sources: Luigi EDB 671 (aluigi.altervista.org); NWN fandom CD_key
page (key structure, public-id derivation); Synacktiv NWN:EE
write-up (EE transport, if-reachable lab mode); spike observations
2026-12-01. Full sourced notes: tim4net/rougaroux
`docs/nwn-dm-client-research.md`.
