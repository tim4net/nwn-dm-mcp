#!/usr/bin/env python3
"""Lane 1 verification run 2 (Dec 7 2026): rest proof + Color Spray form dig.
Run 1 verdicts: 102 via deployed tool SPENT (deterministic path works);
24 flags=1 self-target STT43 silent no-spend x2; rest cycle unproven
(lobby stall + fb19 miss). This run:
  R: fresh login, rest, logout -> bic must show 102 Ready=1 (re-ready).
  E: fresh login, cast 102 (control, expect spent), then 24 dig:
     flags=2 ground position STT43; on fb22 retry STT58; if silent try
     flags=0 STT43. Logout -> bic.
  F: fresh login, rest, cast 102 same login, logout -> bic.
Seat-side evidence only: no gdb, no tap, no spike restart.
"""
import json, time, urllib.request, hashlib, os, subprocess, sys, re

FEED = "http://127.0.0.1:8800/call"
DMFEED = "http://127.0.0.1:8795/call"
BIC = "/home/saskia/nwn-spike/servervault/EG4JTAPD/glimmer.bic"
BIC_SPELLS = "/home/saskia/nwn-dm-mcp/rig/bic_spells.py"
LOG = "/tmp/lane1-verify2.log"
STONE_POS = [35.41, 47.39, 0.0]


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
    for cycle in range(3):
        r = {}
        for attempt in range(5):
            r = call(FEED, "player_connect", {}, timeout=120)
            log("%s connect cycle %d attempt %d: %s" %
                (tag, cycle, attempt + 1, json.dumps(r)[:160]))
            if r.get("ok"):
                break
            time.sleep(30)
        oid = get_oid()
        log("%s own oid: %s" % (tag, ("0x%08x" % oid) if oid else "NONE"))
        if oid:
            return oid
        call(FEED, "player_disconnect", {}, timeout=60)
        time.sleep(25)
    return None


def watch(fid, seconds):
    t0 = time.time()
    while time.time() - t0 < seconds:
        perc = call(FEED, "player_perception", {}, timeout=60)
        if ("[feedback %d]" % fid) in perc.get("text", ""):
            return True
        time.sleep(3)
    return False


def do_cast(tag, spell, oid, stt, flags, target=None, position=None):
    args = {"spell_id": spell, "multi_class": 0, "domain_level": 0,
            "meta_type": 0, "flags": flags, "spell_target_type": stt,
            "timeout": 10}
    if target is not None:
        args["target"] = target
    if position is not None:
        args["position"] = position
    cast = call(FEED, "player_cast", args, timeout=180)
    log("%s cast spell=%d stt=%d flags=%d: %s" %
        (tag, spell, stt, flags, json.dumps(cast)[:900]))
    fb22 = watch(22, 12)
    log("%s cast spell=%d flags=%d feedback22: %s" % (tag, spell, flags, fb22))
    return cast, fb22


def do_rest(tag):
    rest = call(FEED, "player_rest", {"timeout": 10}, timeout=60)
    log("%s rest: %s" % (tag, json.dumps(rest)[:900]))
    fb19 = watch(19, 60)
    log("%s rest feedback19 seen: %s" % (tag, fb19))
    perc = call(FEED, "player_perception", {}, timeout=60)
    texts = [l for l in perc.get("text", "").splitlines()
             if "est" in l or "feedback" in l]
    log("%s post-rest perception lines: %s" % (tag, texts[:8]))
    return fb19


def disconnect(tag):
    disc = call(FEED, "player_disconnect", {}, timeout=60)
    log("%s disconnect: %s" % (tag, json.dumps(disc)[:150]))
    time.sleep(65)
    log("%s bic: %s" % (tag, bic_state()))


def main():
    log("START lane1 verify2; bic at start: %s" % bic_state())
    call(FEED, "player_disconnect", {}, timeout=60)
    time.sleep(5)

    # Phase R: rest re-ready proof (102 is Ready=0 going in)
    oid = connect("R")
    if oid:
        do_rest("R")
    disconnect("R")

    # Phase E: control cast 102 + Color Spray form dig
    oid = connect("E")
    if oid:
        do_cast("E", 102, oid, 43, 1, target=oid)
        _, fb = do_cast("E", 24, oid, 43, 2, position=STONE_POS)
        if fb:
            log("E 24 flags=2 STT43 drew fb22 (validation taken, WORD wrong); retry STT58")
            do_cast("E", 24, oid, 58, 2, position=STONE_POS)
        else:
            log("E 24 flags=2 STT43 silent; trying flags=0 self form STT43")
            do_cast("E", 24, oid, 43, 0)
    disconnect("E")

    # Phase F: same-login rest -> cast
    oid = connect("F")
    if oid:
        do_rest("F")
        time.sleep(5)
        do_cast("F", 102, oid, 43, 1, target=oid)
    disconnect("F")

    log("DONE lane1 verify2")


if __name__ == "__main__":
    main()
