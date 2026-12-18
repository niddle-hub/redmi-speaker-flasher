import pefile,re
from capstone import *
pe=pefile.PE("re_pc_upgrade.exe"); base=pe.OPTIONAL_HEADER.ImageBase; img=pe.get_memory_mapped_image()
imp={}
for e in pe.DIRECTORY_ENTRY_IMPORT:
    for i in e.imports:
        if i.name: imp[i.address]=i.name.decode()
th={0x409808:"HidD_SetOutputReport",0x409810:"HidD_SetFeature",0x409820:"HidD_GetInputReport",0x409830:"HidD_GetFeature"}
def s_at(va):
    o=va-base
    if 0<=o<len(img):
        b=img[o:o+90].split(b"\0")[0]
        if len(b)>=3 and all(32<=c<127 or c in (10,13,9) for c in b): return b.decode()
md=Cs(CS_ARCH_X86,CS_MODE_32)
import sys
a,b=int(sys.argv[1],16),int(sys.argv[2],16)
for ins in md.disasm(img[a-base:b-base],a):
    ann=""
    for m in re.findall(r"0x[0-9a-f]{3,8}",ins.op_str):
        v=int(m,16)
        if v in imp: ann+=" ; "+imp[v]
        if v in th: ann+=" ; "+th[v]
        s=s_at(v)
        if s and v>0xc00000: ann+=f" ; {s!r}"
    print(f"{ins.address:08x}  {ins.mnemonic:6} {ins.op_str}{ann}")
