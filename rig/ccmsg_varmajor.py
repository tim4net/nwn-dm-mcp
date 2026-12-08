#!/usr/bin/env python3
# Enumerate SendServerToPlayerMessage (0x5ad5d0) call sites where the MAJOR
# (%edx) is NOT an immediate -- i.e. variable-major sites -- and report the
# enclosing function plus the last few instructions before the call, so we
# can tell whether any of them can send major 18 (and hence a variable
# minor-3). Also list every site where %edx immediate == 0x12, for the
# record.
import re, subprocess
asm = subprocess.run(
    ["objdump", "-d", "/home/saskia/binwork/nwserver"],
    capture_output=True, text=True).stdout
lines = asm.splitlines()
# find call sites to 5ad5d0
call_re = re.compile(r"^\s*([0-9a-f]+):\s+.*call\s+.*5ad5d0")
imm_re = re.compile(r"mov\s+\$0x([0-9a-f]+),%edx")
func_re = re.compile(r"^([0-9a-f]+) <([^>]+)>:")
cur_func = "?"
var_major = []
imm18 = []
for i, ln in enumerate(lines):
    m = func_re.match(ln)
    if m:
        cur_func = m.group(2)
    if call_re.search(ln):
        addr = call_re.search(ln).group(1)
        # look back up to 12 lines for a mov $imm,%edx
        imm = None
        ctx = []
        for j in range(max(0, i-12), i):
            ctx.append(lines[j].strip())
            mm = imm_re.search(lines[j])
            if mm:
                imm = mm.group(1)
        if imm is None:
            var_major.append((addr, cur_func, ctx))
        elif int(imm, 16) == 0x12:
            imm18.append((addr, cur_func))
print("=== variable-major SendServerToPlayerMessage sites: %d ===" % len(var_major))
for addr, func, ctx in var_major:
    print("call@%s enclosing=%s" % (addr, func))
    for c in ctx[-6:]:
        print("    " + c)
print("=== immediate-major-18 sites: %d ===" % len(imm18))
for addr, func in imm18:
    print("call@%s enclosing=%s" % (addr, func))
