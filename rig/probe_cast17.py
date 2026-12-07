import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
LOG = "/tmp/probe-0805.log"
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

def has_22(perc_text):
    return "[feedback 22]" in perc_text

def has_fb(perc_text, fid):
    return ("[feedback %s]" % fid) in perc_text

log("START cast-17/18 probe (REST + CAST WITH NO MEMORIZE, Mage Armor 102, flags=1 self-target, 30s watch each - scoreboard #8 22, #9 silent, #10 22, #11 silent, #12 rest-first silent, #13 silent, #14 silent, #15/#16 silent + SLOT SPENT (102 Ready 1->0 at 07:43 CT, first protocol slot consumption). State entering: .bic 102 is Ready=0 after #15/#16. This probe: rest FIRST (no memorize) - if the rest completes, the .bic should show 102 Ready=1 again (the 07:35 memorize-only control proved logout does NOT restore Ready, so a Ready=1 after is the rest doing it); then cast #17 plain. If #17 consumes the slot, #18 (same login) should draw feedback 22 (gate reading an empty list). Two live hypotheses: (a) gate GetMemorizedSpellReadyCount varies PER LOGIN, (b) gate passes and AddCastSpellActions queues an action that never executes - #15/#16 refuted (b) as a universal. Rest completion has NEVER been proven on the protocol seat (no feedback 19 in #12 or any prior rest-first run) - watch to +60s.)")
log("bic before: %s" % bic_state())
r = call(FEED, "player_connect", {}, timeout=120)
log("connect: %s" % json.dumps(r)[:400])
for i in range(12):
    st = call(FEED, "player_status")
    if "In-world for" in st.get("text", ""):
        log("status poll %d: in-world" % i)
        break
    time.sleep(5)
say = call(FEED, "player_say", {"text": "probe-say-0805"})
log("say: %s" % json.dumps(say)[:200])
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
log("dm_perception BEFORE rest (via feed): %s" % json.dumps(dm_pre)[:1500])
# --- the new step: rest, no memorize ---
rest = call(FEED, "player_rest", {"timeout": 10}, timeout=60)
log("rest: %s" % json.dumps(rest)[:1200])
for delay in (10, 30, 60):
    time.sleep(10 if delay == 10 else 20 if delay == 30 else 30)
    perc = call(FEED, "player_perception", {})
    txt = perc.get("text", "")
    log("player server texts AFTER rest (+%ds): %s" % (delay, json.dumps(server_text_lines(txt))))
    log("feedback 18 (began) in ring +%ds: %s | feedback 19 (finished) in ring +%ds: %s | feedback 94 in ring +%ds: %s" % (delay, has_fb(txt, 18), delay, has_fb(txt, 19), delay, has_fb(txt, 94)))
dm_rest = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER rest (+60s, via feed): %s" % json.dumps(dm_rest)[:2500])
# --- cast #17: rest-first, no memorize ---
perc_pre17 = call(FEED, "player_perception", {})
log("player server texts BEFORE cast #17: %s" % json.dumps(server_text_lines(perc_pre17.get("text", ""))))
log("22 in ring before #17 (baseline): %s" % has_22(perc_pre17.get("text", "")))
cast = call(FEED, "player_cast", {"spell_id": 102, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "timeout": 10}, timeout=60)
log("cast #17 (102, flags=1, target=0x%08x age %.1fs, rest-first, NO memorize): %s" % (oid, age, json.dumps(cast)[:1200]))
time.sleep(10)
perc_post = call(FEED, "player_perception", {})
log("player server texts AFTER cast #17 (+10s): %s" % json.dumps(server_text_lines(perc_post.get("text", ""))))
log("22 in ring after #17 (+10s): %s" % has_22(perc_post.get("text", "")))
time.sleep(20)
perc_post2 = call(FEED, "player_perception", {})
log("player server texts AFTER cast #17 (+30s): %s" % json.dumps(server_text_lines(perc_post2.get("text", ""))))
log("22 in ring after #17 (+30s): %s" % has_22(perc_post2.get("text", "")))
dm_mid = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER cast #17 (+30s, via feed): %s" % json.dumps(dm_mid)[:2500])
# --- cast #18: same login, plain re-cast, confirmation leg ---
perc_pre18 = call(FEED, "player_perception", {})
log("player server texts BEFORE cast #18: %s" % json.dumps(server_text_lines(perc_pre18.get("text", ""))))
log("22 in ring before #18 (baseline - if #17 drew 22 it re-emits): %s" % has_22(perc_pre18.get("text", "")))
cast2 = call(FEED, "player_cast", {"spell_id": 102, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "timeout": 10}, timeout=60)
log("cast #18 (102, flags=1, target=0x%08x SAME LOGIN, no reconnect, no re-memorize): %s" % (oid, json.dumps(cast2)[:1200]))
time.sleep(10)
perc_post18 = call(FEED, "player_perception", {})
log("player server texts AFTER cast #18 (+10s): %s" % json.dumps(server_text_lines(perc_post18.get("text", ""))))
log("22 in ring after #18 (+10s): %s" % has_22(perc_post18.get("text", "")))
time.sleep(20)
perc_post18b = call(FEED, "player_perception", {})
log("player server texts AFTER cast #18 (+30s): %s" % json.dumps(server_text_lines(perc_post18b.get("text", ""))))
log("22 in ring after #18 (+30s): %s" % has_22(perc_post18b.get("text", "")))
dm_post = call(DMFEED, "dm_perception", {}, timeout=60)
log("dm_perception AFTER cast #18 (+30s, via feed): %s" % json.dumps(dm_post)[:2500])
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:200])
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
