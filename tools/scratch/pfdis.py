import struct, bisect, sys
import capstone
P='/var/home/kevinh/development/games/nativizer/mac-experiment/artifacts/nms-framework/PlayFabPartyMac'
f=open(P,'rb'); f.seek(4); n=struct.unpack('>I',f.read(4))[0]
off=None
for i in range(n):
    ct,cst,o,size,al=struct.unpack('>iiIII', f.read(20))
    if ct==0x0100000c: off=o
f.seek(off); magic,cputype,cpusub,ft,ncmds,sc,fl,rs=struct.unpack('<IiiIIIII', f.read(32))
p2=off+32; symtab=None
for i in range(ncmds):
    f.seek(p2); cmd,cmdsize=struct.unpack('<II', f.read(8)); body=f.read(cmdsize-8); p2+=cmdsize
    if cmd==0x2: symtab=struct.unpack('<IIII', body[:16])
symoff,nsyms,stroff,strsize=symtab
f.seek(off+symoff); sd=f.read(nsyms*16); f.seek(off+stroff); st=f.read(strsize)
syms=[]; undef=[]
for k in range(nsyms):
    strx,typ,sect,desc,val=struct.unpack_from('<IBBhQ', sd, k*16)
    e=st.find(b'\0',strx); nm=st[strx:e].decode('utf-8','replace')
    if val: syms.append((val,nm))
    elif nm: undef.append(nm)
syms.sort(); keys=[s[0] for s in syms]
def nearest(a):
    i=bisect.bisect_right(keys,a)-1
    return syms[i][1]+('+'+hex(a-syms[i][0]) if a!=syms[i][0] else '') if i>=0 else '?'
# slice-relative file offset == vaddr for a dylib
f.seek(off)
md=capstone.Cs(capstone.CS_ARCH_ARM64, capstone.CS_MODE_ARM); md.detail=True
start=int(sys.argv[1],16); size=int(sys.argv[2],16) if len(sys.argv)>2 else 0x400
code=open(P,'rb').read()[off+start:off+start+size]
print('###', hex(start), nearest(start))
for ins in md.disasm(code, start):
    ann=''
    if ins.mnemonic in ('bl','b') and ins.operands and ins.operands[0].type==capstone.arm64.ARM64_OP_IMM:
        ann='   ; -> '+nearest(ins.operands[0].imm)
    if ins.mnemonic in ('br','blr'): ann='   ; indirect'
    print('%06x: %-8s %-32s%s'%(ins.address, ins.mnemonic, ins.op_str, ann))
