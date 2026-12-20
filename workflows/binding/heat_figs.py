import os, tempfile
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from rigcheck_util import read_json  # noqa: E402
import json, math
from PIL import Image, ImageDraw, ImageFont
import argparse


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.join(tempfile.gettempdir(), "heat_data.json"))
    ap.add_argument("--outdir", default=os.path.join(tempfile.gettempdir(), "heat"))
    a=ap.parse_args()
    D=read_json(a.data)
    import os; os.makedirs(a.outdir, exist_ok=True)
    OUT=a.outdir
    F='/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'
    FB='/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
    def f(sz,b=False): return ImageFont.truetype(FB if b else F, sz)
    def jet(v):
        v=max(0,min(1,v))
        r=max(0,min(1,1.5-abs(4*v-3))); g=max(0,min(1,1.5-abs(4*v-2))); b=max(0,min(1,1.5-abs(4*v-1)))
        return (int(r*255),int(g*255),int(b*255),255)
    Z0,Z1=0.55,0.88      # 展示胸腰段
    X0,X1=-0.10,0.10
    def panel(dr,box,label,vals,vmax,sub):
        x0,y0,x1,y1=box; w=x1-x0; h=y1-y0
        dr.rectangle([x0,y0,x1,y1],fill=(250,250,250))
        for xi,zi,v in zip(D['x'],D['z'],vals):
            if zi<Z0 or zi>Z1: continue
            px=x0+(xi-X0)/(X1-X0)*w; py=y1-(zi-Z0)/(Z1-Z0)*h
            dr.ellipse([px-1.6,py-1.6,px+1.6,py+1.6],fill=jet(v/vmax))
        dr.rectangle([x0,y0,x1,y1],outline=(160,160,160))
        dr.rectangle([x0,y0,x0+min(w,300),y0+48],fill=(255,255,255))
        dr.text((x0+8,y0+6),label,font=f(17,True),fill=(20,20,20))
        dr.text((x0+8,y0+28),sub,font=f(12),fill=(70,70,70))
    # 图1 四骨
    S=430; PAD=14; TITLE_H=60
    img=Image.new('RGB',(2*S+3*PAD, 2*S+3*PAD+TITLE_H+40),'white')
    dr=ImageDraw.Draw(img)
    dr.text((PAD,12),'图1 四骨宽混合是设计：spine.001–004 各占一段，四段平滑重叠',font=f(19,True),fill=(0,0,0))
    names=[('DEF-spine.001','骨盆/下腰'),('DEF-spine.002','腰'),('DEF-spine.003','胸'),('DEF-spine.004','上胸')]
    mx=[max(r[j] for r in D['w']) for j in range(4)]
    for j,(b,zh) in enumerate(names):
        cx=PAD+(j%2)*(S+PAD); cy=TITLE_H+12+(j//2)*(S+PAD)
        panel(dr,(cx,cy,cx+S,cy+S),'%s（%s）'%(b,zh),[r[j] for r in D['w']],mx[j],
              '最大权重 %.2f  ·  蓝=0 红=该骨峰值'%mx[j])
    # 色条
    cbx=PAD; cby=TITLE_H+12+2*S+PAD+8; cbw=2*S+PAD; cbh=14
    for i in range(cbw):
        dr.rectangle([cbx+i,cby,cbx+i+1,cby+cbh],fill=jet(i/cbw))
    dr.text((cbx,cby+cbh+4),'权重 0 → 峰值（每图独立归一，蓝0 / 红≈0.32）· 相邻红带的黄/绿交界 = 0.2–0.3 的混合过渡区',font=f(13),fill=(60,60,60))
    img.save('heat/fig1_weights.png') if False else None
    img.save(os.path.join(OUT,'heat_1_weights.png'))
    # 图2 拉伸
    def kget(d, a):
        for k in (str(a), str(float(a)), '%.1f' % a):
            if k in d: return d[k]
        raise KeyError(a)
    ST=kget(D['stretch'],-70)
    img2=Image.new('RGB',(S+2*PAD+60, S+TITLE_H+70),'white'); dr2=ImageDraw.Draw(img2)
    dr2.text((PAD,12),'图2 拉伸落在腰段：spine.003 −70° 边长比',font=f(18,True),fill=(0,0,0))
    panel(dr2,(PAD,TITLE_H+6,PAD+S,TITLE_H+6+S),'边长比热力图  0.55≤z≤0.88',
          ST['vmax'],3.6-0.0,'比值 1.0×→蓝，3.6×→红（取顶点邻边最大）')
    dr2.text((PAD,TITLE_H+6+S+6),'head 件实为「腰–头整段皮肤壳」；红=拉伸大，集中在 z 0.60–0.75',font=f(12),fill=(60,60,60))
    dr2.text((PAD,TITLE_H+6+S+26),'band p99.9 %.2fx  ·  band max %.2fx  ·  热边(>2.5×) %d 条'%(
        ST['band_p999'],max(ST['vmax']),ST['band_hot']),font=f(13),fill=(40,40,40))
    for i in range(S):
        dr2.rectangle([PAD+i,TITLE_H+6+S+52,PAD+i+1,TITLE_H+6+S+64],fill=jet(i/S))
    dr2.text((PAD,TITLE_H+6+S+68),'1.0× → 3.6×',font=f(12),fill=(60,60,60))
    img2.save(os.path.join(OUT,'heat_2_stretch.png'))
    # 图3 曲线
    angles=[-10,-20,-30,-45,-55,-70]
    band=[kget(D['stretch'],a)['band_p999'] for a in angles]
    alls=[kget(D['allskin'],a) for a in angles]
    W3,H3=900,560; img3=Image.new('RGB',(W3,H3),'white'); dr3=ImageDraw.Draw(img3)
    L,R,T,B=110,60,90,90
    def px(a): return L+(a-(-80))/70*(W3-L-R)
    def py(v): return H3-B-(v-1.0)/(3.6-1.0)*(H3-T-B)
    dr3.text((40,22),'图3 单骨角度阶梯：拉伸随角度单调积累，−70° 在尾部不在常态',font=f(19,True),fill=(0,0,0))
    # 生理区
    dr3.rectangle([px(-12),T,W3-R,H3-B],fill=(228,240,228))
    dr3.rectangle([W3-R-196,T+6,W3-R-6,T+58],fill=(255,255,255))
    dr3.rectangle([W3-R-250,T+6,W3-R-4,T+64],fill=(255,255,255))
    dr3.text((W3-R-244,T+10),'生理区间：屈伸 10–12°/节',font=f(11),fill=(40,90,40))
    dr3.text((W3-R-244,T+26),'L3–L4 侧弯 ≤8°',font=f(11),fill=(40,90,40))
    dr3.text((W3-R-244,T+44),'−70° 是它的 6 倍',font=f(11),fill=(40,90,40))
    for v in (1.0,1.5,2.0,2.5,3.0,3.5):
        dr3.line([L,py(v),W3-R,py(v)],fill=(226,226,226))
        dr3.text((L-52,py(v)-9),'%.1fx'%v,font=f(12),fill=(90,90,90))
    dr3.line([L,py(2.0),W3-R,py(2.0)],fill=(200,80,80),width=2)
    dr3.text((W3-R-150,py(2.0)-20),'skin 阈值 2.00×',font=f(12),fill=(200,80,80))
    for a in angles:
        dr3.line([px(a),H3-B,px(a),H3-B+5],fill=(120,120,120))
        dr3.text((px(a)-16,H3-B+10),'%d°'%a,font=f(12),fill=(60,60,60))
    dr3.line(list(zip([px(a) for a in angles],[py(v) for v in band])),fill=(30,90,200),width=3)
    dr3.line(list(zip([px(a) for a in angles],[py(v) for v in alls])),fill=(210,130,20),width=2)
    for a,v in zip(angles,band):
        dr3.ellipse([px(a)-4,py(v)-4,px(a)+4,py(v)+4],fill=(30,90,200))
        dr3.text((px(a)-12,py(v)-24),'%.2f'%v,font=f(12),fill=(30,60,150))
    dr3.text((L+10,T+12),'— 胸腰带 0.55–0.88 的 p99.9',font=f(13),fill=(30,90,200))
    dr3.text((L+10,T+34),'— 全资产 skin 并集 p99.9（闸门口径）',font=f(13),fill=(210,130,20))
    dr3.text((W3/2-40,H3-40),'单骨角度',font=f(14),fill=(40,40,40))
    img3.save(os.path.join(OUT,'heat_3_ladder.png'))
    print('FIGS ok -> %s' % OUT)


if __name__ == "__main__":
    main()
