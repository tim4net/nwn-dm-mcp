# NWN:EE Protocol — Web Research Report (Workstream A)

Date: 2026-12-09 (America/Chicago)
Scope: PUBLISHED sources only, for build 8193.37-era NWN:EE, on:
(a) player movement updates / movement action queue,
(b) combat/attack client messages and action-queue processing,
(c) creature appearance / perception update messages to players.

## Bottom line (read this first)

**The published record is thin — close to empty — on all three target questions at the wire level.**

- No published source found gives the exact client→server message (major/minor, field layout) for native locomotion, nor for initiating an attack. Any specific major/minor or layout for those two in this report would be invented, so none is asserted. Both are marked **UNVERIFIED / NOT PUBLISHED** below.
- The one solid published wire-level source is Synacktiv's 2024 RE writeup (patched in 89.8193.37-13). It establishes the message framing, the dispatch architecture, exactly two concrete server→player (major,minor) pairs, and one creature-appearance payload layout. It does **not** cover movement, attack, input, or spawn/perception streaming.
- NWNX:EE source/docs establish server-side *function names and visibility/perception semantics*, not wire formats. neverwinter.nim / nwn-net establish only the cleartext server-query protocol (BNES/BNXR etc.), which is a different protocol from the in-game encrypted session.
- Beamdog 8193.37 patch notes confirm the protocol was hardened/compression-changed in 37, but publish no message catalogue.

Consequence: movement, attack, and spawn-streaming must be established by the binary/tap lanes (see §6 for exactly what each lane must prove). Web research cannot close them.

---

## 1. What IS published: framing and dispatch (sourced)

Source for all of §1 unless noted: Synacktiv, "Exploiting Neverwinter Nights",
https://www.synacktiv.com/en/publications/exploiting-neverwinter-nights?ref=blog.exploits.club
(version studied: 88.8193.36.13, Windows VMs; Linux binary noted as carrying more symbols.)

1. **Transport/discovery.** Game uses its own UDP protocol. LAN discovery: client broadcasts a packet starting with 4-byte identifier `BNES`; server replies with a packet starting `BNER` followed by the multiplayer game name. First exchanges are cleartext, later ones encrypted. (§ "Multiplayer attack surface")
2. **Session crypto.** On login the client initiates a key exchange using the Noise Protocol Framework; the game uses LibHydrogen (elliptic-curve / Gimli primitives). (§ "Multiplayer attack surface")
3. **Frame layer.** A decrypted packet contains a "frame" (per debug symbols):
   - `Magic` always `0x4D`
   - integrity via CRC-16
   - two `FrameId` fields, incremental — assumed by the authors to order message processing (their word: "We assume")
   - `nFrame` = number of frames a game message is split across
   - frame type ∈ {DATA, ACK, NAK}
   - `Length` = size of Frame Data
   (§ "Network Layers")
4. **Reassembly/decompression path.** `CNetLayerWindow::UnpacketizeFullMessages` reassembles frames, then `CNetLayerInternal::UncompressMessage` decompresses; the buffer goes to `CClientExoApp::HandleMessage` (client) or `CServerExoApp::HandleMessage` (host). (§ "Network Layers")
   - Corroborating stack trace in NWNX issue #1857 shows the server-side chain `CServerExoAppInternal::HandleMessage` → `CNWSMessage::HandlePlayerToServerMessage` → `CNWSMessage::HandlePlayerToServerLoginMessage`, fed from `CNetLayerInternal::UncompressMessage`:
     https://github.com/nwnxee/unified/issues/1857
5. **Message header.** First byte: `'p'` = from player, `'P'` = from server, `'s'/'S'` = ServerAdmin (different format). Next two bytes are **major** and **minor**: major = message category (examples given: Journal, Quest, Creature, Chat), minor = operation within the category. Then a length field and serialized data whose layout depends on the message type. (§ "Network Layers")
   - Client-side dispatch pseudocode confirms the read order: `Magic = *Buf; Major = Buf[1]; Minor = Buf[2];` then `CNWMessage::SetReadMessage(this, Buf+3, Len-3, …)`, gated on `Magic == 'P'` in `CNWCMessage::HandleServerToPlayerMessage`. (§ "Bypass ASLR")
6. **Serialization helper.** `CNWMessage` maintains a read cursor; `ReadWORD` = LE 16-bit (+2), `ReadINT` = LE 32-bit (+4), `ReadBOOL` reads from a separate bits buffer, `ReadCExoString` reads a bit-sized length then that many bytes. (§ "Network Layers")
   - Implication for a custom client (inference, labelled as such): scalar fields are little-endian, and booleans do not occupy the main byte stream — a layout error in either will desynchronise a hand-built message without necessarily failing framing.
7. **Server→player send API shape.** `CNWSMessage::SendServerToPlayerMessage(CNWSMessage*, PlayerId, Major:uint8, Minor:uint8, Buf, BufLen)` — the Frida PoC hooks/replaces exactly this to inject a message. (§ "Vulnerabilities", PoC code)
8. **Patch status.** The two vulnerabilities in the writeup "have been reported and patched"; Synacktiv links Beamdog's 89.8193.37-13 notes (2025-01-07). Beamdog's 8193.37 notes independently say: "Fixed potential out of bounds reads and writes in the network protocol. With thanks to Thomas Dubier at Synacktiv."
   Source: https://www.dreunoctem.com/showthread.php?tid=4787&pid=47478&mode=threaded (§ "Security")
   And 89.8193.37-13 lists "Network code improvements (70+ changes): Improved de/compression behaviour. Added server/client messaging debug logging. Network code hardening… Fixed relays not working."
   Source: https://nwn.wiki/pages/diffpagesbyversion.action?pageId=149291011&selectedPageVersions=1&selectedPageVersions=2
   - **Practical warning (sourced):** pre-37 wire observations (including Synacktiv's 8193.36-era layouts) may not be byte-identical under 8193.37, because 37 changed de/compression behaviour. The one place Synacktiv explicitly flags a version-dependent layout is in §3 below.

## 2. (a) Player movement / movement action queue

### 2.1 Wire level — NOT PUBLISHED

- No published source located names a client→server movement/input handler (no `HandlePlayerToServer…Input/Movement…` name, major/minor, or field layout) in NWNX:EE, Synacktiv, nwdocs/nwn.wiki, neverwinter.nim, or xoreos. Synacktiv explicitly notes xoreos (open-source Aurora reimplementation) has **no multiplayer implementation**: https://www.synacktiv.com/en/publications/exploiting-neverwinter-nights?ref=blog.exploits.club (§ "Introduction").
- Therefore: **the exact client→server message that initiates native locomotion is UNVERIFIED — not in the published record.** Do not adopt any major/minor for it from this report.
- Also **UNVERIFIED**: whether native locomotion is (i) a continuous position/orientation update stream, (ii) a click-to-move action-queue node, or (iii) both (keyboard/WASD vs click-to-move may be different paths — see §2.2, item 3, which hints they behave differently at the *gameplay* level; that hint is not wire evidence).

### 2.2 Gameplay-level action-queue semantics (sourced, NOT wire evidence)

These describe how the engine treats movement vs queued actions as observed in play/scripting. They are consistent with — but do **not** prove — the hypothesis that a movement node is handled on a different path from Use/cast nodes.

1. "Similar to a move action, an attack bypasses and cancels the action queue." — NWNWiki, Attack:
   https://Nwnwiki.com/wiki/Attack (§ "Notes")
2. Movement is excepted from round timers / free at any time; only one (standard) action per 6-second round otherwise. — nwn.wiki, "Round Actions and Casting":
   https://nwn.wiki/spaces/NWN1/pages/95518726/Round+Actions+and+Casting
3. Speedrunners' mechanics notes (community, gameplay-observed): "You can move around with WASD or clicking at almost any time… However, **this will cancel any queued actions you have at the time. The reverse is not true**: you can order a long move (via clicking on a distant target), then queue up other actions to perform after it completes." And: melee-only actions on distant targets (open door, attack) move the character to the target **without** cancelling queued actions.
   Source: https://kb.speeddemosarchive.com/index.php?title=Neverwinter_Nights/Mechanics_and_Glitches&oldid=37848 (§ "Timing rules")
   - Reading (inference, labelled): direct movement input appears to be a *queue-clearing, immediately-processed* input class, while click-to-move-to-object and Use/cast are *queued action* class. If our client sends locomotion **as an action-queue node**, starvation behind/against other nodes is exactly the failure mode this split would predict. This is a hypothesis for the tap lane to test (§6), not a published protocol fact.
4. PC walk/run rates are hardcoded from creaturespeed.2da line 0 (`PLAYER`: walk 2.00, run 4.00 m/s); DM line 8 (5.50 / 11.00). — nwn.wiki, "Creature Movement":
   https://nwn.wiki/spaces/NWN1/pages/38174878/Creature+Movement
   (Useful as a tap-lane sanity check: a real client's sustained native movement should not exceed run rate × speed modifiers.)

### 2.3 NWNX-side movement-adjacent facts (sourced, server-internal)

- NWNX:EE's Creature plugin exposes movement-related creature properties and the Player plugin exposes player properties, but the published Doxygen index does not document any client input/movement message handler:
  https://nwnxee.github.io/unified/modules.html and https://github.com/nwnxee/unified (README: "NWNX:EE (build 8193.37.17 - v89)")
- **UNVERIFIED:** any claim that NWNX hooks a named player-input message function for locomotion. No such hook name was found in the published docs/issues searched. The binary lane should enumerate `CNWSMessage::HandlePlayerToServer*` symbols in nwserver-linux directly (§6) rather than relying on NWNX docs.

## 3. (c) Creature appearance / perception updates to players

(Taken before attack, because this is the one area with a concrete published wire layout.)

### 3.1 The one concrete server→player creature message published

Source: Synacktiv, as above, § "Vulnerabilities" (second vulnerability + PoC).

- **Major = 5, Minor = 1** reaches `CNWCMessage::HandleServerToPlayerCreatureUpdate_Appearance` (client-side handler for a server→player creature-update/appearance message).
- PoC payload construction (offsets are within the buffer passed to `SendServerToPlayerMessage`, per the published Frida code):
  - `+3`: uint32 `0x1C` — commented `// bitPos`
  - `+7`: uint8 `0x50` — commented `// HandleServerToPlayerUpdate_Appearance`
  - `+8`: uint8 `5` — commented `// OBJECT_TYPE_CREATURE`
  - `+9`: uint32 object id (example valid id observed in real exchanges: `0x80000013`)
  - `+0x0D`: uint16 `0x100` — commented `// flags`
  - `+0x0F`: uint8 count of (index,value) writes (PoC uses 4)
  - then per write: uint8 index, then value
  - **Version-dependent value width (critical):** in the handler pseudocode, if `_bVersionSup_8193_35` the value is `ReadWORD` (16-bit), otherwise `ReadBYTE` (8-bit). PoC writes uint16 values. So on 8193.37 the appearance-part values are **16-bit**.
- Handler semantics: it first calls `CNWCCreatureAppearance::GetPartVariations(…, Buf, 0)` when count ≤ 9, then applies count × (index → Buf[index]) into an 18-entry uint16 array. (The missing index bounds check is the vulnerability; patched in 37 per §1.8 — the *layout*, not the bug, is what matters here.)
- **What this does NOT establish:** (5,1) is an appearance *update for an already-known creature*, per its handler name and its need for a valid existing object id. Nothing published says (5,1) creates/introduces a creature to a client, and nothing published gives the major/minor of a creature *add-to-visible-list / full creature update* message. **Any claim that (5,1) is the spawn-announcement message is UNVERIFIED and, on the published evidence, unlikely.**

### 3.2 The other concrete server→player pair published

- **Major = 0x02, Minor = 0x0A (10)** → `CNWCMessage::HandleServerToPlayerLogin`, the "character conflict with an existing saved character" message, carrying two serialized lists (class list: `ReadBYTE(8)` count, then per entry `ReadINT(32)` class + `ReadBYTE(8)` level; then `ReadDWORD(32)` experience). Source: Synacktiv, § "Vulnerabilities" (first vulnerability).
- Also named, without numbers: `CNWCMessage::HandleServerToPlayerPortalActivatePortal` and `HandleServerToPlayerCharacterDownload` (minor == 2 within its category; category number **not** published — do not infer it). Source: Synacktiv, §§ "Activate Portal" / "Bypass ASLR".
- Client dispatch switch (partial, from published pseudocode): major 1 = "ServerStatus" → `HandleServerToPlayerServerStatus`; major 2 = "Login" → `HandleServerToPlayerLogin`. Source: Synacktiv, § "Bypass ASLR".

### 3.3 Perception / visibility semantics (sourced, engine-level, NOT wire-level)

1. **Hardcoded visibility ceiling 40.0 m; player perception range from ranges.2da line 12 "PercepRngPlayer": 35 m sight (primary) / 20 m listen (secondary).** Non-static placeables spawn/appear slightly earlier than NPCs *because* of the 40 m hard cap vs 35 m creature range. Creatures maintain per-pair perception lists (Heard / Seen); players rely on the same list for what the game shows them and what they can click to attack.
   Source: nwn.wiki, "Creature Line of Sight and Perception":
   https://nwn.wiki/spaces/NWN1/pages/38174882/Creature+Line+of+Sight+and+Perception (§§ "Perception Ranges", "Perception States")
2. **Per-observer visibility is a first-class server concept, overridable per (player, target):** NWNX Visibility plugin — `NWNX_Visibility_Get/SetVisibilityOverride(oPlayer, oTarget, nOverride)` with values DEFAULT=-1, VISIBLE=0, HIDDEN=1, DM_ONLY=2, ALWAYS_VISIBLE=3, ALWAYS_VISIBLE_DM_ONLY=4; "player state overrides the global state".
   Sources: https://nwnxee.github.io/unified/group__visibility.html and https://nwnxee.github.io/unified/dark/nwnx__visibility_8nss.html
   - Relevance (inference, labelled): the server maintains a per-player visible-object decision; a newly spawned creature reaches a given client only if that server-side decision/update fires for that player. A custom client that never triggers/qualifies for the update will silently miss spawns while receiving static (area-load-time) creatures — matching the reported symptom shape, but **not** identifying the missing trigger.
3. **Appearance is also per-player overridable server-side** (NWNX Appearance plugin: "allows the appearance and some other things of creatures to be overridden per player"):
   https://nwnxee.github.io/unified/modules.html
4. **UNVERIFIED / NOT PUBLISHED:**
   - The major/minor and layout of any server→player "add creature to visible list", "full creature update", "destroy/remove object", or "creature position update" message.
   - The trigger conditions/timing (perception tick? area update loop? on-demand?) under which the server sends a newly spawned creature to an already-present player.
   - Whether the client must send anything after area entry (a "ready"/perception-arming/visibility-request message) to start receiving dynamic spawn updates. **No published source describes such a client→server arming message — and none rules one out.** This is the single most important open question for gap 3 and only the tap/binary lanes can answer it (§6).
   - Whether static-vs-spawned asymmetry is a known engine behaviour. No published source found states it.

## 4. (b) Attack / combat client messages

### 4.1 Wire level — NOT PUBLISHED

- No published source located gives: a client→server attack message (major/minor/layout), a `HandlePlayerToServer…Attack/Combat…` handler name, an action-queue-node wire format for attack, or the numeric action type for attack as sent by a real client. **All such specifics are UNVERIFIED.**
- NWScript-level `ActionAttack` exists as a scripting function (it "maps to a numbered engine routine" like other NWScript calls) — but that is the script VM's internal numbering, **not** evidence of a network message shape:
  https://vectree.io/pdf/c/nwscript (§ "nwscript.nss Function Library") — treat any attempt to reuse script action numbers on the wire as UNVERIFIED until tap-proven.

### 4.2 Gameplay-level combat semantics (sourced, NOT wire evidence)

1. Attack **bypasses and cancels the action queue** (like a move action); changing attack target mid-round blocks remaining attacks in that round. — https://Nwnwiki.com/wiki/Attack
2. One standard action per 6 s round; attacks are standard actions; movement and Attacks of Opportunity are excepted. — https://nwn.wiki/spaces/NWN1/pages/95518726/Round+Actions+and+Casting
3. Scripting-side: `ActionAttack` "will just continue until the attack target is dead, or until ActionAttack is canceled manually"; `ClearAllActions(TRUE)` also clears combat state. — Neverwinter Vault forum, "Action Scripting": https://forum.neverwintervault.org/t/action-scripting/268
   - Reading (inference, labelled): at the engine level attack behaves like a *persistent, queue-bypassing* state, not a one-shot queued node. That suggests (hypothesis only) a real client may initiate attack via a targeted-action / object-interaction path (cf. §2.2 item 3: clicking a distant enemy runs you to it and attacks, without cancelling queued actions) rather than via a dedicated "attack packet". The tap lane must distinguish: dedicated attack message vs Use/action message with attack action-type vs target-selection message. All three shapes are **UNVERIFIED**.

## 5. Ecosystem check (what each named starting point actually contains)

| Source | What it actually publishes | URL |
|---|---|---|
| Synacktiv RE writeup + PoC | Framing, dispatch, CNWMessage serialization, (2,10) login-conflict, (5,1) creature-appearance-update, portal/download handler names, SendServerToPlayerMessage signature. No movement/attack/input/spawn messages. | https://www.synacktiv.com/en/publications/exploiting-neverwinter-nights?ref=blog.exploits.club |
| NWNX:EE (nwnxee/unified) | Server-side hooks/plugins by *function name*; build "8193.37.17 - v89". Published docs cover Visibility/Appearance/Player/Creature script APIs (§§2.3, 3.3). No wire catalogue found. Issue #1857 corroborates server HandleMessage dispatch chain (§1.4). | https://github.com/nwnxee/unified ; https://nwnxee.github.io/unified/modules.html |
| neverwinter.nim (niv) / nwn_net | **Cleartext query protocol only:** BNES→BNER (session name), BNXI→BNXR (extended info), BNDS→BNDR (description), BNLM→BNLR, BSST→BSSR; master-server BMST/BMMA/BMRA families; packets defined in `private/packets.nim`, arpie-serialized, size-prefixed strings. This is the server-browser protocol, **not** the encrypted in-game session — it contains nothing on movement/attack/perception. | https://deepwiki.com/niv/neverwinter.nim/3.6-network-utilities |
| xoreos | Open-source Aurora reimplementation; explicitly **no multiplayer implementation** (per Synacktiv § "Introduction"). | via Synacktiv link above |
| nwn.wiki / NWNWiki | Engine/gameplay semantics: perception ranges & 40 m cap, creature movement rates, round/action timing, attack queue-bypass. No wire formats. | URLs in §§2–4 |
| Beamdog 8193.37 notes | 37-13: 70+ network changes, de/compression changes, hardening, Synacktiv fixes, relay fix, "Player network latency is now tracked… `GetPlayerNetworkLatency`". No message catalogue, no movement/attack/perception protocol changes itemised. | https://nwn.wiki/pages/diffpagesbyversion.action?pageId=149291011&selectedPageVersions=1&selectedPageVersions=2 ; https://www.dreunoctem.com/showthread.php?tid=4787&pid=47478&mode=threaded |
| nwn-lib / nwn-rs / "nwdocs" / standalone NWN client or server reimplementations | **Nothing found** in web search that publishes an in-game session protocol implementation or message catalogue. If such a project exists, it is not discoverable under those names via public search as of this run — stated as a search result, not as proof of non-existence. | — (negative result) |

## 6. What the binary / tap lanes must establish instead

Because §§2.1, 3.3(4), 4.1 are unpublished, the following are the minimum decisive experiments. (Framing for these lanes, not findings.)

**Movement (gap 1)**
1. Tap a real client in three separate captures: (i) WASD/arrow-key movement, (ii) click-to-move to empty ground, (iii) click-to-move to a usable object. Diff the client→server messages: are (i) and (ii) the same major/minor? Does either resemble the action-queue node shape our client already sends for Use/cast, or is it a distinct message?
2. In the same captures, record cadence: is movement a stream (repeated updates while moving) or a single destination message? Record whether the real client sends anything *before* the first movement (an arming/enabling message our client may lack).
3. Binary lane: enumerate `CNWSMessage::HandlePlayerToServer*` symbols in the Linux nwserver (Synacktiv notes the Linux binary carries more symbols) and map each handler to its (major,minor) dispatch case; identify which handler writes position vs which enqueues an action node.

**Attack (gap 2)**
1. Tap a real client: click-attack a creature in melee range; click-attack a creature out of range (tests the run-to-target path, §4.2.3); ranged attack if available. Diff against a Use-object capture with the same client.
2. Determine which of the three candidate shapes (§4.2.3) is real, and capture the exact bytes including target object id encoding and any action-type field.
3. Binary lane: find the server handler reached by that message and confirm whether it sets a persistent combat state or enqueues a node.

**Spawn streaming (gap 3)**
1. Tap a real client already in an area while a second actor (DM/script) spawns a creature in sight range (≤35 m, §3.3.1) and, as a control, out of range (>40 m). Capture the server→player message(s) at spawn time; identify major/minor and whether a full-creature message precedes any (5,1)-type appearance update.
2. Diff the real client's post-area-entry client→server traffic against our client's, message by message, from area-load to first dynamic spawn — looking specifically for any message our client never sends (the hypothetical arming message, §3.3.4).
3. Binary lane: locate the server function that adds an object to a player's visible list (NWNX Visibility plugin's hook target is the published starting point, §3.3.2) and trace what client/session state it checks before sending.

## 7. Method / negative-result note

Searches run 2026-12-09 (CT) across: NWNX:EE repo/docs/issues, Synacktiv, neverwinter.nim (DeepWiki), nwn.wiki, NWNWiki, Beamdog 8193.37 patch-note mirrors, and general web for NWN protocol documentation / custom clients / Ghidra writeups. Generic search results claiming NWN "message type" tables that turned out to belong to other games (Minecraft-derived, Lineage, unrelated projects) were discarded and are not cited. Every concrete number in §§1–3 is tied to the source shown next to it; everything else is explicitly marked UNVERIFIED.
