# -*- coding: utf-8 -*-
"""uv_topology.py — 一件的拓扑底账：壳 / 边界环（带长度）/ 蝴蝶结 / χ 可信度

为什么要有它：§二十.118 里我拿「234 条边界边」当「脖子开口」，
把主壳判成「拓扑圆盘」，后来又手搓 χ 得到 genus 1，两条结论互相矛盾，
于是在 ADR 里写了个说不清的解释。真正的原因是**边界边的条数不等于开口**：

  · 主壳 3 个边界环，每个总长只有 1.4mm —— 是发丝断面的针孔，不是脖子；
  · 另有 1 个蝴蝶结顶点（两片薄壳共点焊接），χ 公式在这类件上会把
    共点读成「柄」，于是 genus 编造出 1。

所以这个脚本只报**可复核的量**，不给「圆盘/环形」下断言：
  shells        面连通块数
  loops         边界环数（按顶点图走，不是数边界边）
  open_mm       该壳全部边界环周长之和
  max_loop_mm   最长的一个环 —— 判「真实开口」用它，不用边数
  kind          OPEN（max_loop_mm ≥ OPEN_MM）/ PINHOLE（< PINHOLE_MM）/ MIXED
  bowtie        顶点扇面分叉数 >1 的顶点数（非流形边之外唯一的奇点）
  genus_formula 仅当 bowtie=0 且无非流形边时打印，否则打 None（别用）

用法：
  python3 uv_topology.py a.obj [b.obj ...] [--json out.json] [--open-mm 5]
"""

import argparse
import json
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

import uv_swap_core

# 判「是不是真开口」只看环**围住的面积**占壳表面积的比例——不是周长，也不是边数。
# 这批件的边界几乎全是发梢锯齿：周长可以很长（锯齿来回走），围住的面积却接近零。
# 经验线：脖口/袖口 ≥1%；锯齿缝 <0.1%。与导出单位无关（这批 OBJ 是归一化空间，
# ADR 里那些 "mm" 标签正是把归一化单位当成了毫米）。
PINHOLE_FRAC = 0.001
OPEN_FRAC = 0.010


# ------------------------------------------------------------------ 基础
def edge_table(vi):
    """vi: (nf,3) 0-based → {edge:(min,max): [face,...]}，边键是整数对。"""
    ef = {}
    for fi in range(len(vi)):
        a, b, c = int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])
        for e in ((a, b), (b, c), (c, a)):
            k = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
            lst = ef.get(k)
            if lst is None:
                ef[k] = [fi]
            else:
                lst.append(fi)
    return ef


def face_shells(vi, ef):
    """按「共享一条边」把面并成壳，返回 [[face,...], ...]（大壳在前）。

    key_space=face，relation=edge-shared（任意重数都并，与「共享顶点」无关）；
    `ef` 由调用方传入，是契约的一部分，不在这里从 `vi` 重建。
    连通划分走 `core.topo.face_components`（面空间具名入口），二者都是 `components` 的委派，
    所以标签/块大小与原语逐位同源；顺序在两个实现里都是旧契约：
    `(-len(块), min(块))` —— 旧实现靠「按 fi 升序建桶 + 稳定排序」得到它，
    这里显式写出来，不依赖字典插入顺序。
    负下标/越界属未定义输入（旧实现会静默别名或抛 IndexError），不承诺兼容。
    """
    nf = len(vi)
    from core.topo import face_components   # 局部导入：与 uv_seam_metrics.chart_id 同惯例

    pairs = []
    for fs in ef.values():
        if not fs:
            # 旧实现 fs[0] 必抛；空桶不是合法输入，但异常类型要保留，别静默放过
            raise IndexError("face_shells: 空的边桶（ef 值必须是面列表）")
        pairs.extend((fs[0], j) for j in fs[1:])

    labels, _ = face_components(nf, pairs)
    groups = {}
    for fi in range(nf):
        groups.setdefault(int(labels[fi]), []).append(fi)
    return sorted(groups.values(), key=lambda g: (-len(g), g[0]))


def boundary_loops(sub):
    """sub 是本壳自己的 {edge: [face,...]}；只挂 1 张面的边即边界 → 走顶点图成环。"""
    adj = {}
    for (a, b), fs in sub.items():
        if len(fs) == 1:
            adj.setdefault(a, []).append(b)
            adj.setdefault(b, []).append(a)
    seen = set()
    loops = []
    for v in adj:
        if v in seen:
            continue
        st = [v]
        comp = []
        while st:
            x = st.pop()
            if x in seen:
                continue
            seen.add(x)
            comp.append(x)
            st.extend(adj[x])
        loops.append(comp)
    return loops, adj


def loop_area(V, verts, adj):
    """Newell 面积：非平面环也能算，返回围住的面积（不依赖环是否共面）。"""
    if len(verts) < 3:
        return 0.0
    # 沿环走一圈：从任一点出发，按邻接选未走过的下一个
    nxt = {}
    for x in verts:
        for y in adj.get(x, []):
            nxt.setdefault(x, []).append(y)
    start = verts[0]
    order = [start]
    prev = None
    cur = start
    for _ in range(len(verts) - 1):
        nb = [y for y in adj.get(cur, []) if y != prev]
        if not nb:
            break
        prev, cur = cur, nb[0]
        if cur == start:
            break
        order.append(cur)
    P = V[order]
    if len(P) < 3:
        return 0.0
    A = np.zeros(3)
    for i in range(len(P)):
        a, b = P[i], P[(i + 1) % len(P)]
        A += np.cross(a, b)
    return float(np.linalg.norm(A) / 2.0)


def loop_length(V, verts, adj):
    return float(sum(np.linalg.norm(V[x] - V[y]) for x in verts for y in adj.get(x, []) if x < y))


def bowties(vi):
    """顶点扇面按「含该顶点的边」连通；分叉数 >1 即蝴蝶结。返回 [(v, k)]。"""
    vf = {}
    for fi in range(len(vi)):
        for v in (int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])):
            vf.setdefault(v, []).append(fi)
    # 顶点 -> 该顶点出发的边对应的面对
    vedge = {}
    for fi in range(len(vi)):
        a, b, c = int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])
        for e in ((a, b), (b, c), (c, a)):
            vedge.setdefault(e[0], []).append((fi, e[1]))
            vedge.setdefault(e[1], []).append((fi, e[0]))
    out = []
    for v, fs in vf.items():
        par = {f: f for f in fs}

        def find(x):
            while par[x] != x:
                par[x] = par[par[x]]
                x = par[x]
            return x

        # 同一顶点 + 同一邻居 → 这两张面共享该边
        by_nb = {}
        for fi, nb in vedge.get(v, []):
            by_nb.setdefault(nb, []).append(fi)
        for nb, lst in by_nb.items():
            r0 = find(lst[0])
            for j in lst[1:]:
                rj = find(j)
                if rj != r0:
                    par[rj] = r0
                    r0 = find(r0)
        k = len({find(f) for f in fs})
        if k > 1:
            out.append((int(v), int(k)))
    return out


def classify(frac):
    """环长/对角线 → 档。纯函数，单测按数值钉，不靠造几何。"""
    if frac >= OPEN_FRAC:
        return "OPEN"
    if frac >= PINHOLE_FRAC:
        return "MIXED"
    return "PINHOLE"


def shell_report(V, vi, faces, bowtie_set):
    own = set(faces)
    sub = {}
    for fi in faces:
        a, b, c = int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])
        for e in ((a, b), (b, c), (c, a)):
            k = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
            sub.setdefault(k, []).append(fi)
    loops, adj = boundary_loops(sub)
    lens = sorted((loop_length(V, l, adj) for l in loops), reverse=True)
    verts = {x for k in sub for x in k}
    chi = len(verts) - len(sub) + len(faces)
    nm = sum(1 for fs in sub.values() if len(fs) > 2)
    bt = len(verts & bowtie_set)
    areas = sorted((loop_area(V, l, adj) for l in loops), reverse=True)
    tri = V[vi[faces]]
    shell_area = float(np.linalg.norm(np.cross(tri[:, 1] - tri[:, 0],
                                               tri[:, 2] - tri[:, 0]), axis=1).sum() / 2.0)
    mx = lens[0] if lens else 0.0
    max_area = areas[0] if areas else 0.0
    frac = (max_area / shell_area) if shell_area > 0 else 0.0
    kind = classify(frac)
    genus = None
    if not bt and nm == 0:
        g = (2 - chi - len(loops)) / 2.0
        genus = float(g) if abs(g - round(g)) < 1e-9 else None
    return {
        "faces": len(faces),
        "verts": len(verts),
        "edges": len(sub),
        "chi": chi,
        "loops": len(loops),
        "area": round(shell_area, 6),
        "loop_u": [round(float(x), 6) for x in lens],
        "loop_area": [round(float(a), 8) for a in areas],
        "open_u": float(sum(lens)),
        "max_loop_u": float(mx),
        "max_loop_frac": round(float(frac), 6),     # 环围面积 / 壳面积
        "nonmanifold_edges": nm,
        "bowtie_verts": bt,
        "genus_formula": genus,
        "kind": kind,
    }


def report(V, vi):
    ef = {}
    for fi in range(len(vi)):
        a, b, c = int(vi[fi, 0]), int(vi[fi, 1]), int(vi[fi, 2])
        for e in ((a, b), (b, c), (c, a)):
            k = (e[0], e[1]) if e[0] < e[1] else (e[1], e[0])
            ef.setdefault(k, []).append(fi)
    shells = face_shells(vi, ef)
    bowtie_set = {v for v, _k in bowties(vi)}      # 全网格算一次，按顶点归属分到壳
    rows = [shell_report(V, vi, fs, bowtie_set) for fs in shells]
    return {
        "faces": int(len(vi)),
        "shells": len(rows),
        "open_u": round(sum(r["open_u"] for r in rows), 6),
        "pinholes": sum(r["loops"] for r in rows if r["kind"] == "PINHOLE"),
        "real_open": sum(1 for r in rows if r["kind"] == "OPEN"),
        "bowtie_verts": sum(r["bowtie_verts"] for r in rows),
        "shell_detail": rows,
    }


# ------------------------------------------------------------------ CLI
def load(path):
    V, _VT, Fl = uv_swap_core.read_obj(path)
    vi = np.array([[f[0][0], f[0][1], f[0][2]] for f in Fl], int) - 1
    return V, vi


def main(argv=None):
    global OPEN_FRAC
    ap = argparse.ArgumentParser()
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--json", default=None)
    ap.add_argument("--open-frac", type=float, default=None,
                    help="改 OPEN 阈值（环长/对角线，默认 %.3f）" % OPEN_FRAC)
    args = ap.parse_args(argv)
    if args.open_frac is not None:
        OPEN_FRAC = args.open_frac

    out = []
    for p in args.paths:
        V, vi = load(p)
        r = report(V, vi)
        r["file"] = os.path.basename(p)
        out.append(r)
        print("TOPO %s shells=%d faces=%d open=%.3fu real_open=%d pinholes=%d bowtie=%d"
              % (r["file"], r["shells"], r["faces"], r["open_u"],
                 r["real_open"], r["pinholes"], r["bowtie_verts"]))
        for i, s in enumerate(r["shell_detail"]):
            print("  shell#%d %-7s faces=%-5d V=%-5d E=%-5d chi=%-3d loops=%d "
                  "max_loop=%.3fu(area %.3f%%) sum=%.3fu nm=%d bowtie=%d genus=%s"
                  % (i, s["kind"], s["faces"], s["verts"], s["edges"], s["chi"],
                     s["loops"], s["max_loop_u"], 100.0 * s["max_loop_frac"],
                     s["open_u"], s["nonmanifold_edges"], s["bowtie_verts"],
                     "None" if s["genus_formula"] is None else "%d" % s["genus_formula"]))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as fh:
            json.dump(out if len(out) > 1 else out[0], fh, ensure_ascii=False, indent=1)
        print("TOPO json=%s" % args.json)
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    try:
        raise SystemExit(exit_cli(main))
    except BrokenPipeError:
        raise SystemExit(0)
