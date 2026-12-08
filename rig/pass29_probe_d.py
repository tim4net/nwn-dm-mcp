#!/usr/bin/env python3
"""Pass-29 probe D: name the two fields.

(a) CNWSObject+0x8: find getters that return it, the CNWSObject ctor,
    stores to +0x8, and the 0x7fffffff-descending ID allocator.
(b) CGameEffect+0x18: find getters that return it (GetCreator?),
    the SetCreator body (0x512390), and stores to +0x18.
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


print("=== CGameEffect getters (nm) ===")
for a, n in SYMS:
    if n.startswith("CGameEffect::") and ("Get" in n or "Set" in n):
        print(f"{a:#x} {n}")

print()
print("=== CNWSObject getters incl. GetID/GetObjectID (nm) ===")
for a, n in SYMS:
    if n.startswith("CNWSObject::") and ("Get" in n or "Set" in n or "ID" in n):
        print(f"{a:#x} {n}")

print()
print("=== CGameEffect::SetCreator body (0x512390) ===")
for a, t in dis(0x512390, 0x5123E0):
    print(f"    {a:#x}: {t}")

print()
print("=== CNWSObject ctor candidates (nm) ===")
for a, n in SYMS:
    if n.startswith("CNWSObject::CNWSObject") or n.startswith("CNWSCreature::CNWSCreature"):
        print(f"{a:#x} {n}")
