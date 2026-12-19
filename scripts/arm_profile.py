"""arm_profile: 沿骨轴切片剖面，量化"网格臂长 vs 骨长"打架的三种形态。
用法: blender -b --factory-startup -P arm_profile.py -- <file.blend> [tag]
输出: ART <tag> <bone> len=.. cov=[t0,t1] cover=.. r50=[..] cls=..
cls: OUT(骨在网格外) TRUNK(骨穿躯干) OK(覆盖连续)
"""
import bpy, sys, math
import os as _o
sys.path.insert(0, _o.path.dirname(_o.path.dirname(_o.path.abspath(__file__))))
from core.scene_boot import pick_largest_armature  # noqa: E402
def main():
    argv = sys.argv[sys.argv.index("--")+1:]
    f = argv[0]; tag = argv[1] if len(argv) > 1 else f.split("/")[-1]
    bpy.ops.wm.open_mainfile(filepath=f)
    rig = pick_largest_armature()
    mw = rig.matrix_world
    segs = {}
    for b in rig.data.bones:
        if b.use_deform:
            segs[b.name.split(":")[-1]] = (mw@b.head_local, mw@b.tail_local)
    verts = []
    for o in bpy.data.objects:
        if o.type=="MESH" and o.name.split(".")[0] in ("body","Body") or (o.type=="MESH" and "body" in o.name.lower()):
            M = o.matrix_world
            verts += [M@v.co for v in o.data.vertices]
    if not verts:
        for o in bpy.data.objects:
            if o.type=="MESH": M=o.matrix_world; verts += [M@v.co for v in o.data.vertices]
    print("ART %s nverts=%d" % (tag, len(verts)))
    for side in "LR":
        for pat,label in (("upper_arm","uarm"),("forearm","farm"),("hand","hand")):
            name = None
            for k in segs:
                if pat in k and k.endswith("."+side): name = k; break
            if not name: continue
            a,b = segs[name]; L=(b-a).length
            if L < 1e-6: continue
            u=(b-a)/L
            ns=[]; rs=[]
            for i in range(1,20):
                t=i/20.0; c=a+u*(L*t)
                n=0; rd=[]
                for p in verts:
                    d=p-c; ax=d.dot(u)
                    if abs(ax) < 0.006:
                        r=(d-u*ax).length
                        if r < 0.080:   # 径向截断：只认骨轴附近 80mm，排除躯干/对侧
                            n+=1; rd.append(r)
                ns.append(n)
                if n: rd.sort(); rs.append(rd[len(rd)//2])
                else: rs.append(float("nan"))
            cov=[i for i,n in enumerate(ns) if n>=8]
            t0=cov[0]/20.0 if cov else None; t1=(cov[-1]+1)/20.0 if cov else None
            cover=(t1-t0) if cov else 0.0
            good=[r for r in rs if r==r]
            jump = (max(good)/min(good)) if len(good)>1 else 1.0
            med = sorted(good)[len(good)//2] if good else 0.0
            if cover < 0.30: cls="OUT"
            elif med > 0.050 or jump > 2.2: cls="TRUNK"
            else: cls="OK"
            print("ART %s %s.%s len=%.1fmm cov=[%s,%s] cover=%.2f n@t=[%s] r50med=%.0fmm jump=%.1fx cls=%s" % (
                tag, label, side, L*1000,
                ("%.2f"%t0) if t0 is not None else "None", ("%.2f"%t1) if t1 is not None else "None",
                cover, ",".join(str(min(n,99)) for n in ns), med*1000, jump, cls))
if __name__ == "__main__":
    main()
