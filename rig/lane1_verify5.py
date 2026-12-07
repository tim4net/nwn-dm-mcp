#!/usr/bin/env python3
"""Lane 1 run 5 (Dec 7 2026): isolation test, 24 FIRST then 102.
  R3: rest login -> both Ready=1 in the bic.
  N3: cast 24 (flags=1 STT43), then cast 102 (flags=1 STT43),
      logout -> bic. Reads: both spent / only 24 / only 102 / none.
"""
import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"
LOG = "/tmp/lane1-verify5.log"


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


def do_cast(tag, spell, oid, stt=43):
    cast = call(FEED, "player_cast",
                {"spell_id": spell, "multi_class": 0, "domain_level": 0,
                 "meta_type": 0, "flags": 1, "target": oid,
                 "spell_target_type": stt, "timeout": 10}, timeout=180)
    log("%s cast spell=%d: %s" % (tag, spell, json.dumps(cast)[:400]))
    time.sleep(5)


def disconnect(tag):
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("%s disconnect: %s" % (tag, json.dumps(disc)[:150]))
    time.sleep(65)
    log("%s bic: %s" % (tag, bic_state()))


def main():
    log("START lane1 verify5; bic at start: %s" % bic_state())
    call(FEED, "player_disconnect", {}, timeout=60)
    time.sleep(5)

    oid = connect("R3")
    if oid:
        rest = call(FEED, "player_rest", {"timeout": 10}, timeout=60)
        log("R3 rest: %s" % json.dumps(rest)[:300])
        time.sleep(20)
    disconnect("R3")

    oid = connect("N3")
    if oid:
        do_cast("N3", 24, oid)
        do_cast("N3", 102, oid)
    disconnect("N3")

    log("DONE lane1 verify5")


if __name__ == "__main__":
    main()
