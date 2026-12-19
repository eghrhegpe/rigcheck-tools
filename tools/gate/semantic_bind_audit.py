import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
import bpy,sys,os,glob,math,collections,bmesh
import numpy as np
def part(n):
    n=n.lower().replace("def-","").replace("mixamorig:","").replace("mixamorig","")
    if "autoskirt" in n or "skirt" in n: return "skirt"
    for k in ("palm","thumb","finger","wrist","hand"): 
        if k in n: return "hand"
    for k in ("forearm","lowerarm"): 
        if k in n: return "forearm"
    for k in ("upper_arm","upperarm"):
        if k in n: return "upperarm"
    if "shoulder" in n or "clavicle" in n: return "shoulder"
    if "breast" in n: return "breast"
    for k in ("thigh","upleg"):
        if k in n: return "thigh"
    for k in ("shin","calf","knee"):
        if k in n: return "shin"
    for k in ("foot","toe"):
        if k in n: return "foot"
    for k in ("pelvis","hips"): 
        if k in n: return "pelvis"
    if "spine" in n or "chest" in n or "head" in n or "neck" in n: return "torso"
    return "other"
def run(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try: bpy.ops.import_scene.gltf(filepath=path)
    except Exception: print("FAIL",os.path.basename(path)); return
    body=max([o for o in bpy.data.objects if o.type=="MESH" and len(o.data.vertices)>500],key=lambda o:len(o.data.vertices))
    me=body.data; mw=body.matrix_world
    P=np.array([(mw@v.co)[:] for v in me.vertices]); H=float(P[:,2].max())
    cx,cy=P[:,0].mean(),P[:,1].mean()
    gn={g.index:g.name for g in body.vertex_groups}
    dom={}
    for v in me.vertices:
        gs=[(g.weight,g.group) for g in v.groups]
        dom[v.index]=gn.get(max(gs)[1],"0") if gs else "<none>"
    bm=bmesh.new(); bm.from_mesh(me); bm.verts.ensure_lookup_table()
    seen=set(); bad=[]
    for v in bm.verts:
        if v.index in seen: continue
        seen.add(v.index); st=[v]; ids=[v.index]
        while st:
            c=st.pop()
            for e in c.link_edges:
                o=e.other_vert(c)
                if o.index not in seen: seen.add(o.index); st.append(o); ids.append(o.index)
        if len(ids)<60: continue
        zs=P[ids,2]; rr=np.hypot(P[ids,0]-cx,P[ids,1]-cy)
        cnt=collections.Counter(part(dom[i]) for i in ids)
        top,cn=cnt.most_common(1)[0]
        share=cn/len(ids)
        zlo,zhi=zs.min()/H,zs.max()/H; rmean=rr.mean()/H
        # 裙/胯带：z 0.35-0.62、外扩 r>0.09、整岛
        if 0.33<=zlo and zhi<=0.66 and rmean>0.09 and top in ("forearm","hand","upperarm"):
            bad.append(("SKIRT_ON_ARM",len(ids),round(zlo,2),round(zhi,2),round(rmean,3),dict(cnt),share))
        if zlo>0.75 and top in ("thigh","shin","foot","pelvis"):
            bad.append(("HEAD_ON_LEG",len(ids),round(zlo,2),round(zhi,2),round(rmean,3),dict(cnt),share))
    print("ISLSEM|%s|H=%.2f|bad=%d"%(os.path.basename(path),H,len(bad)))
    for b in bad[:8]:
        print("  BAD|%s|n=%d|z=%.2f-%.2f|r=%.3f|%s|%.0f%%"%(b[0],b[1],b[2],b[3],b[4],{k:v for k,v in b[5].items()},100*b[6]))
argv=[p for p in (_argv()) if p.endswith(".glb")]
paths=argv or sorted(glob.glob("rigcheck-dist/**/*.glb",recursive=True))
for p in paths: run(p)
