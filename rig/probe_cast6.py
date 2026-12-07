import json, time, urllib.request, hashlib, os

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
LOG = "/tmp/probe-0335.log"
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"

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

def bic_md5():
    try:
        h = hashlib.md5(open(BIC, "rb").read()).hexdigest()
        mtime = time.strftime("%H:%M:%S", time.localtime(os.path.getmtime(BIC)))
        return "%s mtime %s" % (h, mtime)
    except Exception as e:
        return "ERR %s" % e

log("START cast-6 probe (NO REST FIRST - slot already present Ready=1; discriminates rest-state vs (6,0x12) spec error)")
log("bic before: %s" % bic_md5())
st = call(FEED, "player_status")
log("status before: %s" % json.dumps(st)[:800])
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:800])
for i in range(12):
    st = call(FEED, "player_status")
    txt = st.get("text", "")
    log("status poll %d: %s" % (i, txt.replace("\n", " | ")[:400]))
    if "In-world for" in txt:
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-0335"})
log("say: %s" % json.dumps(say)[:400])
perc_pre = call(FEED, "player_perception", {})
log("perception before cast: %s" % json.dumps(perc_pre)[:1500])
dm_pre = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception BEFORE cast (via feed): %s" % json.dumps(dm_pre)[:2000])
cast = call(FEED, "player_cast", {"spell_id": 102, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 0, "timeout": 10}, timeout=60)
log("cast #6 (102, no rest first): %s" % json.dumps(cast)[:1200])
time.sleep(10)
perc_post = call(FEED, "player_perception", {})
log("perception after cast: %s" % json.dumps(perc_post)[:1500])
dm_post = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER cast (via feed): %s" % json.dumps(dm_post)[:3000])
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:400])
time.sleep(3)
log("bic after (+3s, expect stale pre-reap): %s" % bic_md5())
log("DONE")
