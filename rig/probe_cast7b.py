import json, time, urllib.request, hashlib, os, subprocess, sys

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
LOG = "/tmp/probe-0405b.log"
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

log("START cast-7b probe (TARGET=SELF retry - poll perception for own oid up to 60s; cast #7a aborted: own was empty at 0.0s in-world)")
log("bic before: %s" % bic_state())
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:400])
for i in range(12):
    st = call(FEED, "player_status")
    txt = st.get("text", "")
    if "In-world for" in txt:
        log("status poll %d: in-world" % i)
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-0405b"})
log("say: %s" % json.dumps(say)[:200])
own_oid = None
for i in range(12):
    perc = call(FEED, "player_perception", {})
    own = (perc.get("own") or {})
    own_oid = own.get("object_id")
    roster = [c.get("name") for c in (perc.get("characters") or [])]
    log("perception poll %d: own=%s roster=%s" % (i, json.dumps(own)[:200], json.dumps(roster)[:300]))
    if own_oid:
        break
    time.sleep(5)
if not own_oid:
    log("ABORT cast: own object_id still None after 60s of roster polling")
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("disconnect: %s" % json.dumps(disc)[:200])
    log("DONE-ABORTED")
    sys.exit(0)
dm_pre = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception BEFORE cast (via feed): %s" % json.dumps(dm_pre)[:1500])
cast = call(FEED, "player_cast", {"spell_id": 102, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": own_oid, "timeout": 10}, timeout=60)
log("cast #7 (102, flags=1, target=%s): %s" % (own_oid, json.dumps(cast)[:1200]))
time.sleep(10)
perc_post = call(FEED, "player_perception", {})
texts = [t.get("text") for t in (perc_post.get("server_texts") or [])]
log("perception after cast server_texts: %s" % json.dumps(texts)[:1000])
dm_post = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER cast (via feed): %s" % json.dumps(dm_post)[:2500])
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:200])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
