"""尺度无关的足部串权重判据（v2）。

问题：绝对阈值（20mm/40mm）在不同尺寸的资产上不可比 —— MMD 参照件与 Tripo 件尺度差一个量级，
分件判死活只能靠人对数，这才显得「分件无力」。

做法：所有量都按该件足区自身尺寸归一化。
  D  = 足区（本侧足骨权重≥0.2 的顶点）包围盒对角线
  分腿 = ±0.6·D（沿 Y，一前一后），探针位移 = +0.15·D（沿 Z）
  残差 = 逐顶点 vs 本侧足骨 rigid 变换
  输出：p99/D、max/D、尾部因子 p99/p50、左右不对称 |p99L−p99R|/max

用法： blender -b --factory-startup --python foot_scale_probe.py -- <blend>
"""
import bpy, sys, os
import numpy as np

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

IK = {"L": ("足ＩＫ.L", "foot_ik.L", "ik_foot.L"), "R": ("足ＩＫ.R", "foot_ik.R", "ik_foot.R")}
GRP = {"L": ("足.L", "DEF-foot.L", "foot.L"), "R": ("足.R", "DEF-foot.R", "foot.R")}
BONE = {"L": ("足.L", "DEF-foot.L", "foot.L"), "R": ("足.R", "DEF-foot.R", "foot.R")}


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
        print("SKIP 缺 <blend>")
        return 2
    path = argv[0]
    if not os.path.exists(path):
        print("SKIP 文件不存在")
        return 2

    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
               key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    mw = np.array(mesh.matrix_world)
    rest_co = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]

    rh.force_ik(rig)
    rh.settle()

    report = {"file": os.path.basename(path), "sides": {}}
    for S in ("L", "R"):
        ik = next((n for n in IK[S] if n in names), None)
        grp = next((g for g in GRP[S] if g in mesh.vertex_groups), None)
        fb = next((n for n in BONE[S] if n in names), None)
        if not (ik and grp and fb):
            report["sides"][S] = {"error": "missing ik/group/bone"}
            continue
        region = [i for i, v in enumerate(mesh.data.vertices)
                  if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
        if len(region) < 50:
            report["sides"][S] = {"error": "region<50"}
            continue
        pts = rest_co[region] * 1000.0     # mm（世界坐标直接换单位）
        D = float(np.linalg.norm(pts.max(0) - pts.min(0)))
        if D < 1.0 or D > 5000.0:
            report["sides"][S] = {"error": "D out of range %.1fmm" % D}
            continue

        rest_m = np.array(rig.matrix_world @ rig.data.bones[fb].matrix_local)
        other = "R" if S == "L" else "L"
        ik_o = next((n for n in IK[other] if n in names), None)
        base = {ik: rig.pose.bones[ik].location[:]}
        if ik_o:
            base[ik_o] = rig.pose.bones[ik_o].location[:]

        # 分腿：本侧 +0.6D、对侧 −0.6D（世界 Z 之下的 Y 位移，按 armature 空间近似）
        for name, dy in ((ik, 0.6 * D / 1000.0), (ik_o, -0.6 * D / 1000.0)):
            if not name:
                continue
            l = list(rig.pose.bones[name].location[:])
            l[1] += dy
            rig.pose.bones[name].location = l
        rh.settle()

        # 探针：本侧再抬 0.15D
        l = list(rig.pose.bones[ik].location[:])
        l[2] += 0.15 * D / 1000.0
        rig.pose.bones[ik].location = l
        rh.settle()
        m1 = snap(mesh)
        pose_m = np.array(rig.matrix_world @ rig.pose.bones[fb].matrix)
        for n, loc in base.items():
            rig.pose.bones[n].location = loc
        rh.settle()

        delta = pose_m @ np.linalg.inv(rest_m)
        exp = (delta[:3, :3] @ rest_co[region].T).T + delta[:3, 3]
        res = np.linalg.norm(m1[region] - exp, axis=1) * 1000.0
        p50 = float(np.percentile(res, 50))
        p99 = float(np.percentile(res, 99))
        mx = float(res.max())
        report["sides"][S] = {
            "ik": ik, "n": len(region), "D_mm": round(D, 1), "move_mm": round(0.15 * D, 1),
            "p50": round(p50, 2), "p99": round(p99, 2), "max": round(mx, 2),
            "p99_over_D": round(p99 / D, 4), "p99_over_move": round(p99 / (0.15 * D), 4),
            "tail_p99_p50": round(p99 / p50, 2) if p50 > 1e-6 else None,
        }
        print("S2 %s %s n=%d D=%.1f move=%.1f p50=%.2f p99=%.2f max=%.2f | p99/D=%.3f p99/move=%.3f tail=%.2f"
              % (report["file"], S, len(region), D, 0.15 * D, p50, p99, mx,
                 p99 / D, p99 / (0.15 * D), (p99 / p50) if p50 > 1e-6 else -1), flush=True)

    sl = report["sides"].get("L", {})
    sr = report["sides"].get("R", {})
    if "p99" in sl and "p99" in sr:
        asym = abs(sl["p99"] - sr["p99"]) / max(sl["p99"], sr["p99"], 1e-6)
        report["asym"] = round(asym, 3)
        print("S2ASYM %s L=%.2f R=%.2f asym=%.3f" % (report["file"], sl["p99"], sr["p99"], asym), flush=True)

    out = os.environ.get("SCALE_OUT")
    if out:
        import json
        with open(out, "a") as fh:
            fh.write(json.dumps(report, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
