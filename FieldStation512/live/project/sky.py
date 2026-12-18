"""Deterministic procedural sky for the desktop, dashboard and boot menu."""
from pathlib import Path
import numpy as np
from scipy.ndimage import zoom,gaussian_filter,map_coordinates
from PIL import Image,ImageDraw,ImageFont
import math
out=Path(__file__).resolve().parent/'art';out.mkdir(exist_ok=True)
rng=np.random.default_rng(514)
h,w=1200,2160
Y,X=np.mgrid[0:h,0:w].astype('float32')
def cloud(s,stretch=1):
    a=rng.standard_normal((int(h/s)+4,int(w/(s*stretch))+4)).astype('float32')
    return map_coordinates(a,[Y/s+1,X/(s*stretch)+1],mode='reflect',order=3)
def fbm(n):
    return sum(cloud(s)*.76**i for i,s in enumerate(n))
a=fbm([192,96,48,24,12,6,3,1.5])
b=fbm([126,63,32,16,8,4,2])
c=fbm([48,24,12,6,3,1.5])
def col(s):return np.array(s,dtype='float32')
def t(f,color):return f[:,:,None]*col(color)
light=np.zeros((h,w,3),dtype='float32')
light+=col([4,7,20])
x=X-1480;y=Y-465
u=(x*.936-y*.35)/424
v=(x*.35+y*.936)/145
u+=.013*a;v+=.029*b
r=np.sqrt(u*u+v*v)
theta=np.arctan2(v,u)+2.85*np.log(0.18+r)+.16*a+.07*b
arms=(.5+.5*np.cos(2*theta+.45))**2
fil=(.5+.5*np.sin(5*theta+.7*b+.2*c))**3
gas=np.exp(-r*1.48)*np.clip(1.+.14*a+.085*c,0,2.3)
dust=np.exp(-np.abs(v-.09-.024*b-.019*a)*9)*np.exp(-r*.9)
light+=t(.5+.5*np.sin(.005*X+.1*b),[6,4,13])
light+=t(gas*(1+.37*arms),[124,62,212])
light+=t(np.exp(-r*.94)*(arms+.28*fil)*np.clip(1+.23*c+.13*b,0,2.1),[80,96,183])
light+=t(np.exp(-.78*r)*np.maximum(0,a-.6)*(.26+fil),[60,10,56])
light+=t(np.exp(-r*3.7),[226,136,115])+t(np.exp(-r*10),[180,211,221])
light+=t(np.exp(-np.abs(v+.04*b)*3.7)*np.exp(-np.abs(u)*1.6),[71,49,27])
light*=1-.58*dust[:,:,None]
outer=np.exp(-((Y-780+X*.075-105*np.sin(X*.004)+65*a)/208)**2)*np.minimum(1,.35*np.abs(b)+.16*c+.15)
light+=t(outer*(.45+.55*np.sin(.002*X)**2),[16,17,47])
light+=t(np.maximum(0,outer*(b+.33*c)),[6,10,17])
light+=t(np.maximum(0,a+.55*b)*np.exp(-((Y-928)/318)**2),[10,3,14])
sp=np.zeros_like(light)
for n,cluster in [(11500,False),(24500,True)]:
    if cluster:
        rx,ry=rng.standard_normal((2,n))
        xx=1480+rx*460+ry*62;yy=465+ry*156-rx*174
    else:xx=rng.random(n)*w;yy=rng.random(n)*h
    good=(xx>=0)&(xx<w-1)&(yy>=0)&(yy<h-1)
    colors=np.array([[185,219,255],[255,225,185],[161,163,255],[85,204,255],[240,245,255]])
    lum=rng.random(n)**4
    rgb=colors[rng.integers(0,5,n)]*(.06+lum[:,None])*(.52 if cluster else 1.2)
    np.add.at(sp,(yy[good].astype(int),xx[good].astype(int)),rgb[good])
light+=.42*sp+gaussian_filter(sp,[.62,.62,0])*1.38+gaussian_filter(sp,[2.1,2.1,0])*1.25
for _ in range(90):
    i,j=int(rng.integers(32,h-32)),int(rng.integers(32,w-32))
    side=int(rng.integers(7,30));sy,sx=np.mgrid[-side:side+1,-side:side+1]
    d=(sx*sx+sy*sy)**.5
    z=np.exp(-d*3/side)*.25+np.exp(-d*.8)*1.6+np.exp(-np.minimum(abs(sx),abs(sy))*3-d*5/side)*.6
    light[i-side:i+side+1,j-side:j+side+1]+=t(z,[206,222,255])
light+=rng.normal(0,1.2,(h,w,1))
im=Image.fromarray(np.clip(light,0,255).astype(np.uint8))
im.save(out/'galaxy.jpg',quality=94,subsampling=0)
im.resize((960,533),Image.Resampling.LANCZOS).save(out/'preview.jpg',quality=93)
im.crop((420,172,2160,759)).resize((1500,506),Image.Resampling.LANCZOS).save(out/'banner.jpg',quality=92)
def font(size):
 return ImageFont.truetype('/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',size)
def orbit(canvas,x,y,s):
 d=ImageDraw.Draw(canvas)
 def pos(a):
  r=math.radians(a)
  return (x+s*(.86*math.cos(r)+.186*math.sin(r)),y+s*(-.51*math.cos(r)+.314*math.sin(r)))
 w=max(1,int(s*.057))
 d.line([pos(a) for a in range(180,361)],fill='#69edd7',width=w)
 d.ellipse((x-.53*s,y-.53*s,x+.53*s,y+.53*s),fill='#977aff')
 d.line([pos(a) for a in range(181)],fill='#7df4dd',width=w)
 cx,cy=pos(332);d.ellipse((cx-.12*s,cy-.12*s,cx+.12*s,cy+.12*s),fill='white')
icon=Image.new('RGBA',(256,256),(0,0,0,0)); orbit(icon,128,128,122);icon.save(out/'orbit.png')
def bg(x,y,title):
 page=im.resize((x,y),Image.Resampling.LANCZOS).convert('RGBA')
 layer=Image.new('RGBA',page.size,(0,0,0,0))
 d=ImageDraw.Draw(layer);k=x/1024
 if title:
  d.rounded_rectangle((.048*x,.173*y,.95*x,.865*y),radius=19*k,fill=(6,10,25,217),outline=(116,126,185,170),width=1)
 orbit(layer,95*k,.097*y,48*k)
 d.text((154*k,.065*y),'FIELDSTATION',font=font(int(28*k)),fill='#f4f5ff')
 d.text((157*k,.117*y),'DIGITAL DROPKICK     /     '+title,font=font(int(12*k)),fill='#9be7eb')
 return Image.alpha_composite(page,layer).convert('RGB')
bg(1024,768,'BOOT LIBRARY').save(out/'ventoy.png')
bg(800,600,'LIVE   1.0').save(out/'boot.png')
bg(640,480,'LIVE   1.0').save(out/'bios.png')
