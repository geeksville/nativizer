# Walk the AArch64 frame-pointer chain of the faulting thread in an ELF core, and
# print the registers, so return addresses can be symbolised against the build's symtab.
import struct, sys
path, want = sys.argv[1], int(sys.argv[2], 16)
d = open(path, 'rb').read()
phoff = struct.unpack_from('<Q', d, 0x20)[0]
phents = struct.unpack_from('<H', d, 0x36)[0]
phnum = struct.unpack_from('<H', d, 0x38)[0]
loads, notes = [], []
for i in range(phnum):
    o = phoff + i * phents
    t, fl = struct.unpack_from('<II', d, o)
    off, va, pa, fsz, msz, al = struct.unpack_from('<QQQQQQ', d, o + 8)
    if t == 1 and off + fsz <= len(d):
        loads.append((off, va, fsz))
    elif t == 4:
        notes.append((off, fsz))
def read(addr, n):
    for off, va, fsz in loads:
        if va <= addr and addr + n <= va + fsz:
            return d[off + (addr - va): off + (addr - va) + n]
    return None
regs = None
for off, fsz in notes:
    p, end = off, off + fsz
    while p + 12 <= end:
        namesz, descsz, ntype = struct.unpack_from('<III', d, p); p += 12
        nm = d[p:p + namesz]; p += (namesz + 3) // 4 * 4
        de = d[p:p + descsz]; p += (descsz + 3) // 4 * 4
        if ntype == 1 and len(de) >= 336:
            r = struct.unpack_from('<34Q', de, 112)
            if r[32] == want:
                regs = r
if regs is None:
    print('thread with that pc not found in the core'); sys.exit(1)
names = ['x%d' % i for i in range(31)] + ['sp', 'pc', 'pstate']
interesting = ['x0', 'x1', 'x2', 'x19', 'x20', 'x21', 'x22', 'x23', 'x24', 'x25', 'x26', 'x27', 'x28', 'fp', 'lr', 'sp', 'pc']
print('faulting thread registers:')
for i, n in enumerate(names):
    key = 'fp' if n == 'x29' else ('lr' if n == 'x30' else n)
    if key in interesting:
        print(f'  {key:6s} = {regs[i]:#018x}')
fp = regs[29]
print('frame chain:')
for i in range(14):
    mem = read(fp, 16)
    if mem is None:
        print(f'  frame {i}: fp={fp:#x}  (stack not present in this truncated core)'); break
    prev, ret = struct.unpack('<QQ', mem)
    print(f'  frame {i}: fp={fp:#x} next={prev:#x} ret={ret:#x}')
    if prev <= fp or prev - fp > 0x100000:
        break
    fp = prev
