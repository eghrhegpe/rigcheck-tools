"""part_scan.py — 易混/易干扰部位的统一摸排扫描（2026-12-09）。

按 mesh 统计：顶点、bbox、低于髋线比例、跨类权重（torso/arm/leg/skirt 同顶点 ≥2 类）、薄片判定。
启发式，不含材质语义；薄片会把睫毛/眼睑一起抓进来，读表按语义剔。

用法：python _rigcheck/part_scan.py --list paths.json --out scan.json
"""
from pathlib import Path
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, json, glob, os, sys
from mathutils import Vector
from rigcheck_util import write_json  # noqa: E402
def cls(n):
    n=n.lower()
    if "head" in n or "neck" in n or n.endswith("spine.006"): return "head"
    if "spine" in n or n=="root" or "pelvis" in n or "hips" in n: return "torso"
    if "arm" in n or "hand" in n or "shoulder" in n or "clavicle" in n: return "arm"
    if "thigh" in n or "shin" in n or "foot" in n or "toe" in n or "leg" in n: return "leg"
    if "skirt" in n or "cloth" in n: return "skirt"
    return "other"

def scan(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        bpy.ops.import_scene.gltf(filepath=path)
    except Exception as e:
        return {"path":path,"error":str(e)}
    arm=None
    for o in bpy.data.objects:
        if o.type=="ARMATURE": arm=o; break
    hip=None; headb=None
    if arm:
        for b in arm.data.bones:
            if b.name in ("DEF-spine","spine","root","DEF-pelvis"):
                hip=arm.matrix_world @ b.head_local
            if "head" in b.name.lower() or b.name.endswith("spine.006"):
                headb=arm.matrix_world @ b.head_local
    meshes=[o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>0]
    out={"path":path,"verts":sum(len(o.data.vertices) for o in meshes),"parts":[],"hip":None}
    if hip: out["hip"]=round(hip.z,3)
    for o in meshes:
        me=o.data; mw=o.matrix_world
        pts=[mw @ v.co for v in me.vertices]
        mn=Vector((min(p.x for p in pts),min(p.y for p in pts),min(p.z for p in pts)))
        mx=Vector((max(p.x for p in pts),max(p.y for p in pts),max(p.z for p in pts)))
        dim=mx-mn
        units=sum(1 for v in me.vertices)/max(1,len(me.vertices))*0
        # 权重类占比：按顶点主骨分类
        gnames={g.index:g.name for g in o.vertex_groups}
        cnt={"head":0,"torso":0,"arm":0,"leg":0,"skirt":0,"other":0}
        cross=0
        for v in me.vertices:
            best=None;bw=-1;cats=set()
            for ge in v.groups:
                if ge.weight>0.08: cats.add(cls(gnames.get(ge.group,"")))
                if ge.weight>bw: bw=ge.weight; best=cls(gnames.get(ge.group,""))
            if best: cnt[best]+=1
            if len({"torso","arm","leg","skirt"} & cats)>=2: cross+=1
        below=0
        if hip:
            below=sum(1 for p in pts if p.z<hip.z-0.03)/len(pts)
        dims=[dim.x,dim.y,dim.z]; sdim=sorted(dims)
        thin=(sdim[0]<0.05 and sdim[2]/max(sdim[0],1e-6)>6)
        rec={"n":o.name,"v":len(me.vertices),"dims":{k:round(v,2) for k,v in zip("xyz",dims)},
             "below_hip":round(below,2),"cross":round(cross/len(pts),2),"cats":{k:round(v/len(pts),2) for k,v in cnt.items() if v},
             "thin":thin,"zmin":round(mn.z,2),"zmax":round(mx.z,2)}
        out["parts"].append(rec)
    return out


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser(description="逐件统计跨类权重/薄片/裙域，供易混部位摸排")
    ap.add_argument("--list", required=True, help="GLB 路径列表（JSON 数组或每行一个）")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    txt = Path(a.list).read_text(encoding="utf-8").strip()
    paths = json.loads(txt) if txt.startswith("[") else [l.strip() for l in txt.splitlines() if l.strip()]
    res = [scan(p) for p in paths]
    write_json(a.out, res)
    print("SCANNED", len(res))

