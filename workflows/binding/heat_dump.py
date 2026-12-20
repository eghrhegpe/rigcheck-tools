import tempfile
# path bootstrap: repo root + script dir (moved into workflows/binding)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
# 跨族：pose_sweep 已搬进 pose/（2026-12-12 分层），只插根会 ModuleNotFoundError
_sys.path.insert(0, _os.path.join(_rc_ROOT, "pose"))
from rigcheck_util import write_json  # noqa: E402
import sys, json, os
import bpy, numpy as np, pose_sweep as ps, measure_metrics as mm
from section import section_compare as sc
from core import pose as core_pose
from rigcheck_util import parse_kv_argv
o = parse_kv_argv()
out_json = str(o.get("out", os.path.join(tempfile.gettempdir(), "heat_data.json")))
part = str(o.get("part", "head"))
band_lo, band_hi = float(o.get("lo", 0.55)), float(o.get("hi", 0.85))
DEGS = [float(x) for x in str(o.get("degs", "-10,-20,-30,-45,-55,-70")).split(",")]
probe = str(o.get("bone", "DEF-spine.003"))
BONES = [b.strip() for b in str(o.get("bones", "DEF-spine.001,DEF-spine.002,DEF-spine.003,DEF-spine.004")).split(",")]
ARM=sc._main_armature(); MESH=[x for x in bpy.data.objects if x.type=="MESH"]
ob=bpy.data.objects[part]
gi={g.name:g.index for g in ob.vertex_groups}
n=len(ob.data.vertices)
co=np.array([v.co[:] for v in ob.data.vertices])
W=np.zeros((n,4))
for vi,v in enumerate(ob.data.vertices):
    for g in v.groups:
        for j,b in enumerate(BONES):
            if g.group==gi.get(b,-1): W[vi,j]=g.weight
ps._clear(ARM)
if ps.BASE:
    core_pose.apply_base(ARM, ps.BASE)
ps._flush()
rest=ps._co(ob)
e=np.array([x.vertices[:] for x in ob.data.edges])
b0=np.linalg.norm(rest[e[:,0]]-rest[e[:,1]],axis=1); k=mm.keep_mask(b0); e2=e[k]; b0k=b0[k]
zmid=0.5*(rest[e2[:,0]][:,2]+rest[e2[:,1]][:,2])
band=(zmid>band_lo)&(zmid<band_hi)
stretch={}
for deg in DEGS:
    ps._pose2(ARM,probe,deg,0.0)
    cur=ps._co(ob)
    r=np.linalg.norm(cur[e2[:,0]]-cur[e2[:,1]],axis=1)/b0k
    vmax=np.ones(n)
    for a,b,rr in zip(e2[:,0],e2[:,1],r):
        vmax[a]=max(vmax[a],rr); vmax[b]=max(vmax[b],rr)
    stretch[str(deg)]={"vmax":[round(float(x),3) for x in vmax],
        "band_p999":round(float(np.quantile(r[band],0.999)),3),
        "band_p50":round(float(np.quantile(r[band],0.5)),3),
        "band_hot":int((r[band]>2.5).sum()),
        "all_p999":round(float(np.quantile(r,0.999)),3),
        "all_max":round(float(r.max()),3)}
# 全资产 skin 并集 p99.9 随角度（对照：闸门口径）
allskin={}
for deg in DEGS:
    rows=[r for r in ps.sweep_union(ARM,MESH,[probe],[deg],(0,),klass_filter="skin")]
    allskin[str(deg)]=rows[0]["p999"] if rows else None
ps._clear(ARM)
write_json(out_json, {"part":"head","bones":BONES,"x":[round(float(v),4) for v in co[:,0]],
  "z":[round(float(v),4) for v in co[:,2]],"w":[[round(float(x),4) for x in row] for row in W],
  "stretch":stretch,"allskin":allskin})
print("DUMP %s verts=%d wmax=%s" % (out_json, n, [round(float(W[:,j].max()),3) for j in range(4)]))
