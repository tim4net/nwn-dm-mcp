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
   (`player + 0xd0 != -1`). On the test server it never
   does for the DM session: no `LoadCharacterStart`,
   `LoadCharacterFinish`, `LoadDMCharacter`, or
   `SetGameObject` call has ever been observed — for this
   client, for the player bots, or for the reference
   client. The staged character is set by
   `CNWSPlayer::LoadCharacterFromIFO` / `LoadCreatureData`,
   i.e. from the module's stored player characters — the
   DM has none stored, and the (11, 03) preview does not
   stage one.

And the list itself: the DM's `P 11 02` is empty on the
test server even though a genuine DM .bic exists. Seeding
the server's dmvault directory — flat, in a per-account
subdirectory, via a symlink to a persistent directory, and
raced into place across a container restart — never
changed the list. (The dmvault is container-local in this
rig; the startup script symlinks servervault and several
other directories from the persistent home, but not
dmvault.) Where the module packs the DM's list from
(`CNWSModule::PackPlayerCharacterListIntoMessage`) is the
open server-side question; the vault key tables are not it
(they report 0 entries even for the working servervault).
Field dumps of the test characters are in `docs/bic-dumps/` — a
listed player file vs the two unlisted DM files, plus a
`DIFF-NOTES.md` comparison: no field in the .bic marks DM/player
kind or origin, so the difference is not in the file contents.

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

- Populate the DM's character list on the test server and
  identify what the module packs it from; confirm the
  select then stages the character (+0xd0) and
  `LoadCharacterStart` fires.
- Re-run the bridge consumer's DM-jump matrix rows (the
  three rows blocked on "no DM avatar in world") once a
  DM avatar exists.
- Capture a genuine (2, 04) upload at the net layer if
  the upload door is ever needed (first-entry on a server
  where the DM has no vault character at all).
- A witness for "our avatar exists" that is stronger
  than P 31 03 (see the caveat above).
