#!/usr/bin/env python3
"""Drive a remote nwn-dm-mcp server over SSH stdio.

The MCP server runs on the game-server host (started per
session by this driver through an SSH wrapper); this script
holds that SSH stdio session open in a small daemon and lets
short-lived CLI invocations send JSON-RPC requests to it, so a
DM session (dm_connect ... dm_disconnect) can span many calls.
The player tools (player_connect ... player_disconnect) pass
through the same way; the bridge-DB auto-pairing below applies
to dm_connect only.

Nothing site-specific lives in this file. All deployment
values come from a JSON config (first hit wins):

    --config PATH
    $NWN_DM_DRIVER_CONFIG
    ~/.config/nwn-dm-driver/driver.json

Config shape:

    {
      "ssh_command": ["/path/to/ssh-wrapper", "user@host"],
      "remote_launcher": "~/nwn-dm-mcp/run-stdio.sh",
      "state_dir": "~/.cache/nwn-dm-driver",
      "default_port": 5122,
      "bridge_db_by_port": {"5122": "/abs/spike.sqlite3",
                            "5121": "/abs/live.sqlite3"}
    }

`ssh_command` is the base command that opens a shell session
on the host; `remote_launcher` is appended as the remote
command. `bridge_db_by_port` maps a game-server port to the
world database the bridge tools should use with it: when
dm_connect is called without an explicit bridge_db, the
driver injects the entry matching the target port, so bridge
rows always land in the database of the server actually
connected to.

Usage:

    dm_remote.py call dm_status
    dm_remote.py call dm_connect --args '{"port": 5122}'
    dm_remote.py call dm_disconnect
    dm_remote.py rpc '{"jsonrpc":"2.0","id":9,"method":"ping"}'
    dm_remote.py status        # daemon + session state
    dm_remote.py stale-check   # heartbeat age, no socket I/O
    dm_remote.py stop          # end session, stop the daemon

Exit status is non-zero when the tool result is an error or
the transport fails.
"""
import argparse
import fcntl
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time

DEFAULT_CONFIG = "~/.config/nwn-dm-driver/driver.json"
REQUEST_TIMEOUT = 180.0
# Staleness detection (#23): the daemon rewrites a heartbeat
# file (pid + epoch) on this cadence from its own thread, so
# a wedged daemon is distinguishable from a live-but-idle one
# without any socket I/O that could itself hang. A heartbeat
# older than the default max age (12 missed beats) is stale.
HEARTBEAT_EVERY = 15.0
DEFAULT_MAX_HEARTBEAT_AGE = 180.0
# The daemon socket is newline-framed JSON both ways. The
# read loops buffered until a newline with no cap and (on
# the daemon side) no timeout: a client streaming bytes
# without a newline grew the daemon buffer without bound
# and parked its thread, and a reply doing the same grew
# the caller. A request is one tool call, already capped
# at 1 MiB on the HTTP and seat_feed surfaces; a reply is
# tool text, given generous headroom. Over-cap refuses
# instead of buffering (the #177/#178 cap, socket layer).
MAX_REQUEST_LINE_BYTES = 1024 * 1024
MAX_REPLY_LINE_BYTES = 16 * 1024 * 1024
CLIENT_READ_TIMEOUT = 30.0
# Residual hardening (#297): absolute read deadlines
# (a per-recv timeout let a trickling peer hold a
# thread/caller effectively forever), bounded daemon
# client threads, a short grace after a malformed
# server reply before its caller fails fast with the
# cause instead of the full REQUEST_TIMEOUT, and a
# small clock-skew allowance for heartbeat epochs.
MAX_CLIENT_THREADS = 32
MALFORMED_REPLY_GRACE = 5.0
HEARTBEAT_MAX_SKEW = 60.0
MAX_HEARTBEAT_BYTES = 128


def _no_dup_object(pairs):
    # Duplicate JSON keys: plain json.loads keeps the
    # LAST value silently, so {"op": "ping", "op":
    # "stop"} stopped the daemon while anything
    # reading the first value saw a ping, a reply
    # with two "id" values landed in the second
    # slot, and a duplicated "driver_error" could
    # hide behind a benign first spelling (an
    # escaped key decodes to the same string, so a
    # text scan cannot catch it). Refuse as a parse
    # error - the reader skip, the _client
    # driver_error, and the send_op malformed-reply
    # DriverError malformed JSON already gets
    # (#107). Same key in sibling objects is legal.
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(
                f"duplicate JSON key: {key!r}")
        obj[key] = value
    return obj


def _finite_json_float(text):
    # Non-finite JSON numbers: Python json.loads
    # accepts the non-standard constants NaN /
    # Infinity / -Infinity, and an overflowing
    # exponent (1e999) silently becomes inf. Neither
    # is legal JSON, and both poison downstream:
    # a NaN request id echoes back through
    # json.dumps as bare NaN, which a strict MCP
    # client cannot parse - the tool already ran
    # but its reply reads as lost, inviting a retry
    # of a destructive verb; in dm_remote a NaN
    # reply id never matches its response slot
    # (nan != nan), so the caller times out on a
    # call that executed; a NaN event field or
    # daemon reply re-dumps as invalid JSON for
    # every strict reader. Refuse at parse, as a
    # ValueError, landing in the parse-error shape
    # each site already produces (#107). The mirror
    # case underflows: 1e-999 silently becomes 0.0,
    # so a nonzero value reads back as exact zero
    # (a zero id, a zero argument) with no signal.
    # Refuse a nonzero mantissa that rounds to
    # zero; true zeros (0.0, -0.0, 0e-999) and
    # tiny-but-representable values (5e-324,
    # 1e-320) parse as before, as do finite floats
    # however large (1e308); per-verb validators
    # still bound them.
    out = float(text)
    if out != out or out in (float("inf"),
                             float("-inf")):
        raise ValueError(
            f"non-finite JSON number: {text!r}")
    if out == 0.0:
        mantissa = text.lower().split("e", 1)[0]
        if any(c in "123456789" for c in mantissa):
            raise ValueError(
                f"JSON number underflows to zero: "
                f"{text!r}")
    return out


def _refuse_json_constant(name):
    raise ValueError(
        f"non-finite JSON constant: {name!r}")


def _valid_rpc_id(msg_id):
    # JSON-RPC id types: string, finite number, or
    # null. An unhashable id ([], {}) crashed
    # dm_remote Daemon._reader at responses.get(mid)
    # into its outer except - daemon dead, and
    # exiting while serving - and a bool id hashed
    # equal to response slot 1 (initialize), landing
    # in the wrong slot. On the server any id type
    # echoed back while tools/call executed under
    # an id no strict client can correlate. Bool is
    # not a JSON number; non-finite floats are
    # already refused at parse, refused here too
    # for direct callers. A lone-surrogate string
    # id (an unpaired JSON escape) echoed back as
    # a surrogate escape no strict UTF-8 reader can
    # decode, and crashed .encode() on the HTTP
    # transport; a surrogate PAIR decodes to one
    # codepoint above the range and stays legal.
    if msg_id is None:
        return True
    if isinstance(msg_id, str):
        return not any(0xD800 <= ord(c) <= 0xDFFF
                       for c in msg_id)
    return isinstance(msg_id, (int, float)) \
        and not isinstance(msg_id, bool) \
        and msg_id == msg_id \
        and msg_id not in (float("inf"),
                           float("-inf"))


def _rpc_slot_key(msg_id):
    # Response slots keyed by the raw id aliased
    # across JSON types Python equates: a reply
    # with id 1.0 hashed equal to int slot 1 (the
    # initialize request), and -0.0 to 0 / 0.0, so
    # one caller could collect another reply.
    # Tag the slot by JSON type instead, keeping
    # every legal peer id (1 and 1.0 in flight at
    # once included); repr keeps -0.0 distinct
    # from 0.0. Callers validate the id first.
    if isinstance(msg_id, bool):
        return ("bool", msg_id)
    if isinstance(msg_id, float):
        return ("float", repr(msg_id))
    if isinstance(msg_id, str):
        return ("str", msg_id)
    if msg_id is None:
        return ("null", None)
    return ("int", msg_id)


class DriverError(Exception):
    pass


def _read_line_capped(sock, cap, timeout=None):
    """One newline-terminated line, at most cap bytes.

    timeout is an absolute deadline for the whole line,
    not a per-recv timeout: a peer trickling one byte
    just inside each recv window otherwise holds the
    reader up to the byte cap (#297)."""
    deadline = None if timeout is None \
        else time.monotonic() + timeout
    data = b""
    while not data.endswith(b"\n"):
        if deadline is not None:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise DriverError(
                    "socket line read deadline exceeded")
            sock.settimeout(remaining)
        chunk = sock.recv(65536)
        if not chunk:
            break
        data += chunk
        if len(data) > cap:
            raise DriverError(
                f"socket line exceeds {cap} bytes")
    return data


def _read_server_line(stream, cap, drain_cap=None):
    """One newline-terminated line from the server
    process stdout, at most cap content bytes, or
    None at EOF. The daemon reader iterated
    proc.stdout unbounded, so a server (or SSH
    wrapper) streaming bytes without a newline grew
    the daemon buffer without limit and parked the
    reader behind a line that never ends - every
    reply queued after it unread, the caller timing
    out on a call that executed. That was the one
    line read the socket caps above (#180) and the
    server stdio cap (#181) did not cover. An
    over-cap line is drained toward its newline in
    bounded chunks and refused with ValueError, so
    the stream stays in sync for the next reply
    instead of buffering without bound (server.py
    _read_stdio_line, same shape) (#107).

    The drain itself is bounded too (Glimmer wart on
    #194): at most drain_cap further bytes (default
    cap) are consumed looking for the newline. The
    unbounded drain bounded memory but not work - a
    peer streaming without a newline parked the
    reader inside one call forever, routing nothing.
    Past the drain bound the line is abandoned
    mid-stream and refused; the reader re-enters and
    the remainder is re-read as further over-cap or
    malformed lines until the newline segment, after
    which the next reply resyncs and lands. A peer
    that stalls mid-line still blocks in readline,
    the same as a legal partial line; the bound caps
    the work once bytes are flowing."""
    if drain_cap is None:
        drain_cap = cap
    line = stream.readline(cap + 2)
    if not line:
        return None
    content = line[:-1] if line.endswith(b"\n") else line
    if content.endswith(b"\r"):
        content = content[:-1]
    if len(content) <= cap:
        return line
    if not line.endswith(b"\n"):
        drained = 0
        while drained <= drain_cap:
            chunk = stream.readline(
                min(65536, drain_cap - drained + 1))
            if not chunk:
                break
            drained += len(chunk)
            if chunk.endswith(b"\n"):
                break
    raise ValueError(f"server line exceeds {cap} bytes")


def load_config(path):
    path = os.path.expanduser(path)
    try:
        with open(path) as f:
            cfg = json.load(
                f,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
    except OSError as e:
        raise DriverError(f"cannot read driver config {path}: {e}")
    except (ValueError, RecursionError) as e:
        raise DriverError(f"driver config {path} is not JSON: {e}")
    # Shape: a non-object config crashed cfg.get bare
    # (AttributeError traceback out of main, which only
    # catches DriverError/ValueError), a string
    # ssh_command was split by list() in start_server
    # into single-character argv, non-string argv /
    # launcher / state_dir crashed Popen/expanduser
    # bare, and a non-object bridge_db_by_port crashed
    # call_tool .get -- all after ensure_daemon had
    # already spawned. Refuse the shape here, as
    # DriverError, before anything starts. Duplicate
    # keys and NaN/Infinity refuse at parse above,
    # same strictness as every other JSON surface.
    if not isinstance(cfg, dict):
        raise DriverError(
            f"driver config {path} must be a JSON object")
    # Unknown keys silently did nothing (#297): a typo
    # in bridge_db_by_port / default_port / state_dir
    # loaded clean and paired bridge rows with no (or
    # the wrong) database, fell back to the default
    # port, or spawned a second daemon. Refuse, naming
    # the offender.
    unknown = sorted(set(cfg) - {
        "ssh_command", "remote_launcher", "state_dir",
        "default_port", "bridge_db_by_port"})
    if unknown:
        raise DriverError(
            f"driver config {path} unknown key(s): "
            + ", ".join(unknown))
    ssh_command = cfg.get("ssh_command")
    if not isinstance(ssh_command, list) or not ssh_command \
            or not all(isinstance(a, str) and a
                       for a in ssh_command):
        raise DriverError(
            f"driver config {path} ssh_command must be a "
            "non-empty list of strings")
    if not isinstance(cfg.get("remote_launcher"), str) \
            or not cfg["remote_launcher"]:
        raise DriverError(
            f"driver config {path} must set ssh_command and "
            "remote_launcher")
    state_dir = cfg.setdefault(
        "state_dir", "~/.cache/nwn-dm-driver")
    if not isinstance(state_dir, str) or not state_dir:
        raise DriverError(
            f"driver config {path} state_dir must be a "
            "non-empty string")
    cfg["state_dir"] = os.path.expanduser(state_dir)
    port = cfg.get("default_port")
    if port is not None and (isinstance(port, bool)
                             or not isinstance(port, int)
                             or not 1 <= port <= 65535):
        raise DriverError(
            f"driver config {path} default_port must be "
            "an integer 1-65535")
    bridge = cfg.get("bridge_db_by_port")
    # Keys must be canonical port strings (#297):
    # "05122" / "5122.0" / "spike" never matched a call
    # port and never warned, silently dropping pairing.
    # Length first (#624): a key with thousands of digits
    # crashed int() with a bare ValueError (the digit
    # conversion limit) instead of this DriverError;
    # canonical ports are at most 5 digits.
    if bridge is not None and (
            not isinstance(bridge, dict)
            or not all(isinstance(k, str)
                       and len(k) <= 5
                       and k.isdigit()
                       and str(int(k)) == k
                       and 1 <= int(k) <= 65535
                       and isinstance(v, str) and v
                       for k, v in bridge.items())):
        raise DriverError(
            f"driver config {path} bridge_db_by_port "
            "must map canonical port strings (1-65535) "
            "to path strings")
    cfg["_path"] = path
    return cfg


def sock_path(cfg):
    return os.path.join(cfg["state_dir"], "driver.sock")


def heartbeat_path(cfg):
    return os.path.join(cfg["state_dir"], "heartbeat")


def read_heartbeat(state_dir):
    """Parse the daemon heartbeat file; None if absent/bad.

    Missing is NOT stale: a daemon started before heartbeat
    support (or no daemon at all) has no file, and callers
    must not kill on that evidence alone.
    """
    try:
        with open(os.path.join(state_dir, "heartbeat")) as f:
            # Bounded read, exact two-field parse (#297):
            # the whole file was read unbounded and extra
            # fields ignored.
            raw = f.read(MAX_HEARTBEAT_BYTES + 1)
        if len(raw) > MAX_HEARTBEAT_BYTES:
            return None
        parts = raw.split()
        if len(parts) != 2:
            return None
    except OSError:
        return None
    try:
        pid, epoch = int(parts[0]), float(parts[1])
    except (IndexError, ValueError):
        return None
    # A nan/inf epoch (corrupt or hand-written file)
    # classified fresh forever -- every age comparison
    # against nan is False -- so stale-check never
    # fired on the wedged daemon it exists to catch.
    # Same for a non-positive pid: not a daemon.
    if pid <= 0 or not math.isfinite(epoch):
        return None
    # Cross-check the ready file when one exists: a
    # heartbeat naming another pid is not this daemon.
    try:
        with open(os.path.join(state_dir, "ready")) as f:
            ready_pid = int(f.read(MAX_HEARTBEAT_BYTES).strip())
    except (OSError, ValueError):
        ready_pid = None
    if ready_pid is not None and ready_pid != pid:
        return None
    return {"pid": pid, "epoch": epoch}


def classify_staleness(heartbeat, now,
                       max_age=DEFAULT_MAX_HEARTBEAT_AGE):
    """Return (verdict, age_s): fresh, stale, or missing."""
    # --max-age nan/inf read every daemon fresh and a
    # negative one read every daemon stale; refuse the
    # bound instead of silently disabling the check.
    if isinstance(max_age, bool) \
            or not isinstance(max_age, (int, float)) \
            or not math.isfinite(max_age) or max_age < 0:
        raise DriverError(
            f"max heartbeat age must be finite and >= 0, "
            f"got {max_age!r}")
    if heartbeat is None:
        return "missing", None
    age = now - heartbeat["epoch"]
    # A far-future epoch (clock step, hand-written
    # file) read as negative age = fresh, masking a
    # wedged daemon for the full skew (#297). Beyond a
    # small skew allowance it is not fresh evidence.
    if age < -HEARTBEAT_MAX_SKEW:
        return "stale", age
    return ("stale" if age > max_age else "fresh"), age


# ---------------------------------------------------------------- daemon

class Daemon:
    """Owns the SSH subprocess and the MCP stdio session."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.proc = None
        self.responses = {}  # _rpc_slot_key(id) -> (event, buf)
        self.lock = threading.Lock()  # responses dict
        self.wlock = threading.Lock()  # serialize stdin writes
        self.next_id = 1000
        self.dead = None             # reason string once server dies
        self.serving = False
        self.started = time.time()
        self.last_rx = None          # last valid reply from server
        self._client_sem = threading.BoundedSemaphore(
            MAX_CLIENT_THREADS)
        self._malformed_at = None    # monotonic, last bad reply
        self._log = None

    # -- server process -------------------------------------------------

    def start_server(self):
        cmd = list(self.cfg["ssh_command"]) + [self.cfg["remote_launcher"]]
        try:
            log = open(os.path.join(
                self.cfg["state_dir"], "server.log"),
                "ab", buffering=0)
        except OSError as e:
            raise DriverError(
                f"cannot open server log in state dir "
                f"{self.cfg['state_dir']}: {e}")
        self._log = log
        try:
            self.proc = subprocess.Popen(
                cmd, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=log)
        except Exception:
            log.close()
            self._log = None
            raise
        threading.Thread(target=self._reader, daemon=True).start()
        try:
            resp = self.request({
                "jsonrpc": "2.0", "id": 1,
                "method": "initialize",
                "params": {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "dm-remote-driver",
                                   "version": "1"},
                }})
            if not resp or "result" not in resp:
                raise DriverError(
                    f"initialize failed: {resp}")
            self.request({"jsonrpc": "2.0",
                          "method":
                              "notifications/initialized"},
                         wait=False)
        except Exception:
            # Initialize failure/timeout orphaned the
            # child holding the seat session (#297):
            # reap it (terminate -> kill) and close the
            # log before propagating.
            self.stop_server()
            raise

    def _reader(self):
        try:
            while True:
                try:
                    raw = _read_server_line(
                        self.proc.stdout,
                        MAX_REPLY_LINE_BYTES)
                except ValueError:
                    # Over-cap line: drained (bounded)
                    # and refused like a malformed one,
                    # never buffered whole and never
                    # fatal to the reader - the next
                    # reply still lands in its slot.
                    # No last_rx stamp: garbage is not
                    # a reply, and stamping it made a
                    # spewing or wedged peer read as
                    # freshly heard from (Glimmer wart
                    # on #194).
                    self._malformed_at = time.monotonic()
                    continue
                if raw is None:
                    break
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(
                        line,
                        object_pairs_hook=_no_dup_object,
                        parse_float=_finite_json_float,
                        parse_constant=_refuse_json_constant)
                except (ValueError, RecursionError):
                    # A deeply nested line raises
                    # RecursionError, not ValueError: it
                    # fell into the outer except, which
                    # marks the server dead and exits the
                    # serving daemon - one stray line
                    # killed the seat driver, the same
                    # fate the non-object refusal below
                    # already prevents.
                    self._malformed_at = time.monotonic()
                    continue
                if not isinstance(msg, dict):
                    # A valid-JSON non-object line crashed
                    # msg.get into the outer except, which
                    # marks the server dead and exits the
                    # serving daemon - one stray line
                    # killed the seat driver.
                    self._malformed_at = time.monotonic()
                    continue
                if "id" not in msg or "method" in msg:
                    # A server notification (no id key)
                    # or server-initiated request
                    # (method + id) is not a response.
                    # msg.get("id") conflated a
                    # notification with an id:null
                    # reply: it landed in the null slot,
                    # the caller collected it as its
                    # response, and the real reply was
                    # dropped as a duplicate. Valid
                    # protocol traffic, so it stamps
                    # last_rx; it just routes nowhere.
                    self.last_rx = time.time()
                    continue
                mid = msg.get("id")
                if not _valid_rpc_id(mid):
                    # Unhashable/bool reply id: skip
                    # the line like a malformed one
                    # instead of crashing responses.get
                    # into the outer except (daemon
                    # dead + exit while serving), or
                    # landing bool True in slot 1.
                    self._malformed_at = time.monotonic()
                    continue
                # Only a parsed protocol reply stamps
                # last_rx; over-cap, malformed, and
                # non-object garbage above does not, so
                # server_last_rx_age_s measures time
                # since the server last actually
                # answered, not since it last spewed.
                self.last_rx = time.time()
                with self.lock:
                    slot = self.responses.get(
                        _rpc_slot_key(mid))
                if slot is not None:
                    # First reply wins; duplicates for
                    # the same id are dropped, not
                    # buffered. Appending every copy
                    # let a spewing peer grow one slot
                    # without bound (each line up to
                    # the 16 MiB reply cap) in the
                    # window before the caller popped
                    # it, and forever in a slot leaked
                    # by a timed-out request.
                    if not slot[1]:
                        slot[1].append(msg)
                    slot[0].set()
        except Exception:
            pass
        # dead is set under the responses lock so a
        # request registering concurrently either lands
        # in this snapshot or sees dead on its re-check
        # (#297 dead-check race).
        with self.lock:
            self.dead = "server process ended"
            slots = list(self.responses.values())
        for event, _buf in slots:
            event.set()
        if self.serving:
            # The session is gone; exit so the next CLI call
            # starts a fresh daemon instead of finding a husk.
            time.sleep(1)
            os._exit(0)

    def request(self, msg, wait=True):
        if not isinstance(msg, dict):
            raise DriverError(
                "rpc message must be a JSON object")
        if self.dead:
            raise DriverError(self.dead)
        if "id" in msg and not _valid_rpc_id(msg["id"]):
            raise DriverError(
                "rpc id must be a string, number, "
                "or null")
        data = (json.dumps(msg) + "\n").encode()
        if not wait:
            with self.wlock:
                self.proc.stdin.write(data)
                self.proc.stdin.flush()
            return None
        mid = msg.get("id")
        key = _rpc_slot_key(mid)
        event = threading.Event()
        buf = []
        with self.lock:
            if key in self.responses:
                # Reusing an in-flight id overwrote
                # the first caller response slot,
                # stranding it until timeout even
                # though its reply arrived. The
                # type-tagged key keeps 1 and 1.0
                # distinct in flight, as on the wire.
                raise DriverError(
                    f"rpc id {mid!r} already in flight")
            self.responses[key] = (event, buf)
            # Re-check dead under the lock (#297): the
            # reader may have died between the early
            # check and registration, snapshotting
            # responses without this slot; without the
            # re-check the caller waited the full
            # timeout on a pipe nobody reads.
            if self.dead:
                del self.responses[key]
                raise DriverError(self.dead)
        registered_at = time.monotonic()
        try:
            try:
                with self.wlock:
                    self.proc.stdin.write(data)
                    self.proc.stdin.flush()
            except (BrokenPipeError, OSError):
                raise DriverError("server stdin closed")
            deadline = time.monotonic() + REQUEST_TIMEOUT
            while not event.wait(min(
                    0.25,
                    max(0.0, deadline - time.monotonic()))):
                # A malformed/over-cap reply line was
                # skipped by the reader and its caller
                # never woken (#297): after a short
                # grace for a resync reply to land, fail
                # fast with the real cause instead of
                # 180 s of "no response" inviting a retry
                # of a verb that executed.
                bad = self._malformed_at
                if bad is not None \
                        and bad >= registered_at \
                        and time.monotonic() - bad \
                        >= MALFORMED_REPLY_GRACE:
                    raise DriverError(
                        "malformed reply from server "
                        f"to {msg.get('method')}")
                if time.monotonic() >= deadline:
                    raise DriverError(
                        f"no response to "
                        f"{msg.get('method')} within "
                        f"{REQUEST_TIMEOUT:.0f} s")
        finally:
            # Every exit path releases the slot. The
            # timeout and write-failure raises used to
            # skip the pop, leaking one responses entry
            # per failed call for the life of this
            # long-lived daemon (call_tool ids are
            # monotonic, so nothing ever reclaimed
            # them) and leaving a dead buffer for late
            # or duplicate replies to accumulate in.
            # Identity check: only remove our own slot.
            with self.lock:
                if self.responses.get(key) is not None and \
                        self.responses[key][0] is event:
                    del self.responses[key]
        if not buf:
            raise DriverError(self.dead or "server closed the session")
        return buf[0]

    def call_tool(self, name, args):
        # dict(args or {}) coerced falsy non-dict args
        # ([], False, 0, "") to {} and EXECUTED the
        # tool with no args, and dict() turned a
        # list of pairs into an arguments object -
        # both before server.py could refuse the
        # shape (the PR #172 envelope trap, one layer
        # out). Only omission/None is the empty form.
        if args is None:
            args = {}
        if not isinstance(name, str) or \
                not isinstance(args, dict):
            raise DriverError(
                "call needs a string tool name and an "
                "args object")
        args = dict(args)
        if name == "dm_connect":
            # Explicit null bridge_db suppressed pairing
            # and passed null through (#297); null is
            # absent. The effective port is validated
            # before injection: 5122.0 stringified to a
            # non-matching key, port 0 was falsy and
            # injected the DEFAULT port database while
            # the server saw port 0, and true injected
            # nothing -- all silently, before the server
            # could refuse. Canonical numeric strings
            # stay legal, matching the server.
            if args.get("bridge_db") is None:
                args.pop("bridge_db", None)
            raw_port = args.get("port")
            if raw_port is None or raw_port == "":
                port = self.cfg.get("default_port", 5122)
            elif isinstance(raw_port, bool):
                raise DriverError(
                    f"dm_connect port must be an integer "
                    f"1-65535, got {raw_port!r}")
            elif isinstance(raw_port, int):
                port = raw_port
            elif isinstance(raw_port, str) \
                    and raw_port.isdigit() \
                    and str(int(raw_port)) == raw_port:
                port = int(raw_port)
            else:
                raise DriverError(
                    f"dm_connect port must be an integer "
                    f"1-65535, got {raw_port!r}")
            if not 1 <= port <= 65535:
                raise DriverError(
                    f"dm_connect port must be an integer "
                    f"1-65535, got {raw_port!r}")
            if "bridge_db" not in args:
                db = (self.cfg.get("bridge_db_by_port")
                      or {}).get(str(port))
                if db:
                    args["bridge_db"] = db
                    print(f"dm_remote: bridge_db for "
                          f"port {port}: {db}",
                          file=sys.stderr)
        with self.lock:
            self.next_id += 1
            mid = self.next_id
        return self.request({
            "jsonrpc": "2.0", "id": mid, "method": "tools/call",
            "params": {"name": name, "arguments": args}})

    def stop_server(self):
        # terminate -> bounded wait -> kill -> wait
        # (#297): stop used to terminate and never wait
        # again or kill, so a wrapper ignoring SIGTERM
        # survived daemon exit holding the seat.
        try:
            proc = self.proc
            if proc and proc.poll() is None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
        except Exception:
            pass
        if self._log is not None:
            try:
                self._log.close()
            except Exception:
                pass
            self._log = None

    # -- unix socket front end ------------------------------------------

    def serve(self):
        self.serving = True
        os.makedirs(self.cfg["state_dir"], exist_ok=True)
        path = sock_path(self.cfg)
        # Never unlink a live socket (#297): a second
        # daemon used to unlink the first daemon socket
        # and orphan its seat session. A socket that
        # accepts a connection is live; a refused one
        # is stale and may be removed.
        if os.path.exists(path):
            probe = socket.socket(
                socket.AF_UNIX, socket.SOCK_STREAM)
            probe.settimeout(2)
            try:
                probe.connect(path)
            except OSError:
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
            else:
                probe.close()
                raise DriverError(
                    f"driver socket {path} is already "
                    "served by a live daemon")
            finally:
                probe.close()
        srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        srv.bind(path)
        srv.listen(MAX_CLIENT_THREADS)
        with open(os.path.join(self.cfg["state_dir"], "ready"),
                  "w") as f:
            f.write(str(os.getpid()))
        self._write_heartbeat()
        threading.Thread(target=self._heartbeat,
                         daemon=True).start()
        try:
            while True:
                conn, _ = srv.accept()
                # Bounded client threads (#297): thread
                # per accept with no bound let trickling
                # clients accumulate without limit.
                if not self._client_sem.acquire(
                        blocking=False):
                    conn.close()
                    continue
                threading.Thread(
                    target=self._client, args=(conn, True),
                    daemon=True).start()
        finally:
            self.stop_server()
            try:
                os.unlink(path)
            except FileNotFoundError:
                pass

    def _write_heartbeat(self):
        # Write-temp-then-rename (#297): truncating in
        # place let a concurrent stale-check read an
        # empty file and report missing for a live
        # daemon.
        tmp = "%s.tmp%d" % (heartbeat_path(self.cfg),
                            os.getpid())
        with open(tmp, "w") as f:
            f.write("%d %.3f\n"
                    % (os.getpid(), time.time()))
        os.replace(tmp, heartbeat_path(self.cfg))

    def _heartbeat(self):
        # Independent of server traffic: an idle in-world seat
        # may see no server lines for a long stretch, so the
        # heartbeat proves the daemon process itself is alive
        # and scheduling, not that the game session is busy.
        while True:
            try:
                self._write_heartbeat()
            except OSError:
                pass
            time.sleep(HEARTBEAT_EVERY)

    def _client(self, conn, acquired=False):
        try:
            # Absolute read deadline (#297): bounds a
            # client that trickles or holds a partial
            # line; the tool dispatch between read and
            # reply is not a socket operation and is
            # unaffected.
            data = _read_line_capped(
                conn, MAX_REQUEST_LINE_BYTES,
                timeout=CLIENT_READ_TIMEOUT)
            req = json.loads(
                data.decode(),
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
            if not isinstance(req, dict):
                raise DriverError(
                    "request must be a JSON object")
            op = req.get("op")
            if op == "call":
                resp = self.call_tool(req["name"], req.get("args"))
            elif op == "rpc":
                msg = req["message"]
                if not isinstance(msg, dict):
                    raise DriverError(
                        "rpc message must be a JSON object")
                resp = self.request(msg, wait=("id" in msg))
                if resp is None:
                    resp = {}
            elif op == "ping":
                now = time.time()
                hb = read_heartbeat(self.cfg["state_dir"])
                resp = {
                    "driver": "ok",
                    "server_dead": self.dead,
                    "daemon_uptime_s": round(now - self.started, 1),
                    "heartbeat_age_s": (
                        None if hb is None
                        else round(now - hb["epoch"], 1)),
                    "server_last_rx_age_s": (
                        None if self.last_rx is None
                        else round(now - self.last_rx, 1)),
                }
            elif op == "stop":
                conn.sendall(b'{"driver": "stopping"}\n')
                conn.close()
                self.stop_server()   # stdin close drops the session
                os._exit(0)
            else:
                resp = {"driver_error": f"unknown op: {op}"}
            conn.sendall((json.dumps(resp) + "\n").encode())
        except (DriverError, KeyError, ValueError) as e:
            try:
                conn.sendall((json.dumps(
                    {"driver_error": str(e)}) + "\n").encode())
            except OSError:
                pass
        except Exception as e:  # never wedge the daemon on one client
            try:
                conn.sendall((json.dumps(
                    {"driver_error":
                     f"{type(e).__name__}: {e}"}) + "\n").encode())
            except OSError:
                pass
        finally:
            try:
                conn.close()
            except OSError:
                pass
            if acquired:
                self._client_sem.release()


def run_daemon(cfg):
    d = Daemon(cfg)
    try:
        d.start_server()
        # serve() failures (socket path over the AF_UNIX
        # limit, bind permission, live socket) used to
        # die in daemon.log while ensure_daemon polled
        # the full 60 s undiagnosed (#297).
        d.serve()
    except Exception as e:
        try:
            os.makedirs(cfg["state_dir"], exist_ok=True)
            with open(os.path.join(
                    cfg["state_dir"], "start-error"),
                    "w") as f:
                f.write(f"{type(e).__name__}: {e}\n")
        except OSError:
            pass
        raise


# ---------------------------------------------------------------- client

def send_op(cfg, op_obj, timeout=REQUEST_TIMEOUT + 30):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(sock_path(cfg))
    try:
        s.sendall((json.dumps(op_obj) + "\n").encode())
        data = _read_line_capped(
            s, MAX_REPLY_LINE_BYTES, timeout=timeout)
    finally:
        s.close()
    if not data:
        raise DriverError("daemon sent no reply")
    try:
        resp = json.loads(
            data.decode(),
            object_pairs_hook=_no_dup_object,
            parse_float=_finite_json_float,
            parse_constant=_refuse_json_constant)
    except (ValueError, RecursionError) as e:
        # An invalid-JSON, invalid-UTF-8, or deeply
        # nested reply raised bare JSONDecodeError /
        # UnicodeDecodeError / RecursionError. The
        # first two are ValueError subclasses (so
        # main() caught them as the caller bad JSON
        # instead of a malformed daemon reply);
        # RecursionError is not, and escaped bare.
        # Either way callers written against the
        # DriverError contract (seat_feed
        # call_driver) got the bare error. Same
        # malformed-reply family as the non-object
        # refusal below.
        raise DriverError(
            f"malformed driver response: {e}")
    if not isinstance(resp, dict):
        # Every daemon reply is an object (a result
        # envelope or {"driver_error": ...}); a
        # valid-JSON non-object reply crashed the
        # "driver_error" in resp checks in main()
        # bare (TypeError on a scalar, AttributeError
        # on .get for a list/str) instead of the
        # clean DriverError exit.
        raise DriverError(
            f"malformed driver response: {resp!r}")
    return resp


def daemon_alive(cfg):
    try:
        resp = send_op(cfg, {"op": "ping"}, timeout=5)
        return resp.get("driver") == "ok" and not resp.get("server_dead")
    except Exception:
        return False


def ensure_daemon(cfg):
    if daemon_alive(cfg):
        return
    # Start lock held across spawn-and-wait (#297):
    # two CLI calls racing when no daemon answered
    # both spawned, and the second daemon unlinked
    # the first live socket. The loser of the lock
    # re-checks and finds the winner daemon.
    try:
        os.makedirs(cfg["state_dir"], exist_ok=True)
        lock = open(os.path.join(cfg["state_dir"],
                                 "start.lock"), "a+")
    except OSError as e:
        raise DriverError(
            f"cannot set up driver state dir "
            f"{cfg['state_dir']}: {e}")
    with lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if daemon_alive(cfg):
            return
        for name in ("ready", "start-error", "heartbeat"):
            try:
                os.unlink(os.path.join(cfg["state_dir"], name))
            except FileNotFoundError:
                pass
        try:
            log = open(os.path.join(cfg["state_dir"],
                                    "daemon.log"),
                       "ab", buffering=0)
        except OSError as e:
            raise DriverError(
                f"cannot open daemon log in state dir "
                f"{cfg['state_dir']}: {e}")
        subprocess.Popen(
            [sys.executable, os.path.abspath(__file__),
             "--config", cfg["_path"], "_daemon"],
            stdin=subprocess.DEVNULL, stdout=log,
            stderr=log, start_new_session=True)
        deadline = time.time() + 60
        while time.time() < deadline:
            err = os.path.join(cfg["state_dir"],
                               "start-error")
            if os.path.exists(err):
                with open(err) as f:
                    raise DriverError(
                        f"daemon failed to start: "
                        f"{f.read().strip()}")
            if daemon_alive(cfg):
                return
            time.sleep(0.25)
        raise DriverError(
            "daemon did not become ready within 60 s "
            "(see daemon.log in the state dir)")


def tool_text(resp):
    if not isinstance(resp, dict):
        return f"malformed driver response: {resp!r}", True
    result = resp.get("result") or {}
    if not isinstance(result, dict):
        return f"malformed driver response: {resp!r}", True
    content = result.get("content", [])
    # A non-list content (42, None, True) crashed
    # bare TypeError iterating it, while a dict/str
    # content iterated keys/chars, filtered to no
    # parts, and read back as an empty success
    # (Glimmer read pass, Dec 16). MCP content is
    # a list; anything else present is malformed,
    # reported as an error like the shapes above.
    # A missing content key stays the empty form.
    if not isinstance(content, list):
        return f"malformed driver response: {resp!r}", True
    # A non-string text value crashed the join the
    # same way; skip it like the non-dict /
    # non-text entries already skipped here.
    parts = [c.get("text", "")
             for c in content
             if isinstance(c, dict)
             and c.get("type") == "text"
             and isinstance(c.get("text", ""), str)]
    return "\n".join(parts), bool(result.get("isError"))


def response_is_error(resp):
    """True when a tools/call envelope failed.

    The call --json path read result.get("isError")
    off `resp.get("result") or {}`: a truthy
    non-dict result ("oops", 42, [...]) crashed
    bare AttributeError, and a JSON-RPC error
    envelope (no result at all) read back as exit
    0 - a false success the non-json path already
    refused. A missing/None result with no error
    key stays the empty form, matching tool_text.
    """
    if not isinstance(resp, dict):
        return True
    if "error" in resp:
        return True
    result = resp.get("result")
    if result is None:
        return False
    if not isinstance(result, dict):
        return True
    return bool(result.get("isError"))


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="dm_remote",
        description="Drive a remote nwn-dm-mcp server over SSH "
                    "stdio (see module docstring)")
    ap.add_argument("--config",
                    default=os.environ.get(
                        "NWN_DM_DRIVER_CONFIG", DEFAULT_CONFIG))
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_call = sub.add_parser("call", help="call one tool")
    p_call.add_argument("name")
    p_call.add_argument("--args", default="{}",
                        help="tool arguments as a JSON object")
    p_call.add_argument("--json", action="store_true",
                        help="print the raw JSON-RPC response")
    p_rpc = sub.add_parser("rpc", help="send one raw JSON-RPC "
                                       "message")
    p_rpc.add_argument("message")
    sub.add_parser("status", help="daemon state plus dm_status")
    p_stale = sub.add_parser(
        "stale-check",
        help="heartbeat staleness only; never starts a daemon "
             "(exit 0 fresh, 3 stale, 4 missing)")
    p_stale.add_argument("--max-age", type=float,
                         default=DEFAULT_MAX_HEARTBEAT_AGE)
    sub.add_parser("start", help="start the daemon only")
    sub.add_parser("stop", help="end the session, stop the daemon")
    sub.add_parser("_daemon", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)

    try:
        cfg = load_config(args.config)
        if args.cmd == "_daemon":
            run_daemon(cfg)
            return 0
        if args.cmd == "stale-check":
            # Deliberately no ensure_daemon: starting a fresh
            # daemon here would mask the staleness being asked
            # about, and no socket I/O means this cannot hang
            # on the wedged daemon it exists to detect.
            hb = read_heartbeat(cfg["state_dir"])
            verdict, age = classify_staleness(
                hb, time.time(), args.max_age)
            if verdict == "missing":
                print("heartbeat: missing (no daemon, or daemon "
                      "predates heartbeat support)")
                return 4
            print("heartbeat: %s pid=%d age=%.1fs max-age=%.1fs"
                  % (verdict, hb["pid"], age, args.max_age))
            return 3 if verdict == "stale" else 0
        if args.cmd == "start":
            ensure_daemon(cfg)
            print("daemon running")
            return 0
        if args.cmd == "stop":
            if daemon_alive(cfg):
                try:
                    send_op(cfg, {"op": "stop"}, timeout=5)
                except Exception:
                    pass
                print("daemon stopped")
            else:
                print("daemon not running")
            return 0
        # Parse caller JSON strictly BEFORE
        # ensure_daemon: bad input used to start the
        # daemon (an SSH session side effect) and only
        # then fail, and plain json.loads collapsed
        # duplicate keys / accepted NaN before the
        # daemon strict parser ever saw them -- the
        # tool executed with the second spelling.
        targs = msg = None
        if args.cmd == "call":
            targs = json.loads(
                args.args,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
            if not isinstance(targs, dict):
                raise DriverError("--args must be a JSON object")
        elif args.cmd == "rpc":
            msg = json.loads(
                args.message,
                object_pairs_hook=_no_dup_object,
                parse_float=_finite_json_float,
                parse_constant=_refuse_json_constant)
            if not isinstance(msg, dict):
                raise DriverError(
                    "rpc message must be a JSON object")
        ensure_daemon(cfg)
        if args.cmd == "status":
            resp = send_op(cfg, {"op": "call", "name": "dm_status",
                                 "args": {}})
            if "driver_error" in resp:
                raise DriverError(resp["driver_error"])
            text, is_error = tool_text(resp)
            print(text)
            # Discarding is_error (and any JSON-RPC
            # error envelope) reported a failed
            # dm_status as exit 0.
            return 1 if (is_error
                         or response_is_error(resp)) else 0
        if args.cmd == "call":
            resp = send_op(cfg, {"op": "call", "name": args.name,
                                 "args": targs})
            if "driver_error" in resp:
                raise DriverError(resp["driver_error"])
            if args.json:
                print(json.dumps(resp, indent=2))
                return 1 if response_is_error(resp) else 0
            if "error" in resp:
                print(f"JSON-RPC error: {resp['error']}",
                      file=sys.stderr)
                return 1
            text, is_error = tool_text(resp)
            print(text)
            return 1 if is_error else 0
        if args.cmd == "rpc":
            resp = send_op(cfg, {"op": "rpc", "message": msg})
            if "driver_error" in resp:
                raise DriverError(resp["driver_error"])
            print(json.dumps(resp, indent=2))
            # Raw passthrough still reports failure:
            # a JSON-RPC error envelope exited 0.
            return 1 if "error" in resp else 0
    except DriverError as e:
        print(f"dm_remote: {e}", file=sys.stderr)
        return 2
    except (ValueError, RecursionError) as e:
        # RecursionError: deeply nested --args / rpc
        # JSON, bad input like any other bad JSON
        # instead of a traceback.
        print(f"dm_remote: bad JSON: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
