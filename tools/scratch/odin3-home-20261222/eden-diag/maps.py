import struct,sys
d=open(sys.argv[1],'rb').read()
PC=int(sys.argv[2],16)
phoff=struct.unpack_from('<Q',d,0x20)[0]; phents=struct.unpack_from('<H',d,0x36)[0]; phnum=struct.unpack_from('<H',d,0x38)[0]
files=[]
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
        if ntype==0x46494c45:
            cnt,pgsz=struct.unpack_from('<QQ',de,0)
            ents=[struct.unpack_from('<QQQ',de,16+i*24) for i in range(cnt)]
            names=de[16+cnt*24:].split(b'\0')
            for i,(s,e,fo) in enumerate(ents):
                files.append((s,e,fo,names[i].decode('latin1','replace') if i<len(names) else '?'))
print('== biggest file-backed mappings ==')
for s,e,fo,nm in sorted(files,key=lambda x:-(x[1]-x[0]))[:8]:
    print(f'{e-s:>12,}  {s:#x}  {nm}')
print('== the pc mapping, full name ==')
for s,e,fo,nm in files:
    if s<=PC<e:
        print(f'  size={e-s:#x} start={s:#x} file_off={fo:#x} name={nm!r}')
