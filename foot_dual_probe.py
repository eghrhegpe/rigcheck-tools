"""双口径足部探针：同一件同时给出
  shipped —— 资产原样（rigify 多段 B-Bone 生效）的可见偏差
  lbs     —— 关段（bbone_segments=1）后的纯 LBS 偏差 = 权重污染真值
两侧一次跑完；姿态 = 分腿 0.6D + 单挪本侧足 IK 0.15D（与定稿口径一致）。
"""
import bpy, sys, os
import numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh


def snap(mesh):
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    ev = mesh.evaluated_get(dg); me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear(); return pts


def pick(names, cands, sd):
    for c in cands:
        for suf in ("." + sd, ".%s.001" % sd):
            if c + suf in names:
                return c + suf
    return None


def main():
    path = sys.argv[sys.argv.index("--") + 1]
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)], key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}
    nseg = sum(1 for b in rig.data.bones if b.bbone_segments > 1)
    stride = min([b for b in rig.data.bones if 'foot_ik' in b.name.lower() or '足ＩＫ' in b.name],
                 key=lambda b: b.name, default=None)

    def measure(sd):
        ik = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), sd)
        grp = pick(names, ("足", "DEF-foot", "foot"), sd)
        fb = grp
        if not (ik and grp):
            return None
        region = [i for i, v in enumerate(mesh.data.vertices)
                  if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
        D = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0
        fams = ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと")
        chain = sum(float(rig.pose.bones[f + suf].length) * 1000.0
                    for f in fams for suf in ("." + sd, "." + sd + ".001", "." + sd + ".002")
                    if f + suf in names)
        ik_o = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), "R" if sd == "L" else "L")
        b_me = rig.pose.bones[ik].location[:]
        b_op = rig.pose.bones[ik_o].location[:] if ik_o else None
        # 分腿：本侧 +0.6D、对侧 −0.6D（与定稿口径一致）
        sgn = 1.0 if sd == "L" else -1.0
        rig.pose.bones[ik].location = (0, sgn * 0.6 * D / 1000.0, 0)
        if ik_o:
            rig.pose.bones[ik_o].location = (0, -sgn * 0.6 * D / 1000.0, 0)
        rh.settle()
        l = list(rig.pose.bones[ik].location)
        l[2] += 0.15 * D / 1000.0
        rig.pose.bones[ik].location = l
        rh.settle()
        ev = snap(mesh)
        pose_m = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
        rig.pose.bones[ik].location = b_me
        if ik_o:
            rig.pose.bones[ik_o].location = b_op
        rh.settle()
        d = pose_m[fb] @ np.linalg.inv(rest_m[fb])
        own = (d[:3, :3] @ rest_v[region].T).T + d[:3, 3]
        e_own = np.linalg.norm(ev[region] - own, axis=1) * 1000.0
        full = np.zeros((len(region), 3))
        for k, i in enumerate(region):
            gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in mesh.data.vertices[i].groups
                  if g.weight > 0 and mesh.vertex_groups[g.group].name in pose_m]
            tot = sum(w for _, w in gs) or 1.0
            p = np.zeros(3)
            for n, w in gs:
                dd = pose_m[n] @ np.linalg.inv(rest_m[n])
                p += (w / tot) * ((dd[:3, :3] @ rest_v[i]) + dd[:3, 3])
            full[k] = p
        e_full = np.linalg.norm(ev[region] - full, axis=1) * 1000.0
        return dict(n=len(region), D=D, chain=chain, own=e_own, full=e_full)

    rh.force_ik(rig); rh.settle()
    A = {sd: measure(sd) for sd in ("L", "R")}
    for b in rig.data.bones:
        if b.bbone_segments > 1:
            b.bbone_segments = 1
    bpy.context.view_layer.update(); rh.settle()
    B = {sd: measure(sd) for sd in ("L", "R")}

    print("DUAL %s seg_bones=%d" % (os.path.basename(path), nseg))
    for sd in ("L", "R"):
        for tag, r in (("shipped", A[sd]), ("lbs", B[sd])):
            if not r:
                print("  %s %s 缺骨" % (sd, tag)); continue
            p99 = np.percentile(r["own"], 99)
            ef = np.percentile(r["full"], 99)
            print("  %s %-7s n=%d chain=%.0f  p99 %.2fmm (%.4f/chain)  e_full %.2fmm"
                  % (sd, tag, r["n"], r["chain"], p99, p99 / r["chain"], ef))
    return 0


if __name__ == "__main__":
    sys.exit(main())
