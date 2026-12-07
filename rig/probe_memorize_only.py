import json, time, urllib.request, hashlib, os, subprocess, sys

FEED = "http://127.0.0.1:8800/call"
LOG = "/tmp/probe-0735b.log"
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

log("START memorize-only control (cast #15/#16 follow-up: 102 went Ready 1->0 after memorize+two casts - the FIRST slot-state movement in 16 casts. Two readings: (A) memorize rebuilt the in-memory list, the gate passed, a cast executed and spent the slot; (B) the memorize itself reset Ready on an occupied slot. This control runs memorize ONLY, no cast, on the currently-spent slot (Ready=0). If the .bic comes back Ready=1, memorize writes Ready=1 even on a spent slot - reading (B) is nearly dead, since memorize would have to write 1 here but 0 in #15. If it stays Ready=0, memorize does NOT re-ready a spent slot and (B) stays alive.)")
log("bic before: %s" % bic_state())
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:300])
for i in range(12):
    st = call(FEED, "player_status")
    if "In-world for" in st.get("text", ""):
        log("status poll %d: in-world" % i)
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-0735b"})
log("say: %s" % json.dumps(say)[:200])
mem = call(FEED, "player_memorize", {"spell_id": 102, "spell_slot": 1, "multi_class": 0, "domain_level": 0, "meta_type": 0, "timeout": 10}, timeout=60)
log("memorize 102 into slot 1 (NO cast follows): %s" % json.dumps(mem)[:800])
time.sleep(5)
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:200])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
