"""块界位移阶跃（只读）：跨件同源顶点对在骨骼驱动下的位移差 + 骨集 Jaccard。
用法: blender -b <blend> --python workflows/binding/boundary_step.py -- <blend> [--json out]
"""
# path bootstrap: repo root + script dir (moved into workflows/binding)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import bpy,sys,json,math,numpy as np
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import write_json  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace）
from core.weight import vertex_weight_dict  # noqa: E402
from core.eval import vert_array  # noqa: E402
from core.geom import build_kdtree  # noqa: E402
argv=_argv()
src=argv[0]; out=argv[1] if len(argv)>1 else None
bpy.ops.wm.open_mainfile(filepath=src)
arm=[o for o in bpy.data.objects if o.type=='ARMATURE'][0]
meshes=[o for o in bpy.data.objects if o.type=='MESH' and len(o.data.vertices)>0]
# 跨件界对：空间重合（拆件按顶点删，同源不复制，只能按坐标配对）
from mathutils import kdtree
P0=[(ob.matrix_world@v.co) for ob in meshes for v in ob.data.vertices]
ids=[(ob.name,i) for ob in meshes for i in range(len(ob.data.vertices))]
kd=build_kdtree(P0)
pairs=set()
for i in range(len(P0)):
    best=None
    for (c,j,d) in kd.find_range(P0[i],2e-2):
        if j==i or ids[j][0]==ids[i][0]: continue
        if best is None or d<best[0]: best=(d,j)
    if best is not None: pairs.add((ids[i],ids[best[1]]))
pairs=sorted(pairs)
print("PAIRS",len(pairs),"src",len(P0))
r0=np.array([float(np.linalg.norm(P0[ids.index(a)]-P0[ids.index(b)])) for a,b in pairs]) if pairs else np.array([])
if len(r0): print("R0_MM p10=%.2f p50=%.2f p90=%.2f max=%.2f"%(np.percentile(r0,10)*1000,np.median(r0)*1000,np.percentile(r0,90)*1000,r0.max()*1000))
def eval_all():
    return {ob.name: vert_array(ob) for ob in meshes}
def setpose(rots):
    for pb in arm.pose.bones: pb.rotation_mode='XYZ'; pb.rotation_euler=(0,0,0); pb.location=(0,0,0)
    for name,ax,deg in rots:
        pb=arm.pose.bones.get(name)
        if pb: pb.rotation_euler[ax]=math.radians(deg)
    bpy.context.view_layer.update()
POSES={"rest":[],"thigh45":[("DEF-thigh.L",0,45)],"spine25":[("DEF-spine",2,25)],
       "arm60":[("DEF-upper_arm.L",1,60)],"knee50":[("DEF-shin.L",0,50)]}
res={}
for nm,rots in POSES.items():
    setpose(rots); P=eval_all()
    ds=[]; pr=[]; buckets=[]
    for (n1,i1),(n2,i2) in pairs:
        d=float(np.linalg.norm(P[n1][i1]-P[n2][i2]))
        r=float(np.linalg.norm(P0[ids.index((n1,i1))]-P0[ids.index((n2,i2))]))
        rr=d/max(r,1e-3)   # r0 重合(0mm)时用 1mm 作分母，避免除零伪影
        ds.append(rr); buckets.append((r,rr))
        if nm!="rest":
            pr.append((rr,n1,n2))
    ds=np.array(ds)
    res[nm]={"n":len(ds),"ratio_median":round(float(np.median(ds)),4),
             "ratio_p95":round(float(np.percentile(ds,95)),4),
             "ratio_p999":round(float(np.percentile(ds,99.9)),4),
             "ratio_max":round(float(ds.max()),4)}
    if pr:
        pr.sort(reverse=True); res[nm]["worst"]=[(round(d,3),a,b) for d,a,b in pr[:5]]
    print("POSE",nm,res[nm])
    if nm in ("thigh45","arm60","knee50"):
        bb=[]
        for (n1,i1),(n2,i2) in pairs:
            if n1.startswith("body__b") and n2.startswith("body__b"):
                r=float(np.linalg.norm(P0[ids.index((n1,i1))]-P0[ids.index((n2,i2))]))
                rr=float(np.linalg.norm(P[n1][i1]-P[n2][i2]))/max(r,1e-6)
                bb.append((rr,r,n1,n2))
        if bb:
            a=np.array([x[0] for x in bb])
            print("   BODY2BODY n=%d p50=%.3f p95=%.3f max=%.2f"%(len(a),np.median(a),np.percentile(a,95),a.max()))
            bb.sort(reverse=True); print("   B2B worst:",[(round(x[0],2),round(x[1]*1000,1),x[2],x[3]) for x in bb[:4]])
    if nm=="thigh45" and buckets:
        from collections import Counter
        c=Counter(); cr={}
        for (n1,i1),(n2,i2) in pairs:
            r=float(np.linalg.norm(P0[ids.index((n1,i1))]-P0[ids.index((n2,i2))]))
            if r<1.5e-3:
                k=tuple(sorted((n1,n2))); c[k]+=1
                rr=float(np.linalg.norm(P[n1][i1]-P[n2][i2]))/max(r,1e-6)
                cr[k]=max(cr.get(k,0),rr)
        print("   SMALLGAP top:", [(tuple(x[0]),x[1],round(cr[x[0]],1)) for x in c.most_common(8)])
    if nm!="rest" and buckets:
        for lo,hi in ((0,1e-3),(1e-3,3e-3),(3e-3,1e-2),(1e-2,1e9)):
            rr=np.array([x[1] for x in buckets if lo<=x[0]<hi])
            if len(rr): print("   BUCKET r0=[%.0f,%.0f)mm n=%d ratio p50=%.3f p95=%.3f max=%.2f"%(
                lo*1000,hi*1000,len(rr),np.median(rr),np.percentile(rr,95),rr.max()))
# 界点骨集 Jaccard（rest，按顶点组）
obn={ob.name:ob for ob in meshes}
def gset(name,i):
    ob=obn[name]; v=ob.data.vertices[i]
    return set(vertex_weight_dict(v, ob.vertex_groups, 0.01))
js=[]
for (n1,i1),(n2,i2) in pairs:
    a,b=gset(n1,i1),gset(n2,i2)
    if not a or not b: continue
    js.append(len(a&b)/len(a|b))
js=np.array(js)
print("JACCARD n=%d median=%.3f p05=%.3f zero=%.1f%%"%(len(js),float(np.median(js)),float(np.percentile(js,5)),float((js==0).mean()*100))
)
if out: write_json(out, res, indent=1)
