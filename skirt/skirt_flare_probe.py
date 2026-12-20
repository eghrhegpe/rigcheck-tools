"""skirt_flare_probe.py — 「外扩（flare）」校正量的可行性探针（ADR 二十.211）。

问的问题：55° 外展时腿从裙摆侧口穿出，**不跟大腿、只把裙面沿径向顶开**能不能压住交叠？

口径：
  - 腿面集 = DEF-thigh/DEF-shin 权重>0.5 的面；裙面集 = SKIRT-* 权重>0.05 的面；
  - 交叠 = 同一 evaluated 世界坐标下两组 BVH 的 overlap 数（rest 与 pose 取差）；
  - 外扩 = 沿 (x,y) 径向推 `A` 毫米，权重 = 角度带（两腿方向 ±45° cos 平滑）× 高度门限；
    `--lock` 控制腰口锁定带（越界部分近腰也参与）。
  - 只改 evaluated 坐标（理想校正形状），不写回权重；用于判断方向值不值得做。

用法：
  blender -b --factory-startup <blend> --python skirt_flare_probe.py -- <deg> [lock]
  产物：stdout 一行 FLARE 读数 + /tmp/flare_sweep.json
"""
import os, tempfile
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
import bpy, sys, math, json
import numpy as np
from mathutils import Matrix
from mathutils.bvhtree import BVHTree
argv = sys.argv[sys.argv.index("--")+1:]
DEG = float(argv[0]) if argv else 55.0
LOCKD = float(argv[1]) if len(argv)>1 else 0.08
ob = max([o for o in bpy.data.objects if o.type=='MESH'], key=lambda o: len(o.data.vertices))
arm = [o for o in bpy.data.objects if o.type=='ARMATURE'][0]
me = ob.data
gi = {g.name:g.index for g in ob.vertex_groups}
n = len(me.vertices)
leg_ids=[gi[nm] for nm in ("DEF-thigh.L","DEF-thigh.R","DEF-shin.L","DEF-shin.R") if nm in gi]
sk_ids=[i for nm,i in gi.items() if nm.startswith("SKIRT-")]
w_leg=np.zeros(n); w_sk=np.zeros(n)
for v in me.vertices:
    for g in v.groups:
        if g.group in leg_ids: w_leg[v.index]=max(w_leg[v.index],g.weight)
        if g.group in sk_ids: w_sk[v.index]=max(w_sk[v.index],g.weight)
LEG=w_leg>0.5; SK=w_sk>0.05
F_LEG=[tuple(p.vertices) for p in me.polygons if all(LEG[i] for i in p.vertices)]
F_SK=[tuple(p.vertices) for p in me.polygons if all(SK[i] for i in p.vertices)]
z=np.array([v.co.z for v in me.vertices]); r=np.hypot([v.co.x for v in me.vertices],[v.co.y for v in me.vertices])
th=np.degrees(np.arctan2([v.co.y for v in me.vertices],[v.co.x for v in me.vertices]))
z_hi,z_lo=z[SK].max(),z[SK].min(); span=z_hi-z_lo
t=np.clip((z_hi-z)/span,0,1)
# 侧向角带：左腿 +Y(90°) / 右腿 -Y(-90°)，40° 半宽 cos 平滑；腰口 15% 内不动
def ang_band(theta_deg,w=45.0):
    d1=np.abs(((theta_deg-90+180)%360)-180); d2=np.abs(((theta_deg+90+180)%360)-180)
    g=lambda d: np.where(d<w, 0.5*(1+np.cos(np.pi*d/w)), 0.0)
    return np.clip(g(d1)+g(d2),0,1)
G=ang_band(th)
LOCK=LOCKD
H=np.clip(t/LOCK,0,1)   # 近腰（顶 8%）仍锁 root，其余全参与外扩
WEIGHT=G*H*np.where(SK,1.0,0.0)

def pose(a):
    for pb in arm.pose.bones: pb.matrix_basis=Matrix.Identity(4)
    for side,sgn in (("L",1.0),("R",-1.0)):
        pb=arm.pose.bones.get("DEF-thigh.%s"%side)
        if pb: pb.matrix_basis=Matrix.Rotation(math.radians(sgn*a),4,'X')
    bpy.context.view_layer.update()

def coords(push_mm):
    dg=bpy.context.evaluated_depsgraph_get(); dg.update()
    ev=ob.evaluated_get(dg); m=ev.to_mesh()
    co=[ob.matrix_world @ v.co for v in m.vertices]
    ev.to_mesh_clear()
    if push_mm>0:
        out=[]
        for i,c in enumerate(co):
            w=WEIGHT[i]
            if w<=1e-4: out.append(c); continue
            rr=math.hypot(c.x,c.y) or 1e-6
            d=push_mm/1000.0*w
            out.append(c.__class__((c.x+c.x/rr*d, c.y+c.y/rr*d, c.z)))
        return out
    return co

def pairs(co):
    bl=BVHTree.FromPolygons([tuple(c) for c in co],F_LEG,all_triangles=False,epsilon=0.0)
    bs=BVHTree.FromPolygons([tuple(c) for c in co],F_SK,all_triangles=False,epsilon=0.0)
    return len(bl.overlap(bs))

pose(0.0); rest=pairs(coords(0))
pose(DEG)
res=[]
for A in (0,5,10,15,20,25,30):
    res.append((A,pairs(coords(A))))
print("FLARE deg=%g rest=%d %s"%(DEG,rest,res))
write_json(os.path.join(tempfile.gettempdir(), "flare_sweep.json"), {"deg":DEG,"rest":rest,"sweep":res})
