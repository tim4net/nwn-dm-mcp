#!/usr/bin/env python3
"""Pass-29 probe A: symbol anchors for the (18,3) residual.

Residual from pass 28 (INTERACT.md twenty-eighth pass): the exact semantic
of creature+0x8 (OID1's field) and the SetObjectID(0) value's source (set
before the dumped range) are not yet tied to named entities.

This probe prints:
 1. The CCMessageData::SetObjectID symbol address + OnApplyDamage neighbours.
 2. The next text symbol after OnApplyDamage @0x51d8e0 (function end).
 3. Any existing /tmp objdump dumps to reuse.
"""
import os
import subprocess

BIN = "/home/saskia/binwork/nwserver"
out = subprocess.run(["nm", "-C", BIN], capture_output=True, text=True).stdout
for ln in out.splitlines():
    low = ln.lower()
    if ("setobjectid" in low or "onapplydamage" in low
            or "broadcastdamagedata" in low or "ccmessagedata" in low):
        print(ln)
print("--- syms 0x51d000..0x51f000 ---")
syms = []
for ln in out.splitlines():
    parts = ln.split(None, 2)
    if len(parts) == 3 and parts[1] in "TtWw":
        try:
            syms.append((int(parts[0], 16), parts[2]))
        except ValueError:
            pass
syms.sort()
for a, n in syms:
    if 0x51d000 <= a <= 0x51f000:
        print(f"{a:#x} {n}")
# next symbol after 0x51d8e0
nxt = [s for s in syms if s[0] > 0x51d8e0]
print("--- OnApplyDamage end (next sym) ---")
print(f"{nxt[0][0]:#x} {nxt[0][1]}" if nxt else "none")
print("--- /tmp .asm dumps ---")
print([f for f in os.listdir("/tmp") if f.endswith(".asm")][:20])
