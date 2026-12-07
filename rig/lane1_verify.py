#!/usr/bin/env python3
"""Lane 1 live verification of PR #25 (20 s cast settle wait), Dec 7 2026.
Drives Lueur (glimmer seat, feed 8800) through the DEPLOYED player_cast
tool only. No gdb, no tap interaction, no spike restart.
Witness: slot consumption in the logout .bic (MemorizedList1 Ready flags).

Phases:
  A: fresh login, cast 102 (STT 43), cast 24 (STT 43; on feedback 22
     retry STT 58), logout, bic read.
  B: fresh login, rest, logout, bic read (re-ready proof).
  C: fresh login, cast 102, cast 24 (STT that worked in A), logout, bic.
  D: fresh login, rest, cast 102 same login, logout, bic.
"""
import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"
LOG = "/tmp/lane1-verify.log"
STT24_OK = [43]  # learned in phase A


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
    dm = call(DMFEED, "dm_perception", {}, timeout=60)
    best = None
    for m in re.finditer(r"Glimmer Beausoleil \(object 0x([0-9a-fA-F]+), class \d+, reported ([\d.]+) s ago\)",
                         dm.get("text", "")):
        oid = int(m.group(1), 16)
        age = float(m.group(2))
        if best is None or age < best[1]:
            best = (oid, age)
    return best[0] if best else None


def watch_feedback(fid, seconds):
    """Poll perception for [feedback <fid>] up to seconds; True if seen."""
    t0 = time.time()
    while time.time() - t0 < seconds:
        perc = call(FEED, "player_perception", {}, timeout=60)
        if ("[feedback %d]" % fid) in perc.get("text", ""):
            return True
        time.sleep(3)
    return False


def connect(tag):
    r = {}
    for attempt in range(5):
        r = call(FEED, "player_connect", {}, timeout=120)
        log("%s connect attempt %d: %s" % (tag, attempt + 1,
                                           json.dumps(r)[:200]))
        if r.get("ok"):
            break
        time.sleep(30)
    oid = get_oid()
    log("%s own oid: %s" % (tag, ("0x%08x" % oid) if oid else "NONE"))
    return oid


def do_cast(tag, spell, oid, stt):
    cast = call(FEED, "player_cast",
                {"spell_id": spell, "multi_class": 0, "domain_level": 0,
                 "meta_type": 0, "flags": 1, "target": oid,
                 "spell_target_type": stt, "timeout": 10}, timeout=180)
    log("%s cast spell=%d stt=%d: %s" % (tag, spell, stt,
                                         json.dumps(cast)[:500]))
    fb22 = watch_feedback(22, 12)
    log("%s cast spell=%d feedback22 seen: %s" % (tag, spell, fb22))
    return cast, fb22


def do_rest(tag):
    rest = call(FEED, "player_rest", {"timeout": 10}, timeout=60)
    log("%s rest: %s" % (tag, json.dumps(rest)[:300]))
    fb19 = watch_feedback(19, 45)
    log("%s rest feedback19 (completion) seen: %s" % (tag, fb19))
    return fb19


def disconnect(tag):
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("%s disconnect: %s" % (tag, json.dumps(disc)[:150]))
    time.sleep(65)
    log("%s bic: %s" % (tag, bic_state()))


def main():
    log("START lane1 verify; bic at start: %s" % bic_state())
    call(FEED, "player_disconnect", {}, timeout=60)
    time.sleep(5)

    # Phase A
    oid = connect("A")
    if oid:
        do_cast("A", 102, oid, 43)
        _, fb22 = do_cast("A", 24, oid, STT24_OK[0])
        if fb22:
            log("A cast 24 STT 43 refused (fb22); retrying STT 58")
            _, fb22b = do_cast("A", 24, oid, 58)
            if not fb22b:
                STT24_OK[0] = 58
            log("A cast 24 STT 58 feedback22 seen: %s" % fb22b)
    disconnect("A")

    # Phase B: rest re-ready proof
    oid = connect("B")
    if oid:
        do_rest("B")
    disconnect("B")

    # Phase C: casts after the rest cycle
    oid = connect("C")
    if oid:
        do_cast("C", 102, oid, 43)
        do_cast("C", 24, oid, STT24_OK[0])
    disconnect("C")

    # Phase D: same-login rest -> cast
    oid = connect("D")
    if oid:
        do_rest("D")
        time.sleep(5)
        do_cast("D", 102, oid, 43)
    disconnect("D")

    log("DONE lane1 verify; STT24 used: %d" % STT24_OK[0])


if __name__ == "__main__":
    main()
