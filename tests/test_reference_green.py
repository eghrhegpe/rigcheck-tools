"""参照模型回归测试：干净的人工作者模型上，体检必须全绿。

用法（无头 Blender，安装位走 blender_path.py 探测，别照抄机器路径）：
    "$(python3 _rigcheck/blender_path.py)" -b --factory-startup \
        --python _rigcheck/test_reference_green.py

存在意义（ADR §二十.79）：本轮在参照模型上抓到 3 个脚本缺陷（辅助组算影响骨、
辅助组算杂组、控制/次级骨算断链），事前没有任何测试能发现——26 件 Tripo 件全红，
分不清是模型的错还是脚本的错。这个用例把「干净模型必须 ok」钉成闸门。
参照件不在（换机器/换仓库）时输出 SKIP 并以 0 退出，不阻断其它流程。
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
from paths_hash import dist_path  # noqa: E402

REF = os.environ.get("RIGCHECK_REFERENCE_BLEND") or str(
    dist_path("_上游参照/Akazure_大肥鱼/大肥鱼_akazure 导入.blend")
)

THRESHOLDS = {
    "reach_ratio_max": 1.05,     # 链够得着：required/available
    "follow_ratio": (0.90, 1.10),
    # 参照基线：整只脚刚性平移（足ＩＫ + つま先ＩＫ 同挪）实测 p99 1.235、max 4.505。
    # 残差来自 足先EX（脚趾末端另有一根 deform 骨，没跟着挪），属参照件自身结构，
    # 阈值定 1.30 只用来抓「整段被拉长」这类回归，不做精细验收。
    "foot_stretch_p99": 1.30,
    # 足区整体刚性（Kabsch 残差，整脚同挪 40mm）。参照件残差来自 足先EX 未同挪，
    # 实测后再定；先给 3.0mm 的保守线。
    # 参照实测定基线 7.19mm（n=818 足骨主导顶点，整脚同挪 40mm）。残差来自 足先EX
    # 未同挪 + 脚踝弯折的自然混合。阈值取 20mm：能抓 96/28.8 这类撕裂，又不误杀踝部混合。
    "foot_rigid_res_p99_mm": 20.0,
    # 异链权重：判据是质量分数，不是 mm（§二十.104：mm = 质量 × 探针位移）
    "foreign_cross_max": 0.01,
    "foreign_limb_max": 0.02,
    "chain_med_min": 0.80,
}


def main():
    if not os.path.exists(REF):
        print("跳过（不算通过）：参照模型不存在：%s" % REF)
        return 0
    import bpy
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
                    if "__file__" in globals() else ".")
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tools.rig import rig_health as rh

    bpy.ops.wm.open_mainfile(filepath=REF)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    meshes = [o for o in bpy.data.objects if o.type == 'MESH'
              and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)]
    mesh = max(meshes or [o for o in bpy.data.objects if o.type == 'MESH'],
               key=lambda o: len(o.data.vertices))

    fails = []
    w = rh.weights_stats(rh.mesh_weights(mesh, rig=rig))
    if not w["ok"]:
        fails.append("weights_stats 未过：%s" % w)
    if w["max_influences"] > 4:
        fails.append("max_influences %d > 4（辅助组没被滤掉？）" % w["max_influences"])

    s = rh.scan(rig, mesh)
    if s["broken_constraints"] or s["stray_groups"] or s["orphan_def_severe"]:
        fails.append("scan 未过：broken=%d stray=%d severe=%d"
                     % (len(s["broken_constraints"]), len(s["stray_groups"]),
                        len(s["orphan_def_severe"])))

    reach = rh.ik_reach_check(rig, step=20)
    worst = max([c["ratio"] for c in reach], default=0.0)
    if worst > THRESHOLDS["reach_ratio_max"]:
        fails.append("reach ratio %.3f > %.2f" % (worst, THRESHOLDS["reach_ratio_max"]))

    follow = rh.follow_probe(rig, mesh, "足ＩＫ.L", {"足.L", "足首.L"})
    lo, hi = THRESHOLDS["follow_ratio"]
    if not (lo <= follow["ratio"] <= hi):
        fails.append("foot follow ratio %.3f 越界 %s" % (follow["ratio"], (lo, hi)))

    # 拉伸要在「整只脚刚性平移」下量：MMD 的 足ＩＫ 与 つま先ＩＫ 是两个独立 IK 靶，
    # 只挪前者会在脚掌/趾缝处撕开（实测 p99 1.301 / max 4.505），那是 IK 语义不是绑定缺陷。
    import math
    ft = [n for n in ("足ＩＫ.L", "つま先ＩＫ.L") if n in rig.pose.bones]
    base = {n: rig.pose.bones[n].location[:] for n in ft}
    region = {i for i, v in enumerate(mesh.data.vertices)
              if any(mesh.vertex_groups[g.group].name in ("足.L", "足首.L") and g.weight >= 0.2
                     for g in v.groups)}

    def snap_mesh():
        bpy.context.view_layer.update()
        dg = bpy.context.evaluated_depsgraph_get()
        dg.update()
        ev = mesh.evaluated_get(dg)
        me = ev.to_mesh()
        pts = [tuple(v.co) for v in me.vertices]
        ev.to_mesh_clear()
        return pts

    r0 = snap_mesh()
    for n in ft:
        loc = list(base[n])
        loc[2] += 0.04
        rig.pose.bones[n].location = loc
    bpy.context.view_layer.update()
    p0 = snap_mesh()
    for n in ft:
        rig.pose.bones[n].location = base[n]
    bpy.context.view_layer.update()
    rr = []
    for e in mesh.data.edges:
        x, y = e.vertices
        if x in region and y in region:
            l0 = math.dist(r0[x], r0[y])
            if l0 > 1e-5:
                rr.append(math.dist(p0[x], p0[y]) / l0)
    rr.sort()
    rigid_p99 = rr[int(len(rr) * 0.99)] if rr else 0.0
    print("RIGID_STRETCH p99 %.3f max %.3f (n=%d)" % (rigid_p99, rr[-1] if rr else 0, len(rr)))
    if rigid_p99 > THRESHOLDS["foot_stretch_p99"]:
        fails.append("rigid foot stretch p99 %.3f > %.2f" % (rigid_p99, THRESHOLDS["foot_stretch_p99"]))

    # 第六条：足区整体刚性（Kabsch 残差）。整脚刚性平移时，脚下垂不应被撕开。
    # 判据用残差而非位移比：纯旋转会放大位移比（lian 实测 6.636 而残差仅 1.01mm）。
    try:
        import numpy as np
    except Exception:
        np = None
    # 残差区域取足骨权重≥0.2（不是「主导≥0.5」）：跨侧缺陷顶点恰恰是「本侧低权重、
    # 异侧高权重」，用主导门槛会正好把它们排除在区域外（实测 matsuri 修前 96.52 被漏成 12.64）。
    region_rigid = {i for i, v in enumerate(mesh.data.vertices)
                    if any(mesh.vertex_groups[g.group].name == "足.L" and g.weight >= 0.2
                           for g in v.groups)}
    if np is not None and region_rigid:
        idx = sorted(region_rigid)
        a = np.array([r0[i] for i in idx], dtype=float)
        b = np.array([p0[i] for i in idx], dtype=float)
        ca, cb = a.mean(0), b.mean(0)
        h = (a - ca).T @ (b - cb)
        u, _s, vt = np.linalg.svd(h)
        d = np.sign(np.linalg.det(vt.T @ u.T))
        rot = vt.T @ np.diag([1, 1, d]) @ u.T
        fit = (rot @ (a - ca).T).T + cb
        res = np.linalg.norm(b - fit, axis=1) * 1000.0
        rigid_res_p99 = float(np.percentile(res, 99))
        print("RIGID_FOOT_RES p99 %.2fmm max %.2fmm (n=%d)"
              % (rigid_res_p99, float(res.max()), len(idx)))
        if rigid_res_p99 > THRESHOLDS["foot_rigid_res_p99_mm"]:
            fails.append("foot rigid residual p99 %.2fmm > %.2fmm"
                         % (rigid_res_p99, THRESHOLDS["foot_rigid_res_p99_mm"]))


    # 第 7 条（ADR §二十.104）：异链权重必须数值零，且手区必须真由手骨驱动。
    # 单看 D_foreign 会漏 koharu 型「假死」（本链中位 0.15、残差却是 0）。
    # 放最后：run_probe 会静音 action / 强制 IK，别影响前面几条的姿态基线。
    try:
        from tools.weight import weight_foreign_probe as fwp
        rep = fwp.run_probe("hand")
        for sd in ("L", "R"):
            m = rep["sides"].get(sd) or {}
            if "error" in m:
                fails.append("异链权重 %s 取不到样本：%s" % (sd, m["error"]))
                continue
            if m["cross_max"] > THRESHOLDS["foreign_cross_max"]:
                fails.append("异链权重 %s 对侧 %.4f > %.3f"
                             % (sd, m["cross_max"], THRESHOLDS["foreign_cross_max"]))
            if m["limb_max"] > THRESHOLDS["foreign_limb_max"]:
                fails.append("异链权重 %s 同侧他肢 %.3f > %.2f"
                             % (sd, m["limb_max"], THRESHOLDS["foreign_limb_max"]))
            if m["chain_med"] < THRESHOLDS["chain_med_min"]:
                fails.append("异链权重 %s 本链权重中位 %.2f < %.2f（假死）"
                             % (sd, m["chain_med"], THRESHOLDS["chain_med_min"]))
        print("FOREIGN %s" % " ".join("%s 对侧 %.4f/他肢 %.3f/躯干 %.2f/本链 %.2f" % (
            sd, rep["sides"][sd].get("cross_max", -1), rep["sides"][sd].get("limb_max", -1),
            rep["sides"][sd].get("torso_max", -1), rep["sides"][sd].get("chain_med", -1))
            for sd in ("L", "R")))
    except Exception as exc:      # 探针自身崩了也是回归，不许静默通过
        fails.append("异链权重探针异常：%s" % exc)

    print("REF %s" % os.path.basename(REF))
    print("W   %s" % w)
    print("S   broken=%d stray=%d orphan=%d severe=%d dead=%d"
          % (len(s["broken_constraints"]), len(s["stray_groups"]), len(s["orphan_def"]),
             len(s["orphan_def_severe"]), len(s["dead_groups"])))
    print("REACH worst %.3f (n=%d)" % (worst, len(reach)))
    print("FOLLOW %s" % follow)
    if fails:
        print("FAIL %d 项" % len(fails))
        for f in fails:
            print("  - %s" % f)
        return 1
    print("PASS 参照模型全绿")
    return 0


if __name__ == "__main__":
    sys.exit(main())
