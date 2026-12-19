"""From project root: python _rigcheck/ren_film/promo.py. Requires Pillow, numpy, ffmpeg, Windows YaHei."""
import math
import sys
import wave
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proc_io import open_stdin_pipe

import numpy as np
from PIL import Image, ImageDraw, ImageFont

out = Path('.work/promo')
out.mkdir(parents=True, exist_ok=True)
sin, cos, pi = math.sin, math.cos, math.pi
mint, white, red, gray = '#62ffcf','#eef6ff','#ff795f','#93abc5'
cards = [
('01   /   MOTION','跑起来，','才看出破绽？','给 AI 生成的 3D 角色做一次体检','RigCheck'),
('02   /   BINDING','有些点，','跟不上骨骼。','未绑定的顶点可能留在原地','UNWEIGHTED_VERTS'),
('03   /   WEIGHTS','权重和  0.5','形变会缩水。','导出前，把每个顶点的权重和归一到 1','WEIGHT_SUM'),
('04   /   QUEST','7,938  面','超出 438 面','Quest 档预算为 7,500 个三角面','TRIANGLE BUDGET'),
('05   /   QUICKCHECK','RigCheck','交付前，先体检。','把你的 GLB 放进这条命令','rigcheck quickcheck hero.glb --target quest')]
@lru_cache(None)
def font(size,bold):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if bold else '')+'.ttc',size)

def frame(t):
    i=int(t/4)
    u=t%4
    accent=red if i in (1,2,3) else mint
    im=Image.new('RGB',(1280,720),'#091221')
    d=ImageDraw.Draw(im)
    def label(x,y,s,n,c=white,b=True):
        d.text((x,y),s,font=font(n,b),fill=c,anchor='lm')
    for r in range(540,0,-8):
        a=(1-r/540)**2
        d.ellipse((954-r,350-r,954+r,350+r),fill=(9+int(18*a),18+int(60*a),33+int(86*a)))
    for x in range(634,1250,44):
        for y in range(96,640,44):
            d.point((x,y),'#6692a3')
    for r in (230,253):
        box=(950-r,361-r,950+r,361+r)
        d.ellipse(box,outline='#24445b')
        d.arc(box,90*t+r,90*t+r+36,accent,3)
    d.ellipse((780,597,1120,633),'#060f1c')
    phase=2*pi*t*1.5
    angle=.55+.56*sin(t*1.47)+.22*cos(t*3)
    if i==3: angle+=u*1.57
    def proj(p):
        x,y,z=p
        return (950+int(128*(x*cos(angle)+z*sin(angle))),614-int(128*(y-.085*(z*cos(angle)-x*sin(angle)))))
    faces=[]
    joints=[]
    def part(a,b,r,h,color=0):
        a,b=np.array(a),np.array(b)
        v=b-a
        v=v/np.linalg.norm(v)
        w=np.cross(v,[1,0,0])
        w/=np.linalg.norm(w)
        q=np.cross(v,w)
        prev=None
        for f,rad in ((0,.48),(.13,1),(.71,.86),(1,.45)):
            ring=[a+(b-a)*f+rad*(r*cos(k*pi/6)*w+h*sin(k*pi/6)*q) for k in range(12)]
            if prev is not None:
                for k in range(12):
                    poly=[prev[k-1],prev[k],ring[k],ring[k-1]]
                    x,y,z=ring[k]+ring[k-1]-2*(a+(b-a)*f)
                    light=.62+.34*(y-.55*x+.5*z)/max(.01,math.sqrt(x*x+y*y+z*z))
                    base=[(194,220,249),(49,79,111),(76,255,211),(255,106,72)][color]
                    faces.append((sum(p[2]*cos(angle)-p[0]*sin(angle) for p in poly),[proj(p) for p in poly],tuple(min(255,int(j*light)) for j in base)))
            prev=ring
        joints.append((proj(a),proj(b)))
    Y=1.88-.092*cos(2*phase)
    part((0,Y,0),(0,Y+.65,.1),.24,.32,1)
    part((0,Y+.36,.06),(0,Y+1.24,.27),.32,.48)
    part((0,Y+1.16,.26),(0,Y+1.52,.34),.14,.14,1)
    part((0,Y+1.4,.35),(0,Y+2.14,.43),.38,.32)
    part((0,Y+1.59,.47),(0,Y+1.87,.5),.39,.34,1)
    part((0,Y+1.72,.49),(0,Y+1.79,.5),.4,.35,2)
    for s in [-1,1]:
        f=phase+(pi if s<0 else 0)
        hip=(s*.21,Y,0)
        def limb(a,l,theta,dx=0):
            return (a[0]+dx,a[1]-l*cos(theta),a[2]+l*sin(theta))
        theta=.36+.79*sin(f)
        knee=limb(hip,.94,theta)
        ankle=limb(knee,.93,theta-.86-.72*cos(f))
        part(hip,knee,.23,.2)
        part(knee,ankle,.17,.14,1)
        part(ankle,(ankle[0],ankle[1]-.12,ankle[2]+.46),.15,.14,2)
        shoulder=(s*.44,Y+1.1,.23)
        elbow=limb(shoulder,.7,-.55-.88*sin(f),s*.09)
        hand=limb(elbow,.69,1.03-.88*sin(f))
        part(shoulder,elbow,.16,.16)
        part(elbow,hand,.14,.13,3 if i==2 else 1)
        part(hand,limb(hand,.22,1.03-.88*sin(f)),.12,.11,2)
        if s==-1: loose=proj(hand)
    for _,poly,c in sorted(faces,key=lambda a:a[0]):
        d.polygon(poly,c if i!=3 else '#112a40',outline='#56889b' if i==3 else None)
    if i==1:
        for a,b in joints:
            d.line((a,b),mint,3)
            d.ellipse((a[0]-4,a[1]-4,a[0]+4,a[1]+4),white)
        for k in range(8):
            x,y=706+k%4*10,405+k//4*10
            d.line((loose,(x,y)),red)
            d.ellipse((x-3,y-3,x+3,y+3),red)
    tag,A,B,C,D=cards[i]
    label(66,49,'RIGCHECK    /    3D 角色资产档案馆',19)
    label(1007,49,'MOTION   +   RIGGING',17,gray)
    d.line((66,83,1214,83),'#304358')
    x=66-int(48*max(0,1-u*4)**3)
    label(x,164,tag,21,accent)
    label(x,253,A,86 if i==4 else 73)
    label(x,347,B,62 if i==4 else 70,accent)
    label(x,439,C,26,white,False)
    label(x,526,D,23 if i==4 else 26,accent)
    if i==3:
        d.rectangle((x,565,x+490,575),red)
        d.rectangle((x,565,x+int(463*min(1,u)),575),white)
    label(66,646,'实测样例   /   demo_bad_rig.glb     ·     动画为示意' if i in (1,2,3) else 'AI 3D   /   模型生成    →    骨骼绑定    →    动作验证',18,gray,False)
    for k in range(5):
        x=66+231*k
        d.rectangle((x,680,x+222,683),'#304358')
        if i>=k:d.rectangle((x,680,x+int(222*(1 if i>k else u/4)),683),mint)
    return im

def score():
    sr=44100
    track=np.zeros(20*sr)
    rng=np.random.default_rng(5)
    def add(start,sound):
        j=int(start*sr)
        track[j:j+len(sound)]+=sound[:len(track)-j]
    for k in range(80):
        t=k*.25
        x=np.arange(sr)/sr
        f=[73.416,58.27,87.31,65.406,73.416][k//16]
        if k%2==0:
            add(t,.52*np.sin(2*pi*(49*x-1.8*np.exp(-58*x)))*np.exp(-11*x))
            add(t,.25*np.sin(2*pi*f*x)*np.exp(-5*x)*np.minimum(1,40*x))
        noise=rng.normal(size=sr)
        add(t,.05*noise*np.exp(-65*x))
        if k%4==2:add(t,.14*noise*np.exp(-23*x))
        if k%8 in (0,3,5,6):
            p=f*[4,6,8,6,4,9,8,6][k%8]
            note=.16*np.sin(2*pi*p*x+.65*np.sin(4*pi*p*x))*np.exp(-5*x)*np.minimum(1,150*x)
            add(t,note)
            add(t+.375,note*.28)
    track[-22050:]*=np.linspace(1,0,22050)
    with wave.open(str(out/'beat.wav'),'wb') as w:
        w.setparams((1,2,sr,0,'NONE','NONE'))
        w.writeframes((np.tanh(track)*32000).astype('<i2').tobytes())

if __name__=='__main__':
    score()
    with open_stdin_pipe(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1280x720','-r','30','-i','-','-i',str(out/'beat.wav'),'-c:v','libx264','-preset','fast','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(out/'RigCheck.mp4')]) as proc:
        for j in range(600):
            proc.stdin.write(frame(j/30).tobytes())
    raise SystemExit(proc.returncode)
