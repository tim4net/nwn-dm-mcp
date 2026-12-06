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
it server-side. The staging question has moved: a third door
was found this session — (02, 02) with a typed resref reaches
`LoadCharacterStart` directly, with no `+0xd0` gate — but the
load then fails inside the server's resource manager
(`LoadCreatureData` returns the hardcoded error 0xf917; it
cannot open the .bic). The same failure hits the player path
with a listed .bic, so it is environmental, not DM-specific.
The (31, 01) candidate is ruled out, and the (02, 04) upload
door is still open but unattempted. The client now performs
the full select + entry choreography (this change), so the
remaining work is server-side.**

**Resolution (2026-12-02): in-world entry works — see
"The follow-up probe" below. The 0xf917 failure was our
own wire form (the typed resref's tag byte baked into
the resref), not a server-side wall; with the corrected
body the (02, 11) direct load enters the world, and the
bridge matrix is complete at 19/19.**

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

The server-vault flow (the one the player bots use,
PLAYER.md — select + IFO works, entry itself is
blocked the same way; see the staging probe section):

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
   server replies `P 02 10`. **Correction (Dec 1 evening):
   `P 02 10` is `SendServerToPlayerLogin_NeedCharacter`,
   not an entry confirmation** — the IFO handler sends it
   when `+0xd0 == -1` (no staged character), and only
   calls `LoadCharacterStart` when `+0xd0 != -1` (with an
   empty CResRef). The client's `_ifo_confirmed` flag and
   the "entry confirmation" wording elsewhere in this
   document are misnamed and should be read as "server
   answered NeedCharacter".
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
comparison: no field in the .bic marks DM/player kind,
so the difference is not in the file contents. The
per-item owner stamp is not a filter either: the unlisted
`tediagine.bic` carries the DM account's public CD key id
stamped on every inventory item (16 occurrences) and is
still ignored, while the listed `kitteh.bic` carries the
same kind of stamp (17 occurrences, naming a different
account's public id) and is listed anyway. (The committed
kitteh fixture was scrubbed of those stamps and the repo
history rewritten on 2026-12-02 — see the Correction
section in `docs/bic-dumps/DIFF-NOTES.md`.)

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
  the 22:05 UTC module reload. **Update (Dec 1 night):
  the player list came back empty again at 23:50:53 UTC
  after the 23:45 UTC container restart, and a two-bot
  run minutes later also listed nothing — so the list
  is not stably non-empty either, and the race is still
  an open variable.** The flip does not affect the DM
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

## The staging probe — traced 2026-12-01 (night)

Frida trace v18–v21 of the spike `nwserver` (build
8193.37, new container PID after a restart at ~23:45
UTC, UDP 5122) with hooks on `LoadCharacterStart`,
`LoadDMCharacter`, `LoadServerCharacter`,
`LoadLocalCharacter`, `LoadCharacterFromIFO`,
`LoadCreatureData`, `Validate*`, `LoadCharacterFinish`,
`SendCharacterQuery`, `Login_Fail`, `QuarantineInvalidCharacter`,
`ReadStatsFromGff`, `AddResourceDirectory` /
`RemoveResourceDirectory`, and `CExoResMan::GetResObject`,
plus DM and player probe scripts sending the candidate
messages. **Lesson from the run: launch traces with
`setsid nohup` — a trace started without it died
mid-session when its SSH parent was reaped, and one
probe ran untraced.**

### (31, 01) — closed, negative

`PlayModuleCharacterList_Start` (0x664ea0) sets
**player+0x78 (0 → 1)**, not +0xd0. Confirmed in two
traces: the slot at +0x78 flips, `+0xd0` stays -1, no
staging response, no `LoadCharacterStart`. The
morning's gate "passes" are fully explained by another
session's character answering our (31, 01).

### `+0xd0` is CreatureSize

Static analysis of the only writers, now confirmed
against the trace: `+0xd0` is the character's
**CreatureSize** DWORD, read out of the .bic GFF
(field name `"CreatureSize"`). The only writers in the
binary are `LoadCharacterFromIFO` (0x596400),
`LoadCreatureData` (0x59afa0), and
`StorePlayerCharacters` (0x60d200, reset/set on save).
Nothing outside the load/save chain writes it. -1
means "no character creature loaded for this player".

### (02, 02) — the door is open; the load fails inside it

`HandlePlayerToServerLoginMessage` dispatches minors
2, 0x0e, 0x11 through a bitmask (0x24004) straight to
`LoadCharacterStart` with the resref from the message —
**no `+0xd0` gate**. The wire form is a TYPED field:
`ReadCResRef` calls `ExpectType(0xd)` before reading
the 16-byte resref, so the body must be
`[0x0d][16-byte CResRef]` (17 bytes). A bare 16-byte
body bails silently at the underflow check; a
`[0x00][16-byte]` body does the same. Minor 0x04 is
the upload path (DWORD length + VOIDPtr body); minor
0x0f (IFO) gates on +0xd0.

Verified live, three times (DM, two different .bics):
`(02, 02)` with the type byte reaches
`LoadCharacterStart` (type 0x2, buf NULL, len 0) →
`LoadServerCharacter` creates a creature and
`SetGameObject`s it → `LoadCreatureData` returns
**0xf917** → creature rolled back
(`SetGameObject(NULL)`) → `Login_Fail(0, 0)`.
`+0xd0` stays -1. The bare IFO sent after still hits
the gate and dies.

**0xf917 = 63767 is the hardcoded GFF-open-failure
code** (`LoadCreatureData` at 0x59b4f3 does
`mov $0xf917,%r15d` when the `CResGFF` fails to open
the .bic). `ReadStatsFromGff` never fires — the
failure is at GFF open, not stats parsing.
`GetResObject` never fires either — the failure is
inside `CResGFF` construction / `CRes::Demand`, i.e.
the resource manager cannot locate the .bic.

**Root cause found:** the load registers only the bare
directory `SERVERVAULT:` — the public-id part is
EMPTY. `LoadCharacterStart` formats `"SERVERVAULT:%s"`
from the connection's player info, but for the DM
connection that field is NULL/empty, so the format
yields `"SERVERVAULT:"`. The .bic files live in
`servervault/<public-id>/` subdirectories, invisible
to a bare-root registration. The type-2 path goes
through `LoadServerCharacter(resref, 0)`, which itself
only refreshes bare `SERVERVAULT:` (remove + re-add).
The per-account registration branch (which formats
`SERVERVAULT:%s` and calls
`LoadServerCharacter(resref, 1)`) is not taken by
type 2. Copying a .bic to the servervault top level
did NOT fix it — the resman key-table lookup fails
even with the file at the registered root.

### Player path fails identically — environmental, not DM-specific

A player bot (public id with a valid `kitteh.bic` in
its vault subdir) got an **empty** character list
(`chars=[]`) at 23:50:53 UTC even though the list path
registers `SERVERVAULT:<public-id>` — transiently
(add at .617, remove at .618). Select (11, 03) still
reached `SendUpdateCharResponse`, but the (02, 02)
load failed identically: `LoadCreatureData` ret
0xf917, `Login_Fail`. The player IFO (length-fielded
form) hit the +0xd0 gate and died. This contradicts
the earlier record that the player list "demonstrably"
reads the vault (kitteh case) — that was observed at
~16:38 CT Dec 1 and does not hold now. A "first-use
race" after module reload was noted once before (first
probe empty, next three listed kitteh); the list has
not been re-tested since the 23:45 UTC container
restart, so warm-up remains an open variable. The
two-bot simultaneous login still passes
(`twobot_test.py`: both bots connected, lobby, clean
disconnect) — but both lists are empty.

**Current blocker, restated:** the spike's resource
manager cannot open .bic files from the servervault at
all right now — DM and player, all files, list and
load alike. Files are present, readable (container
runs as root, files 644, dirs 755), and valid GFFs.
Open questions: the key-table callback's indexing
behavior for the bare `SERVERVAULT:` root vs
per-account subdirs; a first-use race after restart;
whether the live server's load works the same way
(it does — players enter daily — so a live-vs-spike
comparison is the sharpest next step).

### +0xd0 write-watch (Glimmer's addition 1) — not achieved

The gdb hardware watchpoint attempt failed: the
command file was written on the VM, not the XPS, so
gdb attached to the nwserver host PID, found no
command file, and detached (gdb also warned the
target is in a different PID namespace). The Frida
trace still gives handler-level +0xd0 readings (all
-1). The watch as specified — catch the writer during
a successful player entry — could not run because no
entry succeeds on this spike right now; once a load
succeeds, the writer is `LoadCreatureData` by
construction (see the CreatureSize section), so the
watch is only interesting if some OTHER writer
appears. Redo with Frida `MemoryAccessMonitor`
(in-process, no PID-namespace issue) once a load can
succeed; the gdb command file must live on the XPS.

### Disassembly drop for Glimmer (addition 2) — done

20 functions extracted from the spike nwserver
disassembly (objdump, build 8193.37) plus a README
with the findings above, at
`shared-for-glimmer/dm-staging-disassembly/` on the
XPS (21 files). Kept out of the public repo.
Function list: `SendServerToPlayerCharList`,
`HandlePlayerToServerCharListMessage`,
`HandlePlayerToServerLoginMessage`,
`LoadCharacterStart` (wrapper + internal),
`LoadDMCharacter`, `LoadServerCharacter`,
`LoadLocalCharacter`, `LoadCharacterFromIFO`,
`LoadCreatureData`, `PlayModuleCharacterList_Start`,
`SendServerToPlayerLogin_NeedCharacter`,
`SendServerToPlayerUpdateCharResponse`, `CResGFF`
ctor, `CRes::Demand`, `ReadCResRef`, `ExpectType`,
`MessageReadUnderflow`, `MessageReadOverflow`,
`AddCharListRequest` (internal).

## The follow-up probe — 2026-12-02: the wall was the wire form

Trace v22 (the v18 hook set plus argument decoding for
`AddResourceDirectory` / `RemoveResourceDirectory`, the
`CResGFF` constructor, `CRes::Demand`, and
`GetResObject`) on a fresh spike instance, with warm-up
logins, same-session registration tests, and a body-form
matrix for the typed resref. **Verdict: in-world DM
entry works.** The 0xf917 wall was never the resource
manager's directory registration — it was our resref
arriving with the 0x0d type tag baked into its first
byte. Details:

**Warm-up / first-use race — not reproduced.** On a
fresh server process, five player logins over ~6
minutes all listed `kitteh` (and 2/2 on a second fresh
instance the same night). Every list scan traced
identically: `SendCharList` →
`AddResourceDirectory("SERVERVAULT:<public-id>", flags
0x4d3f640)` → `CResGFF` open of the .bic →
`RemoveResourceDirectory`, all within ~1 ms. The
23:50 UTC empty-list observation remains unexplained,
but it is not a deterministic first-use-after-restart
effect.

**Same-session registration (player) — does not
carry.** The per-account registration lives only
inside the list scan (~1 ms), so a (02, 02) sent
seconds later in the same session inherits nothing.
Its own path re-registers only the bare
`SERVERVAULT:` (remove + add traced) and
`LoadCreatureData` fails 0xf917 — with and without an
in-session (11, 01) list re-request first. (02, 0e)
bails inside `LoadCharacterStart` before any load
(immediate `Login_Fail`). (02, 11) **does** take the
per-account branch — `AddResourceDirectory` with the
connection's public id, then `LoadServerCharacter
(resref, 1)` — and still failed 0xf917. Registration
was never the whole story.

**The actual defect — the resref itself.** The
`CResGFF` trace shows the load path's resref as
`"\x0dkitteh"`: the tag-first body
(`[0x0d][16-byte field]`) arrives with the tag byte
inside the resref's first byte. (The list path's
resref, built from the filename, is clean — which is
why listing always worked when loading didn't.) No
directory registration can satisfy a lookup for a file
named `"\x0dkitteh"`. The typed field in this stream
is **value-first**: body = `[16-byte resref
field][0x0d]` loads cleanly. Tag-absent bails silently
at `ExpectType`; tag-first shifts the resref;
value-first works. (`build_login_load_character` in
protocol.py builds the working form.)

**The corrected (02, 11) chain.** AddResDir
(per-account) → `CResGFF` clean resref →
`LoadCreatureData` ret 0 → `LoadServerCharacter`
flag=1 ret 0. Two different endings after that:

- *Player:* the chain stops at `ValidateCharacter`
  ret 0xf947. The engine log says why: "Invalid
  character - player login refused. Character has
  unuseable skills." — `kitteh.bic` is ELC-illegal on
  this server. A fixture defect, not a protocol
  problem; the player load pipeline itself works.
- *DM:* `ValidateCharacter` is not called in this
  chain. Both DM vault characters loaded:
  `LoadCharacterFinish` fired, the server announced
  the character (`SendPMCResponse`) and materialized
  its inventory, and the client reported in-world.

**DM same-session test.** The DM's (11, 01) produced
no list scan and no registration at all — there is
nothing for it to trigger; the DM list send is the
short-circuit. DM (02, 02) re-registers the bare
`SERVERVAULT:` (the type-2 format's public-id part is
empty for the DM connection) → 0xf917. DM (02, 11)
formats the DM's public id correctly and, with the
corrected body, loads.

**End-to-end.** `dm_connect` through the XPS driver
now lands in-world (`dm_status` phase `in-world`).
The bridge consumer's three blocked matrix rows were
retested with the DM avatar in-world (goblin
respawned as the row-1 setup): row 4 **done** ("jump
<dm avatar> to RiverthrowVillageSquare at
spike_goblin"), rows 10 and 11 **refused** with the
expected "bad location" verdicts. The 19-row matrix
is complete: 19/19.

**Detector caveat.** The player session's in-world
heuristic flipped to in-world once when the
`Login_Fail` response to a manual (02, 02) arrived
after an IFO had been sent — the trace showed +0xd0
at -1 throughout and no load. A lone in-world flip
after a failed manual load is suspect; the
trace-grade witnesses for a real entry are
`LoadCharacterFinish` + `SendPMCResponse`.

## What changed in the client

`DMSession` now performs the returning-DM choreography
(the player session already did the same, PLAYER.md):

- parses the vault character list (P 11 02) when it
  arrives,
- selects a character (p 11 03, flag 0) — the configured
  `character` argument / `NWN_DM_CHARACTER`, else the
  first listed,
- sends the entry request (p 02 0f, empty body),
- records the server's response (P 02 10 — see the
  correction above: this is `NeedCharacter`, not an
  entry confirmation; the `ifo_confirmed` flag name is
  a misnomer retained for now) and reports
  `characters` / `selected_character` /
  `ifo_confirmed` / `phase` through `dm_status` and the
  `dm_connect` result.

With an empty server list the behavior is unchanged from
before (nothing to select). The moment the server lists
and stages a DM character, `dm_connect` completes the
flow with no further client work.

**Direct load (2026-12-02).** The choreography above
never fires for a DM on this build — the list is empty
by construction, so there is nothing to select and
nothing gets staged. `DMSession` now also sends the
direct server-vault load (02, 11,
`build_login_load_character`) for the configured
character when the list arrives without selecting one:
the server registers the connection's vault directory
itself and loads the .bic, no list entry and no staged
character required. That is the path that reaches
in-world (see the follow-up probe section above);
`dm_status` reports phase `entry-requested` while the
direct load is in flight.

## Root cause, Dec 3, 2026 — the lobby stall was never the flood

Two `dm_connect` attempts (spike 51220, live 5121) both logged
in and then sat in the lobby for the full 120 s in-world
timeout with no P 31 03. The flood was suspected; it was
innocent. The `dm_connect` tool path had never sent the
(02, 11) direct load at all, because no DM character was
configured: neither the `character` argument nor
`NWN_DM_CHARACTER` was set, and the DM vault list is empty
by construction, so `_maybe_select()` could never fire and
`_want_character` stayed `None`. The Dec 2 in-world successes
were probe-script runs that passed an explicit resref; the
tool path had never reached in-world on its own. Fix: the
client now fails fast when no character is configured
(`server.py` `tool_connect` + `session.py` `DMSession.connect`),
the tool description no longer claims a "first listed"
default, and `dm_status` reports the configured character,
whether the list arrived, and whether a direct load was sent.
The DM character is `merrickdupelade`
(`/home/saskia/nwn-spike/dmvault/merrickdupelade.bic`),
configured as `NWN_DM_CHARACTER` in the remote env file
(`~/.config/nwn-dm-mcp/env` on xps-1). If a future lobby stall
appears WITH a character configured, check the vault first
(is the `.bic` still in the server's dmvault?) before
re-litigating the flood.

## Still owed (server-side / rig)

- ~~The resman wall~~ — **resolved 2026-12-02** (see
  the follow-up probe section): the lookup failed
  because the resref arrived with its type tag baked
  in, not because of directory registration. The
  warm-up question is closed with it (race not
  reproduced). The live-server comparison is moot.
- ~~Bridge matrix rows 4/10/11~~ — **done
  2026-12-02**: all three verdicts as expected with a
  DM avatar in-world; the matrix is 19/19.
- ~~An ELC-legal player fixture~~ — **done
  2026-12-02**: `fixtures/bic/legalplayer1.bic` (the
  kitteh fixture repaired with `tools/gff_edit.py`:
  skill ranks capped, feat list pruned to the level-1
  allowance, renamed to break a character-name listing
  collision, item owner stamps scrubbed). Verified
  in-world through the stock `PlayerSession`, traced
  (`ValidateCharacter` ret 0, `LoadCharacterFinish`,
  `SendPMCResponse`) — see PLAYER.md. The player
  session now sends the (02, 11) direct load itself
  behind the select + IFO, because the IFO's
  NeedCharacter answer never reaches the player client
  (frame-level log: control frames only after the
  list); that non-delivery is the one player-path
  mystery left, and it no longer blocks entry.
- The in-world detector's false positive (see the
  follow-up section's caveat): a `Login_Fail` reply
  after an IFO can flip a player session to
  "in-world". Tighten the pre-world kind set or
  require a stronger signal.
- Capture a genuine (2, 04) upload at the net layer if
  the upload door is ever needed (first-entry on a server
  where the DM has no vault character at all). The
  (02, 04) door is still open: minor 0x04 reads a DWORD
  length + VOIDPtr body and passes the buffer to
  `LoadCharacterStart`, staging via `TEMP:temp_char`.
  Not re-attempted in this session — the engine reader
  rejects the oracle-built form and capturing the
  accepted wire form needs a live client observed
  mid-upload.
- A witness for "our avatar exists" that is stronger
  than P 31 03 (see the caveat above). Trace-side,
  `LoadCharacterFinish` + `SendPMCResponse` is that
  witness; a client-side equivalent is still owed.
