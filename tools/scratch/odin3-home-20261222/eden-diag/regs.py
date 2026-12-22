import struct,sys
d=open(sys.argv[1],'rb').read()
phoff=struct.unpack_from('<Q',d,0x20)[0]; phents=struct.unpack_from('<H',d,0x36)[0]; phnum=struct.unpack_from('<H',d,0x38)[0]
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
        if ntype==1 and len(de)>=336:
            r=struct.unpack_from('<34Q',de,112)
            if r[32]==int(sys.argv[2],16):
                print(' '.join(f'x{i}={r[i]:#x}' for i in range(0,31)))
                print(f'sp={r[31]:#x} pc={r[32]:#x} pstate={r[33]:#x}')
