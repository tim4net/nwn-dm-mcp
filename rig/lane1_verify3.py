#!/usr/bin/env python3
"""Lane 1 run 3 (Dec 7 2026): memorize-fresh test for Color Spray 24.
Runs 1-2: 102 executes deterministically via the deployed settle tool
(A, E spent); 24 never spends in any form (flags 1/2/0, STT 43) while
102 executes in the same logins. Suspect: the in-memory memorized entry
for 24 (login-built from .bic) is defective; player_memorize rebuilds
the in-memory list (the #15/#16 pattern, and the 00:45 live proof was a
memorize of 102). Same-login A/B:
  control cast 24 (flags=1, STT43) -> memorize 24 slot 0 -> cast 24
  again (flags=1, STT43) -> if silent, cast 24 STT58 -> logout -> bic.
"""
import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"
LOG = "/tmp/lane1-verify3.log"


def log(msg):
    line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
    print(line, flush=True)
    with open(LOG, "a") as f:
        f.write(line + "\n")


def call(feed, tool, args=None, timeout=120):
    body = json.dumps({"tool": tool, "args": args or {}}).encode()
    req = urllib.request.Request(feed, data=body,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except Exception as e:
        return {"ok": False, "tool": tool,
                "error": "%s: %s" % (type(e).__name__, e)}


def bic_state():
    try:
        h = hashlib.md5(open(BIC, "rb").read()).hexdigest()
        out = subprocess.run([sys.executable, BIC_SPELLS, BIC],
                             capture_output=True, text=True, timeout=30)
        spells = " | ".join([l for l in out.stdout.splitlines()
                              if "MemorizedList1" in l])
        return "%s :: %s" % (h, spells)
    except Exception as e:
        return "ERR %s" % e


def get_oid():
    for i in range(8):
        perc = call(FEED, "player_perception", {}, timeout=60)
        m = re.search(r"Own character: Glimmer Beausoleil \(resref glimmer, object 0x([0-9a-fA-F]+)\)",
                      perc.get("text", ""))
        if m:
            return int(m.group(1), 16)
        time.sleep(4)
    dm = call(DMFEED, "dm_roster", {}, timeout=60)
    m = re.search(r"Glimmer Beausoleil - .*object 0x([0-9a-fA-F]+)",
                  dm.get("text", ""))
    if m:
        return int(m.group(1), 16)
    return None


def connect(tag):
    for cycle in range(6):
        r = call(FEED, "player_connect", {}, timeout=120)
        log("%s connect cycle %d: %s" % (tag, cycle, json.dumps(r)[:160]))
        if r.get("ok"):
            oid = get_oid()
            log("%s own oid: %s" % (tag, ("0x%08x" % oid) if oid else "NONE"))
            if oid:
                return oid
        call(FEED, "player_disconnect", {}, timeout=60)
        time.sleep(30)
    return None


def watch22(seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        perc = call(FEED, "player_perception", {}, timeout=60)
        if "[feedback 22]" in perc.get("text", ""):
            return True
        time.sleep(3)
    return False


def do_cast(tag, spell, oid, stt):
    cast = call(FEED, "player_cast",
                {"spell_id": spell, "multi_class": 0, "domain_level": 0,
                 "meta_type": 0, "flags": 1, "target": oid,
                 "spell_target_type": stt, "timeout": 10}, timeout=180)
    log("%s cast spell=%d stt=%d: %s" % (tag, spell, stt,
                                         json.dumps(cast)[:700]))
    fb = watch22(12)
    log("%s cast spell=%d stt=%d feedback22: %s" % (tag, spell, stt, fb))
    return fb


def main():
    log("START lane1 verify3; bic at start: %s" % bic_state())
    call(FEED, "player_disconnect", {}, timeout=60)
    time.sleep(5)
    oid = connect("M")
    if oid:
        do_cast("M-control", 24, oid, 43)
        mem = call(FEED, "player_memorize",
                   {"spell_id": 24, "spell_slot": 0}, timeout=60)
        log("M memorize 24 slot 0: %s" % json.dumps(mem)[:700])
        time.sleep(3)
        fb = do_cast("M-fresh", 24, oid, 43)
        if not fb:
            do_cast("M-fresh58", 24, oid, 58)
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("M disconnect: %s" % json.dumps(disc)[:150])
    time.sleep(65)
    log("M bic: %s" % bic_state())
    log("DONE lane1 verify3")


if __name__ == "__main__":
    main()
