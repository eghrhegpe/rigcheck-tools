"""分腿探针：先把两腿一前一后拉开，再逐顶点对照自己的足骨。

绑定姿态下双脚贴合时，跨侧错权重会被"对侧表面就在旁边"掩盖；分腿后，
错顶点会明显留在原地。因此：
  1) force_ik + settle，读 rest
  2) foot_ik.L 前移 +200mm、foot_ik.R 后移 -200mm（分腿），settle → 新基线
  3) 只挪 foot_ik.L +40mm，settle → 采样
  4) 期望位移 = L 足骨（DEF-foot.L / 足.L）的刚性变换；逐顶点算残差
  5) 顺带统计：L 足区顶点里，位移方向与 R 足一致（即被对侧拖走）的个数

用法： blender -b --factory-startup --python stride_probe.py -- <blend> [阈值mm]
退出码 0/1/2。
"""
import bpy, sys, os
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

FOOT_IK_L = ("足ＩＫ.L", "foot_ik.L", "ik_foot.L")
FOOT_IK_R = ("足ＩＫ.R", "foot_ik.R", "ik_foot.R")
FOOT_GRP = ("足.L", "DEF-foot.L", "foot.L")
FOOT_BONE = ("足.L", "DEF-foot.L", "foot.L")


def snap(mesh):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear()
    return pts


def pose_state(rig, names_rest):
    # 当前姿态下各骨的 world 变换（用于把 rest 顶点投到该姿态）
    return {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names_rest}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        print("SKIP 缺 <blend>")
        return 2
    path = argv[0]
    thr = float(argv[1]) if len(argv) > 1 else 40.0
    if not os.path.exists(path):
        print("SKIP 文件不存在")
        return 2

    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
               key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    ikL = next((n for n in FOOT_IK_L if n in names), None)
    ikR = next((n for n in FOOT_IK_R if n in names), None)
    fbL = next((n for n in FOOT_BONE if n in names), None)
    fbR = fbL.replace(".L", ".R") if fbL else None
    grpL = next((g for g in FOOT_GRP if g in mesh.vertex_groups), None)
    if not (ikL and ikR and fbL and grpL):
        print("SKIP 缺骨/组 ikL=%s ikR=%s fbL=%s grp=%s" % (ikL, ikR, fbL, grpL))
        return 2

    rest_L = np.array(rig.matrix_world @ rig.data.bones[fbL].matrix_local)
    rest_R = np.array(rig.matrix_world @ rig.data.bones[fbR].matrix_local) if fbR in names else None

    rh.force_ik(rig)
    rh.settle()
    regionL = [i for i, v in enumerate(mesh.data.vertices)
               if any(mesh.vertex_groups[g.group].name == grpL and g.weight >= 0.2 for g in v.groups)]
    if len(regionL) < 50:
        print("SKIP 足区过小 n=%d" % len(regionL))
        return 2

    # 分腿：L 前、R 后
    bL = rig.pose.bones[ikL].location[:]
    bR = rig.pose.bones[ikR].location[:]
    for pb, base, dy in ((rig.pose.bones[ikL], bL, 0.20), (rig.pose.bones[ikR], bR, -0.20)):
        l = list(base)
        l[1] += dy
        pb.location = l
    rh.settle()
    m_split = snap(mesh)
    SPLIT = pose_state(rig, [n for n in (fbL, fbR) if n in names])

    # 仅挪 L 足 40mm
    l = list(rig.pose.bones[ikL].location[:])
    l[2] += 0.04
    rig.pose.bones[ikL].location = l
    rh.settle()
    m_probe = snap(mesh)
    PROBE = pose_state(rig, [n for n in (fbL, fbR) if n in names])

    # 复原
    rig.pose.bones[ikL].location = bL
    rig.pose.bones[ikR].location = bR
    rh.settle()

    rest_co = np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float)
    DL = PROBE[fbL] @ np.linalg.inv(rest_L)          # pose ∘ rest^-1，才是蒙皮用的刚性变换
    expL = (DL[:3, :3] @ rest_co[regionL].T).T + DL[:3, 3]
    res = np.linalg.norm(m_probe[regionL] - expL, axis=1) * 1000.0
    p99 = float(np.percentile(res, 99))

    # 被对侧拖走：分腿基线里，该顶点跟着 R 腿走了多少
    followR = 0
    if fbR in SPLIT:
        DR = SPLIT[fbR] @ np.linalg.inv(rest_R)
        expR = (DR[:3, :3] @ rest_co[regionL].T).T + DR[:3, 3]
        dr = np.linalg.norm(m_split[regionL] - expR, axis=1) * 1000.0
        DLS = SPLIT[fbL] @ np.linalg.inv(rest_L)
        expLS = (DLS[:3, :3] @ rest_co[regionL].T).T + DLS[:3, 3]
        dl = np.linalg.norm(m_split[regionL] - expLS, axis=1) * 1000.0
        followR = int((dr < 20.0).sum())   # 真正跟着对侧足走了（留在原地的小腿顶点不算）

    GN = {g.index: g.name for g in mesh.vertex_groups}
    for k in np.argsort(-res)[:6]:
        i = regionL[int(k)]
        w = {GN[g.group]: round(g.weight, 2) for g in mesh.data.vertices[i].groups if g.weight > 0}
        print("  STRIDE_V %.1fmm %s" % (float(res[k]), w), flush=True)
    print("STRIDE %s ik=%s foot=%s n=%d p99=%.2fmm max=%.2fmm thr=%.1f followOpp=%d"
          % (os.path.basename(path), ikL, fbL, len(regionL), p99, float(res.max()), thr, followR))
    print("PASS" if (p99 <= thr and followR == 0) else "FAIL")
    out = os.environ.get("STRIDE_OUT")
    if out:
        with open(out, "a") as fh:
            fh.write("%s\t%d\t%.2f\t%.2f\t%d\n" % (os.path.basename(path), len(regionL), p99,
                                                    float(res.max()), followR))
    return 0 if (p99 <= thr and followR == 0) else 1


if __name__ == "__main__":
    sys.exit(main())
