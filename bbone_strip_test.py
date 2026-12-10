"""B-Bone 剥离实验：同一件在「多段形变」与「关段=纯 LBS」两种状态下测同一残差。

若关段后残差显著下降 → 残差里确有逐段样条形成分（B-Bone 干扰成立）；
若几乎不变 → 残差主要来自权重，B-Bone 只是次要项。

同时输出 e_full（全权重 LBS 预测 vs 实测），关段后 e_full 应趋近 0。
"""
import bpy, sys, os
import numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

SD = os.environ.get("SIDE", "L")
IK = ("足ＩＫ.%s" % SD, "foot_ik.%s" % SD, "ik_foot.%s" % SD)
GRP = ("足.%s" % SD, "DEF-foot.%s" % SD, "foot.%s" % SD)
BONE = GRP
CHAIN = tuple(n + ".%s" % SD for n in ("DEF-shin", "DEF-shin.001", "DEF-foot", "DEF-foot.001",
         "DEF-toe", "DEF-toe.001", "足", "足首", "かかと", "つま先"))


def snap(mesh):
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    ev = mesh.evaluated_get(dg); me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear(); return pts


def measure(rig, mesh, rest_v, region, ik, fb, D):
    base = rig.pose.bones[ik].location[:]
    l = list(base); l[2] += 0.15 * D / 1000.0
    rig.pose.bones[ik].location = l
    rh.settle()
    ev = snap(mesh)
    pose_m = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in {b.name for b in rig.data.bones}}
    rig.pose.bones[ik].location = base
    rh.settle()

    d = pose_m[fb] @ np.linalg.inv(np.array(rig.matrix_world @ rig.data.bones[fb].matrix_local))
    own = (d[:3, :3] @ rest_v[region].T).T + d[:3, 3]
    e_own = np.linalg.norm(ev[region] - own, axis=1) * 1000.0

    full = np.zeros((len(region), 3))
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    for k, i in enumerate(region):
        v = mesh.data.vertices[i]
        gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in v.groups
              if g.weight > 0 and mesh.vertex_groups[g.group].name in pose_m]
        tot = sum(w for _, w in gs) or 1.0
        p = np.zeros(3)
        for n, w in gs:
            dd = pose_m[n] @ np.linalg.inv(rest_m[n])
            p += (w / tot) * ((dd[:3, :3] @ rest_v[i]) + dd[:3, 3])
        full[k] = p
    e_full = np.linalg.norm(ev[region] - full, axis=1) * 1000.0
    return e_own, e_full


def main():
    path = sys.argv[sys.argv.index("--") + 1]
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)], key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    ik = next((n for n in IK if n in names), None)
    grp = next((g for g in GRP if g in mesh.vertex_groups), None)
    fb = next((n for n in BONE if n in names), None)
    if not (ik and grp and fb):
        print("SKIP 缺骨/组"); return 2
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    region = [i for i, v in enumerate(mesh.data.vertices)
              if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
    D = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0
    chain = sum(float(rig.pose.bones[b].length) for b in CHAIN if b in names) * 1000.0
    nseg = sum(1 for b in rig.data.bones if b.bbone_segments > 1)

    rh.force_ik(rig); rh.settle()
    e_own1, e_full1 = measure(rig, mesh, rest_v, region, ik, fb, D)

    # 关段：所有多段骨退回单段（纯 LBS）
    for b in rig.data.bones:
        if b.bbone_segments > 1:
            b.bbone_segments = 1
    bpy.context.view_layer.update()
    rh.settle()
    e_own2, e_full2 = measure(rig, mesh, rest_v, region, ik, fb, D)

    def s(x):
        return "p50 %.2f p99 %.2f max %.2f" % (np.percentile(x, 50), np.percentile(x, 99), x.max())

    print("BB[%s] %s n=%d D=%.0f chain=%.0f seg_bones=%d" % (SD, os.path.basename(path), len(region), D, chain, nseg))
    print("  多段(原状)  e_own %s | e_full %s" % (s(e_own1), s(e_full1)))
    print("  关段(纯LBS) e_own %s | e_full %s" % (s(e_own2), s(e_full2)))
    print("  残差下降 p99: %.2f → %.2f mm；归一(chain) %.4f → %.4f"
          % (np.percentile(e_own1, 99), np.percentile(e_own2, 99),
             np.percentile(e_own1, 99) / chain, np.percentile(e_own2, 99) / chain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
