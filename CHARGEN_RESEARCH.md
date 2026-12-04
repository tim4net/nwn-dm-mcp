# Character creation & level-up — published sources + binary research

Status: research only (2026-12-03). No live experiments were run for this
document. It answers two questions for the player MCP: what would it take to
(a) create a character over the wire and (b) level up over the wire, the two
flows PLAYER.md lists as not implemented.

Short answers:

- **Level-up is a small, fully mapped flow** (major `0x1D`). The submission
  layout below is corroborated field-for-field by three sources: the
  published `nwn-message.py` definitions, OpenWinter's independent sender
  implementation, and the read sequence inside the actual `nwserver`
  binary's `CNWSMessage::HandlePlayerToServerLevelUpMessage`.
- **There is no step-by-step chargen protocol.** The client builds the
  character locally and uploads the finished `.bic` in one login message,
  `(02, 0x13)`, as a length-prefixed blob. "Character creation" for the
  player MCP therefore means: build a legal `.bic` offline, then send
  `(02, 0x13)`. No chargen state machine exists to reverse-engineer.

## 1. Published sources — verdicts

### niv/nwn-message.py — THE published spec (GPL-3.0)

`github.com/niv/nwn-message.py` (also on PyPI as `nwn-message`). A registry
of Python dataclasses covering, in its own words, "the full message index
from the game binary," indexed by `(major, minor, direction)`, with field
types, size prefixes, bitmask-conditioned lists, and conditional guards
expressed declaratively. `src/nwn_message/messages/levelup.py` and
`messages/login.py` are the relevant files; both layouts are reproduced in
§3/§4 below.

Caveats that matter for us:

- It targets NWN:EE **8193.37.17** only.
- Its client transport deliberately speaks only to servers running the
  **NWNX_WSNetLayer** plugin (WebSocket bridge); the author withholds a UDP
  transport "to reduce the likelihood of abuse." The WSNetLayer encoding is
  a *simplified* wire format (per OpenWinter's docs, it puts a type byte
  before every field) — it is **not** byte-identical to the native
  `CNWMessage` stream our client speaks. What transfers is field order,
  field types, and conditional structure. Where this document claims a
  layout, the claim is anchored in the native server binary's read
  sequence, with nwn-message.py as the semantic map.
- A handful of irregular messages (level-up is one) carry hand-written
  read/write methods in the library; those encode hard-won empirical
  knowledge (e.g. the ability-gain conditional, §3).

### OpenWinter — NOT a wire source for the native protocol; useful checklist

`github.com/Ambitosis/OpenWinter` (clean-room C# engine). Verdict:
**OpenWinter does not speak Beamdog's native UDP/`CNWSMessage` protocol,
and its own multiplayer is a different protocol entirely.** Evidence from
its README (repo state 2026-12-03):

- "Server and players must run the same OpenWinter version"; connections
  check "the protocol, engine version and a source fingerprint" — i.e. its
  client↔server traffic is OpenWinter-to-OpenWinter only.
- It reaches real NWN:EE servers only through the NWNX_WSNetLayer plugin
  (`docs/NETWORKING.md`): "the client also joins NWN:EE servers that run
  the NWNX_WSNetLayer plugin."
- Its `src/OpenWinter.Net.Nwn` codec is **generated from nwn-message.py**
  (`tools/nwnproto/generate.py` header; GPL-3.0 attribution in `LEGAL.md`),
  so it is a downstream consumer of the same spec, not an independent
  protocol source. Where its generated code and nwn-message.py differ, the
  generator's `apply_corrections` notes are themselves useful field notes
  (they record where recorded traffic disagreed with the definitions).

What OpenWinter *is* good for:

- **An independent send-side implementation** of exactly our two flows,
  written against real servers via WSNetLayer:
  `Bridge/NwnProgression.cs` builds and sends `LevelUpBegin`, then a
  `LevelUpNull` whose doc comment is a field-for-field semantic checklist
  of the level-up submission ("the class, the raised ability when one is
  due, the hit points the level gives, the ranks added to each skill
  raised, the skill points left, the feats chosen and granted, the spells
  learnt by spell level, the associates, and the class's domains or
  school"). `Bridge/NwnCharacterCreation.cs` builds a `.bic` and sends it
  via `LoginNewServerCharacter` — confirming the upload model of §4.
- **Measured facts** (their transport; treat exact numbers as
  to-be-remeasured natively): a character file must fit one client frame —
  their cap works out to a 4075-byte file passing and a 4076-byte file
  stopping the server; their `Compact()` strips defaulted/empty GFF fields
  (and then prepared-spell lists) to get under it; the server's stored copy
  re-expands every field, and login then proceeds with Enforce Legal
  Characters on.
- Its parity/ folder and rules code are a semantic checklist for what a
  level-up *consists of* (2DA-driven), nothing more.

### Synacktiv, "Exploiting Neverwinter Nights" (2024)

Publishes the frame/message format, `CNWMessage` read primitives
(including ReadBOOL-from-the-bit-region — the same primitive that made our
tell layout work), Frida hook points, and handler pseudocode for
server→player login minor `0x0A` and creature appearance `(5,1)`. It does
**not** publish chargen or level-up layouts. No contradictions with
anything below; in fact its `(2, 0x0A)` pseudocode (class list + class
levels + XP, read as BYTE-counted INT/BYTE pairs + DWORD) independently
matches the published `LoginCharacterQuery` layout in §4.

### Everything else checked

- `niv/neverwinter.nim`: server-query packets only (BNES/BNXR family). Out
  of scope.
- NWNX / Anvil: server-side APIs, not wire protocol. (NWNX_WSNetLayer is
  the bridge plugin both published clients target; our native-UDP client
  does not need it.)

## 2. Handler inventory (server binary)

Binary: `nwserver`, Linux amd64, **not stripped**, taken from the
`nwnxee/unified` container image (`/nwn/data/bin/linux-amd64/nwserver`,
the spike/live server installs). No client `nwmain` binary was reachable
on any other household machine checked (crash reports only), so
sender-side layouts rest on the published spec + server read sequences.

| Symbol | Address | Role |
| --- | --- | --- |
| `CNWSMessage::HandlePlayerToServerLevelUpMessage(CNWSPlayer*, uchar)` | `0x668130` | All C2S major-`0x1D` traffic |
| `CNWSMessage::HandlePlayerToServerLoginMessage(CNWSPlayer*, uchar)` | `0x65ec20` | All C2S major-`0x02` traffic |
| `CNWSMessage::HandlePlayerToServerCharListMessage` | `0x65f3e0` | Major `0x11` (already understood) |
| `CNWSMessage::HandlePlayerToServerCharacterDownload` | `0x663c60` | Character download family |
| `CServerExoApp::LoadCharacterStart(uchar, CNWSPlayer*, CResRef, void*, uint)` | `0x5f9a00` | Consumes resref **or** uploaded blob |
| `CNWSPlayer::ValidateCharacter(int*)` | `0x5970c0` | Server-side legality check (ELC) |
| `CNWSCreatureStats::ValidateLevelUp(CNWLevelStats*, uchar, uchar, uchar)` | `0x504370` | Level-up legality check |
| `CNWSMessage::SendServerToPlayerLevelUp_Begin(uint, CNWSCreature*)` | `0x5bdb80` | S2C `(1D,04)` |
| `CNWSMessage::SendServerToPlayerLevelUp_Confirmation(uint, int)` | `0x5bdb50` | S2C `(1D,01)` |

## 3. Level-up flow (major 0x1D) — candidate layout

Flow:

1. C2S `(1D, 04)` **LevelUpBegin** — the **bare form**: `'p'`, major,
   minor, nothing else (3 bytes on the wire). **Capture-proven
   2026-12-04** (Glimmer's Lueur run, §5 L1): the real client's Begin is
   exactly 3 bytes and the handler sees buflen=0. The length-fielded
   form this client first sent (7 bytes) leaves the u32 length in the
   handler's buffer (tap: buflen=3, cursor=4 — a read past the end),
   the handler's underflow check aborts it, the level-up state is
   never armed, and **no reply is sent** — the same bare-vs-fielded
   lesson as the DM IFO message. (Binary: the handler's only explicit
   minor compare is `cmp $0x4`, after which it calls
   `SendServerToPlayerLevelUp_Begin`.)
2. S2C `(1D, 04)` — the Begin reply; the published form is BYTE count,
   then count × BOOL (which classes may be taken). Observed live
   2026-12-04 from a bare Begin: a 2-byte body (`ff5f` for the Druid
   fixture) — recorded verbatim by the session; the count+BOOL reading
   does not fit those bytes, so treat the body as an opaque class
   bitmask until a second sample says more.
3. C2S `(1D, 00)` **the submission** (the library names it `LevelUpNull`;
   it is the whole level-up). Field sequence below.
4. S2C `(1D, 01)` **Confirm** (empty) on success, `(1D, 02)` **Deny**
   (empty) on failure; validation failures also produce chat feedback.
   `(1D, 03)` **LevelUpButtonOn** exists in both directions, empty body
   per the published index.

Submission `(1D, 00)`, in wire order. **The order below is the
capture's** (Glimmer's Lueur Wizard 1→2, §5 L1; our builder now
reproduces her 72-byte submission byte-for-byte, regression-pinned in
`tests/test_levelup_create.py`). It **overturns the order first
derived from the handler's static read sequence** — points-before-
feats and school-at-the-tail both came from reading the handler's
`ReadWORD @668478` / `ReadBYTE @668498` in address order; the live
bytes admit exactly one parse consistent with her ground-truth sheet
(points 3, feats 0, spells added {66, 417} at level 1, familiar
6/"Mouche"), and it is this one. Treat the static order as a
branch-layout artifact of the multi-minor handler.

| # | Field | Type | Evidence / confidence |
| --- | --- | --- | --- |
| 1 | class leveled up in | BYTE | Capture + binary `ReadBYTE` @`668379`, followed by `CNWSCreatureStats::GetLevel(class)`. HIGH |
| 2 | ability gain (which ability rose) | BYTE, **conditional** | Present only when an ability increase is due at the new level. The server derives this from its own state (hence the `GetLevel` lookup after field 1), so a sender must mirror the rule (ability increases at total levels 4, 8, 12, …). Published spec models it as a parse variant tried both ways. HIGH that it is conditional; MEDIUM on the exact predicate until a live capture at an ability-gain level. (The L1 capture is 1→2: no ability byte.) |
| 3 | hit die | BYTE | Capture (rolled 4 on a d4; +1 CON mod = the +5 HP on her summary) + binary. HIGH |
| 4 | skill changes | DWORD bitmask + CHAR per set bit | Capture: mask `0x00010082` = rows 1, 7, 16 (Concentration, Lore, Spellcraft), three CHARs +1/+1/+1 — exactly her sheet. Binary `ReadDWORD` @`6683e1` + `ReadCHAR` loop → `SetSkillRankChange`. HIGH. **Caveat:** the mask is 32 bits — ranks for skills at row ≥ 32 cannot be signalled this way (OpenWinter's implementers flag the same unknown). Needs a live test on our PRC-heavy skill list. |
| 5 | feats | BYTE count + count × WORD feat id | **Capture order: feats come BEFORE the points word.** Her count byte is 0 (no feats at Wizard 2) — the swap is proven by the points value landing correctly only in this order (see the note above). Binary `ReadBYTE` @`668498` + `ReadWORD` loop → `AddFeat`. HIGH |
| 6 | skill points remaining | WORD | Capture: `03 00` = 3 left of 6 (3 spent on the three +1 class skills) — matches her sheet verbatim. Binary `ReadWORD` @`668478` (the static-order trap). HIGH |
| 7 | school | BYTE, **conditional** | **Capture position: between the points word and the spell section** — her byte is 0 (Generalist; her sheet says School of Magic: General). Only if the class has `PickSchool`. HIGH for Wizard; other classes untested. |
| 8 | spell changes ×10 spell levels | per level: BYTE added-count + count × DWORD spell id; BYTE removed-count + count × DWORD | Capture: level 1 added-count 2, ids 66 (Grease) + 417 (Shield) — her summary verbatim; all other counts 0. Added-group first. Binary: two `ReadBYTE`+`ReadDWORD`-loop groups per level via `CExoArrayList<uint>::Add`. HIGH |
| 9 | familiar creature type | INT | Capture: 6 (Pixie) + binary `ReadINT` @`668594`. HIGH |
| 10 | familiar name | CExoString | Capture: "Mouche" + binary `ReadCExoString` @`6685b7`. HIGH |
| 11 | animal companion creature type | INT | Capture: 0 + binary `ReadINT` @`668602`. HIGH |
| 12 | animal companion name | CExoString | Capture: "" + binary `ReadCExoString` @`668621`. HIGH |
| 13 | domain 1, domain 2 | BYTE, BYTE, **conditional** | Only if the class has `PickDomains` in classes.2da. Position still the first derivation's (after the companion); **no capture attributes the domain bytes yet**. MEDIUM |
| 14 | choice byte | BYTE | One byte after the companion section, 0 in the capture. The handler reads one byte here on the common path (the post-companion `ReadBYTE` @`6686a4`, before its overflow/underflow checks) and the real client sends it; omitting it leaves the handler a byte short. Semantics unattributed. HIGH that it exists |

After the reads: `MessageReadOverflow`/`MessageReadUnderflow` checks, then
`CNWSCreatureStats::ValidateLevelUp` @`6686f7`, then
`SendServerToPlayerLevelUp_Confirmation` @`6687f2` on the success path.

**Unattributed segment — ATTRIBUTED LIVE 2026-12-04 (see §5 L2).** Near the
handler tail (@`668808`–`6688bb`) a `CanLevelUp()`-gated branch runs when
`CanLevelUp()` returns FALSE. It is **not** a message read and it is **not**
`(1D,03)`: the live backtrace shows it dereferencing a null pointer and
segfaulting the server — fault at handler `+1776`
(`mov 0x40(%rax),%edx` with `rax = 0`, after loading a pointer chain from
`-0x78(%rbp)` + `0xa8`). The branch then touches an object at `+0x38` /
`+0x2` (a byte increment), i.e. it expects a per-player object that a
protocol seat does not have — most plausibly the level-up dialog/feedback
state a GUI client carries. A real client never takes this path, because
its GUI only offers level-up when `CanLevelUp()` is true. **A protocol
seat must never submit `(1D,00)` while `CanLevelUp()` is false: the
server dies instead of denying.**

**Why `CanLevelUp()` was false for L2 — SETTLED 2026-12-04.** The L2
Begin was the length-fielded form: it died in the handler's
read-underflow check (tap buflen=3, cursor=4), so the level-up state
(the `+0xa8` object) was never created, and no Begin reply was sent —
our S2C parser was never the problem (a Begin-only probe with the
length-fielded form recorded zero `0x1D` frames in 20 s; the same probe
with the **bare** Begin got the `(1D,04)` reply immediately, recorded
by the existing `_record_levelup`). The L2 submission then reached the
tail branch with a null state pointer. Two compounding defects, both
now fixed: (1) the Begin form; (2) the submission field order (§3 note)
— under the true layout the L2 bytes also misparse (feat count read as
8, garbage feat ids, a spell section sliding into the companion bytes
and past the buffer end). `PlayerSession.level_up()` now gates on the
Begin reply — the only wire witness that the state is armed — and
never submits without it.

**Still open (2026-12-04): a byte-exact submission from a protocol
seat is silently unacted-on.** With the bare Begin (reply received),
the capture-proven layout, and correct values (Druid 1→2, INT 10, pool
8, companion 6/"Limarik" matching the `.bic`), the submission was
dispatched + handled — and the server sent **no verdict on any frame**
(raw-frame logging rules out a bundle-desync loss), applied **no
level** (saved `.bic` still level 1), and did **not** crash (state was
armed). The message bytes are no longer a suspect. Leading hypotheses:
(a) `ValidateLevelUp` rejects something in the hand-built fixture's
stats that is not carried in the message (its `LvlStatList`/`SkillList`
internals were never diffed against a real level-1 Druid's); (b) the
PRC module's own level-up bookkeeping (its per-character state, built
by organic play) vetoes silently for a fixture that entered by
protocol. Discriminating either needs a GUI-side comparison or PRC
state inspection — future work, not a wire-format question.

## 4. Character creation (major 0x02) — the upload model

The published login index (nwn-message.py `messages/login.py`) and the
binary agree: the login handler dispatches minors
`{0x01, 0x04, 0x0B, 0x0D, 0x0F, 0x11, 0x13}` (cmp chain @`65ec9e`–`65ecc2`,
`65ee79`) and reaches `LoadCharacterStart` by three payload shapes:

| Minor | Name | Payload | Notes |
| --- | --- | --- | --- |
| `0x13` | LoginNewServerCharacter | **VOIDPtr**: DWORD length + raw `.bic` bytes | **The chargen upload.** Binary: `ReadVOIDPtr` @`65effd` → `LoadCharacterStart(mode, player, resref, buf, len)` @`65f078`. |
| `0x01` | LoginLocalCharacter | VOIDPtr, same shape | Local-vault characters. Binary: `ReadVOIDPtr` @`65ef64` → `LoadCharacterStart` @`65efdb`. (One of the two VOIDPtr paths is minor `0x04`, LoginDMCharacter — same shape; branch attribution between `0x01`/`0x04`/`0x13` is by payload shape, which is all a sender needs.) |
| `0x02` / `0x11` | LoginServerCharacter / LoginServerSubDirCharacter | ResRef | Existing vault character by name. Binary: `ReadCResRef` @`65ed37` → `LoadCharacterStart` @`65ed89`. Minor `0x11` is the direct load our client already uses (see note in §6). |
| `0x0B` | LoginCharacterResponse | BOOL `use_save_game_character` | Answer to the S2C `0x0A` query below. Binary: `ReadBOOL` @`65f153` — the bit-region BOOL, same primitive as chat. |
| `0x0D` | LoginWaypointResponse | CExoString waypoint | Answer to S2C `0x0C` GetWaypoint. Binary: `ReadCExoString` in handler. |
| `0x0F` | LoginIFOCharacter | empty | Load from IFO (saved game state). |

Server replies: `(02,05)` Confirm, `(02,06)` Deny, `(02,10)`
NeedCharacter, `(02,12)` CharacterFail (DWORD reason), and `(02,0A)`
LoginCharacterQuery — BYTE count + count × (INT class, BYTE level) +
DWORD xp — the "saved character conflicts" popup Synacktiv documented.

After `LoadCharacterStart`, `CNWSPlayer::ValidateCharacter` runs the
legality check. Our servers run with Enforce Legal Characters on, so an
uploaded build that violates the 2DA rules is refused; legality has to be
computed by the sender (2DA-driven) or discovered by trial against the
spike.

**Implication for the player MCP.** Implementing creation = two pieces,
neither of them a protocol state machine:

1. An offline `.bic` **builder** (extend `tools/gff_edit.py`): start from a
   known-legal fixture and rewrite name/class/ability/skill/feat/appearance
   fields, or generate the GFF from scratch. This is where the real work
   and the real risk (ELC legality) live.
2. A `player_create` send: `(02, 0x13)` with the DWORD-prefixed `.bic`,
   then handle Confirm/Deny/CharacterFail. **Transport solved
   2026-12-04** (§5 L3): the pre-dispatch drop was two stacked defects
   in this client — a 0x00 bit-region byte where the native form is
   0x60, and no net-layer fragmentation (any message over the
   960-byte frame cap went out as one oversized frame). With both
   fixed, a 29,267-byte upload message dispatches and reaches
   `LoadCharacterStart`; neither size nor login-phase timing was the
   operative rule. What remains open is the validation layer: the
   confirmation run's payload (a re-uploaded existing vault
   character) drew `(02, 12)` CharacterFail after delivery.
   **Validation layer solved the same day** (§5 L3 close-out): a
   fresh upload must arrive with XP 0, gold 0, and no items
   (CharacterFail StrRefs 9176 / 9175 / 9174 respectively);
   `tools/bic_builder.py` enforces all three, and a builder-made
   character was accepted, entered, and saved to the server vault
   (tediagine, 2026-12-04 16:59Z). Creation is closed end-to-end.

## 5. Next live experiments (not run here)

- **L1 — level-up + creation captures — RAN 2026-12-04 (Glimmer, GUI
  client on the spike, tap running).** Level-up: Lueur, Wizard 1→2, one
  Begin (13:01:37Z, 3 bytes, buflen=0) and one submission (13:09:19Z,
  72 bytes) 7m42s later, **nothing in between** on the dispatcher.
  Ground truth from her sheet-before/after + summary (skills
  Concentration/Lore/Spellcraft +1, 3 of 6 points banked, spells Grease
  + Shield, familiar Pixie "Mouche" kept, HP +5): the submission parses
  field-by-field in exactly one way — the §3 order above — and our
  builder now reproduces it byte-for-byte. Creation: throwaway
  "Capture Throwaway" (Human Fighter 1) uploaded at 13:39:53Z — one
  dispatch (len=8987), login handler (buflen=8983), `LoadCharacterStart`
  fired, character landed at the entry portal. Her `.bic` was
  **8,975 bytes**; the message form (length-fielded `p` message, DWORD
  `.bic` length, trailing bit byte) is identical to ours — only the
  size differs from our failed uploads. Still unpinned by L1: the
  ability-gain conditional (needs a level 4/8/… crossing) and the
  domain bytes (needs a Cleric).
- **L2 — protocol level-up — RAN 2026-12-04 ~05:57Z, crashed the server.**
  Seat sent `(1D,04)` (dispatched + handled 05:57:33Z) then a legal
  `(1D,00)` for legalplayer2 (Druid 1→2, XP 3026; bytes parsed from the
  tap and verified against §3: class 3, hit die 5, skill mask 0, 8 points
  remaining, 0 feats, spell levels all 0/0, familiar 0/"", companion
  6/"Limarik"). The submission was dispatched + handled 05:57:39Z — and
  the server **segfaulted inside `HandlePlayerToServerLevelUpMessage`**
  (`+1776`, null deref in the `CanLevelUp()`-false branch; backtrace:
  handler ← dispatcher ← `HandleMessage` ← `UncompressMessage` ←
  `UnpacketizeFullMessages` ← `ProcessReceivedFrames`). No Begin reply,
  no Confirm/Deny was ever received — because the server died first. The
  character is unchanged (still level 1, XP 3026). Negative test never
  ran. **Cause settled later the same day** (see the §3 attributed
  segment): the length-fielded Begin never armed the level-up state,
  and the submission's field order was wrong besides. Follow-up runs
  2026-12-04 ~14:12–14:19Z with the fixed client (bare Begin — reply
  received and recorded; byte-exact layout; Begin-reply gate in
  `level_up()`): submission dispatched + handled, **server healthy**,
  but no verdict arrived and no level was applied — the silent-swallow
  problem recorded as still-open in §3. The crash itself is closed:
  both defects are fixed and the gate makes the crash path unreachable
  from this client.
- **L3 — chargen upload — RAN 2026-12-04, verdict: dropped below
  dispatch.** Two `(02,0x13)` repro runs (43,031-byte `.bic`, throwaway
  taptest3) produced **no dispatch line and no login-handler line** on
  the re-armed tap, while a `(02,0x11)` direct load in the same hour
  produced the full dispatch + handler + `LoadCharacterStart` triple
  (positive control). The upload never reaches the game-message
  dispatcher — the drop is in net-layer reassembly
  (`UnpacketizeFullMessages` territory) or the pre-dispatch login-phase
  path, not a gate inside dispatch. **Confirmation run 2026-12-04
  ~14:21Z:** a 14,413-byte `.bic` (same message form) was also dropped
  pre-dispatch — so if the rule is size, the cap sits between Glimmer's
  8,987-byte message (dispatched) and 14,425 bytes. A second, untested
  candidate difference: **timing** — her client uploaded ~a minute
  after connecting, after the server's entry bulk-push finished; ours
  fires seconds after the character-list message, while that push is
  still streaming. Next discriminators, in order: (1) an upload of a
  genuinely compact (≤ ~9 KB) `.bic` — needs a from-scratch minimal
  GFF build or a compaction pass, since every fixture on hand is
  ≥ 14 KB; (2) the same upload delayed until the entry push drains.
  **SUPERSEDED 2026-12-04 ~16:45Z — both candidates exonerated, the
  real defects found (Glimmer's research report, #bot-talk
  2026-12-04 04:28Z, pointed past reassembly at the message and
  frame layers; the discriminators below are hers):**
  (1) *Offline byte diff* — dripbilliam/NWNClientRewrite's
  `characterBlobRequest` output for the same `.bic` vs
  `build_login_new_character`: identical envelope, identical
  boundary DWORD (= total − 1), identical DWORD `.bic` length —
  differing in **exactly one byte**, the trailing bit-region byte:
  reference 0x60, ours 0x00. The native writer seeds every message
  with a 3-bit write (`NativeMessageWriter.create` →
  `writeUnsigned(0, 3)`), so the first fragments byte carries the
  valid-bit count 3 in its top three bits; 0x00 declares zero
  valid bits. (2) *Transport inspection* — `_send_data` emitted
  ANY payload as a single frame (`build_frame` hardcodes
  [8:10] = count 1 and caps the [11] length byte at 255): every
  upload — the only message this client sends over the 960-byte
  frame cap — went out as one oversized frame and died in the
  net layer before `HandlePlayerToServerMessage` (the tap's
  DispatchBP sits at that function's entry and never fired,
  while small single-frame messages from the same client
  dispatch routinely). This also retro-explains the "size"
  pattern: her 8,987-byte message arrived as ~10 legal frames;
  ours at ANY size over the cap (1,012 / 14,425 / 43,043 bytes)
  was one illegal frame. Fixes (commit d4a82e1):
  `build_login_new_character` appends 0x60; `_send_data`
  fragments payloads over 948 bytes into the traced multi-frame
  form (`build_frame_multi`, INWORLD.md Door 1: [8:10] BE total
  count, [10:12] BE per-frame length), paced in batches of 12
  against the 16-frame receive window (NWNX:EE PR #1875's UFM
  hotfix source, via Glimmer's report). **Confirmation run
  2026-12-04 16:45:25Z (the one run authorized):** taptest3
  uploaded its own 29,255-byte `legalplayer3.bic` — message
  29,267 bytes, 31 frames, fired on the character-list message
  at the same early timing as every failed run. The tap
  recorded the full triple: dispatch (len=29267, boundary
  0x7252), login handler (minor 0x13, buflen=29263),
  `LoadCharacterStart` ×2. **The pre-dispatch drop is dead.**
  The server then answered `(02, 12)` CharacterFail (reason
  DWORD 0x23d8) and wrote no vault file: the character was
  refused at validation, after delivery — a different layer.
  The payload was a re-upload of an existing server-vault
  character carrying saved module state, where Glimmer's
  passing upload was a fresh chargen `.bic` under a new
  resref. (The session's in-world flip during the run was
  the known false witness of INWORLD.md: a (31, 03) push for
  another seat; no entry occurred.) **Remaining:** upload a
  fresh-resref build (`tools/bic_builder.py`) and read the
  verdict — that separates "existing-character re-upload is
  refused" from "saved-state `.bic` fails ValidateCharacter",
  and is the last step to end-to-end creation.
  **Fresh-resref close-out — RAN 2026-12-04 16:50–16:59Z;
  creation CLOSED.** Tap-witnessed uploads on taptest3 map
  the validation ladder one step at a time (StrRef texts
  read from the game's own `dialog.tlk`):
  (1) 16:50:29Z — a builder build from the played
  legalplayer1 template (XP zeroed by the builder; gold
  1190 and the full inventory still aboard): dispatch
  (len=43097) + login handler + `LoadCharacterStart`,
  then refused at validation — no vault file, no entry,
  no location row. The run's client-side reply was lost
  with the interrupted session that ran it; the builder
  docstring and test changes written during that run
  attribute the refusal to StrRef 9175 ("Server
  disallowed gold").
  (2) 16:57:27Z — a builder build from the tediagine
  template (a genuine GUI chargen file — the live DM
  vault's Tedia Gine — under a resref fresh to the
  spike; XP and gold zeroed, items still aboard):
  dispatch (len=51088) + handler + `LoadCharacterStart`,
  then `(02, 12)` CharacterFail, reason DWORD 0x23d6 =
  StrRef 9174, "Server disallowed an item." No vault
  file.
  (3) 16:59:48Z — the same build with ItemList /
  Equip_ItemList emptied (`Editor.empty_lists`, added
  to `gff_edit.py`; the builder now empties both lists
  on every build): dispatch (len=51020) + handler +
  `LoadCharacterStart`, **no CharacterFail**, and the
  server wrote `tediagine.bic` into the taptest3
  vault. The saved file carries module entry state —
  server-granted starting gear (2 equipped + 2
  inventory), healed HP, a module SQLite block — so
  the character was accepted, entered, and saved.
  **The fresh-upload rules are exactly: XP 0, gold 0,
  itemless** — the module grants all three on entry,
  which is why every played file violates all three.
  `bic_builder` enforces them and its test asserts
  them. One witness still owed: a `(02, 0x11)` direct
  load of the created character — two attempts in the
  hour after creation were refused at BNCS (the upload
  session's ghost login had not reaped; the spike's
  known lingering-session behavior), so re-entry is
  unverified, not failed.
- **L4 — skills past row 32.** Level a build that raises a skill at
  skills.2da row ≥ 32 and observe whether the DWORD mask scheme loses it,
  and what the real client sends in that case (pairs with L1).

## 6. Contradictions & documentation notes

- **No contradiction** between the published spec and the native binary
  was found for any field above; the Synacktiv `(2,0x0A)` pseudocode is a
  third, independent match.
- PLAYER.md's "(02, 11) direct load" is hex minor `0x11`
  (LoginServerSubDirCharacter, resref payload) in the published index —
  worth a wording pass so the next reader doesn't parse it as decimal 11
  (`0x0B`, the save-game response, a very different message).
- The generated OpenWinter C# reads the skill mask as a DWORD widened to
  64 bits and iterates 2DA rows; the wire field is a DWORD (binary), so
  rows ≥ 32 are unreachable through it — cosmetic in their code, a real
  protocol question for us (see L4).
- nwn-message.py's transport (WSNetLayer, type-byte-per-field encoding)
  must not be imported into our client; only its field semantics,
  as verified against the binary, carry over.
