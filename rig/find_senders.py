#!/usr/bin/env python3
"""Census of SendServerToPlayerMessage call sites (INTERACT.md pass 27).

Every server->player game message goes through
CNWSMessage::SendServerToPlayerMessage(player, major, minor, buf, len)
at 0x5ad5d0 (the only other direct CNetLayer::SendMessageToPlayer caller
is SendServerToServerAdminMessage, 0x687a0e -- server-admin traffic,
0x53-prefixed, not player traffic). The major/minor are passed as
immediates in %edx/%ecx just before the call, so this script disassembles
the spike binary copy and recovers the (major, minor) pair for every call
site -- the authoritative list of which (major, minor) pairs the server
can emit at all. Sites where the minor rides in a register (not an
immediate) are reported as minor=None.

Run on xps-1: python3 rig/find_senders.py [binary]
Default binary: /home/saskia/binwork/nwserver (the spike binary copy).
"""
import os
import re
import subprocess
import sys

BINARY = sys.argv[1] if len(sys.argv) > 1 else os.environ.get(
    "NWNSERVER", "/home/saskia/binwork/nwserver")
TARGET = "5ad5d0"  # SendServerToPlayerMessage


def main():
    out = subprocess.run(["objdump", "-d", BINARY],
                         capture_output=True, text=True).stdout
    pat = re.compile(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$")
    insns = []
    for ln in out.splitlines():
        m = pat.match(ln)
        if m:
            insns.append((int(m.group(1), 16), m.group(2).strip()))
    sites = []
    for i, (addr, text) in enumerate(insns):
        if "call" in text and TARGET in text:
            major = minor = None
            for j in range(max(0, i - 14), i):
                _, t2 = insns[j]
                m1 = re.match(r"mov\s+\$0x([0-9a-f]+),%edx", t2)
                m2 = re.match(r"mov\s+\$0x([0-9a-f]+),%ecx", t2)
                if m1:
                    major = int(m1.group(1), 16)
                if m2:
                    minor = int(m2.group(1), 16)
            sites.append((addr, major, minor))
    print(f"call sites: {len(sites)}")
    for addr, major, minor in sites:
        print(f"call@{addr:#x} major={major} minor={minor}")
    # The pass-27 questions, answered from the census:
    for want_major, want_minor in ((2, 5), (2, 12), (18, 3)):
        hits = [a for a, mj, mn in sites
                if mj == want_major and mn == want_minor]
        print(f"({want_major},{want_minor}) sites: "
              + (", ".join(f"{a:#x}" for a in hits) or "NONE"))
    print("(2,x) sites:",
          ", ".join(f"{a:#x} minor={mn}" for a, mj, mn in sites
                    if mj == 2) or "NONE")


if __name__ == "__main__":
    main()
