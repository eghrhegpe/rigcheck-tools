"""EP01. Run episode.ps1 from repository root. Images are rendered from source OBJ files."""
import sys, math, wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from proc_io import open_stdin_pipe
from paths_hash import LOGICAL_TOOL_PREFIX, VOLUME_ASSETS

from functools import lru_cache
import numpy as np
from PIL import Image,ImageDraw,ImageFont,ImageOps
out=Path('.work/g01')
sys.path[:0]=['.work/promo/lib',LOGICAL_TOOL_PREFIX,f'{LOGICAL_TOOL_PREFIX}/core']
import moderngl as gl
from tools.viewer import clayqa
root=next(Path(VOLUME_ASSETS).glob('*莲/常服'))
ref=root/'参考图'
atlas=Image.open(next(root.glob('*/*/*v1*basecolor.jpg'))).convert('RGB')
ctx=gl.create_standalone_context()
ctx.enable(gl.DEPTH_TEST)
prog=ctx.program(vertex_shader="""#version 330
in vec3 p,n;in vec2 uv;uniform vec4 camera;uniform vec2 shift;uniform float roll;
out vec3 N;out vec2 st;out vec3 pos;
void main(){
 vec2 c=camera.xy;
 vec3 v=p;v.x-=.026*abs(sin(roll));v.z-=shift.y;v.xz=mat2(cos(roll),sin(roll),-sin(roll),cos(roll))*v.xz;vec2 q=vec2(dot(v.xy,vec2(-c.y,c.x))-shift.x,v.z);
 gl_Position=vec4(q*camera.zw,-dot(c,v.xy),1.);
 N=n;st=uv;pos=p;
}""",fragment_shader="""#version 330
in vec3 N,pos;in vec2 st;uniform int mode;uniform sampler2D src;out vec4 color;
void main(){
 vec3 n=normalize(N);
 float l=dot(n,normalize(vec3(.6,-.5,.7)));
 vec3 c=vec3(.79,.81,.87)*(.79+.32*l);
 if(mode==1)c=texture(src,st).rgb*(.96+.07*l);
 if(mode==2)c=vec3(.17,.21,.29);
 if(mode==3)c=vec3(.05,.58,.55);
 if(mode==4)c=mix(vec3(.16,.19,.36),vec3(.92,.96,1.),mod(floor(st.x*36.)+floor(st.y*36.),2.))*(.86+.16*l);
 if(mode==5)c=mix(texture(src,st).rgb,vec3(1.,.28,.13),smoothstep(.18,.19,pos.z));
 if(mode==6)c=vec3(.38,.51,.6);
 color=vec4(c,1.);
}""")
tex=ctx.texture(atlas.size,3,ImageOps.flip(atlas).tobytes())
tex.build_mipmaps()
tex.use()
def load(name):
    a=np.load(out/(name+'.npz'))
    return ctx.vertex_array(prog,[(ctx.buffer(np.column_stack((a['v'],a['n'],a['uv'])).astype('f').tobytes()),'3f 3f 2f','p','n','uv')],ctx.buffer(a['tri'].tobytes()))
meshes=[load(k) for k in ('white','color')]
@lru_cache(12)
def buffers(w,h):
    return ctx.simple_framebuffer((w,h),samples=4),ctx.simple_framebuffer((w,h))
def draw(w,h,a=0,scale=0,x=0,z=0,mode=0,col=False,roll=0):
    fb,dst=buffers(w,h)
    fb.use()
    fb.clear()
    scale=scale or h*.94
    prog['camera'].value=math.cos(a),math.sin(a),2*scale/w,2*scale/h
    prog['shift'].value=x,z
    prog['roll'].value=roll
    prog['mode'].value=mode
    ctx.wireframe=mode==6
    meshes[int(col)].render()
    ctx.copy_framebuffer(dst,fb)
    return Image.frombytes('RGBa',(w,h),dst.read(components=4),'raw','RGBa',0,-1).convert('RGBA')
def white_bg(a):
    img=Image.new('RGB',a.size,'white')
    img.paste(a,(0,0),a)
    return img
front=white_bg(draw(1024,1024,scale=1024/1.15))
front.save(out/'white.png')
mask=clayqa._mask(str(out/'white.png'))
if isinstance(mask,tuple):mask=next(v for v in mask if v.ndim==2)
mirror=mask[:,::-1]
iou=(mask&mirror).sum()/(mask|mirror).sum()
if __name__=='__main__' and 'test' in sys.argv:
    print(iou,clayqa._metrics(str(out/'white.png')))
    a=Image.new('RGB',(1080,600),'white')
    for i,k in enumerate([{},dict(a=1.57),dict(mode=1,col=True),dict(scale=1510,x=.35,z=.25),dict(scale=1450,z=.34),dict(scale=1530,z=.32,col=True,mode=1)]):
        a.paste(white_bg(draw(360,300,**k)),(360*(i%3),300*(i//3)))
    a.save(out/'test.jpg')
    sys.exit()

W,H=1920,1080
ink='#132c39'
teal='#00796e'
red='#de4b2c'
paper='#f6f5ef'
pi=math.pi
lines=(Path(__file__).with_name('lines.txt')).read_text(encoding='utf-8-sig').splitlines()
titles='关掉贴图，还剩什么？|背面，原画没画|让袖口离开腰线|对齐肩线和裙摆|侧面到底有多侧？|背面需要补画什么？|从这里开始查白模|先看有没有出框|一张剪影，两种颜色|差异在哪里？|换个角度看指缝|剪影看不到里面|白模之后，两条路线|一件衣服，几块裁片？|从模型找到贴图|用方格检查拉伸|共用坐标会怎样？|壳和岛，数的是两件事|文件在，路径也对吗？|再看这双眼睛|两次换装，两种检查|从立绘到白模'.split('|')
@lru_cache(None)
def font(n,b):
    return ImageFont.truetype('C:/Windows/Fonts/msyh'+('bd' if b else '')+'.ttc',n)
def smooth(t):
    t=max(0,min(1,t))
    return t*t*(3-2*t)
def interp(a,b,f):
    return a+(b-a)*f
def refimg(p):
    return Image.open(p).convert('RGB')
art=refimg(next((ref/'权威源立绘').glob('*.png')))
imgs=[refimg(ref/'三视图输入源'/(k+'.png')) for k in ('front','left','back','tpose')]
def transparency(a):
    m=np.array(a).min(2)
    b=a.copy()
    b.putalpha(Image.fromarray(np.minimum(255,(255-m).astype('i')*20).astype('uint8')))
    return b
@lru_cache(32)
def flat(k,h):
    a=([art]+imgs)[k]
    return transparency(a.resize((round(a.width*h/a.height),h),Image.Resampling.LANCZOS))
def masklayer(m,color):
    a=Image.new('RGBA',(1024,1024),color)
    a.putalpha(Image.fromarray(m.astype('uint8')*255))
    return a.resize((860,860))
other_mask=masklayer(mirror,red)
sil=masklayer(mask,teal)
diff=masklayer(mask|mirror,red)
diff.paste(masklayer(mask&mirror,ink),(0,0),masklayer(mask&mirror,ink))
uvdata=np.load(out/'color.npz')
hot=atlas.resize((690,690))
d=ImageDraw.Draw(hot)
pts=(uvdata['uv']*[689,-689]+[0,689]).astype(int).tolist()
for tr in uvdata['tri'][uvdata['v'][uvdata['tri'],2].mean(1)>.185]:
    d.polygon([tuple(pts[k]) for k in tr],fill='#ff4822')
base=atlas.resize(hot.size)
log=(out/'uv.log').read_text(encoding='utf8')
assert 'uv_islands_welded=6571' in log and 'weld_shells=67' in log
def frame(i,u):
    f=smooth(u)
    g=smooth((u-.28)*2.5)
    im=Image.new('RGB',(W,H),paper)
    p=ImageDraw.Draw(im)
    def txt(x,y,s,n=34,c=ink,b=True,anchor='lm'):
        p.text((int(x),int(y)),s,font=font(n,b),fill=c,anchor=anchor)
    def center(x,y,s,n=34,c=ink):
        txt(x,y,s,n,c,True,'mm')
    def line(a,b,c=ink,w=4):p.line((a,b),fill=c,width=w)
    def place(a,x,y=534):
        im.paste(a,(round(x-a.width/2),round(y-a.height/2)),a)
    def model(cx=960,w=920,h=734,y=543,**kwargs):
        place(draw(w,h,**kwargs),cx,y)
    def circle(x,y,r):
        r=int(r*(.85+.15*smooth(u*5)))
        p.ellipse((x-r,y-r,x+r,y+r),outline=red,width=6)
    def note(x,y,s,c=teal):
        width=font(29,True).getlength(s)+44
        p.rounded_rectangle((x-width/2,y-29,x+width/2,y+29),14,fill=c)
        center(x,y,s,29,'white')
    if i in [0,19]:
        a=.26-.48*f
        l=draw(1620,700,a,2370,0,.34,1,True)
        r=draw(1620,700,a,2370,0,.34,0,True)
        cut=int(1620*(g if i==0 else 1-g))
        l.paste(r.crop((0,0,cut,700)),(0,0))
        place(l,960,546)
        if 0<cut<1620:line((150+cut,196),(150+cut,896),red,5)
        note(286,253,'同一网格  /  2K 贴图版')
        note(1618,838,'纯色材质' if cut>810 else '基础色贴图',ink)
    if i==1:
        place(flat(0,704),519)
        line((970,235),(970,834),'#bacbc6',2)
        q=flat(3,716)
        t=Image.new('RGBA',q.size,ink)
        t.putalpha(q.getchannel('A').point(lambda k:255 if k>238 else 0))
        place(t,1360)
        center(1360,453,'？',132,'white')
        note(519,864,'原始立绘')
        note(1360,864,'背后还缺信息',red)
    if i==2:
        place(flat(0,708),480)
        place(flat(4,718),1390)
        center(925,516,'→',90,teal)
        note(480,873,'原画姿势')
        note(1390,873,'T 姿参考')
        if u>.32:
            for x in (1300,1480):circle(x,422,47)
    if i in (3,4,5):
        for k,x in enumerate([382,960,1538]):
            place(flat(k+1,726),x,519)
            note(x,888,('正面','侧面','背面')[k],teal if i==3 or k==i-3 else ink)
        if i==3:
            for y in [355,577]:
                line((88,y),(88+1740*smooth(u*2),y),red,3)
        if i==4:
            circle(955,287,92)
            circle(955,822,61)
            if u>.31:
                line((881,264),(696,227),red)
                note(637,225,'单眼可见',red)
                note(1158,800,'双脚重合',red)
        if i==5:
            circle(1538,446,74)
            circle(1440,280,52)
            if u>.35:note(1290,493,'腰结位置',red)
    if i==6:
        model(a=2*pi*f,scale=688)
        txt(108,326,'智能网格归档',38)
        txt(108,410,'49,634',70,teal)
        txt(108,485,'折算三角面',31)
        txt(1484,655,'纯色材质',39)
        txt(1484,718,'固定正交镜头',32,teal)
    if i==7:
        place(sil,758,544)
        for k in (-1,1):
            x=758+k*interp(219,395,g)
            line((x,199),(x,891),red if g<.7 else teal,5)
        txt(1302,390,'正面画高占比',41)
        txt(1302,493,'87.1%',94,teal)
        txt(1302,610,'1024 × 1024   /   正交',30)
        txt(1302,677,'手脚完整入画',36,teal)
    if i in (8,9):
        place(sil,532,538)
        if i==8:
            other=other_mask
            place(other,interp(1370,532,g),538)
        if i==9 or g==1:place(diff,532,538)
        if i==9 or g>.89:
            if i==8:
                center(1415,416,'原图和镜像重合的面积',40)
                line((1114,490),(1716,490))
                center(1415,566,'两张图合起来覆盖的面积',40)
                center(1415,727,'镜像重合率   /   IoU',39,teal)
            else:
                txt(1046,328,f'{iou:.1%}',116,ink)
                txt(1053,467,'橙色标出左右不一致的区域',38,red)
                txt(1053,567,'发饰、姿势也会改变这个数。',34)
                txt(1053,636,'适合同件对比，不能单独判退。',34)
                circle(535,277,134)
    if i==10:
        model(958,1700,690,scale=6420,x=.34,z=.25,roll=-1.53*g)
        note(296,254,'局部放大   /   同一只手')
        note(1630,832,'转过约 90°' if u>.47 else '正面观察',ink)
    if i==11:
        for x in (508,1395):
            p.ellipse((x-230,342,x+230,724),fill='#f1c6a4')
            p.ellipse((x-280,302,x+280,766),outline=teal,width=17)
        pts2=[(1395+int(277*math.cos(q)),534+int(223*math.sin(q)-122*g*math.exp(-((q-pi/2)/.4)**2))) for q in np.linspace(.08*pi,.92*pi,150)]
        p.rectangle((1102,588,1686,795),paper)
        p.ellipse((1165,342,1625,724),fill='#f1c6a4')
        p.line(pts2,red,17)
        center(508,532,'身体',45)
        center(1395,480,'身体',45)
        note(505,842,'衣料在外')
        note(1395,842,'局部向内穿入',red)
        note(1590,242,'截面示意  /  非实测',ink)
    if i==12:
        model(435,750,a=.5*f)
        line((782,535),(1019,535))
        for y in [358,706]:
            line((1019,535),(1019,y))
            line((1019,y),(1122,y))
        txt(1188,348,'A   整模 UV',59,teal)
        txt(1188,425,'为完整模型展开贴图坐标',32)
        txt(1188,691,'B   拆分补全',59)
        txt(1188,768,'分件处理，再分别贴图',32)
        if u>.45:note(1325,243,'本集走这条线')
    if i==13:
        for s in (-1,1):
            x=940+s*(210+210*g)
            poly=[(x+s*a,y) for a,y in [(-210,253),(-87,253),(-53,302),(114,357),(65,487),(-21,457),(3,793),(-210,793)]]
            p.polygon(poly,fill='#a5ded2' if s<0 else '#bdc8f4',outline=ink,width=5)
            for y in range(260,785,27):line((x-s*201,y),(x-s*201,y+14),red,5)
            for y in (356,470,582,694):line((x-s*180,y),(x-s*53,y),'white',4)
        note(936,857,'沿接缝展开   /   原理示意',ink)
        if g>.8:center(945,523,'UV 岛',56,teal)
    if i==14:
        model(474,805,a=.45*f,mode=5 if u>.29 else 1,col=True)
        im.paste(Image.blend(base,hot,smooth((u-.29)*6)),(1080,209))
        center(924,521,'→',82,red)
        note(465,853,'标记肩线附近及以上',red)
        note(1425,855,'同一区域的 UV 三角面',ink)
    if i==15:
        a=.35-.76*f
        model(548,940,660,scale=2250,z=.34,a=a,mode=4,col=True)
        for k in range(2):
            x=1164+k*325
            for m in range(4):
                for n in range(4):
                    dx=54 if not k else 76
                    dy=54 if not k else 33
                    y=516-2*dy
                    p.rectangle((x+m*dx,y+n*dy,x+(m+1)*dx,y+(n+1)*dy),fill=ink if (m+n)%2 else '#a7c5d3')
        note(1273,745,'方格')
        note(1642,745,'拉伸示意',red)
        note(519,847,'真实网格  /  棋盘贴图',ink)
    if i==16:
        for x in (381,1539):
            p.rounded_rectangle((x-207,348,x+207,716),42,'#d4e0e3')
            p.polygon([(x-143,622),(x+141,622),(x,395)],fill=red if g>.5 else teal)
            line((x+(215 if x<900 else -215),533),(960,533),ink,3)
        p.rectangle((740,314,1180,752),'white',ink,5)
        p.polygon([(819,622),(1101,622),(960,395)],fill=red if g>.5 else teal)
        for x,s in [(381,'表面 A'),(960,'共用的 UV 区域'),(1539,'表面 B')]:note(x,831,s,ink)
        center(960,243,'示意   /   镜像复用可以有意为之',34,teal)
    if i==17:
        model(474,790,585,y=473,a=.57*f,col=True,mode=0)
        im.paste(atlas.resize((546,546)),(1124,207))
        center(481,818,'67 个三维壳',50)
        center(1397,818,'6,571 个 UV 岛',50,teal)
        center(960,893,'莲 · 2K 贴图版    /    uv_peek    /    虚拟焊合后',28)
    if i==18:
        model(479,777,a=-.52+.48*f,mode=1,col=True)
        for k,(name,meaning) in enumerate([('map_Kd','底色'),('map_Pr','粗糙度'),('map_Pm','金属度'),('map_Ns','旧路径'),('map_refl','旧路径')]):
            y=285+k*116
            c=teal if k<3 else red
            txt(965,y,name,41)
            txt(1290,y,meaning,36)
            txt(1565,y,'找到文件' if k<3 else '引用失效',35,c)
            line((963,y+58),(1756,y+58),'#c3cdd0',2)
        note(1370,862,'复核材质表，别重复生成贴图',ink)
    if i==20:
        for k,x in enumerate((365,960,1555)):
            model(x,588,618,a=.56*math.sin(u*2*pi),mode=[0,4,1][k],col=True)
            note(x,873,['白模看形状','方格看变形','贴图看细节'][k])
    if i==21:
        model(1416,855,744,a=-.87+.87*f,col=True,mode=1)
        txt(126,386,'RigCheck',112)
        txt(134,535,'生成侧   /   莲 · 常服',48,teal)
        txt(134,665,'下一集     骨骼与动作',39)
    p.rectangle((0,0,W,168),paper)
    txt(89,60,'RIGCHECK     /     01     +     生成侧',28,teal)
    txt(88,126,titles[i],56)
    txt(1814,107,('开场' if i==0 else '参考图   G0' if i<6 else '白模检查   G1' if i<13 else 'UV 与贴图   G2' if i<21 else '下集预告')+f'      {i+1:02} / 22',30,ink,True,'rm')
    p.rectangle((0,930,W,H),ink)
    center(960,1000,lines[i].replace('|',''),41,'white')
    p.rectangle((0,1070,int(W*i/22),1079),'#43dbb8')
    return im




def soundtrack():
    sr=22050
    spans=[]
    sounds=[]
    for i in range(len(lines)):
        with wave.open(str(out/f'{i}.wav')) as a:
            assert a.getframerate()==sr and a.getnchannels()==1
            data=np.frombuffer(a.readframes(a.getnframes()),'<i2').astype(float)
        data*=.81/max(1,np.abs(data).max())
        duration=math.ceil((len(data)/sr+.64)*2)/2
        spans.append(duration)
        sounds.append(np.pad(data,(int(.24*sr),int(duration*sr)-len(data)-int(.24*sr))))
    y=np.concatenate(sounds)
    x=np.arange(2*sr)/sr
    for j in range(int(len(y)/sr*2)):
        notes=[[50,57,64,66],[45,52,61,64],[47,54,62,66],[43,50,57,62]][j//8%4]
        k=j*sr//2
        tone=notes[[0,2,3,1,2,3,1,2][j%8]]
        f=440*2**((tone-69)/12)
        a=.032*np.sin(2*pi*f*x)*np.exp(-2.4*x)*np.minimum(x*40,1)
        if not j%4:a+=.031*np.sin(pi*f*x)*np.sin(pi*x/2)
        y[k:k+len(a)]+=a[:len(y)-k]
    y[-sr:]*=np.linspace(1,0,sr)
    with wave.open(str(out/'sound.wav'),'wb') as w:
        w.setparams((1,2,sr,0,'NONE','NONE'))
        w.writeframes((y*32000).astype('<i2').tobytes())
    return spans
def stamp(t):
    return f'00:{int(t//60):02d}:{int(t%60):02d},{round(t%1*1000):03d}'
if __name__=='__main__':
    spans=soundtrack()
    elapsed=0
    subs=[]
    fps=24
    movie=out/'RigCheck-EP01.mp4'
    with open_stdin_pipe(['ffmpeg','-loglevel','error','-y','-f','rawvideo','-pix_fmt','rgb24','-s','1920x1080','-r',str(fps),'-i','-','-i',str(out/'sound.wav'),'-c:v','libx264','-preset','veryfast','-crf','16','-pix_fmt','yuv420p','-c:a','aac','-b:a','128k','-movflags','+faststart',str(movie)]) as proc:
        for i,span in enumerate(spans):
            print(i,elapsed,titles[i],flush=True)
            subs.append(str(i+1)+'\n'+stamp(elapsed)+' --> '+stamp(elapsed+span)+'\n'+lines[i].replace('|','\n')+'\n')
            n=int(span*fps)
            cached={}
            for j in range(n):
                u=j/(n-1)
                if i in (1,17,18):key=0 if i==1 else j
                elif i in (2,4,5,9,12,16):key=int(u*20)
                elif i in (0,7,8,10,11,13,19):key=max(int(.27*n),min(int(.7*n),j))
                else:key=j
                if key not in cached:
                    cached.clear()
                    picture=frame(i,u)
                    cached[key]=picture.tobytes()
                proc.stdin.write(cached[key])
            elapsed+=span
    (out/'EP01.srt').write_text('\n'.join(subs),encoding='utf8')
    raise SystemExit(proc.returncode)

