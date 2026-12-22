from pngio import *
D='/Users/anhyojun/Downloads/트렌드 분석/site_icon/'
W,H=680,440; cv=[(247,247,245)]*(W*220)+[(20,20,22)]*(W*220)
def paste(px,T,X,Y,z=1):
    for y in range(T*z):
        for x in range(T*z):
            r,g,b,a=px[(y//z)*T+x//z]; k=(Y+y)*W+X+x; c=cv[k]; af=a/255
            cv[k]=tuple(round(v*af+bv*(1-af)) for v,bv in zip((r,g,b),c))
items=[('icon-192.png',192,1),('apple-touch-icon-180.png',180,1),('favicon-32.png',32,4),('favicon-32.png',32,1),('_f16.png',16,1)]
for band in (0,1):
    X=14; Y0=14+band*220
    for f,T,z in items:
        p=f if f.startswith('_') else D+f
        _,_,px=read_png(p); paste(px,T,X,Y0+(192-T*z)//2,z); X+=T*z+20
write_png(D+'아이콘_작은크기_확인.png',W,H,[c+(255,) for c in cv])
