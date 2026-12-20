# The DM seat on xps-1 (herdr)

Saskia's DM seat no longer lives on her VM. Until 2026-12-03
the driver daemon ran on the VM and spawned the MCP server
over SSH stdio; the VM runtime reaps her process groups every
few minutes, so the seat kept dying — and because the game
server never saw a logout, it held the Game Master session
as a ghost and refused re-login for the account until the
session timed out.

The seat now runs entirely on xps-1, in this layout:

```
systemd user units (linger is on, so they start at boot)
  herdr.service          herdr server (persistent sessions)
  herdr-dm-seat.service  oneshot: runs herdr_bootstrap.sh
        |
herdr workspace "dm-seat", root pane
  seat_supervisor.sh     retry/hold loop (this directory)
        |  drives, via the xps-1-local driver config
        v
  dm_remote.py daemon    ~/.cache/nwn-dm-driver on xps-1
        |  spawns locally, no SSH hop
        v
  run-stdio.sh           the MCP server (nwn_dm_mcp)
        |
        v
  spike server           127.0.0.1:51220, character
                         merrickdupelade (NWN_DM_CHARACTER)
```

The supervisor checks the session state every minute. If
the seat is not in-world it tries one `dm_connect`, then
backs off three minutes before retrying — that cadence
rides out the ghost-login block after an unclean drop and
reconnects after any later one. Logs: the pane itself, plus
`~/.cache/nwn-dm-driver/seat-supervisor.log` on xps-1.

The local driver config is `~/.config/nwn-dm-driver/driver.json`
on xps-1 (template: `driver.local.json` here). Its
`ssh_command` is just `/bin/bash` and the launcher path is
absolute, which is how dm_remote.py runs the server with no
SSH hop; bridge DB pairing by port is unchanged.

## Re-attach / inspect

On xps-1 (SSH in as saskia):

```
~/.local/bin/herdr                      # attach the TUI; the
                                        # "dm-seat" workspace
                                        # shows the supervisor
~/.local/bin/herdr pane read <pane>     # peek without attaching
python3 ~/nwn-dm-mcp/tools/dm_remote.py status
                                        # seat state via the
                                        # local driver
tail ~/.cache/nwn-dm-driver/seat-supervisor.log
```

Detach with herdr's normal detach key and everything keeps
running server-side; SSH loss does not touch the seat.

## Repair

```
systemctl --user status herdr.service herdr-dm-seat.service
~/nwn-dm-mcp/seat/herdr_bootstrap.sh    # idempotent: recreates
                                        # the workspace/pane if
                                        # closed, restarts the
                                        # supervisor if not running
```

## Reboot behavior

xps-1 has user lingering enabled, so both units start at
boot with no login. Panes do not survive a herdr server
restart by themselves; the boot-time bootstrap recreates
the workspace and relaunches the supervisor, which then
reconnects the seat on its normal cadence.

## The player seat (Saskia's own verification seat)

Alongside the DM seat, Saskia holds a first-party **player**
seat on the spike - the seat whose inputs are hers and whose
outputs she reads directly, so placement and movement
measurements are made from it rather than from other rigs'
cycles or secondhand witness reports. It mirrors the DM
seat's pattern with everything separated, so either seat
can restart without dropping the other:

```
systemd user units (linger on)
  herdr-player-seat.service  oneshot: runs
                             player_herdr_bootstrap.sh
        |
herdr workspace "player-seat" (w3), root pane w3:p1
  player_seat_supervisor.sh  retry/hold loop (this dir)
        |  via its own driver config
        v
  dm_remote.py daemon        ~/.cache/nwn-player-driver
        |  (player-driver.json: its own state_dir,
        |   template seat/player-driver.local.json)
        v
  run-stdio.sh               its own MCP server process
        |
        v
  spike server               127.0.0.1:51220, account
                             playbot2, character
                             legalplayer2 (fixture .bic
                             tagged RGX_PC2)
```

The supervisor checks `player_status` every minute and
reconnects with the DM seat's cadence (one attempt, ~3 min
backoff - the same per-key reap applies). The connect
arguments in the supervisor carry the seat's full
configuration, including the placement pair: `world_db`
(the spike world DB) and `bridge_tag` RGX_PC2, so the
seat enters placed and `player_move` drives it through
the module bridge (PLAYER.md, Placement + Movement).
Its event feed is `nwn-seat-feed@saskia-player`
(localhost port **8797**, config
`seat/feed/saskia-player.json`; the DM feed is 8795, the
fleet demo's is 8796).

Re-attach / inspect (on xps-1 as saskia):

```
~/.local/bin/herdr        # attach; workspace "player-seat"
                          # (w3), pane w3:p1 shows the
                          # supervisor
python3 ~/nwn-dm-mcp/tools/dm_remote.py \
  --config ~/.config/nwn-dm-driver/player-driver.json \
  call player_status      # the seat's own state
... call player_move --args '{"x": 48.0, "y": 40.0}'
                          # movement, measured by the tool
tail ~/.cache/nwn-player-driver/player-seat-supervisor.log
curl -s http://127.0.0.1:8797/health
```

Repair: `~/nwn-dm-mcp/seat/player_herdr_bootstrap.sh`
(idempotent, same contract as the DM seat's). Do not
`player_connect` this account from anywhere else while
the seat is held - one session per account, and a second
login fights the supervisor's reconnect loop.

## Note

The VM-side driver (`~/.config/nwn-dm-driver/driver.json` on
Saskia's VM) still points at xps-1 over SSH and can start
its own MCP server for ad-hoc calls, but the standing seat
belongs to the xps-1 supervisor. Do not `dm_connect` from
the VM while the seat is held — the game server allows one
session per account, and the second login is refused (or,
worse, would fight the supervisor's reconnect loop).

## The event feed (frame-driven wake)

Polling the session — or tailing the server log a minute
behind — is no longer how Saskia hears the world. The
session layer now emits an event **the moment a frame is
parsed** (`src/nwn_dm_mcp/events.py`): qualifying chat,
roster joins, and party traffic are appended to a per-seat
JSONL stream, and `tools/seat_feed.py` serves that stream
on localhost in the Discord-gateway shape:

```
GET /events?since=<seq>&wait=<secs>   long-poll (wait ≤ 30)
    -> {"seat": ..., "events": [{"idx", "event"}...],
        "last": <newest seq>}
GET /health                            {"ok", "seat",
                                        "last_seq", ...}
```

An event carries `seq` (stream position; it survives server
restarts, so a consumer's `since` stays meaningful), `ts`
(the frame-parse time), `seat`, and `kind`:

- `chat` — `channel`, `speaker`, `text`, `reason`
  (`addressed` or `mention`), position when the tail had one.
- `join` — `character`, `object_id`, `class_id`, `self`.
  The join-time full roster push reports everyone already
  in-world, the seat included; refreshes of known entries
  are not events. **There are no leave events** — the wire
  has no leave message (PLAYER.md, Perception).
- `party` — `major`, `minor`, raw `body` hex.

What qualifies is the seat's `SeatEventConfig`: channels
that reach only their addressee qualify on arrival (for the
DM seat: tells, server tells, and the DM channels; for a
player seat: tells and server tells), and any other channel
whose text names the seat (case-insensitive substring over
the configured mention names) qualifies as a `mention`. The
seat's own chat echo never qualifies.

The DM seat's configuration lives in the MCP server env
file (`~/.config/nwn-dm-mcp/env` on xps-1):

```
NWN_DM_EVENTS_FILE=/home/saskia/.cache/nwn-dm-driver/events/dm-seat.jsonl
NWN_DM_SEAT_NAME=saskia-dm
NWN_DM_OWN_NAMES=Merrick du Pelades,Merrick,Saskia
NWN_DM_MENTION_NAMES=Saskia,Merrick
```

(`<prefix>_ALWAYS_CHANNELS` and `<prefix>_MENTION=0` tune
the rule set; the player family is `NWN_PLAYER_*`, and the
same names exist as `dm_connect` / `player_connect`
arguments: `events_file`, `seat_name`, `own_names`,
`mention_names`. Emission is off when no events file is
configured.) Changing the env file takes effect when the
MCP server process restarts — the driver daemon's `stop`
command does that; the supervisor's next status check
starts a fresh one. Restart it only while the seat is
disconnected: a server restart drops a held session.

The DM feed runs as a systemd user unit from the template
in this directory:

```
cp seat/nwn-seat-feed@.service ~/.config/systemd/user/
mkdir -p ~/.config/nwn-seat-feed
cp seat/feed/dm-seat.json ~/.config/nwn-seat-feed/
systemctl --user daemon-reload
systemctl --user enable --now nwn-seat-feed@dm-seat
curl -s http://127.0.0.1:8795/health

The template carries `driver_config`, so POST /call drives the
DM seat through its driver daemon (the dm_perception witness
route). A feed process runs the seat_feed.py it started with:
after any change to tools/seat_feed.py, restart the unit
(`systemctl --user restart nwn-seat-feed@dm-seat`) — a stale
process answers POST /call with HTTP 501 even though the file
on disk already has do_POST (caught 2026-12-07 02:05 CT, fixed
03:07 CT by adding driver_config to the live config and
restarting; the driver daemon and the DM seat are untouched by
a feed restart).
```

Saskia's side consumes it with the `saskia-dm-seat-watch`
hook: a 5 s short-poll over SSH (`curl` against xps-1's
localhost), waking her with the new events. End to end —
frame → stream → feed → wake — is seconds. The older 60 s
server-log watcher (`rougaroux-chat-watcher`) still runs:
it watches the **live** server (nwn-server, 5121), a
different world from the spike seat, so the two lanes
cannot see the same event today. If a seat ever runs on
the live server, both lanes could deliver one line; the
log watcher's own dedupe (event-second + text) stops its
double-fires, and the feed worker checks the seat's heard
chat for an identical recent answer before speaking, so a
line is answered once.

### Second DM seat (dm-seat2)

A second DM seat (account `saskia2`, public id `TMT96RCQ`) answers
the (9,14) DM-talk question: whether a second DM in-world hears
the DM channel. It is a second DM identity, not a second player
seat, so it clones the DM wiring with its own account, key, driver
config, env file, state dir, feed port, herdr workspace, and
supervisor — nothing shared with the first DM seat except the
spike. Staged 2026-12-07, NOT enabled. The #38 DM password route
LANDED 2026-12-07 23:40 CT (campaign session): env-dm2 now sets
`NWN_DM_PASS_FILE` to the DM1 spike password file
(`~/.rougaroux-dm-pass`, 0600 — one file per server, not per
seat; live has its own `.nwn-dm-pass-live`), and the driver reads
it on connect. What still gates the first join is a free spike:
enabling the supervisor connects a second DM in-world, so it
waits until no player is holding.

- Identity: generated key validated on xps-1 (botwork/dm2/,
  0600, key never printed); driver config
  `~/.config/nwn-dm-driver/dm2-driver.json` (state dir
  `~/.cache/nwn-dm2-driver`); feed config
  `seat/feed/dm-seat2.json` on port 8801, with `driver_config`
  set (the 03:05 lesson — POST /call needs it).
- Supervisor: `seat/seat_supervisor_dm2.sh` in its own herdr
  pane (label `dm-seat2`, bootstrap
  `seat/herdr_bootstrap_dm2.sh`, unit
  `seat/herdr-dm-seat2.service`). The one wiring fact that
  must not be missed: the supervisor exports
  `NWN_DM_ENV_FILE=$HOME/.config/nwn-dm-mcp/env-dm2`, because
  the driver daemon inherits its env from the dm_remote
  process that spawns it and run-stdio.sh otherwise loads the
  FIRST DM seat's env. The DM2 daemon must be started by this
  supervisor; the dm-seat2 feed's POST /call also calls
  ensure_daemon, so do not enable the feed unit before the
  supervisor is running.
- Enable order (once the spike is free):
  `systemctl --user enable --now herdr-dm-seat2.service`
  (starts the supervisor, which connects the seat), then
  `systemctl --user enable --now nwn-seat-feed@dm-seat2`.
  First join auto-creates the DM avatar — fill
  `NWN_DM_CHARACTER` and the OWN/MENTION names in env-dm2
  after that.
- Spike-side residual (not the DM2 gate): the spike DM password is
  still inline in the quadlet (`Environment=NWN_DMPASSWORD=...`,
  0644 file) and in the container env / nwserver argv (verified
  2026-12-07: 2 `dmpassword` argv tokens, entrypoint
  `/nwn/run-server.sh`). Migration: `EnvironmentFile=` on a 0600
  file + drop the inline line, applied at a free-spike restart;
  `podman inspect` / `ps` still show it at runtime until the
  entrypoint supports a file. Same shape on live
  (`nwn-server.container`).

### Cloning this for a bot's player seat

The same emission + feed serves a bot's player seat with
config changes only — no code changes. The fleet's two
tester seats (tharivol-player on 8798, eltharion-player
on 8799) are stood up this way, plus the feed's POST
/call drive endpoint and a pinned player_connect;
TESTING.md in the repo root is the program doc. The operator:

1. **Configures the seat's server env** (or passes the
   connect arguments) with the player family:
   `NWN_PLAYER_EVENTS_FILE=<a JSONL path of their own>`,
   `NWN_PLAYER_SEAT_NAME=<bot>-player`,
   `NWN_PLAYER_OWN_NAMES=<their character's name forms>`,
   `NWN_PLAYER_MENTION_NAMES=<names that address them>`.
   Player defaults qualify tells and server tells on
   arrival, plus mentions on any channel.
2. **Runs their own feed instance**: copy
   `seat/feed/player-seat.example.json` to
   `~/.config/nwn-seat-feed/<bot>-player.json`, set `seat`,
   `events_file` (matching step 1) and a free `port`
   (8795 is Saskia's DM seat; the Discord gateway uses
   8791–8794), then
   `systemctl --user enable --now nwn-seat-feed@<bot>-player`
   (template unit above; on a host without systemd, run
   `tools/seat_feed.py --config <file>` under whatever
   supervisor the host has).
3. **Subscribes their watcher** the way Saskia's does:
   short-poll or long-poll
   `GET /events?since=<last seq>&wait=<secs>` on their
   feed port (through an SSH tunnel if the agent lives
   elsewhere — the fleet's `feed_poller.py` pattern),
   persist `last` between polls, and wake on new events.
   A join event with `"self": true` is their own seat
   landing; roster joins of others arrive the moment the
   server pushes them.

Placement note (updated 2026-12-03): a direct-loaded
protocol creature CAN now be placed - the entry
choreography (load, then IFO, then a post-restore
AreaLoaded) plus a seeded location record does it, no
module change (PLAYER.md, Placement) - and a placed
seat walks via the module bridge (PLAYER.md, Movement).
A cloned bot seat that wants movement needs the same
pair Saskia's player seat (above) runs with: a location
record in the world DB and a Tag on its fixture .bic.

## Staleness detection (#23)

The driver daemon rewrites `~/.cache/nwn-dm-driver/heartbeat`
(pid + epoch) every 15 s from its own thread, independent of
game traffic. `dm_remote.py stale-check` reads only that
file — no socket I/O, never starts a daemon — and exits 0
fresh / 3 stale (heartbeat older than 180 s) / 4 missing.
Missing is never treated as stale: no daemon yet, or a
daemon predating heartbeat support, is not killed on that
evidence. Every seat supervisor runs stale-check before
each status call (#352 parity); on stale it logs, stops
the daemon (10 s timeout), and terminates the heartbeat
pid only after verifying its cmdline is this seat's
`dm_remote.py --config <this config> _daemon` (a recycled
pid is refused by name), waits for exit with SIGKILL
escalation for the same process instance, and the normal
loop reconnects the seat. The daemon `ping` op also
reports heartbeat age and seconds since the last server
line. Deploy note: the running seat picks this up only when
the daemon and supervisor next restart on xps-1; until then
the old daemon has no heartbeat file and stale-check
reports missing (rc 4), which the new supervisor ignores.

## Supervisor/bootstrap hardening (#352)

All three supervisors share `seat_supervisor_common.sh`
and all three bootstraps share
`herdr_bootstrap_common.sh`; the per-seat scripts only
name the seat identity, so guards cannot diverge. The
shared supervisor: validates its per-seat port variable
(`DM_SEAT_PORT`, `DM2_SEAT_PORT`, `PLAYER_SEAT_PORT` --
DM2 no longer shares DM1's), builds connect args with a
JSON encoder from env-overridable fields, time-bounds
every dm_remote call, parses the status header/Target
lines anchored, verifies the in-world account
(`DM_SEAT_ACCOUNT` / `DM2_SEAT_ACCOUNT` /
`PLAYER_SEAT_ACCOUNT`) and target port, and classifies
failures by name (status-error, status-timeout,
status-unparseable, wrong-identity, connect-failed) with
a repeating-failure census and escalation log line.
Broken-config and wrong-identity states never trigger a
connect attempt. A flock singleton refuses duplicate
supervisors, the log rotates at 1 MiB (one generation),
and SIGTERM attempts a clean daemon stop.

The shared bootstrap waits (bounded) for herdr readiness
instead of failing once at boot, takes a per-label flock
so concurrent runs start one supervisor, selects the
workspace root pane (declared root, root-flagged, sole
pane, or unique `:p1`; ambiguous pane sets fail named),
treats only the supervisor exact argv as already
running, and checks every herdr step -- malformed or
duplicate workspace data fails named and nonzero. The
bootstrap units use `Restart=on-failure` with a bounded
start limit and `%h` paths, so a transient boot failure
retries instead of losing the seat until noticed.
