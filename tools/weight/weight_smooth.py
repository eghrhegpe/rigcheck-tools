# -*- coding: utf-8 -*-
"""weight_smooth.py — 局部权重平滑：把「一段 1 cm 内从 60% 掉到 11%」这种陡坎拉平。

    blender -b 02_reheat.blend -P _rigcheck/weight_smooth.py -- \
        --piece cloth_top_03 --at 0.087,0.119,0.706 --radius 0.06 \
        --iters 4 --lam 0.5 --out 02_smooth.blend [--json r.json]

    # 分级减权（本轮实测最好的一档）：不是铺平，是「少跟一点」
    ... --at 0.087,0.119,0.706 --radius 0.12 --damp DEF-upper_arm=0.5 --grade 1 \
        --mirror 1 --piece cloth_top_03,cloth_top_04 --out 02_damp.blend

为什么要有（2026-12-06 夜）：
  `pose_sweep` 在 `DEF-upper_arm.L` x=−90 z=+90 扫出布料 4.01×，24 条超线边全挤在
  `cloth_top_03` 腋下肩缝。读权重发现不是「绑错了」，是**过渡带太窄**：相邻两个顶点
  一个 `breast.L 0.646 / upper_arm 0.354`、另一个 `breast.L 0.912 / upper_arm 0.088`，
  相距 1.4 cm。摆 90° 时两个点的位移差被这条边放大成 3×。

做法：
  1. 取 `--piece` 指定件里落在 `--at` 半径 `--radius` 内的顶点为**选区**。
  2. 选区顶点按网格邻接做 `--iters` 次拉普拉斯平滑（`w ← (1−lam)w + lam·mean(邻居)`），
     每轮重新归一化；邻居可以是选区外的顶点（不更新它们，只借它们的权重）。
  3. 写回顶点组（丢掉 < 1e-3 的项），不新建骨、不改骨架。

口径边界：
  - **只动权重，不动几何**；平滑会让「该分清的地方」也糊一点，所以半径别开太大。
  - 归一化口径与 `weight_rebind` 一致（DEF 组权重和为 1）；它不管白名单/越区，
    这是「手术」，跑完要重跑 `bind_audit` 和 `pose_sweep` 才算数。
"""
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

try:
    import bpy
except ModuleNotFoundError:          # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

from rigcheck_util import parse_kv_argv, write_json, CROP_MIN_W  # noqa: E402

SMOOTH_REV = 1


def adjacency(n, edges):
    """无向邻接表（list[list[int]]）。"""
    adj = [[] for _ in range(n)]
    for a, b in edges:
        adj[a].append(b)
        adj[b].append(a)
    return adj


def rigid_map(spec):
    """`"arm_L_02=DEF-upper_arm.L,arm_R_02=DEF-upper_arm.R"` → [("arm_L_02","DEF-upper_arm.L"), ...]

    骨名后可跟 `@0.18`：只把离身体中线 `|x| ≥ 0.18` 的那段绑死，靠肩一侧
    保留原来的混合权重（关节缝不能一硬到底，否则肩口会开一道口子）。
    `@0.18/0.10` 的第二段是过渡带宽（默认 0.06）。"""
    out = []
    for item in str(spec or "").split(","):
        item = item.strip()
        if not item or "=" not in item:
            continue
        piece, bone = item.split("=", 1)
        ramp = None
        band = 0.06
        if "@" in bone:
            bone, r = bone.split("@", 1)
            band = 0.06
            if "/" in r:
                r, bd = r.split("/", 1)
                try:
                    band = float(bd)
                except ValueError:
                    band = 0.06
            try:
                ramp = float(r)
            except ValueError:
                ramp = None
        if piece.strip() and bone.strip():
            out.append((piece.strip(), bone.strip(), ramp, band))
    return out


def grade_factor(dist, radius, fac, grade=True):
    """减权系数：中心（dist=0）取满 `fac`，到 `radius` 边界时回到 1.0（smoothstep 过渡）。

    这个方向是有意的：**边界不施力**，否则选区边界会造出新的权重陡坎——二值减权实测
    6.33×，尖峰正好长在半径边界上。"""
    t = min(max(float(dist) / float(radius), 0.0), 1.0)
    k = (1.0 - t * t * (3.0 - 2.0 * t)) if grade else 1.0
    return 1.0 + (float(fac) - 1.0) * k


def smooth(w, adj, sel, iters=4, lam=0.5, min_w=CROP_MIN_W):
    """w: list[dict[骨名,权重]]；sel: 选区布尔；返回新的 w（只改选区，逐轮归一化）。"""
    cur = [dict(x) for x in w]
    for _ in range(int(iters)):
        nxt = []
        for i, wi in enumerate(cur):
            if not sel[i] or not adj[i]:
                nxt.append(wi)
                continue
            acc = {}
            for j in adj[i]:
                for k, v in cur[j].items():
                    acc[k] = acc.get(k, 0.0) + v
            cnt = float(len(adj[i]))
            keys = set(wi) | set(acc)
            mix = {k: (1.0 - lam) * wi.get(k, 0.0) + lam * acc.get(k, 0.0) / cnt for k in keys}
            s = sum(mix.values())
            if s <= 0:
                nxt.append(wi)
                continue
            nxt.append({k: v / s for k, v in mix.items() if v / s >= min_w})
        cur = nxt
    return cur


def max_gradient(w, edges, sel=None):
    """相邻顶点同一根骨的权重差的最大值（越大越陡）。"""
    worst = 0.0
    for a, b in edges:
        if sel is not None and not (sel[a] or sel[b]):
            continue
        keys = set(w[a]) | set(w[b])
        for k in keys:
            d = abs(w[a].get(k, 0.0) - w[b].get(k, 0.0))
            worst = max(worst, d)
    return worst


# ---------------- bpy 侧 ----------------

def read_weights(ob):
    gi = {g.index: g.name for g in ob.vertex_groups}
    out = []
    for v in ob.data.vertices:
        out.append({gi[g.group]: float(g.weight) for g in v.groups if g.weight >= CROP_MIN_W and g.group in gi})
    return out


def write_weights(ob, w):
    names = {g.name: g for g in ob.vertex_groups}
    for i, wi in enumerate(w):
        for name, vg in names.items():
            if name in wi:
                vg.add([i], float(wi[name]), "REPLACE")
            else:
                vg.remove([i])


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    rigid = rigid_map(o.get("rigid", ""))
    for piece, bone, ramp, band in rigid:
        ob = bpy.data.objects.get(piece)
        if ob is None:
            print("× 找不到件 %s" % piece, file=sys.stderr)
            return 2
        me = ob.data
        mw = np.array(ob.matrix_world)
        P = np.array([v.co[:] for v in me.vertices]) @ mw[:3, :3].T + mw[:3, 3]
        ax = np.abs(P[:, 0]) - float(P[:, 0].mean()) * 0        # 用世界 x 的绝对值
        hard = np.ones(len(me.vertices), dtype=bool) if ramp is None \
            else (np.abs(P[:, 0]) >= ramp - 0.0005)
        if ramp is not None:
            # 肩缝过渡带：距 ramp 再往里 6cm 之内，从 1.0 平滑退到原权重
            lo = max(ramp - band, 0.0)
            t = np.clip((np.abs(P[:, 0]) - lo) / max(ramp - lo, 1e-6), 0.0, 1.0)
            f = t * t * (3 - 2 * t)
            hard = f >= 0.999
        w = read_weights(ob)
        if bone not in [g.name for g in ob.vertex_groups]:
            ob.vertex_groups.new(name=bone)
        for i in range(len(me.vertices)):
            if ramp is None:
                w[i] = {bone: 1.0}
            else:
                lo = max(ramp - band, 0.0)
                f = float(np.clip((abs(P[i, 0]) - lo) / max(ramp - lo, 1e-6), 0.0, 1.0))
                f = f * f * (3 - 2 * f)
                if f <= 0.0:
                    continue
                old = {k: v * (1 - f) for k, v in w[i].items() if k != bone}
                old[bone] = old.get(bone, 0.0) + f
                s0 = sum(old.values())
                w[i] = {k: v / s0 for k, v in old.items() if v / s0 >= CROP_MIN_W} if s0 > 0 else {bone: 1.0}
        write_weights(ob, w)
        print("RIGID %-14s → %s（%d 顶点%s）" % (piece, bone, len(me.vertices),
              "" if ramp is None else "，|x|≥%.2f 硬绑、往里 6cm 过渡" % ramp))
    if rigid and not o.get("piece"):
        if o.get("out"):
            bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(str(o["out"])))
            print("SAVE %s" % o["out"])
        return 0

    pieces = [x for x in str(o.get("piece", "cloth_top_03")).split(",") if x]
    for p in pieces:
        if p not in bpy.data.objects:
            print("× 找不到件 %s" % p, file=sys.stderr)
            return 2
    # `--whole 1`：整件选区（不按 --at 半径）。用于 G6 皮肤拉伸的自愈（bind_flow 段 3.7）：
    # heat 在肩/肘过渡带权重陡坎，整件拉普拉斯把过渡带拉宽（蕾娜 arm p99.9 4.25×→2.42×）。
    whole = str(o.get("whole", "0")) not in ("0", "false", "no")
    at = np.array([float(x) for x in str(o.get("at", "0,0,0")).split(",")])
    radius = float(o.get("radius", 0.06))
    iters = int(o.get("iters", 0 if o.get("damp") else (16 if whole else 4)))
    lam = float(o.get("lam", 0.5))
    grade = str(o.get("grade", "1")) not in ("0", "false", "no")
    mirror = str(o.get("mirror", "1")) not in ("0", "false", "no")
    damp = str(o.get("damp", "")).strip()
    rows = []
    for p in pieces:
        ob = bpy.data.objects[p]
        me = ob.data
        mw = np.array(ob.matrix_world)
        P = np.array([v.co[:] for v in me.vertices]) @ mw[:3, :3].T + mw[:3, 3]
        c = at
        if mirror and at.any() and np.sign(P[:, 0].mean()) * np.sign(at[0]) < 0:
            c = np.array([-at[0], at[1], at[2]])      # 左右对称件：把中心镜像过去
        d = np.linalg.norm(P - c, axis=1)
        sel = np.ones(len(me.vertices), dtype=bool) if whole else (d <= radius)
        if not sel.any():
            print("× %s 半径内没有顶点" % p, file=sys.stderr)
            return 2
        edges = [tuple(e.vertices[:]) for e in me.edges]
        adj = adjacency(len(me.vertices), edges)
        w = read_weights(ob)
        g0 = max_gradient(w, edges, sel.tolist())
        if damp:
            # 大壳（振袖）要的是「少跟一点」，不是「铺平一点」：实测平滑 4.01 → 7.37×，
            # 减权 4.01 → 3.72×（p99.9 3.73 → 2.96）。**必须带 smoothstep 衰减**：
            # 二值选区会在半径边界造出新的陡坎（实测 6.33× 的尖峰就长在边界上）。
            key, fac = damp.split("=")
            fac = float(fac)
            fvec = [grade_factor(x, radius, fac, grade) for x in d]
            for i, flag in enumerate(sel):
                if not flag:
                    continue
                hit = [k for k in w[i] if k == key or k.startswith(key)]
                if not hit:
                    continue
                for k in hit:
                    w[i][k] *= float(fvec[i])
                s0 = sum(w[i].values())
                if s0 > 0:
                    w[i] = {k: v / s0 for k, v in w[i].items() if v / s0 >= CROP_MIN_W}
        if iters > 0:
            w = smooth(w, adj, sel.tolist(), iters=iters, lam=lam)
        g1 = max_gradient(w, edges, sel.tolist())
        write_weights(ob, w)
        print("SMOOTH %-14s 选区 %4d 顶点，梯度 %.3f → %.3f（%d 轮 lam=%.2f r=%.0fmm%s）"
              % (p, int(sel.sum()), g0, g1, iters, lam, radius * 1000,
                 "，damp %s×%.2f" % (damp.split("=")[0], float(damp.split("=")[1])) if damp else ""))
        rows.append({"piece": p, "sel": int(sel.sum()),
                     "grad_before": round(g0, 4), "grad_after": round(g1, 4)})
    res = {"tool_rev": SMOOTH_REV, "whole": whole, "at": at.tolist(), "radius": radius,
           "iters": iters, "lam": lam, "damp": damp, "grade": grade, "pieces": rows}
    if o.get("out"):
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(str(o["out"])))
        print("SAVE %s" % o["out"])
    if o.get("json"):
        print("json → %s" % write_json(str(o["json"]), res, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
