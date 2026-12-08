#!/usr/bin/env python3
"""Pass-28: callers of SendServerToPlayerCCMessage (0x5b85a0).

Recover the minor argument (3rd param, %edx) at each call site, with the
enclosing function. The minor-3 caller determines what CCMessageData the
(18,3) carries -- the values behind DWORDs 0x80000000 / -78 and the loop.
"""
import re
import subprocess

BIN = "/home/saskia/binwork/nwserver"

syms = []
out = subprocess.run(["nm", "-C", BIN], capture_output=True,
                     text=True).stdout
for ln in out.splitlines():
    parts = ln.split(None, 2)
    if len(parts) == 3 and parts[1] in "TtWw":
        try:
            syms.append((int(parts[0], 16), parts[2]))
        except ValueError:
            pass
syms.sort()


def enclosing(addr):
    best = None
    for a, n in syms:
        if a <= addr:
            best = (a, n)
        else:
            break
    return best


out = subprocess.run(["objdump", "-d", BIN], capture_output=True,
                     text=True).stdout
pat = re.compile(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$")
insns = []
for ln in out.splitlines():
    m = pat.match(ln)
    if m:
        insns.append((int(m.group(1), 16), m.group(2).strip()))

TARGET = "5b85a0"


def back_imm(i, reg, window=25):
    for j in range(max(0, i - window), i):
        m = re.match(r"mov\s+\$0x([0-9a-f]+),%" + reg, insns[j][1])
        if m:
            return int(m.group(1), 16)
    return None


print("=== call sites of SendServerToPlayerCCMessage ===")
for i, (a, t) in enumerate(insns):
    if "call" in t and TARGET in t:
        minor = back_imm(i, "edx")
        enc = enclosing(a)
        name = enc[1].split("(")[0] if enc else "?"
        print(f"call@{a:#x} minor={minor} enclosing={name}")
