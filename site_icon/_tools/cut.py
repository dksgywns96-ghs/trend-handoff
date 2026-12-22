from pngio import *
from collections import deque
SRC='/Users/anhyojun/Downloads/트렌드 분석/site_icon/character.png'
w,h,px=read_png(SRC)
bg=[False]*(w*h); q=deque()
def light(p): return min(p[:3])>=235
for x in range(w):
    for y in (0,h-1):
        q.append(y*w+x)
for y in range(h):
    for x in (0,w-1):
        q.append(y*w+x)
while q:
    k=q.popleft()
    if bg[k] or not light(px[k]): continue
    bg[k]=True; x,y=k%w,k//w
    for dx,dy in ((1,0),(-1,0),(0,1),(0,-1)):
        nx,ny=x+dx,y+dy
        if 0<=nx<w and 0<=ny<h and not bg[ny*w+nx]: q.append(ny*w+nx)
print('background px',sum(bg),'of',w*h)
# fringe: non-bg pixels within 2px of bg -> color-to-alpha against white
out=[]
fr=0
for k in range(w*h):
    p=px[k]
    if bg[k]: out.append((0,0,0,0)); continue
    x,y=k%w,k//w; near=False
    for dy in range(-2,3):
        for dx in range(-2,3):
            nx,ny=x+dx,y+dy
            if 0<=nx<w and 0<=ny<h and bg[ny*w+nx]: near=True;break
        if near:break
    if not near: out.append(p); continue
    fr+=1
    a=max((255-c)/255 for c in p[:3])
    if a<=0.004: out.append((0,0,0,0)); continue
    col=tuple(max(0,min(255,round((c-255*(1-a))/a))) for c in p[:3])
    out.append(col+(round(a*255),))
print('fringe',fr)
write_png('cut.png',w,h,out)
xs=[k%w for k in range(w*h) if out[k][3]>8]; ys=[k//w for k in range(w*h) if out[k][3]>8]
print('bbox',min(xs),min(ys),max(xs),max(ys))
