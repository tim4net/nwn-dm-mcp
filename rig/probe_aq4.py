import json, time, urllib.request, hashlib, os, subprocess, sys, re, signal

# Delayed-cast probe (2026-12-07): one fresh login, WAIT 45 s, one cast,
# then TWO live dumps. Follows probe_aq2b (11:25 CT), which proved
# the cast reaches RET0 (the common return-0 site) 2 ms after
# entry, with NO queue call and NO executor. This probe names the
# exact jump that produced RET0: probe aq3 (11:29 CT) proved the
# in-function uses gate PASSES and the cast dies at TGTNULL --
# GetGameObject(0x7ffffffe) returns NULL. The lone execution in
# the arc (#15) is also the only cast that came after a multi-second
# in-world delay (a memorize step first). This probe tests the
# timing hypothesis: same cast, 45 s after login. If TGTNULL still
# fires, the oid mapping itself is wrong; if the cast queues, the
# object-table entry resolves late and the client needs a settle wait.
# argv: spell_id tag stt. STT defaults to 43 (0x2B).

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
TAPLOG = "/home/saskia/tapwork/capture_cast.log"
FIFOIN = "/home/saskia/tapwork/gdb.in"
TARGETFILE = "/home/saskia/tapwork/dump_target.txt"
GDBPID = 2075078
SPELL = int(sys.argv[1]) if len(sys.argv) > 1 else 102
TAG = sys.argv[2] if len(sys.argv) > 2 else "aq4"
STT = int(sys.argv[3]) if len(sys.argv) > 3 else 43
LOG = "/tmp/probe-%s.log" % TAG
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"

def glimmer_oid_from_dm():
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

def tap_lines_since(mark, keep_pred):
    try:
        with open(TAPLOG, "rb") as f:
            f.seek(mark)
            data = f.read().decode(errors="replace")
    except Exception as e:
        return ["ERR %s" % e]
    return [ln for ln in data.splitlines() if keep_pred(ln)]

def tap_mark():
    try:
        return os.path.getsize(TAPLOG)
    except Exception:
        return 0

def gdb_cmd(cmdline, expect, timeout=30):
    # FIFO + SIGINT pattern (tap lane, proved in gdb.out7): write the
    # command + continue to the FIFO, then SIGINT the controlling gdb.
    # The server pauses only while gdb is at the prompt (seconds).
    with open(FIFOIN, "w") as f:
        f.write(cmdline + "\ncontinue\n")
    os.kill(GDBPID, signal.SIGINT)
    t0 = time.time()
    mark = tap_mark()
    while time.time() - t0 < timeout:
        time.sleep(1)
        lines = tap_lines_since(mark, lambda ln: expect in ln)
        if lines:
            return lines
    return []

def trigger_dump():
    lines = gdb_cmd("python dump_actionq3()", "AQDUMP3")
    return lines

log("START aq4 tag=%s spell=%d stt=%d flags=1 self-target" % (TAG, SPELL, STT))
log("bic before: %s" % bic_state())
mark0 = tap_mark()
armed = gdb_cmd("source /home/saskia/tapwork/actionq3.py", "aq3 armed")
log("arm AQ3/dump: %s" % ("OK " + armed[0][:120] if armed else "TIMEOUT (no armed marker in 30s)"))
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
    gdb_cmd("python aq3_off()", "aq3 trace OFF")
    log("DONE-ABORTED")
    sys.exit(0)
log("DELAY 45 s in-world before cast (timing hypothesis: GetGameObject resolves late)")
time.sleep(45)
perc2 = call(FEED, "player_perception", {}, timeout=60)
log("post-delay perception ok=%s own oid still 0x%08x: %s" % (perc2.get("ok"), oid, ("0x%08x" % oid) in perc2.get("text", "")))
cast = call(FEED, "player_cast", {"spell_id": SPELL, "multi_class": 0, "domain_level": 0, "meta_type": 0, "flags": 1, "target": oid, "spell_target_type": STT, "timeout": 10}, timeout=60)
log("cast (spell %d, target=0x%08x, spell_target_type=%d): %s" % (SPELL, oid, STT, json.dumps(cast)[:400]))
time.sleep(2)
# creature pointer from the tap CALL line for this cast
creature = None
for ln in tap_lines_since(mark, lambda l: "CALL AddCastSpellActions" in l):
    m = re.search(r"creature=0x([0-9a-fA-F]+)", ln)
    if m:
        creature = m.group(1)
if creature:
    log("creature pointer from tap: 0x%s" % creature)
    with open(TARGETFILE, "w") as f:
        f.write("0x%s\n" % creature)
else:
    log("WARN: no AddCastSpellActions CALL line in tap window")
aq4lines = tap_lines_since(mark, lambda l: ("AQADD" in l or "AQFRONT" in l or "AQEXIT" in l or "AICAST" in l or "AIITEMCAST" in l))
ours = [l for l in aq4lines if creature and ("cre=0x%s" % creature) in l]
log("AQ3 lines total=%d ours(cre=0x%s)=%d" % (len(aq4lines), creature, len(ours)))
for ln in ours:
    log("  OURS " + ln)
if len(aq4lines) > len(ours):
    log("  (first 10 non-ours AQ3 lines:)")
    for ln in [l for l in aq4lines if l not in ours][:10]:
        log("  OTHER " + ln)
time.sleep(3)
log("DUMP 1 (+5s):")
for ln in trigger_dump():
    log("  " + ln)
time.sleep(20)
log("DUMP 2 (+25s):")
for ln in trigger_dump():
    log("  " + ln)
perc = call(FEED, "player_perception", {})
log("watch +30s: 22 in ring: %s" % ("[feedback 22]" in perc.get("text", "")))
log("TAP DELTA after cast (non-PUMP):")
delta = tap_lines_since(mark, lambda l: ("CALL " in l or "RET " in l or "handler=input" in l or "dispatch" in l or "AQEXIT" in l or "AICAST" in l) and "PUMP" not in l and "AQADD" not in l and "AQFRONT" not in l)
log("\n".join(delta) if delta else "(no tap lines in window)")
disc = call(FEED, "player_disconnect", {}, timeout=60)
log("disconnect: %s" % json.dumps(disc)[:150])
off = gdb_cmd("python aq3_off()", "aq3 trace OFF")
log("disarm: %s" % ("OK" if off else "TIMEOUT (check tap log)"))
time.sleep(65)
log("bic after (+65s, post-reap): %s" % bic_state())
log("DONE")
