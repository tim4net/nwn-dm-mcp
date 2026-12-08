#!/usr/bin/env python3
"""Pass-29 probe B: OnApplyDamage full disassembly + SetObjectID arg trace.

OnApplyDamage @0x51d8e0..0x51efb0 (CNWSEffectListHandler::OnApplyDamage
(CNWSObject*, CGameEffect*, int)).

For every CNWCCMessageData::SetObjectID call (0x3f8680) in the function:
  - recover the index (2nd arg, %esi) and the value source (3rd arg, %edx)
    by walking back through the movs that set them.
Also list every `mov 0x8(%reg),%reg` load in the function and its consumers,
and every call whose return value (%eax) feeds a SetObjectID value.
"""
import re
import subprocess

BIN = "/home/saskia/binwork/nwserver"
START, STOP = 0x51D8E0, 0x51EFB0
SETOID = 0x3F8680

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
by_addr = {a: t for a, t in insns}
idx = {a: i for i, (a, _) in enumerate(insns)}
print(f"instructions in OnApplyDamage: {len(insns)} "
      f"({insns[0][0]:#x}..{insns[-1][0]:#x})")

# ---- register back-trace: find the last writer of %reg before insns[i] ----
MOV_RE = re.compile(r"mov\s+(?:\$0x([0-9a-f]+),)?%([a-z0-9]+),%([a-z0-9]+)$")
LEA_RE = re.compile(r"lea\s+(-?0x[0-9a-f]+)?\((%[a-z0-9]+)?\),%([a-z0-9]+)$")
REG32 = {"eax": "rax", "ebx": "rbx", "ecx": "rcx", "edx": "rdx",
         "esi": "rsi", "edi": "rdi", "ebp": "rbp", "esp": "rsp",
         "r8d": "r8", "r9d": "r9", "r10d": "r10", "r11d": "r11",
         "r12d": "r12", "r13d": "r13", "r14d": "r14", "r15d": "r15"}
REG64 = {v: k for k, v in REG32.items()}


def norm(r):
    return REG32.get(r, r)


def trace_reg(i, reg, depth=0):
    """Walk back from insns[i] to find how %reg got its value."""
    reg = norm(reg)
    for j in range(i - 1, max(0, i - 60), -1):
        a, t = insns[j]
        m = MOV_RE.match(t)
        if m and norm(m.group(3)) == reg:
            if m.group(1) is not None:
                return f"{a:#x}: mov ${m.group(1)} -> %{reg} (immediate)"
            src = norm(m.group(2))
            if src == reg:
                continue
            inner = trace_reg(j, src, depth + 1) if depth < 4 else "..."
            return f"{a:#x}: mov %{src} -> %{reg}; {inner}"
        m2 = LEA_RE.match(t)
        if m2 and norm(m2.group(3)) == reg:
            return f"{a:#x}: lea {t}"
        # a call clobbers rax; if reg is rax, the call is the source
        if reg == "rax" and "call" in t:
            return f"{a:#x}: call -> %rax: {t}"
        # memory load into reg
        mm = re.match(r"mov\s+(-?0x[0-9a-f]+)?\(%([a-z0-9]+)\),%([a-z0-9]+)$", t)
        if mm and norm(mm.group(3)) == reg:
            return (f"{a:#x}: load {mm.group(1) or ''}(%{mm.group(2)}) "
                    f"-> %{reg}")
    return f"(no writer found in 60 insns before {insns[i][0]:#x})"


print()
print("=== SetObjectID (0x3f8680) call sites in OnApplyDamage ===")
for i, (a, t) in enumerate(insns):
    if "call" in t and f"{SETOID:x}" in t:
        # index in %esi, value in %edx, this in %rdi
        idx_src = trace_reg(i, "esi")
        val_src = trace_reg(i, "edx")
        this_src = trace_reg(i, "rdi")
        print(f"--- call@{a:#x}")
        print(f"    this(%rdi): {this_src}")
        print(f"    index(%esi): {idx_src}")
        print(f"    value(%edx): {val_src}")

print()
print("=== mov 0x8(%reg),%reg loads in OnApplyDamage ===")
for a, t in insns:
    m = re.match(r"mov\s+0x8\(%([a-z0-9]+)\),%([a-z0-9]+)", t)
    if m:
        print(f"{a:#x}: {t}")

print()
print("=== all calls in OnApplyDamage (targets) ===")
from collections import Counter
c = Counter()
for a, t in insns:
    m = re.match(r"call\s+([0-9a-f]+)", t)
    if m:
        c[m.group(1)] += 1
for tgt, n in sorted(c.items()):
    print(f"  {tgt} x{n}")
