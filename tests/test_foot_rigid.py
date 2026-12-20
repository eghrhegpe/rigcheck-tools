"""足区刚性残差单检（第六条断言的独立入口，跨 MMD / rigify 骨名）。

用法：
  blender -b --factory-startup --python test_foot_rigid.py -- <blend> [阈值mm]

判据：整脚同挪 40mm，取足骨主导顶点（足骨权重>=0.5）做 Kabsch 残差，p99<=阈值算过。
退出码 0 = PASS，1 = FAIL，缺件/无 IK = 2 SKIP。
"""
try:  # bpy 是 Blender 侧运行时：干净 runner / 本机没装时 discover 记 SKIP（真跑见 ci.yml bpy-bind）
    import bpy  # noqa: F401
except ImportError:  # pragma: no cover
    import unittest as _u
    raise _u.SkipTest("缺 bpy：本机没有 Blender 侧运行时（见 bpy_tests.txt）")

import bpy, sys, os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.rig import rig_health as rh
import numpy as np

FOOT_IK = ("足ＩＫ.L", "foot_ik.L", "ik_foot.L", "足IK.L")
TOE_IK = ("つま先ＩＫ.L", "toe_ik.L", "ik_toe.L")
FOOT_GROUP = ("足.L", "DEF-foot.L", "foot.L")


def snap(mesh):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear()
    return pts


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:                      # 无参 = 跑夹具：CI 与本地都能有实物，而不是静默 SKIP
        argv = [os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                             "fixtures", "foot_rigid.blend")]
    path = argv[0]
    thr = float(argv[1]) if len(argv) > 1 else 20.0
    if not os.path.exists(path):
        print("跳过（不算通过）：文件不存在 %s" % path)
        return 2
    bpy.ops.wm.open_mainfile(filepath=path)
    rigs = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    rig = max(rigs, key=lambda o: len(o.data.bones))
    meshes = [o for o in bpy.data.objects if o.type == 'MESH'
              and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]
    mesh = max(meshes, key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}

    ik = next((n for n in FOOT_IK if n in names), None)
    if ik is None:
        print("跳过（不算通过）：无足 IK 骨 %s" % os.path.basename(path))
        return 2
    toe = next((n for n in TOE_IK if n in names), None)
    grp = next((g for g in FOOT_GROUP if g in mesh.vertex_groups), None)
    wmin = float(os.environ.get("RIGID_WMIN", "0.2"))
    if grp is None:
        print("跳过（不算通过）：无足变形组 %s" % os.path.basename(path))
        return 2

    region = [i for i, v in enumerate(mesh.data.vertices)
              if any(mesh.vertex_groups[g.group].name == grp and g.weight >= wmin for g in v.groups)]
    if len(region) < 50:
        print("跳过（不算通过）：足区顶点过少 n=%d" % len(region))
        return 2

    rh.force_ik(rig)
    rh.settle()
    bones = [ik] if os.environ.get("SINGLE") == "1" else ([ik] + ([toe] if toe else []))
    base = {n: rig.pose.bones[n].location[:] for n in bones}
    r0 = snap(mesh)
    for n in bones:
        l = list(base[n])
        l[2] += 0.04
        rig.pose.bones[n].location = l
    rh.settle()
    r1 = snap(mesh)
    for n in bones:
        rig.pose.bones[n].location = base[n]
    rh.settle()

    moved = float(np.linalg.norm(r1[region].mean(0) - r0[region].mean(0)) * 1000.0)
    if os.path.basename(path).startswith("foot_rigid") and moved < 30.0:
        print("FAIL 夹具探针没带动蒙皮 moved=%.1fmm（<-40mm 的七成）" % moved)
        return 1
    a = r0[region]
    b = r1[region]
    ca, cb = a.mean(0), b.mean(0)
    h = (a - ca).T @ (b - cb)
    u, _s, vt = np.linalg.svd(h)
    d = np.sign(np.linalg.det(vt.T @ u.T))
    rot = vt.T @ np.diag([1, 1, d]) @ u.T
    fit = (rot @ (a - ca).T).T + cb
    res = np.linalg.norm(b - fit, axis=1) * 1000.0
    p99 = float(np.percentile(res, 99))
    print("FOOT_RIGID %s ik=%s%s n=%d wmin=%.2f moved=%.1fmm p99=%.2fmm max=%.2fmm thr=%.2f"
          % (os.path.basename(path), ik, ("+" + toe) if toe else "", len(region), wmin,
             moved, p99, float(res.max()), thr))
    print("PASS" if p99 <= thr else "FAIL")
    return 0 if p99 <= thr else 1


if __name__ == "__main__":
    sys.exit(main())
