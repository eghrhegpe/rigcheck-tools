# -*- coding: utf-8 -*-
"""shell_weld_probe.py — 「813 个碎壳能不能焊回去」的可行性探针（Blender 侧）

为什么要有它（2026-12-11）：头发的露缝有两种可能——
  a) 壳本来就是**同一张皮被切开**（切口两侧顶点一一重合）→ 焊回去就永远不裂，只是权重连续性问题；
  b) 壳本来就是**独立的发片**（彼此不重合、有厚度或本来就分层）→ 焊不回去，只能接受或重建几何。
判 a/b 只看一件事：**边界顶点在别的壳上有没有 < ε 的配对**。

报告：
  壳数 / 边界边数 / 边界顶点数 / 每壳是否闭合
  边界顶点到「其他壳」最近距离的分位（p50/p90/p99）与 <ε 占比
  按阈值实际焊一遍后的壳数、边界边数、最大位移

用法:
  blender -b --factory-startup in.blend -P shell_weld_probe.py -- tripo_part_0 [eps...]
"""
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import bmesh
from mathutils import Vector
from mathutils.kdtree import KDTree

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
name = argv[0] if argv else "tripo_part_0"
EPS = [float(x) for x in argv[1:]] or [0.0001, 0.0005, 0.001, 0.002]


def components(bm):
    seen = set()
    comp = []
    for v in bm.verts:
        if v.index in seen:
            continue
        stack = [v]
        seen.add(v.index)
        cur = []
        while stack:
            x = stack.pop()
            cur.append(x)
            for e in x.link_edges:
                o = e.other_vert(x)
                if o.index not in seen:
                    seen.add(o.index)
                    stack.append(o)
        comp.append(cur)
    return comp


def stats(bm):
    comp = components(bm)
    bnd = [v for v in bm.verts if any(len(e.link_faces) == 1 for e in v.link_edges)]
    return comp, bnd


def main():
    ob = bpy.data.objects[name]
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    comp, bnd = stats(bm)
    print("SHELLS %d  verts %d  boundary_verts %d  boundary_edges %d"
          % (len(comp), len(bm.verts), len(bnd),
             sum(1 for e in bm.edges if len(e.link_faces) == 1)))

    # 每个边界顶点找「其他壳」上的最近顶点
    shell_of = {}
    for si, vs in enumerate(comp):
        for v in vs:
            shell_of[v.index] = si
    kd = KDTree(len(bnd))
    for i, v in enumerate(bnd):
        kd.insert(v.co, i)
    kd.balance()
    dists = []
    for i, v in enumerate(bnd):
        best = 1e9
        for co, idx, d in kd.find_range(v.co, 0.02):
            if shell_of[bnd[idx].index] != shell_of[v.index]:
                best = min(best, d)
        dists.append(best)
    dists.sort()
    n = len(dists)

    def q(p):
        return dists[min(n - 1, int(p * n))] if n else float("nan")

    print("PAIR p50 %.4fmm p90 %.4fmm p99 %.4fmm max %.4fmm"
          % (q(.5) * 1000, q(.9) * 1000, q(.99) * 1000, dists[-1] * 1000 if n else -1))
    for th in (0.0001, 0.0005, 0.001, 0.002, 0.005):
        c = sum(1 for d in dists if d < th)
        print("PAIR   <%.2fmm  %d/%d = %.1f%%" % (th * 1000, c, n, 100.0 * c / max(1, n)))

    # 实焊：逐阈值看壳数/边界边数/最大位移
    base = [v.co.copy() for v in bm.verts]
    for th in EPS:
        bm2 = bmesh.new()
        bm2.from_mesh(me)
        bm2.verts.ensure_lookup_table()
        before = len(bm2.verts)
        bmesh.ops.remove_doubles(bm2, verts=bm2.verts[:], dist=th)
        comp2, bnd2 = stats(bm2)
        be = sum(1 for e in bm2.edges if len(e.link_faces) == 1)
        nm = sum(1 for e in bm2.edges if len(e.link_faces) > 2)
        # 位移：每个新顶点到最近原顶点（焊接只会合并，位移应当 ≈0）
        print("WELD th=%.2fmm verts %d->%d shells %d boundary_edges %d nonmanifold_edges %d"
              % (th * 1000, before, len(bm2.verts), len(comp2), be, nm))
        bm2.free()

    bm.free()


main()
