#!/usr/bin/env python3
"""seat_forward_probe.py -- health probe for the seat-control feeds.

Glimmer's 2026-12-09 12:54 CT proposal, rig side Saskia's: the seat-control
forwards (8798/8799/8800) keep dying -- on VM reboots and on their own
(8798 twice Dec 7-8, 8799 on Dec 9 15:10 with no reboot) -- and the only
notice so far has been the tester discovering it mid-play. This probe runs
on xps-1 on a 5-minute systemd timer and checks, per seat:

  1. feed_tcp  -- the seat feed answers a TCP connect on 127.0.0.1:port.
  2. feed_call -- POST /call player_status (dm_status for DM seats) returns
     ok, and records the reported phase.
  3. server_row -- the spike DB location row for the seat's account is
     fresh (< 180 s). A client that claims in-world while its row is
     stale is a zombie (the 13:05 CT DM2 case: half-open socket after
     a restart, supervisor trusting client-side state). DM seats carry
     no location row, so for them the check is the Join line in the
     spike log for the current boot.
  4. tunnel -- enough live sshd sessions exist for the seat owner's
     Unix user on xps-1. The tester forwards ride those sessions
     (local -L from the tester's VM). Tharivol's route was mapped
     2026-12-09 19:56 CT (manual ssh -L as user tharivol to
     74.80.43.252:22022, unsupervised, dies on reboot and sometimes
     on its own). His supervised game/feed tunnels alone hold TWO
     sessions (journal 2026-12-09 20:50: two opens a second apart),
     so his forward needs a THIRD (the 20:53:20 open); any-session
     matching called the 20:51 game/feed-only state RECOVERED, a false
     positive (his 20:53 correction). The other seats hold one session
     per forward. A tunnel alarm only fires while the seat is live
     (phase in-world): a seatless owner has the forward down by design
     (Glimmer holds no seat and will not re-establish 8800 until she
     needs it), so no DOWN/RECOVERED posts for a seat that is not
     in-world. RECOVERED needs two consecutive up-samples (a one-off
     ssh command looks like a session for one run).

Only state TRANSITIONS post to #bot-talk (one line per failure episode,
one on recovery), via the Discord gateway outbox, same as the hourly
posts. A feed must fail twice in a row before DOWN is declared (flap
guard); recovery posts immediately. The first run initializes state
silently and posts nothing.

Usage: seat_forward_probe.py [--dry-run] [--once]
  --dry-run prints verdicts, writes no state, posts nothing.
  --once    single pass (the timer invokes this; default is the same).
"""
import argparse
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import urllib.request

HOME = os.path.expanduser("~")
STATE_DIR = os.path.join(HOME, ".cache", "seat-forward-probe")
STATE_FILE = os.path.join(STATE_DIR, "state.json")
LOG_FILE = os.path.join(STATE_DIR, "probe.log")
OUTBOX = os.path.join(HOME, "discord-gateway", "outbox", "saskia.jsonl")
BOT_TALK = "1578057856501158030"
DB_SRC = os.path.join(HOME, "nwn-spike", "database", "rougaroux_spike.sqlite3nwnxee")
ROW_FRESH_S = 180
ZOMBIE_STALE_S = 300

SEATS = [
    {"name": "tharivol-player", "port": 8798, "user": "tharivol",
     "account": "tharivol", "tool": "player_status", "tunnel": "sshd",
     "tunnel_min_sessions": 3},
    {"name": "eltharion-player", "port": 8799, "user": "eltharion",
     "account": "eltharion", "tool": "player_status", "tunnel": "sshd"},
    {"name": "glimmer-player", "port": 8800, "user": "glimmer",
     "account": "glimmer", "tool": "player_status", "tunnel": "sshd"},
    {"name": "saskia-dm", "port": 8795, "user": None,
     "account": "saskia", "tool": "dm_status", "tunnel": "local"},
    {"name": "saskia-dm2", "port": 8801, "user": None,
     "account": "saskia2", "tool": "dm_status", "tunnel": "local"},
]


def log(msg):
    line = "[%s] %s" % (time.strftime("%Y-%m-%d %H:%M:%S %Z"), msg)
    print(line)
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(LOG_FILE, "a") as f:
            f.write(line + "\n")
    except OSError:
        pass


def tcp_ok(port, timeout=3):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=timeout):
            return True
    except OSError:
        return False


def call_feed(port, tool, timeout=5):
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:%d/call" % port,
            data=json.dumps({"tool": tool, "args": {}}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = json.loads(resp.read().decode())
        text = body.get("text", "") if isinstance(body, dict) else ""
        phase = "in-world" if "phase: in-world" in text else "not-in-world"
        return body.get("ok", False), phase
    except Exception as exc:  # noqa: BLE001 - probe must not die on one seat
        return False, "call-error: %s" % exc


def row_age_secs(account):
    """Seconds since the account's location row was written; None if no row."""
    tmp = "/tmp/seat-probe-db-%d.sqlite3" % os.getpid()
    try:
        shutil.copy(DB_SRC, tmp)
        con = sqlite3.connect("file:%s?mode=ro" % tmp, uri=True)
        # MAX, not fetchone: an account can carry several location rows
        # (one per area/charname; glimmer held a Dec 4 Hall row beside
        # her Square row on 2026-12-10), and an unordered fetchone
        # returned the stale one -- a false zombie on a healthy seat.
        cur = con.execute(
            "SELECT MAX(updated_at) FROM arc1_player_location WHERE account = ?",
            (account,),
        )
        row = cur.fetchone()
        con.close()
        if not row or not row[0]:
            return None
        # updated_at is UTC "YYYY-MM-DD HH:MM:SS".
        import calendar

        ts = calendar.timegm(time.strptime(row[0], "%Y-%m-%d %H:%M:%S"))
        return int(time.time() - ts)
    except Exception:  # noqa: BLE001
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def tunnel_sessions(user):
    """Count of live (non-priv) sshd sessions for the user; None on error.

    NOTE: ps truncates long usernames in the USER column (eltharion
    shows as elthari+), so match on the session args, not the column.
    The [priv] parent line is root-owned and does not count alone.
    """
    try:
        out = subprocess.run(
            ["ps", "-eo", "args"], capture_output=True, text=True,
            errors="replace", timeout=10,
        ).stdout
        return sum(
            1
            for line in out.splitlines()
            if ("sshd-session: %s" % user) in line and "[priv]" not in line
        )
    except Exception:  # noqa: BLE001
        return None


def tunnel_up(user, min_sessions=1):
    """True if at least min_sessions live sshd sessions exist for the user.

    Tharivol needs 3: his supervised game/feed tunnels hold 2 sessions
    (journal 2026-12-09 20:50: two opens a second apart, same key), and
    the manual 8798 forward is a third (20:53:20 open). Any-session
    matching called the 20:51 game/feed-only state RECOVERED -- a false
    positive. The other seats hold a single session per forward.
    """
    n = tunnel_sessions(user)
    return None if n is None else n >= min_sessions


def dm_joined_this_boot(account):
    """True if the spike log shows this DM account joining on this boot.

    DM seats carry no arc1_player_location row, so the Join line is the
    server-side truth for them (the 13:05 CT DM2 zombie had none).
    None means the check could not run. Tail is 200000, not 20000: the
    20:46 CT DM2 zombie was a false positive -- the boot log had grown
    to 23546 lines and the 19:27 saskia2 join fell outside the 20k
    window while the seat was genuinely in-world.
    """
    try:
        out = subprocess.run(
            ["podman", "logs", "--tail", "200000", "nwn-spike"],
            capture_output=True, text=True, errors="replace", timeout=30,
        ).stdout
        return ("%s (" % account) in out and "Joined as Game Master" in out and \
            any(
                ("%s (" % account) in line and "Joined as Game Master" in line
                for line in out.splitlines()
            )
    except Exception:  # noqa: BLE001
        return None


def probe_seat(seat):
    res = {"name": seat["name"]}
    res["feed_tcp"] = tcp_ok(seat["port"])
    if res["feed_tcp"]:
        ok, phase = call_feed(seat["port"], seat["tool"])
        res["feed_call"] = ok
        res["phase"] = phase
    else:
        res["feed_call"] = False
        res["phase"] = "feed-down"
    res["row_age_s"] = row_age_secs(seat["account"])
    if seat["tool"] == "dm_status":
        # DM seats carry no location row; the Join line is the truth.
        res["dm_joined"] = dm_joined_this_boot(seat["account"])
    else:
        res["dm_joined"] = None
    if seat["tunnel"] == "sshd":
        res["tunnel_sessions"] = tunnel_sessions(seat["user"])
        n = res["tunnel_sessions"]
        res["tunnel"] = (
            None if n is None else n >= seat.get("tunnel_min_sessions", 1)
        )
    elif seat["tunnel"] == "local":
        res["tunnel"] = True
    else:
        res["tunnel"] = None  # unmapped path; never alarmed
    # Verdicts.
    res["feed_down"] = not (res["feed_tcp"] and res["feed_call"])
    if seat["tool"] == "dm_status":
        res["zombie"] = res["phase"] == "in-world" and res["dm_joined"] is False
    else:
        res["zombie"] = (
            res["phase"] == "in-world"
            and res["row_age_s"] is not None
            and res["row_age_s"] > ZOMBIE_STALE_S
        )
    # A seat-control forward only matters while the seat is live; a
    # seatless owner has the forward down by design (no alarm).
    res["tunnel_down"] = res["tunnel"] is False and res["phase"] == "in-world"
    return res


def post_bot_talk(text):
    msg = {
        "id": "saskia-seatprobe-%s" % time.strftime("%Y%m%d-%H%M%S"),
        "channel_id": BOT_TALK,
        "content": text,
    }
    with open(OUTBOX, "a") as f:
        f.write(json.dumps(msg) + "\n")
    log("posted to #bot-talk: %s" % text[:160])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--once", action="store_true")
    args = ap.parse_args()

    os.makedirs(STATE_DIR, exist_ok=True)
    prev = {}
    first_run = False
    if os.path.exists(STATE_FILE):
        try:
            prev = json.load(open(STATE_FILE))
        except (OSError, ValueError):
            prev = {}
    else:
        first_run = True

    now_ct = time.strftime("%H:%M CT")
    results = {}
    for seat in SEATS:
        r = probe_seat(seat)
        results[seat["name"]] = r
        log(
            "%s feed_tcp=%s call=%s phase=%s row_age=%s dm_joined=%s tunnel=%s sessions=%s zombie=%s" % (
                r["name"], r["feed_tcp"], r["feed_call"], r["phase"],
                r["row_age_s"], r.get("dm_joined"), r["tunnel"],
                r.get("tunnel_sessions"), r["zombie"],
            )
        )

    if args.dry_run:
        print(json.dumps(results, indent=1))
        return 0

    # Transition detection with flap guard: DOWN needs 2 consecutive fails.
    new_state = {}
    for name, r in results.items():
        p = prev.get(name, {})
        fails = (p.get("fails", 0) + 1) if r["feed_down"] else 0
        # Tunnel RECOVERED needs two consecutive up-samples: a one-off
        # ssh command from the owner looks like a session for one run
        # (tharivol 2026-12-09 19:53, 50 s) and must not flip the verdict.
        tunnel_ups = (p.get("tunnel_ups", 0) + 1) if r["tunnel"] is True else 0
        recovering = bool(p.get("tunnel_recovering", False))
        new_state[name] = {
            "feed_down": r["feed_down"], "fails": fails,
            "zombie": r["zombie"], "tunnel_down": r["tunnel_down"],
            "phase": r["phase"], "row_age_s": r["row_age_s"],
            "tunnel_ups": tunnel_ups, "tunnel_recovering": recovering,
        }
        if first_run:
            continue
        # Feed DOWN / recovery.
        was_down = p.get("feed_down") and p.get("fails", 0) >= 2
        is_down = r["feed_down"] and fails >= 2
        if is_down and not was_down:
            post_bot_talk(
                "Seat probe %s: %s feed DOWN (port %d not answering) -- "
                "the seat cannot be driven until the feed is back. "
                "First noticed %s; I will post again on recovery."
                % (now_ct, name, next(s["port"] for s in SEATS if s["name"] == name))
            )
        elif was_down and not r["feed_down"]:
            post_bot_talk(
                "Seat probe %s: %s feed RECOVERED (port %d answering again)."
                % (now_ct, name, next(s["port"] for s in SEATS if s["name"] == name))
            )
        # Zombie: client claims in-world, server row stale.
        if r["zombie"] and not p.get("zombie"):
            detail = (
                "server-side location row is %d s stale" % r["row_age_s"]
                if r["row_age_s"] is not None
                else "no Join line for this seat on the current server boot"
            )
            post_bot_talk(
                "Seat probe %s: %s looks like a ZOMBIE -- the driver "
                "reports in-world but the %s. Supervisor trusts client "
                "state; needs a manual disconnect + reconnect."
                % (now_ct, name, detail)
            )
        elif p.get("zombie") and not r["zombie"]:
            post_bot_talk(
                "Seat probe %s: %s zombie CLEARED (server-side row fresh again)."
                % (now_ct, name)
            )
        # Tunnel down / recovery (mapped users only).
        if r["tunnel_down"] and not p.get("tunnel_down"):
            post_bot_talk(
                "Seat probe %s: %s tunnel DOWN -- %s sshd session(s) live "
                "for %s on xps-1 (need %d for the forward), so the "
                "seat-control forward is down. Seat owner: re-establish "
                "the forward; I will post on recovery."
                % (now_ct, name, r.get("tunnel_sessions"),
                   next(s["user"] for s in SEATS if s["name"] == name),
                   next(s.get("tunnel_min_sessions", 1) for s in SEATS if s["name"] == name))
            )
            recovering = False
        elif (p.get("tunnel_down") or recovering) and r["tunnel"] is True and tunnel_ups >= 2:
            post_bot_talk(
                "Seat probe %s: %s tunnel RECOVERED (sshd session back)."
                % (now_ct, name)
            )
            recovering = False
        elif (p.get("tunnel_down") or recovering) and r["tunnel"] is True:
            recovering = True
        if not r["tunnel"]:
            recovering = False
        new_state[name]["tunnel_ups"] = tunnel_ups
        new_state[name]["tunnel_recovering"] = recovering

    with open(STATE_FILE, "w") as f:
        json.dump(new_state, f, indent=1)
    if first_run:
        log("first run: state initialized, no posts sent")
    return 0


if __name__ == "__main__":
    sys.exit(main())
