import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
LOG = "/tmp/probe-0605.log"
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

def glimmer_oid_from_dm():
    """Freshest Glimmer Beausoleil entry in the DM roster, or None.
    Roster lines look like: - Glimmer Beausoleil (object 0x0000000a, class 2, reported 3.1 s ago)"""
    dm = call(DMFEED, "dm_perception", {}, timeout=60)
    txt = dm.get("text", "")
    best = None
    for m in re.finditer(r"Glimmer Beausoleil \(object 0x([0-9a-fA-F]+), class \d+, reported ([\d.]+) s ago\)", txt):
        oid = int(m.group(1), 16)
        age = float(m.group(2))
        if best is None or age < best[1]:
            best = (oid, age)
    return best, txt

def server_text_lines(perc_text):
    """The Server texts heard section of a perception dump,
    verbatim - the feedback-aware witness: a bare feedback
    id now renders as [feedback N] on its line."""
    lines = perc_text.splitlines()
    out = []
    in_section = False
    for ln in lines:
        if ln.startswith("Server texts heard:"):
            in_section = True
            out.append(ln)
            continue
        if in_section:
            if ln.startswith("- ("):
                out.append(ln)
            else:
                break
    return out

log("START cast-12 probe (REST-FIRST discriminator, Mage Armor 102, flags=1 self-target, 30s watch - #8/#10 drew feedback 22, #9/#11 silent, same shape non-deterministic; new prime is the in-memory memorized state at cast time. If a fresh rest rebuilds the in-memory list, the gate passes AND the slot consumes; if 22 arrives anyway, rest does NOT rebuild it; if silent with no consumption, the gate passed but the action never executed)")
log("bic before: %s" % bic_state())
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:400])
for i in range(12):
    st = call(FEED, "player_status")
    if "In-world for" in st.get("text", ""):
        log("status poll %d: in-world" % i)
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-0605"})
log("say: %s" % json.dumps(say)[:200])
rest = call(FEED, "player_rest", {"timeout": 30}, timeout=90)
log("rest: %s" % json.dumps(rest)[:1200])
time.sleep(20)
perc_rest = call(FEED, "player_perception", {})
log("player server texts AFTER rest (+20s): %s" % json.dumps(server_text_lines(perc_rest.get("text", ""))))
best = None
for i in range(6):
    best, _txt = glimmer_oid_from_dm()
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
dm_pre = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception BEFORE cast (via feed): %s" % json.dumps(dm_pre)[:1500])
perc_pre = call(FEED, "player_perception", {})
log("player server texts BEFORE cast: %s" % json.dumps(server_text_lines(perc_pre.get("text", ""))))
cast = call(FEED, "player_cast", {"spell_id": 102, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "timeout": 10}, timeout=60)
log("cast #12 (102, flags=1, target=0x%08x age %.1fs): %s" % (oid, age, json.dumps(cast)[:1200]))
time.sleep(10)
perc_post = call(FEED, "player_perception", {})
log("player server texts AFTER cast (+10s): %s" % json.dumps(server_text_lines(perc_post.get("text", ""))))
time.sleep(20)
perc_post2 = call(FEED, "player_perception", {})
log("player server texts AFTER cast (+30s): %s" % json.dumps(server_text_lines(perc_post2.get("text", ""))))
dm_post = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER cast (+30s, via feed): %s" % json.dumps(dm_post)[:2500])
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:200])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
