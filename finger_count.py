# -*- coding: utf-8 -*-
"""finger_count.py — 数手指：手部测地极大 + 指管去重，判「多指 / 连蹼」

    blender -b asset.blend -P finger_count.py -- [--side L|R|both] [--part arm_L] \
        [--bone DEF-hand.L] [--merge 0.018] [--expect 5] [--json r.json]

为什么要有（2026-12-10）：白模阶段最容易漏的一类缺陷——AI 生成的手**指缝不通到底**
（同一张面从掌连到指尖，只在最后 1cm 裂开），灰模+低模下肉眼很难数清，等到贴图/特写
才发现多出一根。koharu 实测：拇指之外还有 6 个指管凸起，正常应 4 个。

做法（只用网格自身，不依赖视角）：
  1. 手部 = `DEF-hand.<side>` 权重 >0.2 的顶点（不按 x 阈值切，半身像/短臂也稳）。
  2. 从手骨 head 起做**测地 Dijkstra**（沿边累加长度），得到每点到腕的距离。
  3. 手部顶点里的**测地局部极大**（2 环最大 + 突出度 >4mm）就是指尖候选：
     一根手指的指尖无论从哪个视角看都满足，且不受相机影响。
  4. 候选按 `--merge` 半径去重（同一指管的双凸起会并掉），剩下的就是指管数。
     **口径弱点**：去重半径是硬阈值。koharu 实测同一份网格，10/18/25/32mm → 7 / 5·6 / 4 / 3；
     候选凸起数（7）才是稳的原始信号，去重数是「至少这么多根」。
  5. 超 `--expect` 判 WARN 并把每个指尖坐标打出来，供渲染标记复核。

口径边界：只数「指尖凸起」，不判长短、不判关节位置；蹼连得极深时会把两根并成一根（少报
不会多报），所以要配一张标点渲染看一眼。
"""
import sys
import json

import re

import numpy as np

HERE = __import__("os").path.dirname(__import__("os").path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

try:
    import bpy
except ModuleNotFoundError:      # pragma: no cover
    bpy = None

from core.eval import rest_world_array  # noqa: E402
from core.mesh_scan import mesh_edges  # noqa: E402

def dedupe_tips(points, dists, merge=0.018):
    """指尖候选去重（纯函数）：按测地距离从远到近，离已保留点 < merge 的并掉。

    注意口径：merge 是硬阈值，**数出来的指管数对它敏感**（koharu 实测 10/18/25/32mm 把
    同一份网格数成 7 / 5·6 / 4 / 3）。所以判词必须同时给候选数，人工标点复核一次。
    """
    kept = []
    for i in np.argsort(-np.asarray(dists)):
        p = np.asarray(points)[i]
        near = any(np.linalg.norm(p - np.asarray(points)[k]) < merge for k, _ in kept)
        if not near:
            kept.append((int(i), float(dists[i])))
    return kept


def dedupe_tips_by_ratio(points, dists, ratios, same_ratio=0.90):
    """按「绕行比」去重（纯函数）：只有 geo/euclid ≥ same_ratio 才算同一指的重复凸起。

    为什么放弃距离阈值：koharu 两侧都是「5 长 + 2 短（拇指侧）」共 7 个凸起，近对只隔
    14–18mm，但它们的测地绕行比只有 0.18–0.71——中间隔着蹼，是两根真指。按 18mm 去重会
    把真指并掉（数成 5/6），而且阈值在 14–18mm 区间来回抖。`ratios[(i,j)]` 取 tip i/j 的
    geo/euclid；缺项按 0（视为分指，宁可多数不可漏数）。
    """
    kept = []
    for i in np.argsort(-np.asarray(dists)):
        dup = False
        for k, _ in kept:
            r = ratios.get((min(int(i), int(k)), max(int(i), int(k))), 0.0)
            if r >= same_ratio:
                dup = True
                break
        if not dup:
            kept.append((int(i), float(dists[i])))
    return kept


def finger_verdict(n_digits, expect=5):
    """判词（纯函数）：少指/多指/正常。"""
    if n_digits < expect:
        return "WARN 少指 %d<%d" % (n_digits, expect)
    if n_digits > expect:
        return "WARN 多指 %d>%d" % (n_digits, expect)
    return "OK %d" % n_digits


def tip_pair_web(V, adj, hand, tips, merge_pairs=0.045, web_max=0.85):
    """相邻指尖的「蹼粘连度」：欧氏距离 / 表面距离（纯函数）。

    正常手：相邻指尖欧氏 ~15mm、绕过指缝的表面距离 ~30mm → ratio ≈ 0.5；
    蹼连到底：表面距离≈直线距离 → ratio 趋 1。取每对里最近的几对（欧氏 < merge_pairs），
    报最大值。`tips` 是顶点索引列表。
    """
    import heapq
    hand = set(int(i) for i in hand)
    n = len(V)
    D = {}
    for t in tips:
        d = {int(t): 0.0}
        h = [(0.0, int(t))]
        while h:
            du, u = heapq.heappop(h)
            if du > d.get(u, 1e9) + 1e-12:
                continue
            for w, l in adj.get(u, ()):
                if w not in hand:
                    continue
                nd = du + l
                if nd < d.get(w, 1e9) - 1e-12:
                    d[w] = nd
                    heapq.heappush(h, (nd, w))
        D[int(t)] = d
    pairs = []
    for a in range(len(tips)):
        for b in range(a + 1, len(tips)):
            i, j = int(tips[a]), int(tips[b])
            eu = float(np.linalg.norm(V[i] - V[j]))
            if eu > merge_pairs:
                continue
            ge = D[i].get(j, 1e9)
            if ge >= 1e8:
                continue
            pairs.append({"i": i, "j": j, "euclid_mm": round(eu * 1000.0, 1),
                          "geo_mm": round(ge * 1000.0, 1),
                          "ratio": round(eu / max(ge, 1e-9), 3)})
    pairs.sort(key=lambda p: -p["ratio"])
    return {"pairs": pairs, "max_ratio": pairs[0]["ratio"] if pairs else 0.0,
            "verdict": web_verdict(pairs[0]["ratio"] if pairs else 0.0, web_max)}


def web_verdict(max_ratio, web_max=0.85):
    """连蹼判词（纯函数）：表面距离和直线距离差不多，就说明指缝没通到底。"""
    if max_ratio <= 0:
        return "SKIP"
    return ("WARN 连蹼 %.2f>%.2f" % (max_ratio, web_max)) if max_ratio > web_max \
        else "OK %.2f" % max_ratio


def pick_part(bone, prefer=None):
    """批次口径：`arm_L` 这类件名是 koharu 专属，其他资产会把手并在 body/arm 里。

    规则：显式 `prefer` 存在就用它；否则挑「该手骨权重顶点最多」的网格件。
    """
    if prefer:
        o = bpy.data.objects.get(prefer)
        if o is not None and o.type == "MESH":
            return prefer
    best, name = 0, None
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        gi = next((g.index for g in o.vertex_groups if g.name == bone), None)
        if gi is None:
            continue
        n = sum(1 for v in o.data.vertices if any(g.group == gi and g.weight > 0.2 for g in v.groups))
        if n > best:
            best, name = n, o.name
    if name is None:
        raise RuntimeError("无手部权重网格（%s 没人吃）" % bone)
    return name


# 手部组名：Rigify 命名（finger/thumb/f_index…）+ 自建 f 骨（DEF-f1.01.R）。
# 只用 Rigify 那串会把自建 f 骨整只漏掉（wsmooth 件指管读 0），这条是硬约束。
HAND_GROUP_PAT = re.compile(
    r"(hand|finger|thumb|f_index|f_middle|f_ring|f_pinky|(^|[^a-z])f\d)", re.I)


def count_side(side, part=None, bone=None, merge=0.018, expect=5, strict_side=False,
               merge_mode="dist", same_ratio=0.90):
    bone = bone or ("DEF-hand." + side)
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE" and bone in o.data.bones), None)
    if arm is None:
        raise RuntimeError("无 %s（该资产没有手骨）" % bone)
    part = pick_part(bone, part or ("arm_" + side))
    m = bpy.data.objects[part]
    # 手部顶点 = 手骨 + 任何指骨（Rigify 的 DEF-f_index.01.L 一类）：
    # 只按 hand 权重圈，正确绑定的手会把手指全漏掉（茉子实测只剩 1 个凸起）。
    import re
    # 自建指骨命名 `DEF-f1.01.R` 不含 finger/thumb 字样，只用旧正则会把整只手指管漏掉
    # （wsmooth 件实测只手骨权重 48 点、指管读成 0）。加 f\d 一支。
    pat = HAND_GROUP_PAT
    groups = {g.index: g.name for g in m.vertex_groups if pat.search(g.name)}
    if strict_side:
        # 整身件里两只手都在同一网格：不按侧过滤会把 L+R 合成一只手来数（barbara 实测 0）。
        sub = {k: v for k, v in groups.items() if v.endswith("." + side)}
        if sub:
            groups = sub
    V = rest_world_array(m)
    W = np.zeros(len(V))
    for v in m.data.vertices:
        for g in v.groups:
            if g.group in groups:
                W[v.index] += g.weight
    E = mesh_edges(m.data)
    L = np.linalg.norm(V[E[:, 0]] - V[E[:, 1]], axis=1)
    adj = {}
    for (a, b), l in zip(E, L):
        adj.setdefault(int(a), []).append((int(b), float(l)))
        adj.setdefault(int(b), []).append((int(a), float(l)))
    head = np.array((arm.matrix_world @ arm.data.bones[bone].head_local)[:])
    # 手部顶点图：glb 复导后手会按 UV/法线拆成独立岛，不能只从腕环一个种子做 Dijkstra
    # （koharu engine 口径实测只剩 72 个顶点可达，指管被数成 1）。逐连通分量各种一个
    # 种子（该分量里离手骨 head 最近的点），分量内测地距离比。
    handset = [i for i in range(len(V)) if W[i] > 0.2]
    comp = {}
    cid = 0
    for g in handset:
        if g in comp:
            continue
        stack = [g]; comp[g] = cid
        while stack:
            u = stack.pop()
            for w, _l in adj.get(u, ()):
                if w not in comp and W[w] > 0.2:
                    comp[w] = cid; stack.append(w)
        cid += 1
    d = np.full(len(V), 1e9)
    par = [-1] * len(V)
    import heapq
    for c in range(cid):
        verts = [i for i in handset if comp[i] == c]
        seeds = [i for i in verts if float(np.linalg.norm(V[i] - head)) <= 0.006]
        if not seeds:
            seeds = [min(verts, key=lambda i: float(np.linalg.norm(V[i] - head)))]
        sd = seeds[0]
        for i in seeds:
            d[i] = 0.0
        h = [(0.0, i) for i in seeds]
        heapq.heapify(h)
        while h:
            du, u = heapq.heappop(h)
            if du > d[u] + 1e-12:
                continue
            for w, l in adj.get(u, ()):
                if comp.get(w) != c:
                    continue
                nd = du + l
                if nd < d[w] - 1e-12:
                    d[w] = nd
                    par[w] = u
                    heapq.heappush(h, (nd, w))
    hand = [i for i in handset if d[i] < 1e8]
    dmax = max([d[i] for i in hand] + [1e-9])
    # 突出度下限随网格尺度走：固定 4mm 在细分网格上会把每一个三角脊都算成指尖
    # （koharu_dessert 实测 1091 顶点的手数出 11–14 根）。取 1.5×中位边长与 4mm 的较大者。
    med = float(np.median([l for _u, lst in adj.items() for _w, l in lst])) if adj else 0.0
    prom_min = max(0.004, 1.5 * med)
    tips, dd = [], []
    for g in hand:
        nb = {x[0] for x in adj.get(g, ())}
        for j in list(nb):
            nb |= {x[0] for x in adj.get(j, ())}
        if d[g] < max([d[x] for x in nb] + [d[g]]) - 1e-9:
            continue
        nb3 = set(nb)
        for j in list(nb):
            nb3 |= {x[0] for x in adj.get(j, ())}
        prom = d[g] - min([d[x] for x in nb3] + [d[g]])
        if prom > prom_min and d[g] > 0.35 * dmax:   # 腕环侧也有浅凸起，按测地深度滤掉
            tips.append(g)
            dd.append(d[g])
    if merge_mode == "ratio":
        wp = tip_pair_web(V, adj, hand, tips, merge_pairs=1.0)
        rat = {(min(p["i"], p["j"]), max(p["i"], p["j"])): float(p["ratio"]) for p in wp["pairs"]}
        kept = dedupe_tips_by_ratio([V[i] for i in tips], dd, rat, same_ratio)
    else:
        kept = dedupe_tips([V[i] for i in tips], dd, merge)
    digits = [(float(dd[k]), [round(float(x), 3) for x in V[tips[k]]]) for k, _ in kept]
    digits.sort(key=lambda t: -t[0])
    tip_ids = [tips[k] for k, _ in kept]
    web = tip_pair_web(V, adj, hand, tip_ids)
    return {"side": side, "part": part, "bone": bone, "hand_verts": len(hand),
            "web": web,
            "geo_max_mm": round(float(max(d[i] for i in hand)) * 1000.0, 1),
            "tip_candidates": len(tips), "digits": len(digits), "merge_mode": merge_mode,
            "points": digits, "verdict": finger_verdict(len(digits), expect)}


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio, parse_kv_argv
    ensure_utf8_stdio()
    o = parse_kv_argv(argv)
    sides = ["L", "R"] if str(o.get("side", "both")).lower() in ("both", "lr") else [str(o.get("side")).upper()[:1]]
    merge = float(o.get("merge", 0.018))
    merge_mode = str(o.get("merge-mode", "dist"))
    same_ratio = float(o.get("same-ratio", 0.90))
    expect = int(o.get("expect", 5))
    out = []
    for s in sides:
        try:
            r = count_side(s, o.get("part") if s == "L" else o.get("part-r"),
                           o.get("bone") if s == "L" else o.get("bone-r"), merge, expect,
                           merge_mode=merge_mode, same_ratio=same_ratio)
        except Exception as e:                       # 半身像/无手件：记 SKIP 不判死
            print("FINGER %s SKIP %s" % (s, e))
            continue
        out.append(r)
        print("FINGER %s %s｜手部顶点 %d｜测地最远 %.1fmm｜候选 %d｜**指管 %d**｜蹼 %s"
              % (s, r["verdict"], r["hand_verts"], r["geo_max_mm"], r["tip_candidates"],
                 r["digits"], r["web"]["verdict"]))
        for dist, p in r["points"]:
            print("  TIP geo=%.1fmm at %s" % (dist * 1000.0, tuple(p)))
    jp = o.get("json")
    if jp:
        with open(jp, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("FINGER json -> %s" % jp)
    bad = [r for r in out if r["verdict"].startswith("WARN")]
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
