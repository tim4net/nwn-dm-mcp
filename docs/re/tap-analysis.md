# Tap Capture Analysis — Rougaroux spike, R6 gibberling spawn (2026-12-09)

Workstream C, 2026-12-09 ~18:27 CT. Read-only analysis only: no second gdb
attach, no restart, no reboot. Sources: `~/tapwork/capture.log`,
`~/tapwork/tap_prod.py` / `tap_arm_window.py` (the armed tap's own code),
`podman logs nwn-spike`, spike DB
`/home/saskia/nwn-spike/database/rougaroux_spike.sqlite3nwnxee`.

## HEADLINE FINDING — the production tap cannot see the R6 event at all

The tap armed on the live spike nwserver (PID 3287236, confirmed live;
gdb PID 3294460 attached since 12:23 CT = 18:23 UTC, matching the
`### tap production armed 2026-12-09T18:23:45.489Z` line in capture.log)
is **inbound-only and hooks exactly three C2S handler classes**:

`tap_prod.py` breakpoints (complete list):

- `CNWSMessage::HandlePlayerToServerChatMessage` — major 0x09, "chat"
- `CNWSMessage::HandlePlayerToServerLevelUpMessage` — major 0x1D, "levelup"
- `CNWSMessage::HandlePlayerToServerLoginMessage` — major 0x02, "login"
- `HandlePlayerToServerMessage` dispatch — but logged **only** if the head
  matches login/levelup (`70 02…`, `70 1d…`, or leading 0x02/0x1D)
- `CServerExoApp::LoadCharacterStart` (+Internal)

There is **no S2C (server→client) hook of any kind**, no Input hook
(major 0x06), no object/use/examine/dialog hook, no appearance/perception
hook. Whole-file inventory of capture.log (2,675 lines, Dec 4 + Dec 6 + Dec 9):

- handler=login ×168 (minor 0x11 ×104, 0x0f ×59, 0x13 ×5)
- handler=chat ×43 (minor 0x0e ×31, 0x01 ×6, 0x02 ×6)
- handler=levelup ×38 (minor 0x04 ×24, 0x00 ×14)
- handler=input / movement / attack / use / examine: **×0, by construction**

Therefore capture.log can neither prove nor disprove what the server sent
Eltharion's seat at spawn time. Any claim of the form "the tap shows the
server did/did not send perception frames" would be false — those frames
are outside the tap's design, not absent from the wire.

## 1. Spawn streaming (R6, ribbon oak) — target verdict

### Timeline (UTC, 2026-12-09), server log + DB + capture correlated

| Time | Event | Source |
|---|---|---|
| 21:22:19–20 | eltharion joins as Player 3; capture: login minor=0x11 account `legalplayer2`, player=0x5570cbcd4ce0, head `700211170000006c6567616c706c6179657232000000000d`, buf@+0x38 `170000006c6567616c706c617965723200000000` | podman + capture.log:2611 |
| 21:22:28 | capture: login minor=0x0f (char confirm), buf `060000` | capture.log:2623 |
| 21:22:41 | BRIDGE [speak] #343 — Célie greet in Hall | podman |
| 21:23:46 | BRIDGE [jump] #344 from dmfi_start_area:47.52:46.14 → Square | podman |
| 21:23:53 | LOCPERSIST save eltharion → riverthrowvillag (33.8, 98.0) | podman |
| 21:27:53 | tharivol joins; capture: login `legalplayer3`, player=0x5570cd241cd0 | podman + capture.log:2633 |
| 21:28:01 | capture: login minor=0x0f for Tharivol seat — **last capture entry before the R6 window** | capture.log:2645 |
| 21:33:01 | BRIDGE [move] #345 done | podman |
| 21:39:08 | BRIDGE [inspect] #346 done: oid:4cc8 type:64 loc:RiverthrowVillageSquare:42.21:97.39 (the ribbon oak) | podman |
| **21:41:02** | **DMVOICE: "Eltharion Moonwatcher examined the ribbon oak — quest arc1_ribbon given" + "oak roots: 3 gibberlings on Eltharion Moonwatcher"**; DB module row `RGX_ARC1_OAK_DONE` stamped exactly `2026-12-09 21:41:02` | podman + DB |
| 21:41:03 | CHAT ch13 ×3: Renton's Apprentice `NW_I_WAS_ATTACKED` (static NPCs engage the spawns) | podman |
| 21:41:04 | Célie / Waystone / Tante Eulalie: `BC_FIGHTING` | podman |
| 21:41:06 | Gibberling `NW_I_AM_DEAD` (1st death shout) + `NW_ATTACK_MY_TARGET`, `NW_I_WAS_ATTACKED` | podman |
| 21:41:16 | Gibberling `NW_I_AM_DEAD` (2nd) | podman |
| 21:41:28 | Gibberling `NW_I_AM_DEAD` (3rd) — the death cited in the tasking is the last of three shouts, not the only death | podman |
| 22:12:30–43 | BRIDGE [inspect] #347–349 refused: `no such tag: zep_gibber_001` (nth 0,1,2) — all three gibberlings already gone from the world ~31 min later | podman |
| 22:17:32 | BRIDGE [move] #350 done | podman |
| 22:18:22 | DMVOICE: quest XP +150; "Célie: arc1_ribbon complete, arc1_dogs given"; DB: eltharion `arc1_ribbon` stage 2 and `arc1_dogs` stage 1, both `2026-12-09 22:18:22` | podman + DB |

Correction to the tasking premise: server log shows **three**
`NW_I_AM_DEAD` shouts (21:41:06, 21:41:16, 21:41:28), i.e. the fight was
NPC-driven (Renton's Apprentice attacked at 21:41:03, before any gibberling
death) and all three spawns appear to have died to static NPCs within
26 seconds — none of it involved a player attack frame.

### What the capture contains for the spawn window: NOTHING

- Zero capture.log entries between **21:28:01.994Z** (Tharivol login
  confirm) and **23:21:46.416Z** (merrickdupelade login) — a ~1 h 54 m hole
  that fully contains 21:41:02–21:41:28. The tap was armed and the server
  was busy (bridge actions #345/#346, the spawn, the fight) throughout.
- The oak examine/use that triggered the spawn is itself invisible: it is
  not a chat/login/levelup message, so no handler entry exists for it.
- `grep -i "gibber|ribbon|Riverthrow"` over capture.log: **no hits**.
- Static-creature comparison is likewise impossible from this file: area
  entry sends appearance/perception S2C, and the tap has no S2C hook, so
  there is no "frames his seat received for static creatures" baseline in
  capture.log either. The only area-entry artifacts present are the two
  login frames above (minor 0x11 buflen=20, minor 0x0f buflen=3 `060000`).

**PROVES:** the spawn, fight, and deaths happened server-side at the times
above (podman + DB, independent of the tap). The tap was live before and
after the window (logins at 21:22/21:27 and 23:21 recorded normally).
**SUGGESTS:** nothing about the wire — the tap is blind here by design.
**ABSENT:** every S2C appearance/perception/object-create frame class;
the C2S examine/use frame that triggered the spawn.

## 2. Movement — target verdict

- capture.log (production tap): **zero movement frames from any session,
  any date.** Movement/input traffic is major 0x06
  (`HandlePlayerToServerInputMessage`), which tap_prod.py does not hook,
  and its DispatchBP explicitly filters out everything except majors
  0x02/0x1D.
- No session in the Dec 9 capture is a real/GUI client: accounts are
  `legalplayer2` (Eltharion seat, 21:22), `legalplayer3` (Tharivol seat,
  21:27), `saskiaadm2` (DM seat, 19:27:26), `merrickdupelade` (23:21:46) —
  all protocol/test seats. So there is no "real client movement" sample in
  this file to contrast with protocol-client action-queue movement.
- Adjacent evidence (NOT Dec 9, NOT capture.log): the older combined tap
  `tap_session.py`/`tap_cast.py` DID hook Input and wrote
  `~/tapwork/capture_cast.log` (Dec 7–8). Its input inventory:
  minor 0x12 ×34, 0x05 ×41, 0x0b ×16, 0x08 ×11, 0x0d ×8, 0x10 ×2.
  Wire shape at dispatch: `7006…` ('p', major 0x06, minor byte 2), e.g.
  `=== 2026-12-07T14:38:07.283Z dispatch a1=1 len=22 head=700612150000006600000000000001feffff7f000000`
  → handler=input minor=0x12 buflen=18 buf@+0x38
  `150000006600000000000001feffff7f0000`.
  Small minors are 8-byte bodies, e.g. minor=0x05/0x0b
  `0b000000f5ffffff`, minor=0x08 `0b000000d34d0000`.
  These are Dec 7–8 protocol/test seats too — still no GUI-client sample.

**PROVES:** production capture contains no movement traffic whatsoever;
the starving action-queue movement question cannot be answered from it.
**ABSENT:** both sides of the requested comparison (GUI movement and
protocol-client movement) for Dec 9.

## 3. Combat / attack — target verdict

- capture.log: **zero combat/attack frames, any session, any date** — no
  Input hook, no attack handler hook, no S2C combat feedback hook.
- The only combat evidence for Dec 9 is server-side AI bark strings in
  podman logs (ch 13): `NW_I_WAS_ATTACKED`, `NW_ATTACK_MY_TARGET`,
  `NW_I_AM_DEAD`, `BC_FIGHTING` at 21:41:03–21:41:28 (quoted in the
  timeline). These are script/AI shouts logged by the server, not wire
  frames, and the combatants were static NPCs vs the gibberlings.
- No DM attack exists in the window: the only DM-seat login Dec 9 is
  `saskiaadm2` at 19:27:26Z, and no DM combat appears in the server log
  around 21:41.

**PROVES:** NPC-vs-spawn combat ran server-side. **ABSENT:** any
player/DM attack wire frame, in either direction.

## 4. Controlled events that would supply the missing classes

(Not staged — testers are in-world; for the parent to schedule.)

1. **Spawn streaming:** re-arm a tap variant that hooks an S2C send path
   (e.g. a `SendServerToPlayer*` / player-update / perception function —
   the level-up taps already demonstrate a working S2C hook pattern with
   `SendServerToPlayerLevelUp_Confirmation` in tap_lvl.py) plus Input
   major 0x06, then have one protocol seat trigger a fresh scripted spawn
   (another oak-class examine) while a second seat area-enters the same
   area. That yields the static-creature S2C baseline and the dynamic-spawn
   S2C stream for the same seat type, directly comparable.
   Cheaper interim: pcap on the spike port during a controlled spawn —
   the Dec 7 `lane2_examine.pcap` precedent shows pcap capture works here.
2. **Movement:** one GUI client and one protocol client each doing a
   simple click-move / WASD leg in an empty area under an Input-hooking
   tap (tap_session.py already exists and is proven) — capture_cast.log
   format is the ground-truth wire shape to diff against the protocol
   client's action-queue nodes.
3. **Combat:** one seat (either client type) making a single melee attack
   on a static creature under the same Input+S2C tap, so the C2S attack
   action and the S2C combat feedback are both on record.

## Frame excerpts (capture.log, verbatim)

Eltharion seat login, 2026-12-09T21:22:20.623Z (lines 2611–2612):
```
=== dispatch a1=0 len=24 head=700211170000006c6567616c706c6179657232000000000d
=== handler=login minor=0x11 player=0x5570cbcd4ce0 buflen=20 cursor=4
  buf@+0x38 hex=170000006c6567616c706c617965723200000000   ("legalplayer2")
=== handler=login minor=0x0f buflen=3  buf@+0x38 hex=060000   (21:22:28.644Z)
```
Only Dec 9 chat frame from a play seat, 2026-12-09T19:31:05.298Z
(player=0x5570cdf1edd0, chat minor=0x01, buflen=59):
```
buf@+0x38 hex=3e000000330000004261636b20696e207468652048616c6c2c20456c74686172696f6e2e20526561647920666f722074686520726567726f75702e
asc: ">...3...Back in the Hall, Eltharion. Ready for the regroup."
```
Note: the `buf@+0x08` dumps in capture.log are a stale/shared candidate
buffer (character data from other loads appears under unrelated logins —
e.g. Tharivol's BIC text under the 21:22 legalplayer2 entry); only
`buf@+0x38` is the actual message buffer. Do not attribute +0x08 content
to the session on that line.
