# AI生成
"""seam_budget.py — 缝预算：静态算「权重差 × 骨位移」够不够把缝撑开（毫秒级，不摆姿势）

为什么存在（2026-12-11）：
  用户提了两个硬要求——**不能干扰别的绑定质量**、**要能精准定位**。跑物理量缝做不到这两条。
  但蒙皮是线性的：相邻两点的间距 = bind 间距 + Σ_b (Δw_b · d_b)。实测验证过这个式子：
  8974 对「bind 相邻 ≤2.5mm 的异壳顶点」，纯代数预测 vs 真跑 60 帧物理——
  p99 30.03 vs 30.03mm、max 32.33 vs 32.33mm、误差 0.00mm、相关 1.0000。
  所以缝根本不用仿真：读 bind 权重 + 一份「骨位移快照」就够，姿势/碰撞/垂落测试互不干扰。

预算式：允许缝 ≤ BUDGET 时，对位移 d 的骨：**Δw ≤ BUDGET / d**。
  hairF_03 位移 30mm → Δw 必须 ≤0.10。这就是「末节骨只许影响一半以内」这类要求的来源。

用法：
  python3 _rigcheck/seam_budget.py <blend> [--budget 3] [--near 0.0025]
                                  [--snapshot-out f.json | --snapshot f.json] [--json]
  不带 --snapshot 时自己跑一次物理标定（~3s）；带 --snapshot 复用时 <1s。
退出码：0 在预算内；3 超预算；2 输入错。
"""
from __future__ import annotations

import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
# Blender 可执行文件走唯一实现（blender_path，R9-F4）：硬编码安装位换机器就崩，
# 而这里是"外层普通 python 编排、内层 blender -P 本文件"的双模脚本，路径错了只在真跑时炸。
sys.path.insert(0, HERE)   # Blender 的 -P 不会把脚本目录加进 sys.path，import 兄弟模块前必须显式加
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json, read_json, run_capture  # noqa: E402
from infrastructure.registry.blender_path import require as _require, blender_argv  # noqa: E402


def _blender():
    return _require(2)   # 唯一实现：blender_path.require（2 = 拒判/缺前置）


def run_inside(a):
    import addon_utils
    import bpy
    from mathutils import Vector, kdtree

    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=a.blend)
    arm = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"][0]
    sb = arm.data.vrm_addon_extension.spring_bone1
    hair = max((o for o in bpy.context.scene.objects if o.type == "MESH"
                and any(g.name.upper().startswith("HAIR") for g in o.vertex_groups)),
               key=lambda o: len(o.data.vertices))
    me = hair.data
    MW = hair.matrix_world
    par = list(range(len(me.vertices)))

    def find(x):
        while par[x] != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    for e in me.edges:
        p, q = find(e.vertices[0]), find(e.vertices[1])
        if p != q:
            par[p] = q
    sh = [find(i) for i in range(len(me.vertices))]

    sc = bpy.context.scene
    if a.snapshot and os.path.exists(a.snapshot):
        disp = read_json(a.snapshot)           # {骨名: 该骨在发件上的最大位移(mm)}
    else:
        def ev():
            dg = bpy.context.evaluated_depsgraph_get()
            ob = hair.evaluated_get(dg)
            m = ob.to_mesh()
            out = [ob.matrix_world @ v.co for v in m.vertices]
            ob.to_mesh_clear()
            return out

        sb.enable_animation = False
        sc.frame_set(1)
        raw = ev()
        sb.enable_animation = True
        for f in range(2, 2 + max(2, a.settle)):
            sc.frame_set(f)
        st = ev()
        mats = {b.name: arm.pose.bones[b.name].matrix @ b.matrix_local.inverted()
                for b in arm.data.bones}
        disp = {}
        for b in arm.data.bones:
            m = mats[b.name]
            best = 0.0
            for v in me.vertices:
                p = MW @ v.co
                best = max(best, ((MW @ m @ MW.inverted() @ p) - p).length)
            if best > 0.0005:            # 0.5mm（单位是米，别写成 0.05）
                disp[b.name] = best * 1000.0
        if a.snapshot_out:
            write_json(a.snapshot_out, disp, indent=1)

    name = {g.index: g.name for g in hair.vertex_groups}
    W = []
    for v in me.vertices:
        w = {name[g.group]: g.weight for g in v.groups if g.weight > 1e-4}
        s = sum(w.values()) or 1.0
        W.append({k: x / s for k, x in w.items()})

    kd = kdtree.KDTree(len(me.vertices))
    for i, v in enumerate(me.vertices):
        kd.insert(MW @ v.co, i)
    kd.balance()
    pairs = {}
    for i, v in enumerate(me.vertices):
        p = MW @ v.co
        for (q, j, d) in kd.find_range(p, a.near):
            if sh[j] != sh[i] and d > 1e-6:
                pairs[(min(i, j), max(i, j))] = d

    # 精确式：缝 = |Σ_b (Δw_b · dv_b)|，dv_b 是「该骨把顶点 i 挪了几何」，随位置变，不能只用标量位移。
    mats = {b.name: arm.pose.bones[b.name].matrix @ b.matrix_local.inverted()
            for b in arm.data.bones} if not (a.snapshot and os.path.exists(a.snapshot)) else None

    def dv(k, i):
        m = mats.get(k) if mats else None
        p0 = MW @ me.vertices[i].co
        if m is None:
            # 快照模式：只知道标量位移，退化成上界（保守，会高估）
            d = disp.get(k, 0.0) / 1000.0
            return None, d
        return (MW @ m @ MW.inverted() @ p0) - p0, None

    per_bone = {}
    worst = []
    bound_over = 0
    for (i, j), d0 in pairs.items():
        keys = set(W[i]) | set(W[j])
        gvec = Vector((0, 0, 0))
        bound = 0.0
        best_k, best_v = None, 0.0
        for k in keys:
            dwv = W[i].get(k, 0.0) - W[j].get(k, 0.0)
            if abs(dwv) < 1e-6:
                continue
            vec, mag = dv(k, i)
            if vec is None:
                bound += abs(dwv) * mag
                contrib = abs(dwv) * mag
            else:
                gvec += dwv * vec
                contrib = (dwv * vec).length
            pb = per_bone.setdefault(k, {"dw_max": 0.0, "exceed": 0, "share": 0.0, "pairs": 0})
            pb["dw_max"] = max(pb["dw_max"], abs(dwv))
            pb["pairs"] += 1
            pb["share"] += contrib
            if contrib * 1000 > a.budget:
                pb["exceed"] += 1
            if contrib > best_v:
                best_v, best_k = contrib, k
        grow = gvec.length * 1000 if mats else bound * 1000
        if mats and bound * 1000 > a.budget:
            bound_over += 1
        worst.append((grow, best_k, d0 * 1000, i, j))
    for k, pb in per_bone.items():
        pb["disp_mm"] = round(disp.get(k, 0.0), 2)
        pb["dw_budget"] = round(a.budget / pb["disp_mm"], 3) if pb["disp_mm"] > 1e-6 else None
    tot = sum(pb["share"] for pb in per_bone.values()) or 1.0
    for pb in per_bone.values():
        pb["share"] = round(100 * pb["share"] / tot, 1)
        pb["dw_max"] = round(pb["dw_max"], 3)
    worst.sort(reverse=True)
    over = sum(1 for w in worst if w[0] > a.budget)
    g = sorted(w[0] for w in worst)
    out = {"file": os.path.basename(a.blend), "pairs": len(pairs), "budget_mm": a.budget,
           "mode": "exact" if mats else "upper-bound",
           "pred": {"p50": round(g[len(g) // 2], 2), "p99": round(g[int(len(g) * .99)], 2),
                    "max": round(g[-1], 2)},
           "over_budget_pairs": over,
           "over_budget_pct": round(100 * over / max(1, len(g)), 1),
           "bones": dict(sorted(per_bone.items(), key=lambda kv: -kv[1]["share"])),
           "worst": [{"grow": round(w[0], 2), "bone": w[1], "bind_gap": round(w[2], 2),
                      "at": [round(x, 3) for x in (MW @ me.vertices[w[3]].co)]} for w in worst[:5]]}
    print("SEAMBUDGET " + json.dumps(out, ensure_ascii=False))
    return 0


def main(argv):
    if "--" in sys.argv:
        argv = sys.argv[sys.argv.index("--") + 1:]
    inside = "--inside" in argv
    argv = [x for x in argv if x != "--inside"]
    ap = argparse.ArgumentParser()
    ap.add_argument("blend")
    ap.add_argument("--budget", type=float, default=3.0, help="允许的缝（mm）")
    ap.add_argument("--near", type=float, default=0.0025)
    ap.add_argument("--settle", type=int, default=60)
    ap.add_argument("--snapshot")
    ap.add_argument("--snapshot-out")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if inside:
        return run_inside(a)
    if not os.path.exists(a.blend):
        print("SEAMBUDGET 输入错：%s 不存在" % a.blend)
        return 2
    args = [a.blend, "--inside", "--budget", str(a.budget), "--near", str(a.near),
            "--settle", str(a.settle)]
    if a.snapshot:
        args += ["--snapshot", a.snapshot]
    if a.snapshot_out:
        args += ["--snapshot-out", a.snapshot_out]
    r = run_capture(blender_argv(_blender(), os.path.abspath(__file__), *args,
                                 factory_startup=True, exit_code="1"))
    line = next((x for x in (r.stdout or "").splitlines() if x.startswith("SEAMBUDGET ")), "")
    if not line:
        print("SEAMBUDGET REFUSED " + (r.stdout + r.stderr)[-400:])
        return 2
    d = json.loads(line[len("SEAMBUDGET "):])
    if a.json:
        print(json.dumps(d, ensure_ascii=False))
    else:
        print("缝预算 %s  预算 %.1fmm  |  %d 对相邻壳 预测 p99 %.2f / max %.2f mm  |  超预算 %d 对（%.1f%%）"
              % (d["file"], d["budget_mm"], d["pairs"], d["pred"]["p99"], d["pred"]["max"],
                 d["over_budget_pairs"], d["over_budget_pct"]))
        print("  %-12s %8s %8s %8s %7s %6s" % ("骨", "位移mm", "Δw上限", "实际Δw", "贡献%", "超限对"))
        for k, v in d["bones"].items():
            # 只有「成对超限」才算超预算：单骨 Δw 大不等于成对缝大（该骨在这个位置的位移可能很小，
            # 且多骨相加会相消）。Δw上限 那一列用的是「该骨全场最大位移」，属于全局保守值。
            flag = "  ← 超预算" if v["exceed"] else ""
            print("  %-12s %8.2f %8s %8.2f %7.1f %6d%s"
                  % (k, v["disp_mm"], v["dw_budget"], v["dw_max"], v["share"], v["exceed"], flag))
    return 3 if d["over_budget_pairs"] else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
