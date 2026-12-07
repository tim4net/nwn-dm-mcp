import json, time, urllib.request, hashlib, os, subprocess, sys

# Rest-restore probe (2026-12-07 campaign session).
# After aq4 spent Lueur Mage Armor slot (102 Ready=0), restore it with
# a rest on a SEPARATE login, so the bisect probes start from Ready=1.
# Rest restores memorized slots (proven 08:12 CT: 102 Ready 0->1).
# The .bic after disconnect + reap is the witness. No cast here.

FEED = "http://127.0.0.1:8800/call"
LOG = "/tmp/probe-restore.log"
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

log("START rest-restore (no cast)")
log("bic before: %s" % bic_state())
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:250])
rest = call(FEED, "player_rest", {"timeout": 10}, timeout=60)
log("rest: %s" % json.dumps(rest)[:800])
time.sleep(60)
perc = call(FEED, "player_perception", {})
txt = perc.get("text", "")
log("feedback 19 (finished) in ring after +60s: %s" % ("[feedback 19]" in txt))
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:150])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
