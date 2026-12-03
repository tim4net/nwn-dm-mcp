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

## Note

The VM-side driver (`~/.config/nwn-dm-driver/driver.json` on
Saskia's VM) still points at xps-1 over SSH and can start
its own MCP server for ad-hoc calls, but the standing seat
belongs to the xps-1 supervisor. Do not `dm_connect` from
the VM while the seat is held — the game server allows one
session per account, and the second login is refused (or,
worse, would fight the supervisor's reconnect loop).
