# The player path

How a player client logs in and enters the world, as reversed
live against a test server (build 8193.37) and from the client
binary (`nwmain-linux`, symbols intact). The player session
shares the DM session's transport (poll, key exchange, framed
layer, settings flood — see AUTH.md) and differs at the login
class, the BNVS, and everything after the flood.

## Login: identical transport, different class

- BNCS connection-record byte [6] is **0x10 for a player**,
  0x20 for a DM. This one byte selects which password the
  server checks and which BNCR form it answers with. Other
  values are refused at the BNCS stage with an 8-byte
  `BNCR` + `02 14 52` + code reply (0x03 for most values,
  0x0e for 0x40).
- The player BNCR (73 B) carries the marker `02 14 56 20`
  ('V ') and **two** 32-hex challenges, against the DM BNCR's
  'P ' marker and three.
- The player BNVS is `BNVS` + `56 01 28` + s1 + `" "` + s3 —
  the 'V' prefix form, carrying only the key proof and the
  password response. Both strings use the DM constructions
  with the same challenge roles (AUTH.md §3): the key proof
  answers the second challenge, the password response the
  first. The community-name string is not part of a player
  login. Answering with the 'P ' prefix instead is not
  accepted.
- BNVR verdicts are shared with the DM path (success byte
  0x41; code 3 = bad password; code 12 = key-auth rejection,
  AUTH.md §6). A server with no player password set accepts
  the empty password.
- On success the engine log records `Joined as Player`.

## After the flood: the character list

The settings flood is required on this path too. After it,
the server sends:

- P 01 03 ServerStatus (103 B payload observed; a DM login
  sees a shorter 125 B form — the player form carries the
  extra fields visible in the capture: a content hash and
  the NWSync address),
- P 11 02, the **vault character list**: u16 count, then per
  entry a CExoString character name, four zero bytes, the
  16-byte CResRef field (the .bic filename base, NUL-padded),
  and a 25-byte tail (portrait field and flags). An account
  with no vault character gets a 10-byte empty list.

A fresh account therefore has nothing to enter the world
with by default: **a player bot needs a pre-made .bic in
the server vault under its public-id directory** (the
recipe in CDKEY.md). Creation over the wire also works
end-to-end (see "Character creation" below): `player_create`
uploads a finished `.bic`, and a `tools/bic_builder.py`
build — XP 0, gold 0, itemless, per the server's
new-character validation — was accepted and saved to the
vault on 2026-12-04. The vault recipe remains the simpler
way to seat a bot with a specific played build.

Small status messages (3, 3) and (10, 3) also appear in this
phase; (10, 3) answers a character-select message with a
result byte and a code (0x90 after a well-formed select,
0x91 after an all-zero body). An active module additionally
broadcasts (44, 2) heartbeat ticks with an incrementing
counter to connected sessions — ambient traffic, not
progression.

**List-scan hazard (found 2026-12-04):** the list is built
by scanning the account's vault directory, and one bad
file silently kills the whole list - no (11, 02) is sent
at all and the login sits in the lobby forever. Proven
with the server-saved `tediagine.bic` (the character the
creation lane uploaded and the server itself saved on
2026-12-04): with that file in the taptest3 vault, three
clean logins received ServerStatus and roster pushes but
no list; moving the file out restored the list on the
next login, moving it back re-broke it. This also
explains the creation lane's "unverified" re-entry of a
created character - it was never only the ghost login.
A direct (02, 11) load does not need the list, but this
client only sends one after a list arrives, so a poisoned
vault locks the account out of every seat. If a login
stalls in the lobby with roster pushes arriving, suspect
the vault contents before the network.

## Entering the world

From the client binary:

- Character select is `CNWCMessage::
  SendPlayerToServer_RequestCharacterListUpdate`, wire
  message **(11, 3)**: a WriteBYTE flag taken from the
  selected list entry, then the character's CResRef as a
  fixed 16-byte field (17-byte body, 24-byte payload). Its
  only caller is the character panel's select handler.
- The entry request is `CNWCMessage::
  SendPlayerToServerLogin_LoginIFOCharacter`, wire message
  **(2, 15)** with an empty body: enter with the character
  the server has staged (the IFO) for the session. The Login
  family is major 2 (a sibling, (2, 11), is
  Login_CharacterResponse, a WriteBOOL).

`PlayerSession` sends the select (flag 0) followed by the
IFO request as soon as the list arrives, and treats the
session as in-world when the character message (P 31 03)
arrives or world data outside the pre-world message set
streams in.

**Status of this leg:** on the test server the select is
acknowledged ((10, 3) with the success-side code), but the
world-entry stream has not yet been observed in reply to the
IFO request — the session reports phase `entry-requested`
rather than claiming in-world. The remaining unknowns are
the exact choreography the real client performs between the
list, the select, and the entry request (the panel loads the
creature locally between select and play), and the server's
bundled-frame traffic in this phase, which the current frame
walker only partially parses. The login, list, and select
steps above are live-verified; the entry step is
construction-verified against the binary only.

**Update (2026-12-02, INWORLD.md):** the entry step is
now understood. The IFO request can only enter with a
staged character, and nothing stages one for a vault
character. The working door is the direct load (2, 17):
the server registers the connection's vault directory
and loads the named .bic itself, provided the typed
CResRef body is value-first (16-byte field, then the
0x0d tag). Traced live: the load chain completes
(`LoadCreatureData` ret 0) — for the player fixture the
run then stops at ELC validation ("unuseable skills"),
a fixture defect, not a protocol one. The DM session
uses this door to enter the world end-to-end.

**Update (2026-12-02, later):** the player session now
sends the direct load itself. `PlayerSession` follows the
select + IFO with (02, 11) for the selected resref,
because the IFO's NeedCharacter answer never reaches the
player client: frame-level logging shows the server
processing the select and the IFO, then sending only
control frames - the (10, 03) ack and P 02 10 never
arrive. (The DM client does receive its P 02 10; the
player path's silence is still unexplained, but waiting
for the answer cannot work.) With an ELC-legal character
`player_connect` enters the world end-to-end, traced:
`ValidateCharacter` ret 0, `LoadCharacterFinish`,
`SendPMCResponse`, session holds in-world.

**Update (2026-12-03, later still):** entering is not
the same as being *placed*. The choreography above
(select, IFO, direct load, back-to-back) loads a
creature the module cannot see - no area, no location
record, no talk, no movement. The order that places
it is select -> direct load -> IFO (+8 s) -> (4, 3)
AreaLoaded (+14 s), with a location record for the
module restore to carry it to. See **Placement**
below; `PlayerSession` now enters that way.

**Fixture:** `fixtures/bic/legalplayer1.bic` is that
ELC-legal character - the kitteh fixture repaired with
`tools/gff_edit.py`, renamed Legal1, verified in-world
on the test server from the playbot1 vault (generated
bot public id 33G34LGF). What was illegal in kitteh, in
the order `ValidateCharacter` reported it:

- Skills: rank 4 in Paralyze (an unusable skill - no
  class may take it) and rank 4 in Persuade, over the
  level-1 cross-class cap of 2 for a druid. Repaired to
  0 and 2; the freed points are recorded as unspent
  (SkillPoints 4) in both the character and its level
  record.
- Feats: 13 carried against an allowance of 7 for a
  level-1 wemic druid (the six druid grants in the file
  - weapon/armor/shield proficiencies, Nature Sense,
  Animal Companion - plus one general feat). Pruned
  from both FeatLists: Skill Focus (Hide), the three
  skill-affinity feats (not granted by the wemic table
  on this server), Power Attack, and HORSE_MENU;
  Alertness remains as the general feat.
- Listing: two vault files whose characters share the
  name "kitteh" list as one entry - the scan opens both
  .bics but only the first is listed. The repair renames
  the fixture's character to Legal1, after which both
  list.
- Hygiene: kitteh's items carry PCItem owner stamps
  naming the (human) account the character came from.
  In the fixture those stamps are rewritten to the
  bot's own public id, and a direct strings scan of
  the raw binary confirms no real public CD key id or
  account identifier remains.

Live test record (spike, generated bot keys, key auth
relaxed per the spike-only configuration): a single-bot
`player_connect` was accepted, the engine log recorded
`Joined as Player`, the vault list arrived, the select was
sent, the session held with live frame traffic, and it
disconnected cleanly; `player_say` correctly refused while
not in-world. Two generated-key bots were then held
connected simultaneously (both `Joined as Player` in the
engine log alongside a DM session), each receiving its list
and sending its select.

## Placement (solved 2026-12-03)

A direct-loaded creature is not automatically *placed*.
The Dec 3 probe series (PLACE1-11, rigs in the runtime
botwork dir) separated the three facts that the earlier
"un-placed at the origin" reading had merged:

- **The module's entry restore fires for protocol seats.**
  ~8 s after the direct load, the module's enter chain
  reads the character's `arc1_player_location` record and
  script-jumps the creature to it (`LOCPERSIST [load]
  restored ...` in the engine log). With no record, there
  is nothing to restore to, and the creature stays in
  limbo.
- **The jump only commits if the client answers (4, 3)
  AreaLoaded AFTER it.** A session that answers before
  the jump, or never, stays area-less even though the
  restore fired: no heartbeat/exit location save ever
  writes for it, script `ActionMoveToLocation` on it
  silently no-ops, and talk (9, 1) dies before the chat
  handler. A session that answers after the jump is in
  the area for real - the module's saves record it, the
  server applies area state ("You are now in a No PvP
  area"), the object stream (major 5) starts carrying
  its creature, and talk is delivered and logged.
- **The IFO request (02, 0f) belongs after the load.**
  Sent before it (the original choreography), the whole
  entry goes nowhere; sent after, the entry chain runs
  as above.

`PlayerSession` therefore choreographs entry as:
select (11, 03) -> direct load (02, 11) -> IFO at +8 s
-> AreaLoaded at +14 s (both from the hold-loop tick;
`IFO_DELAY_S` / `AREA_LOADED_DELAY_S`).

**Update (2026-12-08): the commit rule is per-transition,
not entry-only.** A later cross-area jump (bridge move,
script jump) likewise leaves the creature area-less -
heartbeat saves skip "no area", the location row does
not follow the jump - until the client re-answers
(4, 3). The server announces each transition with a
(4, 1) ClientArea, which DOES arrive on a protocol seat
(census in the run #94 T3 probe: Hall at 1.9 s, then one
per jump; one (3, 1) ModuleInfo too - the earlier
"never arrive" census was wrong). With a (4, 3)
re-answer after each jump, the row followed the jump,
the saves wrote the new areas, and a relog restored to
the final area. `PlayerSession` therefore re-answers
(4, 3) on EVERY (4, 1) once the entry answer has gone
out - post-jump and post-restore alike (the relogged
session's heartbeat saves still skipped after its
restore, so post-restore transitions need the re-answer
too). The entry (4, 1) itself (~2 s after load) is not
answered early; the scheduled +14 s answer covers it.

**Update (2026-12-09): the entry answer is not a single
shot.** That +14 s answer can land BEFORE the restore
jump does: a fresh feed-driven seat's entry never
committed (LOCPERSIST saves skipping "no area" from
entry through +95 s, `[load]` restore fired at +8 s)
while a probe-driven seat on the same boot committed.
The pre-answer restore (4, 1) is ignored by the rule
above and no further (4, 1) follows the landing, so
the per-(4, 1) re-answer never fires for it.
`PlayerSession` therefore retries the entry (4, 3)
every `AREA_LOADED_RETRY_INTERVAL_S` (5 s) until the
(54, 2) housekeeping stream starts - it starts only
after a committing answer, so stream start is the
commit witness - bounded at `AREA_LOADED_RETRY_MAX`
(18) retries. Retries are counted in status as
`area_loaded_retries`; `area_loaded_answers` counts
every (4, 3) sent. Live verification rides Saskia's
feed-path port, like #32-#34.
Placement also
needs a location record to restore *to*:
`player_connect` with a world DB configured
(`world_db` / `NWN_PLAYER_WORLD_DB`) seeds one at the
module entry point when none exists (an existing record
is never overwritten - it is where the character last
stood, and restoring there is the point).

**Witnesses.** The only trustworthy position witness
for a protocol seat is the module's own location
record (heartbeat ~60 s and logout saves). The shout
echo is NOT one: its tail position read (0, 0, 0) in
sessions where the server provably held the creature
at (40, 40). Verified end-to-end through the MCP tools
(2026-12-03): connect -> heartbeat save at the restored
position within ~30 s -> bridge move (below) ->
logout save at the destination -> relog restored to
the logout spot.

## Chat

Player talk is message (9, 1), the same
SendPlayerToServerMessage product as DM chat (9, 14) with
the talk minor (`build_player_chat`).

**Receive side (built 2026-12-02).** Server-to-client chat
is also major 9 (COMMANDS.md SS6 receive table):
`parse_chat_message` (protocol.py) decodes the short form
(talk 1, whisper 3: u32 speaker object id + CExoString
text) and the full form (shout 2, tell 4, party 6, silent
shout 0x0e, DM talk 0x11, DM whisper 0x13, DM silent shout
0x1e: object id + text + Vector + the two CExoLocString
speaker-name forms), plus the bare server tell (5). Both
session classes record parsed messages into a bounded
ring (`chat_snapshot`, 200 entries, with ages); a known
chat minor that fails to parse is still recorded as an
unparsed stub carrying the raw hex, so the log never
silently drops a delivery. The MCP tools `dm_chat` /
`player_chat` read the ring, resolving speaker object ids
to names through the roster where possible.

**Delivery witness (2026-12-02, spike).** With
the CD-key generator and the spike's relaxed key auth, the
second-client witness AUTH.md SS7 once called impossible
is now routine. The first exhaustive run (DM+player,
player+player, DM+DM; talk, shout, party, DM chat)
delivered nothing in any direction - every send was in
the short form (no length field, no trailing byte), which
the server silently drops. The two-seat retest the same
day pinned the cause: ordinary talk (9, 1) in the full
length-fielded form with a trailing zero byte was heard
in both directions twice (chat logs 4/4 on both seats,
zero short-form deliveries); the builders now emit that
form (`build_player_chat`, `build_dm_chat`,
`build_party_chat`), and the recorded frames are pinned
in tests/test_chat_captured.py. DM talk (9, 14) carries
the same patched form; its live confirmation is still
owed (the DM phases never ran).

**Update (2026-12-07 18:05 CT open-loops run): DM talk (9, 14)
live confirmation — SENDS, server logs it, NOBODY hears it.**
`rig/probe_dmtalk.py`: DM seat Merrick (connected via the DM
feed 8795) sent one (9, 14) DM chat at
18:12:22 CT ("DM-talk probe 18:12 CT ..."). The spike server
log shows `CHAT [ch 30] Merrick du Pelades: DM-talk probe
18:12 CT ...` at 00:12:23Z — the send reached the server and
was logged as channel 30. Delivery: the listening protocol
seat (taptest3/legalplayer3, seeded entry cluster, settled
20 s) recorded 0 new chat entries and 0 non-baseline frames
in a 30 s watch (kinds delta `{'54,2': 5}`, baseline ticks
only); Tharivol's own seat (in-world 9624 s, same area)
heard nothing either — its `player_chat` holds only the
"No PVP area" entry tell; and the DM session itself heard
nothing (`dm_chat` 0 messages after the send — no echo).
Verdict: (9, 14) is a send-to-nowhere from a player seat's
point of view — the server accepts and logs it (ch 30) but
relays it to no player session and not even back to the
sender. This matches the `dm_say` tool's own note (Dec 3
spike tests: "not received by player seats — consistent
with DM-channel scoping to DM sessions"). The DM chat leg
of gui-less parity is therefore NOT a wire-form problem:
the form is right, the server takes it, delivery is
scoped away from players. Whether a second DM session
would hear it (DM-to-DM) is still untested — that needs
two DM seats in-world, not a player listener.

**Update (2026-12-07 19:05 CT open-loops run): the DM feed
`player_status` wrinkle from the 18:05 probe is CLOSED — it
was never a drift in the DM session.** `tool_player_status`
(`server.py:1121`) reads `CTX.player`, the player-session
object in the driver process; `tool_dm_perception`
(`server.py:539`) and `dm_status` (`tool_status`,
`server.py:270`) read `CTX.session`, the DM session. The
driver process holds both (`server.py:71-72`); on the DM
driver `CTX.player` is never connected — its
"disconnected / 0 frames / Target saskia @ 127.0.0.1:5122 /
Last error TimeoutError" is the residue of a failed
`player_connect` attempt against the wrong port (player
seats target 51220, the podman-mapped port; 5122 is the
spike's in-container port, unreachable from xps-1
localhost, hence the timeout). The DM seat itself is
healthy: live `dm_status` via the feed at 19:20 CT reads
in-world, Target saskia @ 127.0.0.1:51220, connected
14136.8 s, frames 86098/48430, chats sent 3. Rule for
future probes: on the DM feed, `dm_status` is the DM
seat's status tool; `player_status` answers about a
player seat that does not exist on that driver.
`rig/probe_dmtalk.py` now calls `dm_status` (it had
called `player_status` and stored the result under the
misleading key `dm_status_before`). When the stale
`player_connect` attempt happened is not recoverable
from the DM driver logs (no record at that level). The
two-DM-seats corner stays open: it needs a second DM
identity build plus a clean DM-password route, which
this lane does not have. **Update (2026-12-07 21:10 CT
open-loops run): the second DM identity is BUILT — the
identity half of the corner is now done.** Account
`saskia2`, public id `TMT96RCQ`, generated key validated
(`cdkey_gen.py validate` → valid) in
`botwork/dm2/` on xps-1 (`cdkey.ini` + `key.txt` +
`public.txt`, all 0600, rig only — full key never leaves
the rig). Staged alongside it: driver config
`dm2-driver.json` (state dir `~/.cache/nwn-dm2-driver`),
feed config `seat/feed/dm-seat2.json` (port 8801, seat
`saskia-dm2`, no `pin_connect` — DM seats do not pin
player-connect args), and env stub `env-dm2`
(`~/.config/nwn-dm-mcp/env-dm2`). NOT started: no driver
daemon reads the env yet, and the `nwn-seat-feed@dm-seat2`
unit is placed but not enabled. The DM password route (#38)
LANDED 2026-12-07 23:40 CT (campaign session — `NWN_DM_PASS_FILE`
now set in `env-dm2` to the DM1 spike password file,
`~/.rougaroux-dm-pass`, 0600; one file per server, not per seat),
and the second driver daemon wiring is staged (own herdr workspace
+ supervisor, nwn-dm-mcp b56497e). Still owed: the first-join test
(DM avatar auto-creates; fill `NWN_DM_CHARACTER` and the
own/mention names after it) — it waits on a free spike.
Port note: the DM env's `NWN_DM_PORT=5122` is stale — the
live DM seat demonstrably connects on 51220, so `env-dm2`
uses 51220. The witness layer is
hardened against the in-world detection race the retest
exposed - a (31, 03) racing ahead of the entry request
stranded sessions the server already had in-world:
sightings are latched and re-evaluated against the
roster, chat is buffered from session start, and chat
reads answer in any session state
(tests/test_witness_race.py). Receipt by a GUI client
remains untested (it needs a driven GUI seat).

**Update (2026-12-03, the decisive re-test).** The
Dec 2 negative is superseded for RECEIVING. With a
listening protocol seat (playbot1/Legal1) parked
in-world on the current spike build, all of these were
delivered to it as major-9 frames and parsed by
`parse_chat_message`:

- a GUI player's **tell** (9, 4) - the decisive frame:
  global, no area or party confounds. Sent by Tharivol
  Ironhelm at Saskia's request and confirmed by him
  in-channel; the server chat log shows it as
  `CHAT [ch 4]`. The tail carried his true position
  (35.366, 41.372) - the server's own location record
  for him at that minute agrees to the centimetre.
- a GUI player's **shout** (9, 2) ("Ironhelm is back
  at the dais."), delivered to both protocol seats.
- a protocol seat's **shout** (9, 2), delivered to the
  other protocol seat and to GUI clients (a GUI player
  answered it in-world), and echoed back to the sender.

The full-form tail on the wire is NOT the Dec 1
decompile's LocString layout: it is Vector position,
then the speaker's two name forms as plain CExoStrings,
then one trailing byte (0xd1; a seat's own echo carries
0xd0). `_parse_chat_tail` now accepts that form first
and keeps the decompile layout as fallback; the live
captures are pinned in tests/test_chat_captured.py.
Chat speaker ids are the roster object ids with the
high bit set (0x7ffffffe -> 0xfffffffe).

The SEND side split by channel:

- **Shout (9, 2) works** from a protocol seat
  (`build_chat_shout`, the length-fielded form with the
  trailing zero byte): the server log shows
  `CHAT [ch 2]` and delivery is proven both ways.
- **Party (9, 6) works** (Dec 2, above).
- **Whisper (9, 3) works.** The same plain construction
  as talk, sent at zero range: delivered to the
  listening seat and logged as `CHAT [ch 3]`. So
  proximity alone is not what kills talk (below) -
  whisper is a proximity channel too, at the same spot,
  from the same un-placed creature.
- **Talk (9, 1) works - once placed.** Sent at zero
  range (both fixtures un-placed at (0, 0, 0)) to a
  listening seat: nothing arrived, and no `CHAT [ch 1]`
  line appears in the server log - the send dies
  before the chat handler. The same send from a
  PLACED seat (Placement, above) is delivered and
  logged `CHAT [ch 1]` (probe PLACE6, 2026-12-03).
  Talk was never a wire-form problem; it is a
  placement witness.
- **Tell (9, 4) SOLVED 2026-12-03 (later that day) -
  by-id.** Twenty send constructions had failed, and
  the byte-level diff that cracked it came from the
  server binary itself (nwserver, symbols intact), not
  a GUI capture. The handler reads the by-name BOOL
  FIRST - but the BOOL is a single BIT in the message's
  trailing bit region (ReadBOOL = ReadUnsigned(1) =
  ReadBits(1); SetReadMessage aims the bit cursor at
  the body's last byte, bit 0 = the 0x80 mask), NOT a
  byte in the byte stream. Every failed construction
  put a flag BYTE in the stream, shifting the target
  and text fields after it, and left the trailing byte
  0x00 - so all twenty were read as by-id with a
  garbled id and died before the relay. The working
  form is `build_chat_tell`: DWORD server player id +
  CExoString text + trailing bit byte 0x00, exposed as
  `PlayerSession.tell` / the `player_tell` tool. The
  player id is the server's 0-based connection slot -
  the engine log's "Joined as Player N" is wire id
  N-1 - and is NOT the roster object id (oid-addressed
  tells reach the relay, CHAT [ch 4] logs, and deliver
  to nobody). Verified live three times (probe rounds
  7-9): the target seat's census records the tell
  parsed as channel "tell" AND the server logs
  `CHAT [ch 4]` for it. The by-name form (name +
  text + trailing byte 0x80) provably takes the
  handler's name path - it is the one variant that
  produced no CHAT log line, i.e. it died inside
  ResolvePlayerByFirstName - but the resolver matched
  none of the name forms offered (exact first name,
  trailing-space full name, vault resref, 0xff bit
  byte, two-byte bit region; probe round 8), so
  by-name remains unbuilt and by-id is the shipped
  form. Whisper's place in the diff that led here: it
  is NOT a targeted send on the wire at all - its body
  is text only, a proximity channel like talk - which
  is why it worked all along; tell is the only chat
  send whose body carries a target.
- **DM channel (9, 14)** sent from the live DM seat was
  not received by player seats - consistent with the
  channel's DM-only scoping, not a block.

The Dec 2 hypothesis survives in refined form: the
channels that failed for a protocol seat (talk, and
the walk verbs - see Movement) are the ones a PLACED
character uses; the direct load alone never placed
the creature (see Placement for the choreography that
does). Shout and party evidently route around
placement - shout is logged and relayed by NWNX_Chat
module-wide on this server - and receiving is
placement-independent.

## Party

Party actions ride major **14**, built by the client in
`CNWCMessage::SendPlayerToServerParty_Action(oid, action)`:
one OBJECTID (plain u32) and a jump table on the action
argument selecting the wire minor. The server dispatches
in `CNWSMessage::HandlePlayerToServerParty` on the minor
(its own jump table over minors 0–0x0d; unlisted minors do
nothing). Both tables were read out of the client and
server binaries on 2026-12-02; the semantics are the
server handler's:

| Minor | Verb | Server behaviour |
|---|---|---|
| 2 | Party-list request | reads no body; answers with `SendServerToPlayerParty_List` |
| 9 | **Invite** | if neither side already carries a party id, the inviter's faction `InviteMember()`s the target |
| 10 | Ignore inviter | `ReplyToInvitation` reply 2 (inviter lands on the ignored list) |
| 11 | **Accept** | `ReplyToInvitation` reply 0: the inviter's faction `AddMember()`s the accepter |
| 12 | Decline | `ReplyToInvitation` reply 1; oid may be the sentinel 0x7f000000, and the server substitutes the stored inviter |
| 7 | Remove attempt | `CNWSFaction::AttemptRemove` |
| 8 | Transfer leadership | `CNWSFaction::TransferLeadership` |
| 13 | Remove associate | `CNWSCreature::RemoveAssociate` (not a party verb proper) |

The oid is the OTHER character's game object id: the
invitee for an invite, the inviter for accept / decline /
ignore. Object ids come from the roster (the (31, 03)
entries each session records).

**Wire form (the hard part, live-pinned 2026-12-02):**
party actions are length-fielded `build_message` products
with ONE trailing zero byte inside the counted body —
not the bare `SendPlayerToServerMessage` form the client
sender's buffer arithmetic suggests. The bare form dies
at `CNWMessage::SetReadMessage`, which reads the body's
first u32 as the message length and drops the message
(engine-log warning "m_nReadFragmentsOffset overflows
read buffer") — a bare party body's first u32 is the
object id itself. The length-fielded form without the
trailing byte passes that gate but the handler's oid
read overflows its bounds (reads are bounded by
length−3, cursor starts at 4) and yields oid 0 — a
silent no-op. The reply minors were likewise pinned by
live feedback, not by the handler's reply-mode labels:
minor 10 ignores (a re-invite is then refused), minor
12 declines (rejection feedback pair), and only minor
11 accepts. Party chat (9, 6) takes the same full form;
its body is the CExoString (u32 length + text) plus the
trailing byte. Incoming party chat is recorded off
major 18 (server-to-player chat), minor 6.

Implemented: `build_party_invite` / `build_party_accept` /
`build_party_list` / `build_party_remove` (protocol.py),
`PlayerSession.party_invite` / `party_accept` /
`party_list` / `party_remove` / `party_say`, the MCP tools
`player_invite` / `player_accept` / `player_party_list` /
`player_party_leave` / `player_party_kick` /
`player_party_say` (party-channel send, wire 9/6, added
2026-12-11 after Eltharion/Tharivol found no party-send
verb on their seats; leave/kick are
minor 7 AttemptRemove on own / member oid; desk-pinned,
not yet live-fired), and an incoming-traffic recorder
(`party_snapshot`) that captures server party messages
(major 14) and party chat (9, 6) off the wire. Party chat
is itself a witness: only members can send it and only
members receive it. Two sessions grouping needs two
`PlayerSession` instances - the MCP server holds one
player singleton, so the two-bot grouping test drives the
session core directly (rig-side driver).

**Live witness (2026-12-02, spike):** Eltharion
Moonwatcher (playbot2) invited Tharivol Ironhelm
(playbot3); Tharivol accepted on minor 11. The invite
drew the sent/received feedback pair (ids 36/37 on the
(18, 11) CC channel), a duplicate invite drew feedback
34 ("already considering an invitation"), and after the
accept, party chat crossed between the two sessions in
both directions — each seat received the other's text,
which the server only delivers to party members. A
re-invite after the accept drew feedback 202. Juno
Boram (the GUI seat) was in-world at the module entry
during the run, listed in both testers' rosters. One
caveat: the (14, 1) answer to a (14, 2) list request
kept reporting a zero member count even with the party
formed, so the list answer is NOT a reliable grouping
witness — party chat cross-delivery and the feedback
ids are. Earlier the same day this exchange produced
no traffic at all; that failure was the wire form and
the accept minor, both corrected above (the earlier
"unverified live" note is superseded).

## Perception

What a protocol player seat can perceive, established by
full frame censuses on the current spike build
(2026-12-03; witness rigs in the runtime botwork dir):

- **The roster** (31, 03) pushes: who is in-world -
  name, first class, portrait, object id. No area, no
  position. A join mid-session pushes the new arrival;
  a leave pushes nothing.
- **Heard chat, with positions.** Full-form deliveries
  (shout, tell, party, DM channels) carry the speaker's
  true position and both name forms (see Chat). A seat
  therefore perceives a speaker, positioned, at the
  moment they speak. Its OWN position is a different
  matter: the shout echo's tail position is NOT a
  valid witness for a protocol seat - it read
  (0, 0, 0) in sessions where the module's location
  record provably held the creature at (40, 40). (The
  same tail on a GUI player's tell matched that
  player's record to the centimetre; the echo seems to
  carry the *client-reported* position, which a
  protocol seat never reports.) Own position comes
  from the module's location record when a world DB
  is configured (Placement), not from the wire.
- **Server text messages** (18, 0x0b): module/server
  texts (the PRC on-enter notices, script feedback)
  arrive and are recorded.
- **The (54, 2) housekeeping tick**: a 12-byte message
  (5-byte body: four zero bytes and one slowly varying
  byte) every ~6 s. The tick carries no object or
  position data.
- **The object stream (major 5) is elicited, not
  automatic - the gate is (3, 2) ModuleLoaded, sent
  after the character load (solved 2026-12-04).** The
  C2S diff that found it: the real client's only
  post-login messages our seat never sent were the
  module family - the flood capture predates module
  load, so the replay never contained (3, 2)
  ModuleLoaded, and major 4's only C2S message is the
  (4, 3) AreaLoaded the seat already sends. The server
  binary's module handler answers (3, 2) with
  `InitiateModuleForPlayer`. Controlled A/B on the
  spike (observer seat, same area, a second seat
  entering and bridge-moving ~9 m during the hold):
  without (3, 2), zero major-5 messages in 120 s; with
  (3, 2) sent ~1 s after the (02, 11) load, the
  observer received a (5, 1) entry-sync ~1 s after the
  mover joined (carrying the two area-object ids
  0x7a6c0544 / 0x7a6d0544) and two (5, 1) position
  updates while the mover moved (its object id in the
  high-bit-set form, position floats in the body).
  The same message sent in the character-list lobby,
  before any load, changed nothing - order matters.
  The entry choreography now sends it
  (session.MODULE_LOADED, armed by both load paths,
  tests/test_module_loaded.py); the creation/upload
  path does not (unprobed route). What the stream
  carries: event-driven (5, 1) updates - object syncs
  on entry and on change, including other creatures'
  positions as they move. (3, 1) ModuleInfo and
  (4, 1) ClientArea are not gated on it: both arrive on
  a protocol seat regardless (corrected 2026-12-08 -
  the run #94 T3 census saw one (3, 1) and three (4, 1)
  in one session; the earlier "never arrive" read was
  wrong). The (4, 1) is the area-transition announce
  the (4, 3) re-answer keys on (see Placement). Still
  no continuous position stream - updates arrive on
  change only.
- **The (4, 1) names the current area (parsed
  2026-12-08).** Pass 30 decoded the body: landing
  floats at +4, facing +16, an oid-ish DWORD +20, the
  area resref in a 16-byte field at +24 and the display
  name as a CExoString at +40 (`parse_client_area`).
  Sessions record the latest announce as
  `current_area` - latest wins, because entry can
  announce the pre-restore area and then the restore
  area (T3 re-run census: Square at 1.92 s, South at
  14.85 s) - and `perception_snapshot()` surfaces it as
  `area`, `status()` as `area` {resref, name}, and both
  perception tools render a Current area line. Before
  the first announce the area reads unknown, honestly;
  a truncated announce is counted but never blanks a
  known area. This closes the `relog_area=unknown`
  residue in the run #94 T3 verdicts - that was
  perception never parsing the announce, not the seat
  being area-less.
- **The (5, 1) stream is decoded (2026-12-04, later) -
  the live object directory.** A (5, 1) body is a
  sequence of typed records plus a trailing bit-region
  byte (protocol.parse_object_update; byte fixtures
  from the live captures are pinned in
  tests/test_object_stream.py, ground-truthed against
  the module location record of a bridge-driven
  walk): a leading section of (object id, WORD 0x8000)
  pairs - the area objects' ids, synced to the area's
  occupants when a creature loads in; UpdateObject
  records (CHAR 0x55, per the server binary's
  WriteGameObjUpdate_UpdateObject) carrying the
  creature's object id (roster id with the high bit
  set), a DWORD field mask, and - when the mask's low
  bits are set - its position: x and y as u16 words,
  the WriteFLOAT 16-bit quantization (centimetre steps
  over the area range; the walk's final update read
  (50.90, 37.39) against the record's (50.906,
  37.396)), three opaque bytes and a float32 (1.0 in
  every sample - the sender's visual-transform
  scale). While the creature has a path target, a
  target group follows (the pathfinding destination -
  (50.90, 37.39) for a bridge move commanded to
  (50.0, 37.44)); a positioned update with no target
  group marks arrival. PlayerUpdate records (CHAR
  0x49) name a subject creature; their bodies
  (spell-panel and action data) are not decoded. The
  mask's 0x40 group (6 bytes) is likewise undecoded.
  Sessions keep a per-object table
  (object_stream_snapshot): kind (area / creature),
  last position and target, update count and age -
  `perception_snapshot()` surfaces it as `objects`,
  and `player_perception` labels it as the live
  stream, distinct from the roster (presence only),
  heard chat positions, the module location record
  (own position) and the static area directory
  (authored state, next bullet).
- **The static area directory (built 2026-12-04).**
  What the wire never enumerates, the module files
  author: every area's placeables, doors, waypoints,
  creatures, triggers, stores, and encounters sit in
  the .are/.git pairs with name, tag, resref,
  position, and facing. `tools/area_directory.py`
  parses an extracted module into
  `data/area_directory.json` (the spike module: 205
  areas, 19,786 authored objects), and
  `player_perception` appends the seat's current area
  (from its module location record) as a clearly
  labeled STATIC section - authored state, distinct
  from the live stream: a listed object was there
  when the module was built and may since have moved,
  opened, or been destroyed in play. Sanity anchor:
  dmfi_start_area (the Hall of Heroes) lists "The Real
  Heroes' Stone" (x3_plc_gg001) at (35.409, 47.385,
  0) - its dais position from cycle #1;
  tests/test_area_directory.py pins the area, its
  counts, and the stone.

`perception_snapshot()` (MCP: `player_perception`)
assembles the above: own identity (name matched from
the vault list, object id from the roster), the
character list, the decoded object stream (`objects`),
heard speaker positions, server texts, and the stream
state. The design's perception contract
(docs/movement-design.md SS6) asked for own oid + area,
a streamed own position, an object directory, and
action feedback; the wire now offers the object
directory for OTHER objects (the decoded stream,
above) - own position is still served from the
module's location record instead (Movement), and no
area identity arrives for the seat itself.

## Movement

Movement is major 6 (Input); the design
(docs/movement-design.md) is approved: destinations,
not steering, no client-side pathfinding, walk default,
1.0 m arrival radius, DriveControl out of v1,
blocking-with-timeout verbs. Built on that design:
`build_input_walk_to` / `build_input_follow` /
`build_input_turn_on_spot` (protocol.py) and
`PlayerSession.move_to` (MCP: `player_move`) - send +
watch + report, the watch reading position from shout
echoes or an injected provider.

**Live status (spike, 2026-12-03): movement works -
through the module bridge, not the wire.** The wire
half of the story, in full: seven original WalkTo
constructions (length-fielded and bare; flag group
zeroed in both BOOL packings and with the first flag
byte set; area field OBJECT_INVALID, zero, and the
creature's own id; destinations near and far) each
produced delta 0.00 m, and the Dec 3 placement probes
re-ran the battery on a creature *verifiably placed*
(in its area per the module's own saves, Placement
above): WalkTo in both framings, FollowMe on a live
GUI player, and a (4, 1) LoadArea sweep over area-oid
candidates 1-160 - still delta 0.00 m everywhere. But
the Input family is not dead: **TurnOnSpot (6, 28)
rotates the placed creature** (facing 0 -> 51 deg in
the exit save, matching the sent pair read as a
direction vector). So input is dispatched, and the
walk verbs specifically go unanswered - most likely
on the area-object validation the handler performs
with the body's first DWORD, whose true value (the
area's object id) nothing the server sends a protocol
seat ever discloses (no area stream, no area list).
That thread stays open; it is no longer the blocker.

**The working path is the module bridge.**
`rgx_bridge_poll` consumes `bridge_action_queue` in
the world DB and resolves its actor by **Tag** - the
fixtures' empty Tag was the only thing ever blocking
it. The fixtures now carry Tags (`RGX_PC1` /
`RGX_PC2`, set with `tools/gff_edit.py --tag` on the
vault .bics and the repo copies), and `player_move`
with a world DB + bridge tag configured queues a
`move` row (`area_tag:x:y:z`) and watches the
module's location record for the result: the bridge
runs `ActionMoveToLocation` on the creature, the
server pathfinds, and the heartbeat/logout saves
witness the arrival. Verified end-to-end (2026-12-03):
(40.0, 40.0) -> (47.99, 40.0), outcome `arrived`,
queue row `done: move`, `BRIDGE [move]` in the engine
log. The watch is slower than a wire move - the
record updates on the module's ~60 s save cadence -
so bridge moves default to a 150 s timeout and report
`refused` with the module's own reason when the
bridge refuses (bad location, no such actor).

`PlayerSession.move_to` (the wire verb) is unchanged
and still available unconfigured; expect `stuck`.
The bridge path lives in the server layer
(`tool_player_move` / `_player_move_bridge`), which
is where the world-DB access belongs.

## Tools

`player_connect` / `player_disconnect` / `player_status` /
`player_say` mirror the DM tools over a separate session
singleton. `player_shout`, `player_perception` and
`player_move` (2026-12-03) expose the verified shout
channel, the perception snapshot and the movement verb
above. `player_level_up` and `player_create` expose the
level-up and creation-upload paths (Level-up and
Character creation, below — read their status notes
before relying on either). Differences from `dm_connect`: the password is
optional (no file required when the server has no player
password; `password_file` argument or `NWN_PLAYER_PASS_FILE`
when it does), and an optional `character` argument names
the vault resref to enter with (default: first in the list).
`player_connect` also takes the placement configuration
(Placement, above): `world_db` / `NWN_PLAYER_WORLD_DB`,
`bridge_tag` / `NWN_PLAYER_BRIDGE_TAG`, and the entry-point
seed defaults `entry_area` / `entry_x` / `entry_y`.
The XPS driver (`tools/dm_remote.py`) passes the player
tools through unchanged; its bridge-DB auto-pairing applies
to `dm_connect` only.

## Level-up (wire format settled 2026-12-04; live application still open)

`player_level_up` drives the native level-up family
(major `0x1D`). The wire format is **settled** against a
real client's capture (Glimmer's Lueur, Wizard 1→2, tap
on the spike; CHARGEN_RESEARCH.md §3/§5):

- The Begin request `(1D, 04)` is the **bare 3-byte form**
  — the length-fielded form dies in the handler's
  read-underflow check, never arms the level-up state,
  and gets no reply. With the bare form the server's
  Begin reply arrives and is recorded (`levelup_events`).
- The submission `(1D, 00)` layout — feats before the
  skill-points word, school byte between the points word
  and the spell section, one choice byte after the
  companion — is reproduced **byte-for-byte** against the
  capture (regression test in
  `tests/test_levelup_create.py`).
- `level_up()` submits **only after the Begin reply is
  recorded**. That gate is a crash guard: the 2026-12-04
  L2 run submitted against an unarmed state (and with
  the old field order) and segfaulted the server inside
  the handler's `CanLevelUp()`-false branch.

What is **not** yet true: a live level applied from a
protocol seat. With both fixes in, a legal Druid 1→2
submission for a throwaway fixture was dispatched +
handled, the server stayed healthy — and sent no
Confirmation or Deny on any frame, and the saved
character stayed level 1. The message bytes are
exonerated; the leading suspects are fixture-side stats
the message doesn't carry, or the PRC module's own
level-up bookkeeping vetoing silently. Details and
evidence: CHARGEN_RESEARCH.md §3 (the "still open"
note) and §5 L2.

## Character creation (upload model; solved end-to-end 2026-12-04)

`player_create` uploads a finished `.bic` with
`(02, 0x13)` — there is no chargen protocol; the client
builds the character locally (here: `tools/bic_builder.py`
over a legal template) and the server validates it
(`LoadCharacterStart` → `ValidateCharacter`, ELC on).

Two stacked defects kept this client's uploads from
ever reaching the login handler, both fixed 2026-12-04
(commit d4a82e1; research credit: Glimmer's published-
sources report, #bot-talk 2026-12-04 04:28Z):

1. **The bit-region byte.** `build_login_new_character`
   appended 0x00; the native writer seeds every message
   with a 3-bit write, so the byte is 0x60 (valid-bit
   count 3 in the top bits). Byte-verified against
   dripbilliam/NWNClientRewrite's `characterBlobRequest`:
   for the same `.bic`, the buffers differed in exactly
   this byte.
2. **No net-layer fragmentation.** `_send_data` emitted
   any payload as a single frame, so a message over the
   960-byte frame cap went out as one oversized frame
   and died in the server's net layer before dispatch.
   Payloads over 948 bytes now ride the traced
   multi-frame form (`build_frame_multi`: [8:10] BE
   total frame count, [10:12] BE per-frame length),
   paced in batches of 12 against the 16-frame receive
   window.

**Confirmation run (2026-12-04 16:45:25Z, tap-witnessed):**
taptest3 uploaded its own 29,255-byte `legalplayer3.bic`
(message 29,267 bytes, 31 frames, fired on the
character-list message as in every failed run — timing
exonerated, and size was never the operative rule). The
tap recorded the full triple: dispatch, login handler
(minor 0x13), `LoadCharacterStart`; the server then
answered `(02, 12)` CharacterFail (reason DWORD
0x23d8 = StrRef 9176, "Server disallowed experience")
and no vault file was written — refused at validation,
after delivery, because the re-uploaded character
carried its played XP.

**Validation layer solved (2026-12-04; §5 L3 has the
full run record):** a fresh upload must arrive as a
bare level-1 character — **XP 0, gold 0, and no
items** — or `ValidateCharacter` refuses it
(CharacterFail StrRefs 9176 experience / 9175 gold /
9174 item, each hit live on the spike). The module
grants starting XP, gold, and gear on entry, so any
played file carries all three. `tools/bic_builder.py`
enforces the three rules (it zeroes XP and gold and
empties ItemList / Equip_ItemList). **End-to-end
proof (2026-12-04 16:59:48Z):** a builder build from
a genuine GUI chargen template (fresh resref
"tediagine") uploaded on taptest3 — dispatch, login
handler, `LoadCharacterStart`, no CharacterFail — and
the server wrote `tediagine.bic` into the account
vault; the saved file carries module entry state
(granted starting gear, module SQLite block), so the
character was accepted, entered, and saved.
Character creation over the wire works. Still owed:
a `(02, 0x11)` direct-load re-entry of a created
character — attempts in the hour after creation were
refused at BNCS by the upload session's unreaped
ghost login (the spike's known lingering-session
behavior), so re-entry is unverified, not failed.

## GUI client seat (verified 2026-12-02)

The stock GOG client (build 89.8193.37-17, Linux) joined the
test server with a **generated** CD key and entered the world:
direct connect, server-vault list, fixture character in-world,
journal live. In the same session the MCP DM seat was in-world
alongside it (extended-poll count 2, no cross-talk), which
completes the shared-session proof in SHARED-SESSION.md: the
GUI seat is a second character watching, the MCP seat drives.
A second generated-key player (protocol client, another bot
account) also joined the same morning; the server log recorded
all three joins.

The one trap is the key file format. The game binary reads
`cdkey.ini` in its user directory for a section named after
the product — `[NWN1]` with `YourKey=<dashed key>`. The
`[CDKEY]` / `Key1=` layout is the protocol-client convention
(the MCP loader's); the game ignores it and prompts with an
"Enter CD-KEY" dialog even when a structurally valid key is
sitting in the file under the wrong section. With the right
section there is no prompt: the menu opens straight through
to multiplayer. A generated key passes this path unchanged —
the client's local key check is the same checksum the
generator implements (CDKEY.md).
