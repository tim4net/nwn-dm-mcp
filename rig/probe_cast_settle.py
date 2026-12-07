import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
LOG = "/tmp/probe-1505-settle.log"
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

log("START cast-settle live check (PR #25, 4c77ce1, deployed this run to the glimmer driver). Lueur casts Mage Armor 102, flags=0 self-cast, WORD=0x2B, through player_cast - the tool must hold the frame until 20 s after in-world entry and report the wait. Before-state .bic 102 Ready=1 (md5 335ac825, read 15:07 CT). PASS = tool reports waited ~20 s AND the logout .bic shows 102 Ready 1->0. FAIL modes: feedback 22 (gate), silent + slot unspent (executor), no settle line (deploy did not take).")
log("bic before: %s" % bic_state())
r = None
for attempt in range(3):
    r = call(FEED, "player_connect", {}, timeout=120)
    if r.get("ok"):
        break
    log("connect attempt %d refused (%s); waiting 40 s for the reap" % (attempt, json.dumps(r)[:200]))
    time.sleep(40)
log("connect: %s" % json.dumps(r)[:400])
if not r.get("ok"):
    log("ABORT: connect refused 3x")
    sys.exit(1)
in_world = False
for i in range(12):
    st = call(FEED, "player_status")
    if "In-world for" in st.get("text", ""):
        log("status poll %d: in-world" % i)
        in_world = True
        break
    time.sleep(5)
if not in_world:
    log("ABORT: never reached in-world")
    sys.exit(1)
say = call(FEED, "player_say", {"text": "probe-say-1505"})
log("say: %s" % json.dumps(say)[:200])
log("NOTE: oid routes both dry on this login (own perception empty, DM roster Merrick-only) - casting flags=0 self-cast, no target oid needed. The settle hold is inside cast_spell and is what this check proves.")
t_cast0 = time.time()
cast = call(FEED, "player_cast", {"spell_id": 102, "flags": 0, "spell_target_type": 0x2B}, timeout=180)
log("cast call took %.1f s wall; result: %s" % (time.time() - t_cast0, json.dumps(cast)[:900]))
time.sleep(60)
dm = call(DMFEED, "dm_perception", {}, timeout=60)
txt = dm.get("text", "")
log("DM heard feedback 22 in post-cast window: %s" % ("[feedback 22]" in txt))
for ln in txt.splitlines():
    if "Server texts heard" in ln or ln.strip().startswith("- ("):
        log("dm-ring: %s" % ln[:220])
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:300])
time.sleep(3)
log("bic after: %s" % bic_state())
log("DONE")
