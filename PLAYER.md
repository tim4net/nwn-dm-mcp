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
with: **a player bot needs a pre-made .bic in the server
vault under its public-id directory** (the recipe in
CDKEY.md). Character creation over the wire is not
implemented.

Small status messages (3, 3) and (10, 3) also appear in this
phase; (10, 3) answers a character-select message with a
result byte and a code (0x90 after a well-formed select,
0x91 after an all-zero body). An active module additionally
broadcasts (44, 2) heartbeat ticks with an incrementing
counter to connected sessions — ambient traffic, not
progression.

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

**Delivery witness (2026-12-02, spike, negative).** With
the CD-key generator and the spike's relaxed key auth, the
second-client witness AUTH.md SS7 once called impossible
is now routine - and it was run exhaustively: DM+player,
player+player (MCP seats, rig-side probes, and a pure
rig-side pair in one process), and DM+DM on the DM channel
(a bot account holding a DM-class login with the DM
password). Sends exercised: talk (9, 1), shout (9, 2),
party invite/accept (14, 9 / 14, 12), party chat (9, 6),
DM chat (9, 14). **No message was delivered in any
direction.** Payload dumps on the receiving sessions show
no major-9 or major-14 frames arriving at all, while
roster pushes (31, 03), server status (1, 3) and module
script messages (12, 0b - the PRC on-enter texts) arrive
normally; the engine log likewise records only
server-generated channel-5 lines (area PVP notices), never
client chat. Working hypothesis (unproven): chat and
party routing in the server is scoped by area/faction
state that a direct-loaded protocol character never
acquires - the full GUI entry flow places the character
in an area; the (02, 11) direct load registers the
connection without that placement - and NWNX_Chat on the
spike reroutes chat through the module layer besides.
Receipt of our sends by a GUI client is untested (it
needs a driven GUI seat). The parser stands ready: the
first major-9 frame any session receives will be recorded
and readable through `dm_chat` / `player_chat`.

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

Implemented: `build_party_invite` / `build_party_accept`
(protocol.py), `PlayerSession.party_invite` /
`party_accept` / `party_say`, the MCP tools `player_invite`
/ `player_accept`, and an incoming-traffic recorder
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

## Tools

`player_connect` / `player_disconnect` / `player_status` /
`player_say` mirror the DM tools over a separate session
singleton. Differences from `dm_connect`: the password is
optional (no file required when the server has no player
password; `password_file` argument or `NWN_PLAYER_PASS_FILE`
when it does), and an optional `character` argument names
the vault resref to enter with (default: first in the list).
The XPS driver (`tools/dm_remote.py`) passes the player
tools through unchanged; its bridge-DB auto-pairing applies
to `dm_connect` only.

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
