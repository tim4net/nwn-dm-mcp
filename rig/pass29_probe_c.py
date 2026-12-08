#!/usr/bin/env python3
"""Pass-29 probe C: raw context around the SetObjectID sites + stack slots.

Prints:
 1. OnApplyDamage prologue (first 40 insns) -- which register holds the
    CNWSObject* arg1 (%rdi) and the CGameEffect* arg2 (%rsi).
 2. Raw insns around each SetObjectID call site (0x51ddb5, 0x51ddc6,
    0x51e5e6, 0x51e5f7, 0x51ea11) -- 35 insns back, 5 forward.
 3. Every store to -0x100(%rbp) and -0x104(%rbp) with 12 insns of context.
 4. Every assignment to %r14 in the function.
"""
import re
import subprocess

BIN = "/home/saskia/binwork/nwserver"
START, STOP = 0x51D8E0, 0x51EFB0

out = subprocess.run(
    ["objdump", "-d", f"--start-address={START:#x}",
     f"--stop-address={STOP:#x}", BIN],
    capture_output=True, text=True).stdout
pat = re.compile(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$")
insns = []
for ln in out.splitlines():
    m = pat.match(ln)
    if m:
        insns.append((int(m.group(1), 16), m.group(2).strip()))
idx = {a: i for i, (a, _) in enumerate(insns)}


def show(a0, back, fwd, label):
    print(f"--- {label} ---")
    i = idx[a0]
    for k in range(max(0, i - back), min(len(insns), i + fwd + 1)):
        a, t = insns[k]
        mark = ">>>" if a == a0 else "   "
        print(f"{mark} {a:#x}: {t}")
    print()


print("=== prologue (first 40 insns) ===")
for a, t in insns[:40]:
    print(f"    {a:#x}: {t}")
print()

for site in (0x51DDB5, 0x51DDC6, 0x51E5E6, 0x51E5F7, 0x51EA11):
    show(site, 35, 5, f"SetObjectID call@{site:#x}")

print("=== stores to -0x100(%rbp) / -0x104(%rbp) ===")
for i, (a, t) in enumerate(insns):
    if "-0x100(%rbp)" in t or "-0x104(%rbp)" in t:
        if "mov" in t and (",-0x10" in t):
            print(f"--- store {a:#x}: {t}")
            for k in range(max(0, i - 12), min(len(insns), i + 3)):
                aa, tt = insns[k]
                mark = ">>>" if aa == a else "   "
                print(f"{mark} {aa:#x}: {tt}")
            print()

print("=== assignments to %r14 ===")
for a, t in insns:
    if re.search(r"%r14\b", t) and ("mov" in t or "lea" in t):
        print(f"{a:#x}: {t}")
