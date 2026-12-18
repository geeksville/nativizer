#!/usr/bin/env python3
"""Disassemble a region of the core dump at an address (arm64), via readcore.py. MLR_CORE=<core> ./disarm.py 0xADDR [N]"""
import sys, struct, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from readcore import read
from capstone import Cs, CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN

start = int(sys.argv[1], 0)
n = int(sys.argv[2], 0)
data = read(start, n)
md = Cs(CS_ARCH_ARM64, CS_MODE_LITTLE_ENDIAN)
md.detail = False
for insn in md.disasm(data, start):
    mark = ""
    if insn.address == 0xffff5967fcc8:
        mark = "   <-- LR (return addr)"
    if insn.address == 0xffff5967fcc4:
        mark = "   <-- call"
    print(f"{insn.address:#014x}: {insn.mnemonic:<10} {insn.op_str}{mark}")
