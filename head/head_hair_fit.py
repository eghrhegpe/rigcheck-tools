#!/usr/bin/env python3
"""头件与 T-pose 原图的头发轮廓拟合（通用工具）。

用途：给定一个头件 OBJ 和一张带头 T-pose 参考图，用一个正视渲染 + 2D 仿射搜索，
求出让头部（主要是头发）轮廓最贴合原图的水平/垂直缩放，输出 IoU、最优参数和差异图。

坐标系约定：OBJ 以 +X 为正面、Z 为高度（与 tripo3d-p2 直出一致）。
只做轮廓拟合，不判断五官比例——五官必须另用带贴图的头部特写核对。

用法：
  python head_hair_fit.py --head 头4.obj --ref tpose.png --out ./fit_head4 \
      [--clip-z 0.60] [--px 900] [--sx 0.70 1.30 0.02] [--sy 0.90 1.15 0.01]

输出：fit.json（best sx/sy/scale/dx/dy/IoU）、fit_overlay.png（原图/模型/叠加三联）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import argparse, json, os, sys, subprocess, tempfile
import numpy as np
from PIL import Image
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # 读数落盘唯一写法：tmp+fsync+replace

RENDER_PY = r'''
import bpy, sys, math
from mathutils import Vector, Matrix
argv = sys.argv[sys.argv.index("--")+1:]
obj_path, out_png, clip_z, ortho, cz = argv[0], argv[1], float(argv[2]), float(argv[3]), float(argv[4])
TEX = argv[5] if len(argv)>5 and argv[5]!="-" else None
bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=obj_path)
o=[x for x in bpy.context.selected_objects if x.type=='MESH'][0]
o.data.transform(o.matrix_world); o.matrix_world=Matrix.Identity(4)
# 剪掉下巴以下（长辫会一路垂到 z=0，不剪会把头部包围盒拉长）
import bmesh
bm=bmesh.new(); bm.from_mesh(o.data)
kill=[f for f in bm.faces if sum(v.co.z for v in f.verts)/len(f.verts) < clip_z]
bmesh.ops.delete(bm, geom=kill, context='FACES')
bm.to_mesh(o.data); bm.free()
sc=bpy.context.scene
sc.render.engine='BLENDER_WORKBENCH'
sc.render.resolution_x=900; sc.render.resolution_y=1000; sc.render.resolution_percentage=100
sc.render.film_transparent=False
sh=sc.display.shading; sh.light='STUDIO'; sh.color_type='TEXTURE' if TEX else 'OBJECT'; sh.show_shadows=False
if TEX:
    img=bpy.data.images.load(TEX)
    m=bpy.data.materials.new("tex"); m.use_nodes=True
    bs=m.node_tree.nodes["Principled BSDF"]
    t=m.node_tree.nodes.new("ShaderNodeTexImage"); t.image=img
    m.node_tree.links.new(t.outputs["Color"], bs.inputs["Base Color"])
    o.data.materials.append(m)
sh.background_type='VIEWPORT'; sh.background_color=(0,1,0)
o.color=(0.8,0.8,0.8,1)
cd=bpy.data.cameras.new("c"); cd.type='ORTHO'; cd.ortho_scale=ortho
cam=bpy.data.objects.new("c",cd); sc.collection.objects.link(cam)
dv=Vector((1,0,0)); cam.location=Vector((0,0,cz))+dv*5
cam.rotation_euler=dv.to_track_quat('Z','Y').to_euler()
sc.camera=cam; sc.render.filepath=out_png
bpy.ops.render.render(write_still=True)
'''

def render_head(obj, out_png, clip_z, ortho, cz, bpy_python, basecolor=None):
    tmp = out_png + ".render.py"
    open(tmp, "w", encoding="utf-8").write(RENDER_PY)
    subprocess.run([bpy_python, tmp, "--", obj, out_png, str(clip_z), str(ortho), str(cz), basecolor or "-"], check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

def mask_of(img, bg=None):
    a = np.asarray(img.convert("RGB")).astype(int)
    if bg is None: bg = a[0, 0]
    return (np.abs(a - bg).sum(2) > 20)

def art_head_box(m):
    ys, xs = np.where(m)
    y0, y1 = ys.min(), ys.max(); h = y1 - y0 + 1
    spans = {}
    for y in range(y0, min(y1, y0 + int(0.35*h))):
        x = np.where(m[y])[0]
        if len(x): spans[y] = (x.min(), x.max())
    # 脖子 = 头部下方第一个宽度极小值
    best = None
    for y in range(y0 + int(0.10*h), y0 + int(0.26*h)):
        if y in spans and y+1 in spans:
            w = spans[y][1] - spans[y][0]
            if best is None or w < best[1]: best = (y, w)
    ychin = best[0] if best else y0 + int(0.17*h)
    wid = max(spans[y][1]-spans[y][0] for y in spans if y < ychin)
    cx = int(np.mean([(spans[y][0]+spans[y][1])/2 for y in spans if y < ychin]))
    x0, x1 = cx - wid//2 - 6, cx + wid//2 + 6
    return x0, x1, y0, ychin, wid, ychin - y0 + 1

def pink_mask(img):
    a=np.asarray(img.convert("RGB")).astype(int)
    r,g,b=a[...,0],a[...,1],a[...,2]
    return (r-g>25)&(r>80)&(b>=g-8)

def fit(head_obj, ref_png, out_dir, clip_z=0.60, px=900, sx=(0.70,1.30,0.02), sy=(0.90,1.15,0.01), bpy_python=None, basecolor=None):
    os.makedirs(out_dir, exist_ok=True)
    png = os.path.join(out_dir, "head_mask.png")
    render_head(head_obj, png, clip_z, 0.62, 0.70, bpy_python, basecolor)
    mm = pink_mask(Image.open(png)) if basecolor else mask_of(Image.open(png))
    ys, xs = np.where(mm)
    mc = Image.open(png).crop((xs.min(), ys.min(), xs.max()+1, ys.max()+1)).convert("RGB")
    am_img = Image.open(ref_png).convert("RGB")
    am = pink_mask(am_img) if basecolor else mask_of(am_img)
    ax0, ax1, ay0, ay1, wid, hh = art_head_box(am)
    art = am_img.crop((ax0, ay0, ax1, ay1+1))
    art_m = am[ay0:ay1+1, ax0:ax1]
    AH, AW = art_m.shape
    best = None
    for sy_ in np.arange(sy[0], sy[1]+1e-9, sy[2]):
        H = int(mc.height * (AH / mc.height) * sy_)
        if H <= 4: continue
        for sx_ in np.arange(sx[0], sx[1]+1e-9, sx[2]):
            W = max(2, int(mc.width * (AH / mc.height) * sx_))
            rs = mc.resize((W, H), Image.LANCZOS)
            rm = pink_mask(rs) if basecolor else mask_of(rs)
            canvas = np.zeros((AH, AW), bool)
            ox = (AW - W)//2; oy = AH - H
            x0, x1 = max(0, ox), min(AW, ox+W); y0, y1 = max(0, oy), min(AH, oy+H)
            if x1 <= x0 or y1 <= y0: continue
            sub = rm[y0-oy:y1-oy, x0-ox:x1-ox]
            canvas[y0:y1, x0:x1] = sub
            inter = (canvas & art_m).sum(); union = (canvas | art_m).sum()
            iou = inter/union if union else 0
            if best is None or iou > best[0]:
                best = (iou, float(sy_), float(sx_), W, H)
    iou, sy_b, sx_b, W, H = best
    # 参考图的头高在像素上换算成世界高度，供 3D 缩放使用
    ppm = 1000.0/0.62  # 渲染像素/世界单位
    head_px = mc.height
    scale_world = (AH / head_px) * sy_b
    overlay = np.array(art).copy()
    rs = mc.resize((W, H), Image.LANCZOS)
    arr = np.asarray(rs).copy()
    rm2 = pink_mask(rs) if basecolor else mask_of(rs)
    ox = (AW - W)//2; oy = AH - H
    for yy in range(H):
        ty = oy + yy
        if ty < 0 or ty >= AH: continue
        for xx in range(W):
            tx = ox + xx
            if tx < 0 or tx >= AW: continue
            if rm2[yy, xx]:
                overlay[ty, tx] = (overlay[ty, tx]*0.3 + np.array([210,50,45])*0.7)
    res = {"head": head_obj, "ref": ref_png, "art_head_px": int(hh), "art_head_w": int(wid),
           "model_head_px": int(head_px), "best": {"iou": round(iou,4), "sy": round(sy_b,4),
           "sx": round(sx_b,4), "world_scale_z": round(scale_world,4)}, "clip_z": clip_z}
    Image.fromarray(overlay.astype(np.uint8)).save(os.path.join(out_dir, "fit_overlay.png"))
    write_json(os.path.join(out_dir, 'fit.json'), res, indent=1)
    return res

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--head", required=True)
    ap.add_argument("--ref", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--clip-z", type=float, default=0.60)
    ap.add_argument("--sx", nargs=3, type=float, default=[0.70,1.30,0.02])
    ap.add_argument("--sy", nargs=3, type=float, default=[0.90,1.15,0.01])
    ap.add_argument("--bpy-python", default=sys.executable)
    ap.add_argument("--basecolor", default=None)
    a = ap.parse_args()
    r = fit(a.head, a.ref, a.out, a.clip_z, sx=a.sx, sy=a.sy, bpy_python=a.bpy_python, basecolor=a.basecolor)
    print(json.dumps(r["best"], ensure_ascii=False))
