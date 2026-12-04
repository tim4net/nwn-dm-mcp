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

1. C2S `(1D, 04)` **LevelUpBegin** — empty body. (Binary: the handler's
   only explicit minor compare is `cmp $0x4`, after which it calls
   `SendServerToPlayerLevelUp_Begin`.)
2. S2C `(1D, 04)` — BYTE count, then count × BOOL: which classes may be
   taken at this level.
3. C2S `(1D, 00)` **the submission** (the library names it `LevelUpNull`;
   it is the whole level-up). Field sequence below.
4. S2C `(1D, 01)` **Confirm** (empty) on success, `(1D, 02)` **Deny**
   (empty) on failure; validation failures also produce chat feedback.
   `(1D, 03)` **LevelUpButtonOn** exists in both directions, empty body
   per the published index.

Submission `(1D, 00)`, in wire order. "Binary" cites are read calls inside
`HandlePlayerToServerLevelUpMessage`, in order.

| # | Field | Type | Evidence / confidence |
| --- | --- | --- | --- |
| 1 | class leveled up in | BYTE | Binary `ReadBYTE` @`668379`, immediately followed by `CNWSCreatureStats::GetLevel(class)`. HIGH |
| 2 | ability gain (which ability rose) | BYTE, **conditional** | Present only when an ability increase is due at the new level. The server derives this from its own state (hence the `GetLevel` lookup after field 1), so a sender must mirror the rule (ability increases at total levels 4, 8, 12, …). Published spec models it as a parse variant tried both ways. HIGH that it is conditional; MEDIUM on the exact predicate until a live capture at an ability-gain level. |
| 3 | hit die | BYTE | Binary `ReadBYTE` #3 in sequence. The rolled (or client-held) hit-die value for the new level. HIGH |
| 4 | skill changes | DWORD bitmask + CHAR per set bit | `ReadDWORD` @`6683e1`, then a `ReadCHAR` loop feeding `CNWLevelStats::SetSkillRankChange(skill, char)`. Bit *i* set ⇒ a signed CHAR rank-change for skills.2da row *i* follows. HIGH. **Caveat:** the mask is 32 bits — ranks for skills at row ≥ 32 cannot be signalled this way (OpenWinter's implementers flag the same unknown). Needs a live test on our PRC-heavy skill list. |
| 5 | skill points remaining | WORD | `ReadWORD` @`668478`. HIGH |
| 6 | feats | BYTE count + count × WORD feat id | `ReadBYTE` @`668498`; `ReadWORD` loop feeding `CNWLevelStats::AddFeat`. Includes both player-chosen and class-granted feats — the server adds only what it is sent. HIGH |
| 7 | spell changes ×10 spell levels | per level: BYTE added-count + count × DWORD spell id; BYTE removed-count + count × DWORD | Two `ReadBYTE`+`ReadDWORD`-loop groups per level, DWORDs accumulated via `CExoArrayList<uint>::Add` (@`6684f5`–`668562` region). HIGH on shape; the ×10 iteration count (`CNWSPELL_NUM_LEVELS`) comes from the published spec. |
| 8 | familiar creature type | INT | `ReadINT` @`668594`. HIGH |
| 9 | familiar name | CExoString | `ReadCExoString` @`6685b7`. HIGH |
| 10 | animal companion creature type | INT | `ReadINT` @`668602`. HIGH |
| 11 | animal companion name | CExoString | `ReadCExoString` @`668621`. HIGH |
| 12 | domain 1, domain 2 | BYTE, BYTE, **conditional** | Only if the class has `PickDomains` in classes.2da. A trailing `ReadBYTE` @`6686a4` sits in this region of the handler. MEDIUM-HIGH |
| 13 | school | BYTE, **conditional** | Only if the class has `PickSchool`. MEDIUM |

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
server dies instead of denying.** Why `CanLevelUp()` was false for the
L2 fixture (Druid 1, XP 3026 — past the 1000-XP bar) is still open: the
Begin reply `(1D,04)` was never observed by our session, so either the
server never sent it or our parser drops major-`0x1D` S2C replies. The
GUI capture (L1) discriminates: if a real client's Begin gets a reply and
its submission succeeds, the difference is session state / reply handling
on our side, not the submission bytes — which parsed clean per §3.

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
   then handle Confirm/Deny/CharacterFail. Frame-size discipline applies:
   the file must fit a single client frame; if it doesn't, strip
   defaulted fields (OpenWinter's `Compact()` list is a proven starting
   set). The exact native cap is **not** established — OpenWinter's
   4075/4076-byte boundary was measured on the WS transport.

## 5. Next live experiments (not run here)

- **L1 — level-up capture.** A GUI client levels a character on the spike
  with the shim relay logging frames. Diff the captured `(1D,00)` against
  §3 byte-by-byte; specifically pin the ability-gain conditional (use a
  character crossing total level 4) and identify the unattributed
  two-BYTE branch.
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
  ran. **Do not re-run L2 until the `CanLevelUp()`-false cause is
  understood** (see the attributed segment above) — a re-run would crash
  the spike again. Next: audit our `0x1D` S2C reply parsing, then
  Glimmer's L1 GUI capture.
- **L3 — chargen upload — RAN 2026-12-04, verdict: dropped below
  dispatch.** Two `(02,0x13)` repro runs (43,031-byte `.bic`, throwaway
  taptest3) produced **no dispatch line and no login-handler line** on
  the re-armed tap, while a `(02,0x11)` direct load in the same hour
  produced the full dispatch + handler + `LoadCharacterStart` triple
  (positive control). The upload never reaches the game-message
  dispatcher — the drop is in net-layer reassembly
  (`UnpacketizeFullMessages` territory) or the pre-dispatch login-phase
  path, not a gate inside dispatch. Glimmer's GUI creation capture (a
  real client sending a fresh ~2–4 KB `.bic`) is the discriminating
  evidence; the native frame cap is still unmeasured.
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
