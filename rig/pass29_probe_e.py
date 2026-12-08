#!/usr/bin/env python3
"""Pass-29 probe E: CNWSObject+0x8 is the object ID (m_idSelf).

 1. CNWSObject ctor @0x56f1e0: where does its unsigned-int arg (%esi)
    get stored? Expect +0x8.
 2. CNWSCreature ctor @0x482fb0: does it forward its unsigned-int arg to
    the base ctor?
 3. Binary-wide: every store `mov %reg,0x8(%reg)` -- who writes +0x8?
 4. Binary-wide: every `mov $0x7fffffff` immediate -- the descending ID
    allocator base; enclosing function names.
"""
import re
import subprocess

BIN = "/home/saskia/binwork/nwserver"


def nm():
    out = subprocess.run(["nm", "-C", BIN], capture_output=True,
                         text=True).stdout
    syms = []
    for ln in out.splitlines():
        parts = ln.split(None, 2)
        if len(parts) == 3 and parts[1] in "TtWw":
            try:
                syms.append((int(parts[0], 16), parts[2]))
            except ValueError:
                pass
    syms.sort()
    return syms


SYMS = nm()


def enclosing(addr):
    best = None
    for a, n in SYMS:
        if a <= addr:
            best = (a, n)
        else:
            break
    return best


def dis(start, stop):
    out = subprocess.run(
        ["objdump", "-d", f"--start-address={start:#x}",
         f"--stop-address={stop:#x}", BIN],
        capture_output=True, text=True).stdout
    pat = re.compile(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$")
    ins = []
    for ln in out.splitlines():
        m = pat.match(ln)
        if m:
            ins.append((int(m.group(1), 16), m.group(2).strip()))
    return ins


print("=== CNWSObject ctor @0x56f1e0 (first 60 insns) ===")
for a, t in dis(0x56F1E0, 0x56F400)[:60]:
    print(f"    {a:#x}: {t}")

print()
print("=== CNWSCreature ctor @0x482fb0 (first 40 insns) ===")
for a, t in dis(0x482FB0, 0x483100)[:40]:
    print(f"    {a:#x}: {t}")
