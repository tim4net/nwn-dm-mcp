import json, time, urllib.request, hashlib, os, subprocess, sys, re

# Tap-session cast driver (2026-12-07): one fresh login, one
# cast, own oid read from the seat's OWN player_perception
# ("Own character: ... object 0x...") — the route proven live
# at 08:33 CT after the DM-roster route missed fresh arrivals
# on the young post-restart DM session. The gdb tap classifies
# the cast server-side; the .bic after the reap is the slot
# witness. argv: spell_id tag

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
TAPLOG = "/home/saskia/tapwork/capture_cast.log"
SPELL = int(sys.argv[1]) if len(sys.argv) > 1 else 102
TAG = sys.argv[2] if len(sys.argv) > 2 else "tapx"
STT = int(sys.argv[3]) if len(sys.argv) > 3 else 0
LOG = "/tmp/probe-%s.log" % TAG
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"

def glimmer_oid_from_dm():
    # DM-roster route (probe_cast21.py): the DM session names every
    # player with a fresh object id; the own-perception route is
    # flaky per login (Dec 7 04:05: own stays {} on some logins).
    dm = call(DMFEED, "dm_roster", {}, timeout=60)
    m = re.search(r"Glimmer Beausoleil - .*object 0x([0-9a-fA-F]+)", dm.get("text", ""))
    if m:
        return int(m.group(1), 16)
    dm = call(DMFEED, "dm_perception", {}, timeout=60)
    best = None
    for m in re.finditer(r"Glimmer Beausoleil \(object 0x([0-9a-fA-F]+), class \d+, reported ([\d.]+) s ago\)", dm.get("text", "")):
        oid = int(m.group(1), 16)
        age = float(m.group(2))
        if best is None or age < best[1]:
            best = (oid, age)
    return best[0] if best else None

def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")

def call(feed, tool, args=None, timeout=120):
    body = json.dumps({"tool": tool, "args": args or {}}).encode()
    req = urllib.request.Request(feed, data=body, headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "tool": tool, "error": "%s: %s" % (type(e).__name__, e)}

def bic_state():
    try:
        h = hashlib.md5(open(BIC, "rb").read()).hexdigest()
        mtime = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(BIC)))
        out = subprocess.run([sys.executable, BIC_SPELLS, BIC],
                             capture_output=True, text=True, timeout=30)
        spells = " | ".join([l for l in out.stdout.splitlines()
                             if "MemorizedList1" in l or "HitPoints" in l])
        return "%s mtime %s :: %s" % (h, mtime, spells)
    except Exception as e:
        return "ERR %s" % e

def tap_mark():
    try:
        return os.path.getsize(TAPLOG)
    except Exception:
        return 0

def tap_delta(mark):
    try:
        with open(TAPLOG, "rb") as f:
            f.seek(mark)
            data = f.read().decode(errors="replace")
    except Exception as e:
        return "ERR %s" % e
    keep = []
    for ln in data.splitlines():
        if ("CALL " in ln or "RET " in ln or "handler=input" in ln
                or "dispatch" in ln):
            keep.append(ln)
    return "\n".join(keep) if keep else "(no tap lines in window)"

log("START tapdrive tag=%s spell=%d flags=1 self-target (own-perception oid)" % (TAG, SPELL))
log("bic before: %s" % bic_state())
mark = tap_mark()
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:250])
oid = None
for i in range(8):
    perc = call(FEED, "player_perception", {}, timeout=60)
    m = re.search(r"Own character: Glimmer Beausoleil \(resref glimmer, object 0x([0-9a-fA-F]+)\)", perc.get("text", ""))
    if m:
        oid = int(m.group(1), 16)
        log("own oid from perception poll %d: 0x%08x" % (i, oid))
        break
    time.sleep(4)
if not oid:
    log("own-perception oid empty; falling back to DM roster")
    oid = glimmer_oid_from_dm()
    if oid:
        log("oid from DM roster: 0x%08x" % oid)
if not oid:
    log("ABORT: no own oid in perception and none in DM roster")
    call(FEED, "player_disconnect", {}, timeout=60)
    log("DONE-ABORTED")
    sys.exit(0)
cast = call(FEED, "player_cast", {"spell_id": SPELL, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "spell_target_type": STT, "timeout": 10}, timeout=60)
log("cast (spell %d, target=0x%08x, spell_target_type=%d): %s" % (SPELL, oid, STT, json.dumps(cast)[:400]))
WATCH = int(os.environ.get("PROBE_WATCH", "12"))
for w in range(0, WATCH, 15):
    time.sleep(15)
    perc = call(FEED, "player_perception", {})
    log("watch +%ds: 22 in ring: %s" % (w + 15, "[feedback 22]" in perc.get("text", "")))
log("TAP DELTA after cast:\n%s" % tap_delta(mark))
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:150])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
