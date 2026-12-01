# The in-world leg: what actually blocks it

Investigation record, 2026-12-01 (follow-up to AUTH.md and
PLAYER.md). Target: the same test server (UDP 5122) throughout;
the live server was never contacted. Method: wire probes from
the XPS driver host, plus function-level tracing of the server
process (symbol-rich `nwserver` binary, build 8193.37) while
the probes ran, and matching disassembly of the client binary.

**Verdict: the DM login, flood, character-list, select, and
entry-request steps all work. The session still does not
reach in-world state, because no character is ever loaded for
it server-side. Two independent doors lead to a character
load; both are blocked on the server side of the test rig,
for different reasons (below). The client now performs the
full select + entry choreography (this change), so the
remaining work is server-side.**

## What the server actually sends after the flood

On a DM login, after the settings flood the server sends
exactly:

- `P 01 03` ServerStatus,
- `P 11 02` — the DM vault character list, **empty** (u16
  count 0; 10-byte payload) on the test server,
- `P 03 03` Module message, ~10 s later,

and then nothing but control traffic. No `P 31 03` ever
arrives, at 25 s, 60 s, or 120 s.

`P 31 03` is `SendServerToPlayerPlayModuleCharacterList
Response`: the (31, 01) Start handler iterates the server's
player list and sends one response **per player whose game
object exists**. It is not an acknowledgement of *our*
entry. Two consequences:

- A session with no loaded character gets no (31, 03),
  however long it waits.
- A session that *does* receive (31, 03) may only be seeing
  **another** session's character. The AUTH.md gate runs
  passed while other sessions were in-world on the test
  server; the (31, 03) they received is fully explained by
  those sessions' characters. Treat "saw P 31 03" as weak
  evidence of in-world state; the session core still uses
  it, with that caveat recorded here.

## Door 1: the character upload (2, 04) — rejected by the server's message layer

The classic first-entry path: the client uploads its DM
character with `SendPlayerToServerLogin_LoginDMCharacter`
(major 2, minor 4: a DWORD length + VOIDPtr body in the CNW
typed stream). Reversed from the client binary and rebuilt
byte-for-byte with an in-process oracle (the client's own
`CreateWriteMessage` / `WriteDWORD` / `WriteVOIDPtr` /
`GetWriteMessage`):

- The message is fragmented correctly (frame header
  [8:10] is a u16 BE **frame count** for the message,
  [10:12] the u16 BE payload length of the frame; payload
  cap 948 bytes = `CExoNet::MAX_MESSAGE_LENGTH` 960 −
  `FRAME_HEADER_LENGTH` 12). The server's sliding window
  acks every fragment, `UnpacketizeFullMessages` assembles
  the full message, and the dispatcher receives it intact
  (all verified by tracing).
- The dispatcher then drops it **before** the Login
  handler: `CNWMessage::SetReadMessage` refuses the message
  and the engine log records, once per attempt,
  `EXOWARNING: m_nReadFragmentsOffset overflows read buffer`
  (nwmessage.cpp:348). No `HandlePlayerToServerLoginMessage`
  call, no `LoadCharacterStart`.
- The same refusal happens for the raw oracle buffer, for
  the buffer without its 3-byte headroom, and with the
  header length field adjusted. The client's own reader
  also cannot read the fields back out of a
  `GetWriteMessage` buffer — the wire form the server
  accepts is produced later in the send path
  (`CNWCMessage::SendPlayerToServerMessage` →
  `CNetLayer::SendMessageToPlayer`), where the fragments
  section is laid out; `GetWriteMessage` alone does not
  reproduce it.

So the upload cannot be fixed from the message bytes the
message layer exposes. Capturing the genuine wire form
needs a live client observed at `SendMessageToPlayer`
during a real character upload — the reference client on
the test rig parks at the character screen (it never
uploads), so that capture is still owed.

## Door 2: vault select + IFO entry (11, 03) → (2, 15) — the staged character is missing

The server-vault flow (the one the working player bots
use, PLAYER.md):

1. `p 11 03` select — reaches `HandlePlayerToServer
   CharListMessage` (minor 3); the server answers with
   `SendServerToPlayerUpdateCharResponse`, which loads the
   named .bic and builds preview creatures from it.
   Verified live from this client, for a resref that is
   **not** in the (empty) list — the preview path does not
   check list membership.
2. `p 02 0f` `Login_LoginIFOCharacter` — **must have an
   empty body**. The handler reads nothing and then checks
   read underflow; any body byte (an earlier probe sent
   four) makes it bail silently. Sent bare, it reaches
   `HandlePlayerToServerLoginMessage` (minor 0x0F) and the
   server replies `P 02 10` (login confirm).
3. The handler then calls `LoadCharacterStart` **only if**
   the player object has a staged character
   (`player + 0xd0 != -1` — the IFO handler,
   `HandlePlayerToServerLoginMessage` minor 0x0F, contains
   the explicit `cmpl $0xffffffff, 0xd0(%r14)` gate and
   skips the call when the slot is -1). On the test server
   it never fires for the DM session: no
   `LoadCharacterStart`, `LoadCharacterFinish`,
   `LoadDMCharacter`, or `SetGameObject` call has ever been
   observed — for this client, for the player bots, or for
   the reference client. The (11, 03) select handler does
   **not** stage the character: it reads the flag byte and
   the resref and answers with
   `SendServerToPlayerUpdateCharResponse` only (verified
   in disassembly and by tracing — `+0xd0` stays -1 after
   flag-0 and flag-1 selects, for DM and player alike).
   `LoadCharacterFromIFO` is called from
   `CNWSModule::SavePlayers`, from
   `CServerExoAppInternal::LoadCharacterFinish`, and twice
   from inside `LoadCharacterStart` itself — none of those
   is a client-driven staging trigger. What sets `+0xd0`
   from the client side is the remaining open question
   (see the trace section below).

And the list itself: the DM's `P 11 02` is empty on the
test server even though a genuine DM .bic exists — and the
evening trace (next section) shows why: for a DM
connection the list builder short-circuits and sends an
empty list without consulting any vault, module list, or
file. No seeding changes it. Field dumps of the test
characters are in `docs/bic-dumps/` — a listed player file
vs the two unlisted DM files, plus a `DIFF-NOTES.md`
comparison: no field in the .bic marks DM/player kind or
origin, so the difference is not in the file contents. The
per-item owner stamp is not a filter either: the unlisted
`tediagine.bic` carries the DM account's public CD key id
stamped on every inventory item (16 occurrences) and is
still ignored, while the listed `kitteh.bic` carries no
owner stamp at all.

## The DM list source — traced 2026-12-01 (evening)

Function-level Frida trace of the spike `nwserver`
(build 8193.37, PID 515793, UDP 5122) across four DM
logins and four player logins, plus disassembly of
`CNWSMessage::SendServerToPlayerCharList` (0x5c4620).

**The DM list has no data source in this build — it is
empty by construction.** `SendServerToPlayerCharList`
reads a per-connection flag from the net layer
(`CNetLayer::GetPlayerInfo` result + 0x24): 1 for a DM
connection, 0 for a player. When the flag is 1 the
function sends the `P 11 02` message immediately with
zero entries — no directory scan, no
`PackPlayerCharacterListIntoMessage` call, no vault
access of any kind. When the flag is 0 (player) it scans
the player's vault through the resource manager
(`AddResourceDirectory("SERVERVAULT:<public-id>")`,
observed live as `SERVERVAULT:<player-public-id>`), opens each
`.bic` as a GFF (`CResGFF`, type `"BIC "`, resref
`kitteh` observed), reads the character name, and lists
it. Branch values were captured live at the decision
points (mid-function hooks): DM `ecx=1` → immediate
empty send; player `ecx=0` → scan path. The app-level
flag at `g_pAppManager + 0x28` is 1 for both and is not
the discriminator.

**`PackPlayerCharacterListIntoMessage` never runs in any
observed login**, DM or player. It is called from one
place (`SendServerToPlayerCharList` + 0xa1e) behind a
gate whose first tested value (`esi` at 0x5c4ff1) was 0
in the traced player login, so the call is skipped. The
module-stored list (`Mod_PlayerList`) therefore never
contributes to any list on this server as observed — and
the DM path never reaches the gate at all, so even a
populated module list would not list for a DM.

**Tests run in this session (all on the spike, UDP 5122):**

- *Flag-byte test (DM):* `(11, 03)` select for
  `merrickdupelade` with flag byte 1 (vs the flag-0 form
  already used), `+0xd0` watched via Frida. Select sent,
  IFO sent, `ifo_confirmed=True`; list stayed empty,
  `+0xd0` stayed -1, not in-world after 30 s. Flag 1
  changes nothing.
- *Flag-byte test (player control):* player bot selecting
  `kitteh` with flag 1. Same outcome: selected, IFO sent,
  no `(02, 10)` confirm, not in-world after 30 s.
  (Side note: the player's IFO form is the
  length-fielded one; the bare 3-byte form is the one the
  DM handler accepts — see Door 2 step 2.)
- *dmvault layout test:* `merrickdupelade.bic` placed in
  the server's **real** dmvault,
  `/nwn/run/dmvault/<dm-public-id>/` (container-local; the
  earlier seedings were verified only via the host mount
  `/nwn/home/dmvault/`, which the server does **not**
  read — the startup script symlinks servervault but not
  dmvault, so the earlier "container-visible" claim was
  wrong). DM login after placement: list still empty.
  The dmvault layout question is closed.
- *Player list flip:* the first player probe of the
  session returned an **empty** list even though
  `kitteh.bic` was in `servervault/<player-public-id>/`; the next
  three identical probes all listed `kitteh`. The first
  probe's trace showed the directory scan running but no
  `AddResourceDirectory` / `CResGFF` calls; the later
  probes showed both. Cause unknown — possibly a
  first-use race in the resource-manager key table after
  the 22:05 UTC module reload — but the player list is
  not stably empty, and the flip does not affect the DM
  path, which never scans.

**The DM entry chain, server-side (static, from the
disassembly):** `HandlePlayerToServerLoginMessage`
minor 0x0F (IFO) → `CServerExoApp::LoadCharacterStart`
(0x5f9a00, four call sites in the login handler) →
`CServerExoAppInternal::LoadCharacterStart` (0x6103b0)
→ `CNWSPlayer::LoadDMCharacter` (0x59c670, called from
exactly one place: inside `LoadCharacterStart`) →
`LoadCreatureData` (loads the DM avatar creature) →
`SetGameObject`. The chain exists and is DM-aware, but
it is gated on the staged character (`+0xd0 != -1`),
which no client message observed so far sets. That
staging trigger is the remaining open question for
in-world DM entry — not the list, which is settled.

## What changed in the client

`DMSession` now performs the returning-DM choreography
(the player session already did the same, PLAYER.md):

- parses the vault character list (P 11 02) when it
  arrives,
- selects a character (p 11 03, flag 0) — the configured
  `character` argument / `NWN_DM_CHARACTER`, else the
  first listed,
- sends the entry request (p 02 0f, empty body),
- records the server's entry confirmation (P 02 10) and
  reports `characters` / `selected_character` /
  `ifo_confirmed` / `phase` through `dm_status` and the
  `dm_connect` result.

With an empty server list the behavior is unchanged from
before (nothing to select). The moment the server lists
and stages a DM character, `dm_connect` completes the
flow with no further client work.

## Still owed (server-side / rig)

- Find what stages a DM character (`player + 0xd0`)
  from the client side, so the IFO handler's gate lets
  `LoadCharacterStart` → `LoadDMCharacter` fire. The
  list question is settled (the DM list is empty by
  construction — see the trace section); the staging
  trigger is the remaining blocker. Candidates: the
  (31, 01) `PlayModuleCharacterList_Start` handler, a
  select form not yet tried, or the (2, 04) upload door
  (see below).
- Re-run the bridge consumer's DM-jump matrix rows (the
  three rows blocked on "no DM avatar in world") once a
  DM avatar exists.
- Capture a genuine (2, 04) upload at the net layer if
  the upload door is ever needed (first-entry on a server
  where the DM has no vault character at all).
- A witness for "our avatar exists" that is stronger
  than P 31 03 (see the caveat above).
