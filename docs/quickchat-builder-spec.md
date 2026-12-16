# QuickChat (22,0) builder spec — sit/emotes desk leg (#129)

Date: 2026-12-16 (00:40 CT open-loops Lane A, desk/gh only; no seat
driven, no fetched code executed, nothing deployed).
Parent pin: issue #129 comment 7761248079 (sit/emotes + flee desk-pin).
Census: sit/emotes and flee stay PARTIAL; this spec flips nothing.

## What is pinned (in-repo evidence, main 85f251d)

- Wire verb: `(22, 0)` `SendPlayerToServerQuickChat` (client sender
  @0x8038c0), payload **WORD**, "Voice-command emotes"
  (COMMANDS.md section 7 table). No builder, session method, or MCP
  tool for it exists on main (parent pin, zero-hit code search).
- Receive-side neighbor: server-to-client `(9,7)`
  `SendServerToPlayerAIActionPlaySound` is the voice-chat bark sender
  (INTERACT.md, dialog (9,12) pass). A second seat seeing (9,7) or a
  chat-ring entry naming the actor is the Leg B witness.
- Text emotes already work (`player_say` (9,1), `player_shout` (9,2),
  `player_party_say` (9,6)); they are the control leg, not the flip.

## Builder to implement (exact, following house patterns)

File: `src/nwn_dm_mcp/protocol.py`, beside the chat builders
(`build_player_chat` / `build_party_chat`). Name:
`build_player_quickchat(voice_id: int) -> bytes`.

```python
def build_player_quickchat(voice_id: int) -> bytes:
    """QuickChat (22, 0): WORD voice id, length-fielded
    build_message form + trailing zero byte (family shape;
    BUILDER-VERIFY on first live fire, #129 Leg B)."""
    return build_message(0x16, 0x00,
                         struct.pack("<H", _word_field("voice_id", voice_id))
                         + b"\x00")
```

Rationale, each piece sourced:

- `build_message(major, minor, body)` is the accepted form: `p` +
  major + minor + u32 LE length (2+4+len(body)) + body
  (protocol.py `build_message` docstring).
- WORD is little-endian u16 via `struct.pack("<H", ...)` validated by
  the existing `_word_field` (0..65535, raises instead of masking) —
  same pattern as `build_input_use_feat` WORD feat/subfeat.
- Trailing zero byte inside the counted body: family shape for
  (6,x)/(9,x)/(14,x) (e.g. `build_party_action`: bare form dropped by
  SetReadMessage; length-fielded without trailing byte reads the
  field as 0). **BUILDER-VERIFY:** whether (22,0) needs it is not
  pinned; it is the first discriminator, not a fact. If Leg B is
  silent on every id, the one allowed variant is dropping the
  trailing byte (body = WORD only), then re-pin from capture — do
  not stack further variants in the same batch.
- Expected frame for voice_id 34 (HELLO, see table caveat):
  `70 16 00 09 00 00 00 22 00 00` (dir, major, minor, u32 LE length
  9, WORD 0x0022 LE, trailing 0x00). Byte-assert this in the unit
  test; it is arithmetic from the spec above, not a capture.

Session/tool wiring (same PR as the builder, or follow-up):
`player_quickchat` MCP tool taking `voice_id` (int) and optionally a
name resolved through the table below; refuse ids outside 0..48 at
the tool layer until a wider range is witnessed (the WORD field
itself accepts 0..65535; the 0..48 bound is the sourced table, and
sending an unsourced id is a probe, not a tool call). No sit claim:
no sit entry exists in the table; sit remains the `player_use`
(6,0x0B) placeable leg (Leg C of the parent pin).

## WORD value table (candidate mapping — BUILDER-VERIFY)

The only sourced id space for NWN voice lines is the NWScript
`VOICE_CHAT_*` soundset index, 0..48 (nwn.wiki "Voicesets or
Soundsets", copying the Lexicon identifiers; cross-checked names
against the NWNWiki quickchat menu: attack, battle cry, heal me,
help, flee, guard me, hold, follow me, look here, group up, move
aside, pick locks, search, hide, hello, yes, no, stop, rest, bored,
goodbye, thank you, laugh, cheer, talk to me, threaten — all present
below). **Whether the (22,0) WORD equals the VOICE_CHAT_* index is
not pinned by any in-repo capture.** It is the leading hypothesis
because the GUI quickchat menu and PlayVoiceChat address the same
soundset lines; Leg B exists to confirm or refute it. Do not cite
this table as wire fact until one id witnesses on an observer seat.

| WORD? | VOICE_CHAT_* | Line |
|---|---|---|
| 0 | ATTACK | attack command |
| 1 | BATTLECRY1 | battle cry 1 |
| 2 | BATTLECRY2 | battle cry 2 |
| 3 | BATTLECRY3 | battle cry 3 |
| 4 | HEALME | heal me |
| 5 | HELP | help |
| 6 | ENEMIES | enemies spotted |
| 7 | FLEE | flee |
| 8 | TAUNT | taunt |
| 9 | GUARDME | guard me |
| 10 | HOLD | hold position |
| 11 | GATTACK1 | attack grunt 1 |
| 12 | GATTACK2 | attack grunt 2 |
| 13 | GATTACK3 | attack grunt 3 |
| 14 | PAIN1 | pain grunt 1 |
| 15 | PAIN2 | pain grunt 2 |
| 16 | PAIN3 | pain grunt 3 |
| 17 | NEARDEATH | near death |
| 18 | DEATH | death |
| 19 | POISONED | poisoned |
| 20 | SPELLFAILED | spell failed |
| 21 | WEAPONSUCKS | ineffective weapon |
| 22 | FOLLOWME | follow me |
| 23 | LOOKHERE | look here |
| 24 | GROUP | group up |
| 25 | MOVEOVER | move aside |
| 26 | PICKLOCK | pick locks |
| 27 | SEARCH | search |
| 28 | HIDE | hide / stealth |
| 29 | CANDO | can do |
| 30 | CANTDO | cannot do |
| 31 | TASKCOMPLETE | task complete |
| 32 | ENCUMBERED | encumbered |
| 33 | SELECTED | selected greeting |
| 34 | HELLO | hello |
| 35 | YES | yes |
| 36 | NO | no |
| 37 | STOP | stop |
| 38 | REST | rest |
| 39 | BORED | bored |
| 40 | GOODBYE | goodbye |
| 41 | THANKS | thank you |
| 42 | LAUGH | laugh |
| 43 | CUSS | cuss |
| 44 | CHEER | cheer |
| 45 | TALKTOME | talk to me |
| 46 | GOODIDEA | good idea |
| 47 | BADIDEA | bad idea |
| 48 | THREATEN | threaten |

Suggested name map for the tool (only menu-facing lines need names;
the rest stay numeric): hello 34, yes 35, no 36, laugh 42, cheer 44,
thanks 41, goodbye 40, bored 39, rest 38, stop 37, follow 22,
group 24, flee 7, attack 0, help 5, healme 4, hold 10, guardme 9.

Note the overlap with other census rows: FLEE (7) is a voice line,
not locomotion — it does not witness the flee row, whose flip stays
the DriveControl composition in the parent pin. TAUNT (8) and SEARCH
(27) / HIDE (28) are likewise voice lines, not the skill verbs.

## Leg B discriminator order (unchanged from parent pin, now concrete)

1. Observer baseline (`player_perception` + `player_chat` snapshot).
2. Fire `player_quickchat` hello (34), wait 10 s; then yes (35);
   then laugh (42). One id per send, single driver.
3. Witness = observer (9,7) bark or chat-ring entry naming the
   actor, or server log. Any one id witnessing confirms both the
   body form and WORD == VOICE_CHAT_* for that id; spot-check a
   second, distant id (e.g. flee 7) before trusting the full table.
4. Silence on all three = body form or id space wrong. Capture raw,
   try the single no-trailing-byte variant once, then stop and
   re-pin desk-side. Do not sweep ids 0..48 blind.

## What remains after this spec

- Implement `build_player_quickchat` + `player_quickchat` tool +
  byte-assert test (desk, closable without a seat).
- Leg B live witness (seat batch, deploy window rules apply);
  Leg C sit via `player_use` unchanged.
- Census flip only on observer witness; split-row rule from the
  parent pin stands if emotes land but sit does not.
