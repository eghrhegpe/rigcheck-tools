"""残差归因分解：把「实测偏差」拆成「异骨权重贡献」与「数值/归一化误差」。

对每个顶点：
  实际位置      eval
  全权重预测    full  = Σ_i w_i (M_i ∘ R_i⁻¹) v_rest      （应与 eval 几乎重合）
  本侧骨预测    own   = M_own ∘ R_own⁻¹ v_rest            （我们判据用的预测）
于是
  e_full = |eval − full|   → 数值/权重归一化/求值误差（理想≈0）
  e_own  = |eval − own|    → 我们的残差（判据读数）
  e_cross= |full − own|    → 异骨权重应贡献的部分
若 e_own ≈ e_cross 且 e_full≈0，则"残差=异骨权重"的归因成立。

用法： blender -b --factory-startup --python decomp.py -- <blend>
"""
import bpy, sys, os
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

IK = ("足ＩＫ.L", "foot_ik.L", "ik_foot.L")
GRP = ("足.L", "DEF-foot.L", "foot.L")
BONE = ("足.L", "DEF-foot.L", "foot.L")


def snap(mesh):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = mesh.evaluated_get(dg)
    me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear()
    return pts


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not argv:
        return 2
    path = argv[0]
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)], key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    ik = next((n for n in IK if n in names), None)
    grp = next((g for g in GRP if g in mesh.vertex_groups), None)
    fb = next((n for n in BONE if n in names), None)
    if not (ik and grp and fb):
        print("SKIP 缺骨/组")
        return 2

    mw_m = np.array(mesh.matrix_world)
    rest_v = (mw_m[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw_m[:3, 3]
    region = [i for i, v in enumerate(mesh.data.vertices)
              if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
    D = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0

    rest_m = {}
    for b in rig.data.bones:
        rest_m[b.name] = np.array(rig.matrix_world @ b.matrix_local)

    rh.force_ik(rig)
    rh.settle()
    base = rig.pose.bones[ik].location[:]
    l = list(base); l[2] += 0.15 * D / 1000.0
    rig.pose.bones[ik].location = l
    rh.settle()
    ev = snap(mesh)
    pose_m = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
    rig.pose.bones[ik].location = base
    rh.settle()

    # 每个顶点：权重归一化后的 LBS 预测
    full = np.zeros((len(mesh.data.vertices), 3))
    e_own = np.zeros(len(mesh.data.vertices))
    e_all = np.zeros(len(mesh.data.vertices))
    for vi, v in enumerate(mesh.data.vertices):
        gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in v.groups if g.weight > 0
              and mesh.vertex_groups[g.group].name in pose_m]
        if not gs:
            continue
        tot = sum(w for _, w in gs)
        p = np.zeros(3)
        for n, w in gs:
            if n not in rest_m:
                continue
            d = pose_m[n] @ np.linalg.inv(rest_m[n])
            p += (w / tot) * ((d[:3, :3] @ rest_v[vi]) + d[:3, 3])
        full[vi] = p

    d_own = pose_m[fb] @ np.linalg.inv(rest_m[fb])
    own = (d_own[:3, :3] @ rest_v.T).T + d_own[:3, 3]

    for k, i in enumerate(region):
        cur = rest_v[i]
        # 用 eval 与预测比较
        p_eval = ev[i]
        e_all[k] = np.linalg.norm(p_eval - full[i])
        e_own[k] = np.linalg.norm(p_eval - own[i])
    e_cross = np.array([np.linalg.norm(full[i] - own[i]) for i in region])

    def stat(x):
        return "p50 %.2f p99 %.2f max %.2f" % (np.percentile(x, 50) * 1000, np.percentile(x, 99) * 1000, x.max() * 1000)

    print("DECOMP %s n=%d D=%.1f" % (os.path.basename(path), len(region), D))
    print("  e_full(数值/归一化)  %s" % stat(e_all[:len(region)]))
    print("  e_own (判据残差)     %s" % stat(e_own))
    print("  e_cross(异骨贡献)    %s" % stat(e_cross))
    if np.percentile(e_own, 99) > 1e-9:
        print("  explain ratio p99 = %.3f" % (np.percentile(e_cross, 99) / np.percentile(e_own, 99)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
