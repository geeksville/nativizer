#!/usr/bin/env python3
"""Write a region of the core dump at an address to stdout (bytes), via readcore.py. MLR_CORE=<core> ./extract.py 0xADDR N"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from readcore import read
va = int(sys.argv[1], 0); n = int(sys.argv[2], 0)
data = read(va, n)
sys.stdout.buffer.write(data)
