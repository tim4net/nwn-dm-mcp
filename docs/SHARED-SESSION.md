# Shared sessions: one driver, one observer

Design note plus spike proof, 2026-12-02. The idea (Tim's):
run a character through the player MCP client while a second
seat watches the same run, so an AI driver gets eyes on the
world as well as a command channel — and the watching seat
can serve as fallback input when the MCP side lacks a verb.

All proof work below ran against the test server (UDP 5122)
only. No GUI or Steam client was launched for any of it.

## The architecture

**One character = one login.** A character exists in-world
only as the game object of one authenticated session. The
server refuses a second login for an account whose session
is still live (fixed 8-byte refusal at the BNCS stage), and
there is no spectator mode in the protocol surface reversed
so far. The observer is therefore necessarily a **second
login with a different character**:

- a **DM login** (the god-view seat: presence polling, the
  bridge verbs, and the wire DM verbs of COMMANDS.md §8 as
  they land), or
- a **second player character** standing in the world near
  the driven one (in-fiction eyes, no elevated powers).

**Single-writer rule.** Exactly one driver per character at
a time. The session that logged the character in owns its
outbound stream; nothing else may inject input into that
character concurrently. The server offers no locking or
arbitration primitive, and two writers would interleave
movement and action commands unpredictably.

**What "fallback input" can and cannot mean.** The observer
seat can never type into the driven character. Fallback
works on the world *around* the character, from the
observer's own session:

- the DM seat acts with its own verbs — bridge `dm_jump` /
  `dm_freeze` today, the wire verb packs of COMMANDS.md §8
  as they are built (teleport the character, spawn what a
  missing verb would have created, freeze the scene);
- a player observer acts with its own character (open the
  door, pull the lever, stand where the driven character
  cannot reach).

A true same-character handover — observer takes the driven
character's controls mid-run — would need either a
disconnect/reconnect of that character's login (the server
reaps a vanished session only after ~75–95 s, so the swap
has a dead minute in the middle) or a future multiplexer
inside the MCP server process, where one process owns the
wire and arbitrates two input sources against the
single-writer rule. Neither is built; the observer-acts
model above covers the stated need (a verb the MCP lacks)
without either.

**The GUI leg.** Once a GUI client exists on the driver
host, it becomes the observer seat: it logs in its own
character (or the DM avatar), renders the run for visual
confirmation, and its input is fallback input under the
same rule — it drives *its* character, never the MCP's.
That leg is currently blocked on an installer file reaching
the driver host; the protocol seats below are proven
without it.

## Spike proof (2026-12-02, test server, both seats live)

Seats: the DM session (`dm_connect`, DM avatar in-world)
and the player bot (`player_connect`, the ELC-legal fixture
character, generated bot account and key). Witnesses were
chosen to avoid chat, whose server-side delivery is still
unverified (AUTH.md §7): the cleartext poll count exposed
by `dm_who`, both sessions' own state, and the server's
engine log.

*Addendum (2026-12-02, later):* the incoming chat parser
shipped (`dm_chat` / `player_chat`) and the chat witness
was then run head-on across DM+player, player+player and
DM+DM seat pairs. Result: no client chat is delivered to
protocol sessions on the spike module in any direction
(no major-9 frames on the receiving wires at all), so
chat remains unusable as a shared-session witness - the
poll/roster/log witnesses above are still the proof
surface. Detail: PLAYER.md, Chat.

1. **Baseline.** No seats connected: poll count byte 1.
2. **DM in.** `dm_connect` lands the DM avatar in-world;
   count byte 2.
3. **Identity collision (a break, now understood).** A
   `player_connect` issued without an explicit bot identity
   inherits the DM account from the server environment and
   was refused at the BNCS stage — the duplicate-login
   refusal, exactly as the one-login rule predicts. The
   live DM session was not disturbed by the refused
   attempt. Operators must pass the bot's own account,
   public id, and key file explicitly; the player tool
   arguably should not inherit the DM account default.
4. **Player in, alongside.** With its own identity the
   player bot entered the world while the DM session was
   live. Count byte 3. The engine log records the two joins
   24 s apart (DM as Game Master, bot as Player), both
   sessions live at once.
5. **Coexistence.** Both seats then held in-world together
   for over 90 s with independent frame traffic in both
   directions. Chat send-paths fired on both seats without
   error (delivery not used as evidence). No cross-talk, no
   session degradation on either side.
6. **Independent teardown.** Disconnecting the player left
   the DM session in-world and untouched. (The poll count
   byte lags after a disconnect — it still read 3 during
   the reap window — so it is a join witness, not a leave
   witness.)
7. **The inspect witness is not currently available.** Four
   bridge `inspect` rows queued during the run (the module
   entry area, and the player character's resref) were all
   refused by the running module's bridge poller with
   `unknown action: inspect`: the test module currently
   loaded carries the inhabitant-only poller, and the
   DM-action consumer (design: `docs/dm-action-consumer-
   design.md`, spike matrix 19/19) lives in a different
   module build. Two consequences when that build is the
   loaded one: area inspect gives a creature-count witness
   per area, but a player character still cannot be
   addressed by `dm_inspect` — PCs carry an empty tag in
   their .bic, and the consumer resolves targets by tag.
   Position-grade witness of a specific PC awaits the
   protocol-native roster: the (31, 01) request /
   (31, 03) reply pair the server already implements
   (INWORLD.md) — no sender or parser is built yet, and it
   is the natural next tool (`dm_roster`).

Minor wart observed: after `player_disconnect`,
`player_status` reports state `disconnected` with a stale
phase label (`entry-requested`, left over from the connect
choreography). Cosmetic; the state field is authoritative.

## What this proves, and what it does not

Proven: two MCP seats — one DM, one player — can be
in-world on the same server at the same time, each driving
its own character, with the DM seat able to witness the
player's presence through the poll count and corroborated
by the engine log. Nothing about the second seat degrades
the first.

Not proven / not built: per-character witness (name,
position) from the observer seat — needs `dm_roster`
(31, 01)/(31, 03) or the consumer module build loaded;
observer-actuated fallback on the driven run (the bridge
verbs exist, the consumer build must be the loaded one);
the GUI observer seat (blocked on the installer file);
same-character handover (designed above, deliberately not
attempted).

## Addendum (2026-12-02, later): `dm_roster` built

The roster tool named above now exists, and it settles the
witness question — half of it. Three wire probes plus a
driver-level acceptance run, all on the test server:

**The message.** (31, 03) describes ONE in-world character:
u32 game object id (PC ids are assigned downward from
0x7fffffff), CExoString first name, CExoString last name,
an opaque u16 (0xffff in every sample), the portrait as a
fixed 16-byte CResRef field, and a 4-byte tail
`01 <class id> 01 d1` whose second byte is the character's
first class (ground-truthed against both repo fixture
.bics). **There is no area or position field** — the
position-grade witness this document hoped for does not
exist in this message. The roster witnesses *presence with
a name*, which is exactly what the bridge inspect could
not do for a PC.

**The exchange.** The request is the bare 3-byte (31, 01)
— a length-fielded form and a body built to the client
decompile's object-list schema (COMMANDS.md §1) were both
silently dropped; the server handler is the PlayModule
Start of INWORLD.md, not the object-list request. The full
roster travels as **join pushes**: a joining session is
sent the existing characters plus its own, and existing
sessions are sent the new arrival. A (31, 01) pull is
answered with a **single** entry — in every probe, from
both seats, the most recently joined character's (the
requester's own when it joined last). So `dm_roster`
accumulates the pushes on the DM session and uses the
pull as a freshness probe for the newest arrival; it is
not a re-list.

**Acceptance (driver level).** DM in-world alone:
`dm_roster` reported the DM avatar and a playtest
character already in-world on the spike (Juno Boram —
not placed there by this test; the campaign's Deck
session), each with name, class, portrait and object id.
Bot in as Legal1: the roster reported her by name within
one pull, while `dm_who` read count byte 3. Two
consecutive pulls both refreshed only Legal1.

**Ghosts are real.** There is no leave message. A departed
character's entry lingers through the server's reap window
(~75–95 s): pulls kept returning the bot's entry after it
disconnected, and the playtest character above stayed
listed while the poll count showed her session gone. The
tool prints entry ages and points at the `dm_who` count as
the cross-check.

Net effect on the lists above: per-character **name**
witness from the observer seat is proven and shipped;
**position** witness is not a matter of building the
parser — the data is not on this wire, and it still rides
on the consumer module build (area creature counts) or the
object-replication channel (COMMANDS.md §8).
