import sys, math
from pngio import *
w,h,px=read_png('cut.png')
X0,Y0,X1,Y1=49,12,346,381
cw,chh=X1-X0+1,Y1-Y0+1
def hexc(s): s=s.lstrip('#'); return tuple(int(s[i:i+2],16) for i in (0,2,4))
def sample(fx,fy):
    # bilinear on premultiplied
    x0=math.floor(fx); y0=math.floor(fy); tx=fx-x0; ty=fy-y0
    acc=[0.0,0.0,0.0,0.0]
    for dx,dy,wt in ((0,0,(1-tx)*(1-ty)),(1,0,tx*(1-ty)),(0,1,(1-tx)*ty),(1,1,tx*ty)):
        x,y=x0+dx,y0+dy
        if 0<=x<w and 0<=y<h and wt>0:
            r,g,b,a=px[y*w+x]; af=a/255
            acc[0]+=r*af*wt; acc[1]+=g*af*wt; acc[2]+=b*af*wt; acc[3]+=af*wt
    return acc
def make(S, bgcol, frac=0.78, radius=0.22, rounded=True, out=None):
    bgc=hexc(bgcol); sc=frac*S/max(cw,chh)
    ox=S/2-(cw/2)*sc; oy=S/2-(chh/2)*sc
    R=radius*S; res=[]
    sub=[(i+.5)/4 for i in range(4)]
    for y in range(S):
        for x in range(S):
            # tile coverage (rounded rect)
            if rounded:
                cov=0
                for sy in sub:
                    for sx in sub:
                        px_,py_=x+sx,y+sy
                        cx=min(max(px_,R),S-R); cy=min(max(py_,R),S-R)
                        if (px_-cx)**2+(py_-cy)**2<=R*R: cov+=1
                cov/=16
            else: cov=1
            # character: average 2x2 samples
            acc=[0,0,0,0]
            for sy in (.25,.75):
                for sx in (.25,.75):
                    s=sample((x+sx-ox)/sc+X0-.5,(y+sy-oy)/sc+Y0-.5)
                    for i in range(4): acc[i]+=s[i]/4
            a=acc[3]
            col=[acc[i]+bgc[i]*(1-a) for i in range(3)]
            res.append(tuple(max(0,min(255,round(c))) for c in col)+(round(255*cov),))
    write_png(out,S,S,res)
if __name__=='__main__':
    make(int(sys.argv[1]),sys.argv[2],out=sys.argv[3],rounded=sys.argv[4]=='1' if len(sys.argv)>4 else True)
