import struct,sys
d=open(sys.argv[1],'rb').read()
phoff=struct.unpack_from('<Q',d,0x20)[0]; phents=struct.unpack_from('<H',d,0x36)[0]; phnum=struct.unpack_from('<H',d,0x38)[0]
def printable(b):
    return ''.join(chr(c) if 32<=c<127 else '.' for c in b)
for i in range(phnum):
    o=phoff+i*phents
    t,fl=struct.unpack_from('<II',d,o)
    off,va,pa,fsz,msz,al=struct.unpack_from('<QQQQQQ',d,o+8)
    if t!=4: continue
    p=off; end=off+fsz
    while p+12<=end:
        namesz,descsz,ntype=struct.unpack_from('<III',d,p); p+=12
        nm=d[p:p+namesz].rstrip(b'\0'); p+=(namesz+3)//4*4
        de=d[p:p+descsz]; p+=(descsz+3)//4*4
        if ntype==1 and nm==b'CORE' and len(de)>=336:
            r=struct.unpack_from('<34Q',de,112)
            tid=struct.unpack_from('<i',de,32)[0]
            mark='CRASH' if r[32]==int(sys.argv[2],16) else '     '
            print(f'{mark} tid={tid:8d} pc={r[32]:#x} x0={r[0]:#x} x18={r[18]:#x} tail={printable(de[380:470])}')
