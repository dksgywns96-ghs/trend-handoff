import struct, compose
from pngio import *
from sheet import down
D='/Users/anhyojun/Downloads/트렌드 분석/site_icon/'
A='#eaf1fe'
def render(T, frac, rounded, scale):
    S=T*scale; compose.make(S,A,frac=frac,rounded=rounded,out='tmp.png')
    _,_,px=read_png('tmp.png')
    return px if scale==1 else down(px,S,T)
jobs={'icon-512.png':(512,.78,True,1),'icon-192.png':(192,.78,True,3),
      'apple-touch-icon-180.png':(180,.78,False,3),'favicon-32.png':(32,.90,True,16),
      '_f16.png':(16,.90,True,32),'_f48.png':(48,.90,True,8)}
for name,(T,f,r,s) in jobs.items():
    px=render(T,f,r,s); write_png((D if not name.startswith('_') else '')+name,T,T,px); print(name)
# favicon.ico with PNG entries 16/32/48
ents=[(16,open('_f16.png','rb').read()),(32,open(D+'favicon-32.png','rb').read()),(48,open('_f48.png','rb').read())]
hdr=struct.pack('<HHH',0,1,len(ents)); off=6+16*len(ents); dirs=b''; body=b''
for sz,b in ents:
    dirs+=struct.pack('<BBBBHHII',sz,sz,0,0,1,32,len(b),off+len(body)); body+=b
open(D+'favicon.ico','wb').write(hdr+dirs+body); print('ico')
