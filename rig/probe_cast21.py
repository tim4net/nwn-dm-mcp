import json, time, urllib.request, hashlib, os, subprocess, sys, re

# Cast probe UNDER THE GDB TAP (2026-12-07, Saskia tap session).
# One login, one cast (argv: spell_id, tag). The tap
# (~/tapwork/capture_cast.log) carries symbol breakpoints on
# GetSpellUsesLeft (+RET), ClassInfo GetMemorizedSpellReadyCount
# (+RET), AddCastSpellActions and SendFeedbackMessage, plus the
# input-handler buffer dump — so each cast is classified
# server-side: gate death (UsesLeft -> 0, feedback 22), queued
# (UsesLeft -> nonzero, AddCastSpellActions), or pre-gate death
# (none of them). The probe marks the tap log offset at connect
# and prints the delta after the cast watch; the .bic after the
# post-disconnect reap is the slot witness, as always.

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
TAPLOG = "/home/saskia/tapwork/capture_cast.log"
SPELL = int(sys.argv[1]) if len(sys.argv) > 1 else 102
TAG = sys.argv[2] if len(sys.argv) > 2 else "tap1"
LOG = "/tmp/probe-%s.log" % TAG
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"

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
                or "dispatch" in ln or "buf@+0x38" in ln):
            keep.append(ln)
    return "\n".join(keep) if keep else "(no tap lines in window)"

def glimmer_oid_from_dm():
    # Primary: dm_roster (accumulates (31, 03) join pushes; the
    # 2026-12-07 08:28 tap-a run showed dm_perception's roster
    # section can miss a fresh arrival on a young DM session).
    dm = call(DMFEED, "dm_roster", {}, timeout=60)
    txt = dm.get("text", "")
    m = re.search(r"Glimmer Beausoleil - .*object 0x([0-9a-fA-F]+)", txt)
    if m:
        return (int(m.group(1), 16), 0.0)
    # Fallback: dm_perception roster lines (age-ranked).
    dm = call(DMFEED, "dm_perception", {}, timeout=60)
    txt = dm.get("text", "")
    best = None
    for m in re.finditer(r"Glimmer Beausoleil \(object 0x([0-9a-fA-F]+), class \d+, reported ([\d.]+) s ago\)", txt):
        oid = int(m.group(1), 16)
        age = float(m.group(2))
        if best is None or age < best[1]:
            best = (oid, age)
    return best

def has_22(perc_text):
    return "[feedback 22]" in perc_text

log("START tap cast probe tag=%s spell=%d flags=1 self-target" % (TAG, SPELL))
log("bic before: %s" % bic_state())
mark = tap_mark()
log("tap mark: %d" % mark)
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:300])
for i in range(12):
    st = call(FEED, "player_status")
    if "In-world for" in st.get("text", ""):
        log("status poll %d: in-world" % i)
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-%s" % TAG})
log("say: %s" % json.dumps(say)[:200])
best = None
for i in range(6):
    best = glimmer_oid_from_dm()
    log("dm roster poll %d: freshest Glimmer=%s" % (i, best))
    if best and best[1] < 60:
        break
    time.sleep(5)
if not best:
    log("ABORT cast: no Glimmer entry in the DM roster")
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("disconnect: %s" % json.dumps(disc)[:200])
    log("DONE-ABORTED")
    sys.exit(0)
oid, age = best
cast = call(FEED, "player_cast", {"spell_id": SPELL, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "timeout": 10}, timeout=60)
log("cast (spell %d, flags=1, target=0x%08x age %.1fs): %s" % (SPELL, oid, age, json.dumps(cast)[:800]))
time.sleep(15)
perc = call(FEED, "player_perception", {})
log("22 in ring after cast (+15s): %s" % has_22(perc.get("text", "")))
log("TAP DELTA after cast:\n%s" % tap_delta(mark))
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:200])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("TAP DELTA final:\n%s" % tap_delta(mark))
log("DONE")
