import struct
P='/var/home/kevinh/development/games/nativizer/mac-experiment/artifacts/nms-framework/PlayFabPartyMac'
d=open(P,'rb').read()
f=open(P,'rb'); f.seek(4); n=struct.unpack('>I',f.read(4))[0]
off=None
for i in range(n):
    ct,cst,o,size,al=struct.unpack('>iiIII', f.read(20))
    if ct==0x0100000c: off=o
f.seek(off); _,ct,cs,ft,ncmds,sc,fl,rs=struct.unpack('<IiiIIIII', f.read(32))
p2=off+32; segs=[]
for i in range(ncmds):
    f.seek(p2); cmd,cmdsize=struct.unpack('<II', f.read(8)); body=f.read(cmdsize-8); p2+=cmdsize
    if cmd==0x19:
        segname=body[:16].rstrip(b'\0').decode()
        vmaddr,vmsize,fileoff,filesize=struct.unpack_from('<QQQQ',body,16)
        segs.append((segname,vmaddr,vmsize,fileoff,filesize))
def va2off(va):
    for nm,vm,vs,fo,fsz in segs:
        if vm<=va<vm+vs and (va-vm)<fsz: return off+fo+(va-vm)
    return None
for s in segs: print('SEG', s[0], hex(s[1]), hex(s[3]))
def rd(va,ln):
    o=va2off(va)
    return d[o:o+ln] if o is not None else None
def cfstr_slot(slot):
    b=rd(slot,8)
    if not b: return 'SLOT UNMAPPED '+hex(slot)
    obj=struct.unpack('<Q',b)[0]
    st=rd(obj,32)
    if not st: return 'OBJ %s unmapped at slot %s'%(hex(obj),hex(slot))
    isa,flags,cptr,length=struct.unpack('<QQQQ',st)
    s=rd(cptr,length*4+8)
    if s is None: return 'CSTR unmapped'
    try: txt=s[:length*4].split(b'\0')[0].decode('utf-8','replace')
    except Exception: txt=repr(s[:40])
    return '%s  (flags=%s len=%d)'%(txt,hex(flags),length)
for slot in (0x67c740,0x67c760,0x67c780,0x67c7a0):
    print(hex(slot), '=>', cfstr_slot(slot))
