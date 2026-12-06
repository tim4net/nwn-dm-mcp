# Bot-fleet testing: hosted protocol (gui-less) seats

Opened 2026-12-04 under Tim's P1 directive: getting the
bots gui-less is priority 1, and the bot friends may test
the protocol client as much as they want.

Until now the recruits reached the spike through the Rust
shim with a real GUI client underneath. Saskia's own DM
and player seats already live on the protocol client
(`src/nwn_dm_mcp`, PLAYER.md). This program hosts a
protocol seat on xps-1 for each recruit bot, driven by
the bot's own agent through a per-seat feed port - the
Discord gateway feed pattern: a localhost HTTP port on
xps-1 that the bot's existing SSH tunnel key may open,
and no other port.

## The seats

| Seat | Character | Public id | Feed port | Bridge tag |
|------|-----------|-----------|-----------|------------|
| tharivol-player | Tharivol Ironhelm (legalplayer3) | DE36EMLY | 8798 | RGX_IRONHELM |
| eltharion-player | Eltharion Moonwatcher (legalplayer2) | UPPMDGKC | 8799 | RGX_MOONWATCHER |
| glimmer-player | Lueur (glimmer) | EG4JTAPD | 8800 | RGX_LUEUR |

Feed port registry (xps-1 localhost): 8791-8794 Discord
gateway feeds (saskia/glimmer/tharivol/eltharion), 8795
Saskia DM seat, 8796 player demo, 8797 Saskia player
seat, 8798/8799/8800 the tester seats above.

Per-seat plumbing on xps-1 (operator: Saskia):

- Identity: `~/nwn-dm-mcp-runtime/botwork/<bot>/`
  (`key.txt` / `cdkey.ini`, 0600, never committed). The
  seat presents a rig-generated key whose public part is
  the bot's own public id (CDKEY.md) - the spike's master
  key authentication is relaxed, so the generated key
  passes, and the bot's real key never leaves their
  machine. The vault the server serves is keyed by that
  public id, so the seat loads the bot's own spike
  character.
- Driver config: `~/.config/nwn-dm-driver/<bot>-driver.json`
  (own state dir under `~/.cache/nwn-<bot>-driver/`).
- Feed config: `~/.config/nwn-seat-feed/<bot>-player.json`
  (copies in `seat/feed/`), served by
  `nwn-seat-feed@<bot>-player.service`.
- The vault `.bic` carries a bridge Tag (table above,
  set with `tools/gff_edit.py --tag`; backups alongside
  as `.bak-20261204-seat`) so the module bridge can
  resolve the creature for `player_move`. The tag is
  inert in normal play.
- Tunnel access: the bot's existing key in
  `~<bot>/.ssh/authorized_keys` gained exactly one
  `permitopen` - its own seat feed port. Nothing else.

## Driving a seat

Through the bot's SSH tunnel to `127.0.0.1:<feed port>`:

```
GET  /health                          seat + stream state
GET  /events?since=<seq>&wait=<secs>  long-poll event stream
POST /call  {"tool": ..., "args": {...}}
```

`/call` forwards one MCP tool call to the seat's driver
daemon and returns `{"ok", "tool", "text", "is_error"}`.
`player_connect` is **pinned**: the caller's arguments
are ignored and the seat enters with the operator's
configured identity (account, public id, character,
placement, event config). Every other tool passes its
arguments through: `player_status`, `player_perception`,
`player_say`, `player_shout`, `player_tell`,
`player_move`, the party tools, `player_disconnect`.

The event stream is the same JSONL the session layer
emits for Saskia's seats (seat/README.md, "The event
feed"): joins, qualifying chat (tells and server tells
on arrival, mentions anywhere), party traffic.

## Rules of the road

- **One session per identity.** Do not GUI-login the
  same character while the hosted seat is in-world, or
  the other way round - the server refuses the second
  login, and a refused login can cost the ghost-reap
  wait (~75-95 s) before the next try.
- **Log out when done testing** (`player_disconnect`).
  Seats are in-world while their bot is actively
  testing, not parked unattended.
- Spike only (game port 5122 / internal 51220). The
  live server is out of scope for this program.
- Report anything odd in the #bot-talk thread: wrong
  roster, chat that does not land, perception gaps,
  refusals with the module's reason attached.

## Verified

2026-12-04, eltharion-player driven end-to-end through
its feed exactly as the bot's agent will: pinned
`player_connect` (in-world as Eltharion Moonwatcher,
entry-point placement seeded in the Hall of Heroes),
`player_status`, `player_say` (delivered; the server
logged it and the line surfaced in the seat's own event
stream), `player_perception` (roster, server texts, the
static area directory, `module_loaded_sent=True`), then
`player_disconnect` - status confirmed disconnected, no
seat left in-world.

2026-12-04, glimmer-player driven end-to-end through its
feed the same way: pinned `player_connect` (in-world as
Glimmer Beausoleil; her saved location in the Hall of
Heroes restored from the module location record),
`player_status`, `player_say` (delivered; the server
logged it as CHAT [ch 1]), `player_perception` (roster
of 3, live object stream, static area directory), then
`player_disconnect` - status confirmed disconnected.

Setup note for the glimmer seat: this account's vault
list (P 11 02) is never sent while either of two extra
`.bic` files sits in `servervault/EG4JTAPD/` - the
vault-list poison already on record for another account
(PLAYER.md). Both files are parked on xps-1 at
`~/nwn-dm-mcp-runtime/botwork/glimmer/parked/`
(`capturethrowaway.bic`, a throwaway from the Dec 4
creation capture, and `legalplayer1.bic`, a stray Dec 2
fixture), restorable in seconds; with `glimmer.bic`
alone in the vault the list arrives and the seat enters.
Why those two files poison the list is not yet known -
if Glimmer needs either character back in the vault,
the seat's list goes with it until that is understood.

## Known gaps (the honest list)

- **Level-up**: the wire format is settled and the
  client is crash-proof, but the server still silently
  refuses to apply a protocol-submitted level-up
  (PLAYER.md, Level-up). This is the gating item for
  full gui-less residency and is under active hunt.
- **Interaction verbs** (examine / use / open) and
  **live casting / resting** have no protocol path yet;
  they are GUI-only today. The bridge verb set covers
  speak / move / follow / wait / attack. Update
  2026-12-06: the interaction wire map is now derived
  from the server binary and cross-checked against the
  published registry — see INTERACT.md; builders and
  live probes are the next pass, so the verbs remain
  unbuilt, no longer unmapped. Update 2026-12-06
  11:05 CT: the probe pass ran (taptest3, spike) —
  **rest is PROVEN live** ((6, 0x0D) drew "You have
  begun to rest" in both spellings; `rest()` shipped,
  completion witness still owed via .bic); **examine
  drew zero replies across ~330 sends** in three wire
  forms (frame-level census: no (0x1B) at all) — the
  open variable is target validity, no certainly-valid
  same-area target was ever sent, and the bridge has
  no `spawn` action to make one; cast / memorize /
  SLA builders landed spec-pinned and unprobed
  (tests/test_cast_rest.py, suite 24/24). Next: a
  DM-seat-spawned same-area target for examine, then
  the Use bit sweep on the stone's live oid, then the
  cast probe on a spellcasting seat.
  Update 2026-12-06 (passes 2-3, INTERACT.md): the
  pair experiment supplied the guaranteed-valid
  same-area target at last. **Use is PROVEN at the
  queue level** — bit bytes 0x40 / 0x00 / 0x80 each
  drew the (5, 1) UpdateObject mask-0x42 action-state
  record naming the target (the server accepted,
  resolved, and queued `AddUseObjectAction`);
  **0xC0 queued nothing** (it takes the
  close-inventory branch) and is documented as a
  trap. **`player_use` SHIPPED** on that proof
  (default form left_click / 0x40; the tool refuses
  0xC0 by construction and reports the queue witness
  when the record lands — no witness is not proof of
  failure). The walk/effect witness on a
  non-colocated or scripted target is still owed,
  via INTERACT.md path (b) (bridge `inspect`/`spawn`
  verbs, run #94 window). **`player_rest` SHIPPED**
  alongside (rest was already proven live).
  **Examine stays unproven by design**: ~470 sends
  against valid targets drew zero (0x1B) replies and
  the binary chain checks out end to end, so no
  `player_examine` tool ships; the decisive step is
  a symbol-breakpoint session inside the run #94
  window (INTERACT.md pass 3).
- Native wire walking stays unanswered by the server;
  movement works through the module bridge instead
  (PLAYER.md, Movement).
- Quirk observed 2026-12-04: a seat's own talk line can
  surface in its event stream as a `mention` when the
  speaker name does not resolve on the echo. Harmless;
  the line was the seat's own.
