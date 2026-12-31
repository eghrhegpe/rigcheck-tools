"""Run ren_pose.py in Blender first, then python _rigcheck/ren_film/film.py (numpy Pillow moderngl ffmpeg)."""
from pathlib import Path
from math import sin,cos,pi
import sys,wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proc_io import open_stdin_pipe
from paths_hash import VOLUME_ASSETS

import numpy as np
from PIL import Image,ImageDraw,ImageFont
from functools import lru_cache
out=Path('.work/promo')
sys.path.insert(0,str(out/'lib'))
import moderngl as gl
root=next(Path(VOLUME_ASSETS).glob('*莲/常服'))
ctx=gl.create_standalone_context()
ctx.enable(gl.DEPTH_TEST)
N=1080
fb=ctx.simple_framebuffer((N,N),samples=4)
dest=ctx.simple_framebuffer((N,N))
tex=Image.open(next(root.glob('*/*/*v1*basecolor.jpg'))).convert('RGB')
texture=ctx.texture(tex.size,3,tex.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes())
texture.build_mipmaps()
texture.use()
program=ctx.program(vertex_shader="""#version 330
in vec3 pos,nor;in vec2 uv;in float wt;
uniform vec4 cam;out vec3 n;out vec2 st;out float w;
void main(){
 vec2 h=cam.xy;
 gl_Position=vec4(dot(pos.xy,vec2(-h.y,h.x))*cam.z,(pos.z-cam.w)*cam.z,-dot(pos.xy,h),1.);
 n=normalize(nor); st=uv;w=wt;
}""",fragment_shader="""#version 330
uniform sampler2D src;uniform float mode;
in vec3 n;in vec2 st;in float w;out vec4 color;
void main(){
 float l=dot(normalize(n),normalize(vec3(.6,-.5,.8)));
 vec3 c=texture(src,st).rgb*(.94+.09*l);
 if(mode==1.)c=vec3(.76,.76,.86)*(.86+.26*l);
 if(mode==2.)c=vec3(.38,.29,.71);
 if(mode==3.)c=mix(mix(vec3(.13,.13,.4),vec3(.1,.95,.94),min(1.,w*2.)),vec3(1.,.26,.21),max(0.,w*2.-1.))*(.87+.16*l);
 color=vec4(c,1.);
}""")
mapping=np.load(out/'mapping.npz')
idx,uv,w,tri=[mapping[k] for k in ('idx','uv','w','tri')]
ibo=ctx.buffer(tri.tobytes())
@lru_cache(None)
def geom(j):
    a=np.load(out/f'frame{j}.npz')
    buf=ctx.buffer(np.column_stack((a['v'][idx],a['n'][idx],uv,w)).astype('f').tobytes())
    return ctx.vertex_array(program,[(buf,'3f 3f 2f 1f','pos','nor','uv','wt')],ibo),a['sk']
def render(j,angle,scale=900,z=.5,mode=0,bone=0):
    vao,sk=geom(j)
    c,s=cos(angle),sin(angle)
    fb.use()
    fb.clear()
    program['cam'].value=c,s,scale/540,z
    program['mode'].value=float(mode)
    ctx.wireframe=mode==2
    vao.render()
    ctx.copy_framebuffer(dest,fb)
    im=Image.frombytes('RGBa',(N,N),dest.read(components=4),'raw','RGBa',0,-1).convert('RGBA')
    if bone:
        d=ImageDraw.Draw(im)
        for line in sk[:int(len(sk)*bone)]:
            pts=[(540+(y*c-x*s)*scale,540-(h-z)*scale) for x,y,h in line]
            for color,size in [('#231d54',12),('#75ffea',6)]:
                d.line(pts,color,size)
            for x,y in pts:d.ellipse((x-8,y-8,x+8,y+8),'white','#30236b',3)
    return im
ink='#241d49'
violet='#6944d7'
pink='#c14874'
@lru_cache(None)
def font(n,b=True):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if b else '')+'.ttc',n)
cards=[
('FROM ART TO MOTION','从立绘到奔跑','莲   /   常服     ·     AI 3D 角色制作流程'),
('ILLUSTRATION','一张立绘','从银发、发带到水手服，记下角色的细节。'),
('MODEL SHEET','三个角度','正面、侧面和背面，共同描述角色的轮廓。'),
('GEOMETRY','转到画的背面','隐藏贴图，绕白模看一圈。'),
('TOPOLOGY','看见网格','82,413 个三角面，拼出莲的轮廓。'),
('UV MAPPING','把颜色贴回去','UV 坐标把平面图案映射到模型表面。'),
('G   /   MODEL     →     U   /   RIG','模型就位','接下来，让她动起来。'),
('ARMATURE','搭起骨架','从躯干到四肢，逐段显示主骨链。'),
('SKIN WEIGHTS','哪里跟着动？','左上臂的权重越高，颜色越接近红色。'),
('POSE TEST','摆臂，屈膝','放慢动作，看骨骼如何带动网格。'),
('RUN CYCLE','迈开脚步','在 Blender 里，用代码驱动跑步循环。'),
('RIGCHECK','RigCheck','从一张立绘，到一个会动的角色。')]
def _art_image(pats):
    for pat in pats:
        hit = next(root.glob(pat), None)
        if hit is not None:
            return Image.open(hit).convert('RGB')
    raise FileNotFoundError(f'no art image under {root} for {pats}')
# 整件三视图/ 已退役（2026-12-31）：视角图改从 三视图输入源/ 取单张
art=[_art_image(['参考图/权威源立绘/*.png','参考图/权威源立绘/*.webp','参考图/权威源立绘/*.jpg']),
     _art_image(['参考图/三视图输入源/front.*','参考图/三视图输入源/tpose.*','参考图/三视图输入源/*.png','参考图/三视图输入源/*.webp'])]
atlas=tex.resize((456,456))
chart=Image.new('RGB',atlas.size,ink)
pen=ImageDraw.Draw(chart)
xy=(uv*[455,-455]+[0,455]).astype(int).tolist()
for poly in tri:pen.polygon([tuple(xy[k]) for k in poly],outline='#af9afc')
def ease(x):
    x=min(1,max(0,x))
    return x*x*(3-2*x)
def frame(t):
    i=int(t//5)
    u=t%5/5
    key,title,desc=cards[i]
    accent=violet if i<6 else pink
    im=Image.new('RGB',(1920,1080),'white' if i in (1,2) else '#f8f7ff')
    d=ImageDraw.Draw(im)
    def text(x,y,a,n,col=ink,b=True):
        d.text((x,y),a,font=font(n,b),fill=col,anchor='lm')
    if i in (1,2):
        a=art[i-1]
        h=int((1720-810*ease(u)) if i==1 else 590+55*ease(u))
        a=a.resize((int(h*a.width/a.height),h),Image.Resampling.BILINEAR)
        im.paste(a,(1330-a.width//2 if i==1 else 960-a.width//2,90 if i==1 else 305))
    else:
        x=1325
        for r in range(520,15,-8):
            k=round(19*(1-r/520))
            d.ellipse((x-r,540-r,x+r,540+r),fill=(248-k,247-2*k,255))
        for rad in [433,481]:
            box=(x-rad,540-rad,x+rad,540+rad)
            d.ellipse(box,outline='#e3dbf7',width=2)
            d.arc(box,t*38+rad,t*38+rad+34,accent,4)
        d.ellipse((x-249,966,x+249,992),'#ded7f3')
        j=20
        angle=.42*sin(t)
        scale,z,mode,bone=880,.49,0,0
        if i in (0,9,10,11):
            j=int(round(t*(12 if i==9 else 30)))%20
            angle={0:-1.22+.98*ease(u),9:.35+u,10:1.35-2.62*ease(u),11:-1.27+1.25*ease(u)}[i]
            if i==9:bone=1
            if i in (0,11):
                close=1-ease(u*1.6) if i==0 else ease(u)
                scale+=720*close
                z+=.245*close
            z+=.022*cos(j*pi/5)
        if i==3:angle=2*pi*ease(u);mode=1
        if i==4:angle=-.73*ease(u);mode=2;scale+=430*ease(u);z+=.185*ease(u)
        if i==5:
            angle=-.73*(1-ease(u))
            dimg=Image.blend(chart,atlas,ease(u*2))
            im.paste(dimg,(125,455))
        if i==6:angle=.72*sin(u*pi)
        if i==7:bone=ease(1.6*u);mode=1
        if i==8:mode=3;angle=-.65*ease(u);scale+=260*ease(u);z+=.115*ease(u)
        a=render(j,angle,scale,z,mode,bone)
        if i==5:
            cut=int(ease((u-.15)*1.3)*1080)
            if cut<1080:
                clay=render(j,angle,scale,z,1)
                a.paste(clay.crop((0,cut,1080,1080)),(0,cut))
                if cut>75:d.line((915,cut,1735,cut),accent,3)
        im.paste(a,(x-540,0),a)
    text(94,62,'RigCheck    /    角色资产档案馆',28)
    text(1544,62,'莲    +    常服     /     V24',24)
    y=440 if i not in (2,5) else 140
    x=96-int(38*(1-ease(u*7)))
    text(x,y,key,29,accent)
    text(x,y+112,title,108 if i==11 else 84)
    text(x if i!=2 else 751,y+222 if i!=2 else y+110,desc,34,ink,False)
    if i==8:
        for k in range(400):
            rgb=np.array([[33,33,102],[26,242,240],[255,66,54]])
            q=k//200
            d.line((100+k,759,100+k,777),tuple((rgb[q]+(rgb[q+1]-rgb[q])*(k%200)/200).astype(int)))
        text(100,808,'0                                             1',24)
    if i==11:text(98,782,'assets-3d-model   /   _rigcheck',31,violet)
    label=['序幕    /    程序跑步演示','生成侧    /    参考立绘','生成侧    /    T 姿三视图','生成侧    /    白模重现','生成侧    /    网格重现','生成侧    /    2K 贴图重现','阶段交接    /    T 姿','绑定侧    /    骨骼透视','绑定侧    /    蒙皮权重','绑定侧    /    程序动作慢放','绑定侧    /    程序跑步演示','片尾    /    程序动作'][i]
    text(96,1003,label,26,accent)
    text(1650,1003,f'{i+1:02}    /    12',25)
    d.rectangle((95,1046,1825,1050),'#e7e3f7')
    d.rectangle((95,1046,95+1730*t/60,1050),accent)
    return im
def music():
    sr=44100
    mix=np.zeros(sr*60)
    rng=np.random.default_rng(11)
    x=np.arange(sr*2)/sr
    def add(t,a):
        k=int(sr*t)
        mix[k:k+len(a)]+=a[:max(0,len(mix)-k)]
    for j in range(192):
        t=j*60/192
        chord=[[50,57,61,66],[45,52,59,61],[47,54,57,62],[43,50,57,59]][j//8%4]
        def tone(m):
            p=2*pi*440*2**((m-69)/12)*x
            return np.sin(p)+.2*np.sin(p*2.001)
        if j%8==0:
            add(t,.083*sum(tone(n) for n in chord)*np.sin(pi*x/2)**.7)
        n=chord[[1,2,3,2,1,3,2,0][j%8]]+12
        bell=.145*tone(n)*np.exp(-4*x)*np.minimum(1,x*200)
        add(t,bell)
        add(t+.46875,bell*.29)
        if 15<=t<57 and j%2==0:
            add(t,.36*np.sin(2*pi*(52*x-1.6*np.exp(-56*x)))*np.exp(-12*x)+.16*tone(chord[0]-12)*np.exp(-4*x))
        if 30<t<57:add(t,.051*rng.normal(size=x.size)*np.exp(-(23 if j%4==2 else 72)*x))
    mix[-sr*2:]*=np.linspace(1,0,2*sr)
    with wave.open(str(out/'ren.wav'),'wb') as f:
        f.setparams((1,2,sr,0,'NONE','NONE'))
        f.writeframes((np.tanh(mix)*32000).astype('<i2').tobytes())
if __name__=='__main__':
    music()
    with open_stdin_pipe(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1920x1080','-r','30','-i','-','-i',str(out/'ren.wav'),'-c:v','libx264','-preset','veryfast','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-movflags','+faststart',str(out/'RigCheck-Ren.mp4')]) as proc:
        for j in range(1800):
            proc.stdin.write(frame(j/30).tobytes())
            if j%150==0:print(j,flush=True)
    raise SystemExit(proc.returncode)


