# Identify which mapping a crash PC belongs to, from an ELF core dump.
import struct, sys
path=sys.argv[1]; PC=int(sys.argv[2],16)
d=open(path,'rb').read()
assert d[:4]==b'\x7fELF' and d[4]==2, 'not ELF64'
phoff=struct.unpack_from('<Q',d,0x20)[0]; phents=struct.unpack_from('<H',d,0x36)[0]; phnum=struct.unpack_from('<H',d,0x38)[0]
segs=[]
for i in range(phnum):
    o=phoff+i*phents
    t,fl=struct.unpack_from('<II',d,o)
    off,va,pa,fsz,msz,al=struct.unpack_from('<QQQQQQ',d,o+8)
    segs.append((t,fl,off,va,fsz,msz))
def notes(off,size):
    out=[];p=off;end=off+size
    while p+12<=end:
        namesz,descsz,ntype=struct.unpack_from('<III',d,p); p+=12
        nm=d[p:p+namesz].rstrip(b'\0'); p+=(namesz+3)//4*4
        de=d[p:p+descsz]; p+=(descsz+3)//4*4
        out.append((ntype,nm,de))
    return out
files=[]
for (t,fl,off,va,fsz,msz) in segs:
    if t!=4: continue
    for (ntype,nm,de) in notes(off,fsz):
        if ntype==0x46494c45:
            cnt,pgsz=struct.unpack_from('<QQ',de,0)
            base=16+8*2-16
            ents=[struct.unpack_from('<QQQ',de,16+i*24) for i in range(cnt)]
            names=de[16+cnt*24:].split(b'\0')
            for i,(s,e,fo) in enumerate(ents):
                files.append((s,e,fo,names[i].decode(errors='replace') if i<len(names) else '?'))
print('mappings:',len(files))
hits=[f for f in files if f[0]<=PC<f[1]]
for (s,e,fo,nm) in hits:
    print(f'PC {PC:#x} -> {nm}  base={s:#x} size={e-s:#x} file_off={fo:#x} -> {nm}+{PC-s+fo:#x}')
if not hits:
    print(f'PC {PC:#x} is NOT in any file-backed mapping (anonymous/JIT)')
    for (t,fl,off,va,fsz,msz) in segs:
        if t==1 and va<=PC<va+msz:
            print(f'  in PT_LOAD va={va:#x} memsz={msz:#x} filesz={fsz:#x} flags={fl:#x}')
# faulting thread regs + stack scan
for (t,fl,off,va,fsz,msz) in segs:
    if t!=4: continue
    for (ntype,nm,de) in notes(off,fsz):
        if ntype!=1: continue
        if len(de)<336: continue
        regs=struct.unpack_from('<34Q',de,112)
        pc=regs[32]
        if pc!=PC: continue
        names=['x%d'%i for i in range(31)]+['sp','pc','pstate']
        print('faulting thread registers:')
        for i,n in enumerate(names):
            if n in ('sp','pc','pstate','x8','x9','x10','x19','x20','x21','x22','x23','x24','x25','x26','x27','x28','x29','x30'):
                print(f'  {n:6s} = {regs[i]:#018x}')
        sp=regs[31]
        seg=[s for s in segs if s[0]==1 and s[3]<=sp<s[3]+s[5]]
        if seg:
            _,_,soff,sva,_,smz=seg[0]
            print(f'stack scan from sp={sp:#x}:')
            cnt=0
            for k in range(0,4096,8):
                a=sp+k
                if a+8>sva+smz: break
                v=struct.unpack_from('<Q',d,soff+(a-sva))[0]
                m=[f for f in files if f[0]<=v<f[1]]
                if m:
                    s,e,fo,nm2=m[0]
                    print(f'  sp+{k:#05x} -> {nm2}+{v-s+fo:#x}')
                    cnt+=1
                    if cnt>=14: break
