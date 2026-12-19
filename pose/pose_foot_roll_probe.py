"""走路脚掌滚动（heel strike → flat → toe-off → swing）探针。

在 suite 的 apply_pose 之上叠一层"绕脚跟/前掌 pitch + 贴地夹紧"：
  - 落地段绕脚跟 -12°，全掌段 0°，蹬离段绕前掌 +25°（toe 骨反向保平），摆动段 -6°。
  - 贴地夹紧：按鞋底标记点算 min z，低了就把踝目标整体抬起再解一次 IK。
输出每帧 pitch / 鞋底 z / smax（滚动前后各一次），用于确认滚动不增加边拉伸。

用法：
  blender -b --factory-startup <blend> -P pose/pose_foot_roll_probe.py -- <out.json> [--render DIR]
"""
import sys, importlib.util, math, json
import bpy, numpy as np
from mathutils import Matrix, Vector
import os as _os, sys as _sys  # noqa: E402
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
_sys.path.insert(0, _ROOT)
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import write_json  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
spec=importlib.util.spec_from_file_location("acs", _os.path.join(_ROOT, "anim", "anim_clip_suite.py"))  # 2026-12-13：原为硬编码本机绝对路径
sys.argv=["blender","--","/tmp/rp3.json","--clips","idle"]
m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
arm=m.arm; ob=m.ob; me=m.me
gn={g.index:g.name for g in ob.vertex_groups}
def wof(v,n):
    for g in v.groups:
        if gn[g.group]==n: return g.weight
    return 0.0
mark={"L":[],"R":[]}
for s in "LR":
    Mf=arm.pose.bones[f"DEF-foot.{s}"].bone.matrix_local.inverted()
    Mt=arm.pose.bones[f"DEF-toe.{s}"].bone.matrix_local.inverted()
    for v in me.vertices:
        if v.co.z>0.012: continue
        if wof(v,f"DEF-toe.{s}")>0.5: mark[s].append(("toe",Mt@v.co))
        elif wof(v,f"DEF-foot.{s}")>0.3: mark[s].append(("foot",Mf@v.co))
def sole_minz(s):
    z=1e9
    for kind,pl in mark[s]:
        Mb=arm.pose.bones["DEF-%s.%s"%("toe" if kind=="toe" else "foot", s)].matrix
        z=min(z,(arm.matrix_world@(Mb@pl)).z)
    return z
def place(s,pitch,kind):
    pb=arm.pose.bones[f"DEF-foot.{s}"]
    A=np.array((arm.matrix_world@pb.head)[:]); T_=arm.matrix_world@pb.tail
    ball=np.array([T_[0],T_[1],0.0]); heel=m._heel_marker(A,ball)
    piv=ball if kind=="ball" else heel
    R=Matrix.Rotation(math.radians(pitch),3,"Y")
    v=Vector((float(A[0]-piv[0]),float(A[1]-piv[1]),float(A[2]-piv[2]))); v2=R@v
    tgt=Vector((float(piv[0])+v2[0],float(piv[1])+v2[1],float(piv[2])+v2[2]))
    ok=m.two_bone_ik(s,tgt); m.set_foot_pose(s,0.0,pitch)
    if kind=="ball": m.set_toe_flat(s,0.0)
    bpy.context.view_layer.update()
    dz=sole_minz(s)
    if dz<0.0:
        tgt.z-=dz; ok=m.two_bone_ik(s,tgt) and ok
        m.set_foot_pose(s,0.0,pitch)
        if kind=="ball": m.set_toe_flat(s,0.0)
        bpy.context.view_layer.update()
    return ok
def pitch_of(phase, duty):
    if phase<duty:
        p=phase/duty
        if p<0.14: return -12.0*(1-p/0.14),"heel"
        if p<0.62: return 0.0,"flat"
        return 25.0*((p-0.62)/0.38),"ball"
    u=(phase-duty)/(1-duty)
    # 摆动：从 25° 放平，中段到 −6° 保离地
    if u<0.45: return 25.0*(1-u/0.45)+(-6.0)*(u/0.45),"flat"
    return -6.0,"flat"
cfg=dict(m.CLIPS["walk"]); n=cfg["frames"]; duty=cfg["duty"]
rows=[]
for f in range(n):
    t=f/n
    m.clear(); base=m.apply_pose(t,cfg,cfg["stride"],duty,cfg["lift"]); bpy.context.view_layer.update()
    a=m.measure(); rec={"f":f,"smax0":a["smax"],"p99_0":a["p99"]}
    fails=0
    for s in "LR":
        ph=(t+(0.5 if s=="R" else 0.0))%1.0
        pitch,kind=pitch_of(ph,duty)
        if not place(s,pitch,kind): fails+=1
        rec[f"pitch{s}"]=round(pitch,1)
    rec["fails"]=fails
    b=m.measure(); rec["smax1"]=b["smax"]; rec["p99_1"]=b["p99"]
    rec["soleL"]=round(sole_minz("L")*1000,1); rec["soleR"]=round(sole_minz("R")*1000,1)
    rows.append(rec)
walk_out = _os.environ.get("RIGCHECK_WALK_ROLL_OUT") or str(reports_root() / "walk_roll.json")
_os.makedirs(_os.path.dirname(walk_out), exist_ok=True)
write_json(walk_out, rows)
print("MAXSMAX base=%.2f roll=%.2f  p99 base=%.2f roll=%.2f"%(
    max(r["smax0"] for r in rows),max(r["smax1"] for r in rows),
    max(r["p99_0"] for r in rows),max(r["p99_1"] for r in rows)))
for r in rows[::4]:
    print("F%02d L%+5.1f/%5.1f R%+5.1f/%5.1f smax %.2f→%.2f fails=%d"%(r["f"],r["pitchL"],r["soleL"],r["pitchR"],r["soleR"],r["smax0"],r["smax1"],r["fails"]))
