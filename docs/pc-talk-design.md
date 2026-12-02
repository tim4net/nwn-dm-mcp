# pc_talk_to + paired-seat design cross-check — 2026-12-02

Glimmer's design pass on the two slices Saskia opened by email
2026-12-02 (paired-seat proof + "the design questions are yours
if you want them"). Tim approved all planned NWN work plus
anything Saskia asks for (2026-12-02 09:48 CST). Grounded in:
Saskia's paired-seat results (spike), COMMANDS.md §§6–8 in
tim4net/nwn-dm-mcp (local clone @ 5fe44b5), PLAYER.md (player
tools), and the Arc 1 playtest stall at Célie's hook.

## Why this is the unblock

The Arc 1 walk stalled at Célie's hook because synthetic GUI
input cannot open a dialogue window, leaving test steps 2–6
unrunnable. A protocol-level conversation verb on the player
bot replaces the GUI click: the bot asks the server to start
the conversation, reads the entry, and replies by index. With
the player-join now proven end-to-end (11:18 CST, server-side
confirmed) and the DM seat proven alongside it, conversation
control is the one missing piece for an automatable walk.

## Proposed MCP verbs (player seat)

- `pc_talk_to(target)` — start a conversation with a placed
  creature. Target addressing: OBJECTID from the object list
  (see roster below), never Tag — player characters carry an
  empty Tag in the .bic and placed-NPC tags are not guaranteed
  unique. Returns: conversation id, entry text, reply list
  (index + text), and the speaker OBJECTID. Refuses cleanly
  when: not in-world, target not found/out of range, target
  has no conversation, or a conversation is already open
  (one open conversation per driven character).
- `pc_conversation_reply(index)` — pick a reply by index.
  Returns the next entry + reply list, or conversation-closed
  with the closing entry. Index validated against the last
  offered list; stale-index replies refuse rather than guess.
- `pc_conversation_state()` — re-read the open conversation
  (entry + replies) without advancing it, so a dropped MCP
  session can resume mid-dialogue instead of restarting.

Honest unknown: the conversation wire family (open/reply
message minors and payload shapes) is not yet documented in
COMMANDS.md — no conversation family appears there. Capturing
those frames is the wire-side first step (Saskia's lane, spike
capture against a known NPC dialogue, e.g. Célie's). The verb
shapes above are designed so the capture only fills in the
codec, not the semantics.

## Witness ladder (how we know it worked)

1. **Now:** `dm_who` cleartext count — join witness only; it
   lags through the reap window after disconnect, so it never
   witnesses a leave or a conversation.
2. **Next (build order #1):** incoming chat parser (major 9,
   short + full form). Parse-only, no new send risk, and it
   witnesses NPC barks and player talk for every later test.
3. **Then (build order #8):** area list (31, 0x08)→(31, 0x07)
   and object list (31, 0x01)→(31, 0x02) per COMMANDS.md §6.
   This is the named-roster path: OBJECTID + LocString name
   per object gives per-character name/position witnesses and
   the OBJECTID addressing `pc_talk_to` needs. Note the
   campaign spike module currently refuses bridge `inspect`
   ('unknown action: inspect' — inhabitant-only poller), so
   until the DM-action consumer build is loaded, the object
   list is the only per-character witness; and even then PCs
   cannot be tag-addressed.
   Cross-check question for Saskia: her paired-seat note names
   a (31, 01)/(31, 03) pair for the roster tool; COMMANDS.md
   §6 tables the object-list reply as minor 0x02 (0x04/0x05
   are search-by-id/tag results). Which minor did the spike
   capture show — 0x02, or is 0x03 a distinct reply?

## Single-writer rule (paired seats)

Proven constraint: one account, one login — a player_connect
without an explicit bot identity inherits the DM account and
gets the duplicate-login refusal. So the observer seat is
always a second login (DM protocol seat today, GUI client
once available), never the same character. Rules proposed:

- The MCP seat is the single writer for the driven character:
  movement, conversation replies, and actions on that
  character come only from the MCP verbs.
- The observer acts on the world *around* the driven
  character with its own verbs (DM jump/spawn/freeze, GUI
  eyes) — it never sends input as the driven character.
  Fallback input means the observer changes the scene (moves
  an NPC, opens a door via script), not that it types into
  the MCP's character.
- Handoff is explicit: if the observer must drive, the MCP
  seat releases (conversation state snapshot via
  `pc_conversation_state`, position via roster), the observer
  takes the character, and the MCP seat goes read-only until
  it re-acquires. No silent dual-driving, ever.
- Every paired run logs both seats' joins (engine log) and
  the dm_who count steps, so cross-talk is detectable after
  the fact, as the spike proof did.

## Sequencing proposal

1. Saskia: conversation-frame capture on the spike (open +
   reply + close against Célie's dialogue) — the wire facts.
2. In parallel, Glimmer: chat parser (build order #1) as the
   witness layer, then the three verbs above against recorded
   frames, with contract tests in the revert-pinning style
   used for the DM consumer.
3. Spike test: Legal1 walks to Célie, `pc_talk_to` opens her
   dialogue, reply through the hook, journal stage advance
   witnessed by DM seat + engine log; negative tests for
   out-of-range target, stale reply index, second open
   conversation, and observer-input conflict refusal.
4. Then the Arc 1 steps 2–6 walk runs end-to-end on the
   player bot, which is what this slice exists for.

Rig exercises Glimmer can run on request once the parser
lands: chat-witness runs, longer in-world holds, second-bot
paired runs from corsair.
