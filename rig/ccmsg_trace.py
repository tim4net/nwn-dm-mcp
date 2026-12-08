#!/usr/bin/env python3
"""Pass-28 analysis of SendServerToPlayerCCMessage (0x5b85a0-0x5ba920).

Reads /tmp/ccmsg_full_1105.asm (objdump -d of the spike binary copy).
Goals:
 1. For every SendServerToPlayerMessage call site in the function, recover
    the (major, minor) immediates and the GetInteger indices written on the
    path into it.
 2. Map the GetInteger(9) strref decision tree (cmp immediates after the
    GetInteger(9) calls).
 3. Trace the control flow backward from the (18,3) send site at 0x5b9ef0:
    which basic block it lives in, which jumps target that block, and which
    Write* calls execute on that path, in order.
"""
import re

ASM = "/tmp/ccmsg_full_1105.asm"
pat = re.compile(r"^\s*([0-9a-f]+):\t[0-9a-f ]+\t(.*)$")

insns = []
for ln in open(ASM):
    m = pat.match(ln)
    if m:
        insns.append((int(m.group(1), 16), m.group(2).strip()))
by_addr = {a: t for a, t in insns}
idx = {a: i for i, (a, _) in enumerate(insns)}

SEND = "5ad5d0"
GETINT = "3f84b0"
WRITE_CALLS = {
    "3fa390": "WriteINT", "3fa420": "WriteBOOL", "3fa040": "WriteBYTE",
    "3fa4e0": "WriteDWORD", "3fa450": "WriteWORD", "3fa300": "WriteSHORT",
    "3fa1f0": "WriteSigned", "3fa570": "WriteINT64", "3fa9e40": "WriteDWORD64",
    "3faaf0": "WriteCExoString", "3faaa0": "WriteCResRef",
    "3fa600": "WriteFLOAT", "3fa710": "WriteFLOAT3", "3fa880": "WriteDOUBLE",
    "3fa960": "WriteDOUBLE3", "3fa9ed0": "WriteUnsigned", "3fa120": "WriteBits",
    "3fa0e0": "WriteType", "543360": "WriteOBJECTIDServer",
    "3fa190": "CreateWriteMessage", "3fac40": "GetWriteMessage",
    "3f84b0": "GetInteger", "3f8660": "GetObjectID", "3f8580": "GetFloat",
    "3f8730": "GetString",
}


def back_imm(i, reg, window=20):
    """Find the most recent mov $imm,%reg before insns[i]."""
    for j in range(max(0, i - window), i):
        m = re.match(r"mov\s+\$0x([0-9a-f]+),%" + reg, insns[j][1])
        if m:
            return int(m.group(1), 16)
    return None


print("=== SendServerToPlayerMessage sites in CCMessage ===")
for i, (a, t) in enumerate(insns):
    if "call" in t and SEND in t:
        major = back_imm(i, "edx")
        minor = back_imm(i, "ecx")
        print(f"send@{a:#x} major={major} minor={minor}")

print()
print("=== GetInteger(9) calls + following cmp immediates ===")
for i, (a, t) in enumerate(insns):
    if "call" in t and GETINT in t:
        gi = back_imm(i, "esi")
        if gi == 9:
            # next few insns: cmp $imm,%eax / test / je
            following = []
            for j in range(i + 1, min(len(insns), i + 6)):
                following.append(f"{insns[j][0]:#x}: {insns[j][1]}")
            print(f"GetInteger(9)@{a:#x} -> " + " | ".join(following))

print()
print("=== all GetInteger indices called in the function (counts) ===")
from collections import Counter
c = Counter()
for i, (a, t) in enumerate(insns):
    if "call" in t and GETINT in t:
        gi = back_imm(i, "esi")
        c[gi] += 1
print(sorted(c.items(), key=lambda kv: (kv[0] is None, kv[0])))

print()
print("=== jumps targeting the block containing 0x5b9ef0 ===")
# basic block start: walk back from 0x5b9ef0 until a jump/call/ret or a
# jump target. First find all jump targets.
targets = {}
for a, t in insns:
    m = re.match(r"(j\w+|call)\s+([0-9a-f]+)", t)
    if m:
        tgt = int(m.group(2), 16)
        targets.setdefault(tgt, []).append(a)
# walk back from 0x5b9ef0 to the block start (previous control transfer)
start = idx[0x5b9ef0]
j = start
while j > 0:
    pa, pt = insns[j - 1]
    if re.match(r"(j\w+|ret|call)", pt) or pa in targets:
        break
    j -= 1
block_start = insns[j][0]
print(f"block containing 0x5b9ef0 starts at {block_start:#x}")
print(f"jumps into {block_start:#x}: " +
      ", ".join(f"{s:#x}" for s in targets.get(block_start, [])))
print(f"--- instructions {block_start:#x} .. 0x5b9ef0 ---")
for k in range(j, idx[0x5b9ef0] + 1):
    a, t = insns[k]
    print(f"  {a:#x}: {t}")
