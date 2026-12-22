from pngio import *
D='/Users/anhyojun/Downloads/트렌드 분석/site_icon/'
def down(px,S,T):
    f=S/T; out=[]
    for y in range(T):
        for x in range(T):
            y0,y1=int(y*f),int((y+1)*f); x0,x1=int(x*f),int((x+1)*f); acc=[0,0,0,0]; n=0
            for yy in range(y0,y1):
                for xx in range(x0,x1):
                    r,g,b,a=px[yy*S+xx]; af=a/255; acc[0]+=r*af; acc[1]+=g*af; acc[2]+=b*af; acc[3]+=af; n+=1
            a=acc[3]/n
            out.append(tuple(round(acc[i]/n/a) if a>0 else 0 for i in range(3))+(round(a*255),))
    return out
if __name__=="__main__":
    W,H=560,300; canvas=[(247,247,245)]*(W*150)+[(20,20,22)]*(W*150)
    def paste(img,T,X,Y):
        for y in range(T):
            for x in range(T):
                r,g,b,a=img[y*T+x]; k=(Y+y)*W+X+x; br,bg_,bb=canvas[k][:3]; af=a/255
                canvas[k]=(round(r*af+br*(1-af)),round(g*af+bg_*(1-af)),round(b*af+bb*(1-af)))
    for i,name in enumerate(['시안_A.png','시안_B.png']):
        _,_,px=read_png(D+name)
        imgs={T:down(px,512,T) for T in (128,64,32)}
        for band in (0,1):
            X=20+i*280; Y=11+band*150
            paste(imgs[128],128,X,Y); paste(imgs[64],64,X+148,Y+32); paste(imgs[32],32,X+228,Y+48)
    write_png('sheet.png',W,H,[c+(255,) for c in canvas])
