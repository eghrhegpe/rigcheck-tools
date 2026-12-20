# -*- coding: utf-8 -*-
"""bone_geom.py — 骨架几何检测族的共享内核：世界坐标口径 / 壳拓扑 / 骨段采样。

为什么要有（2026-12-19 第二轮收敛，审查建议「共享几何缓存与骨骼采样内核」）：
之前 bone 族 15 个脚本各自内联同一批原语，口径已经悄悄漂移——
  · 骨端世界坐标 `arm.matrix_world @ b.head_local` 抄了 11 份；
  · 世界顶点有的用 Python 逐点 `mw @ v.co`（慢），有的用 `foreach_get`；
  · 「独立壳」与「壳是否水密」bone_inside / bone_solid 各写一遍；
  · 骨段采样三套：inside/solid 去端 7 点、align 含端等分、parity 含端 5 点；
  · 点到骨段距离：core.geom.seg_dist 已是全仓唯一实现，bone_fit / bone_views 仍各写一份。

本模块是唯一实现；**顶层不 import bpy**（bpy/mathutils 都在函数里延迟导入），
所以 island_of_faces / shell_closed / axis_frame / sample_points / point_seg_dist
可以在无 Blender 的环境里直接单测。

口径约定：凡交给判定/落盘的坐标一律**世界坐标**；调用方拿到后不得再乘 matrix_world。
"""
from __future__ import annotations

import numpy as np

import riglib  # noqa: E402  （xform / rest_coords / world_co —— 坐标换算唯一实现）
from core.geom import seg_dist as point_seg_dist  # noqa: F401,E402  （全仓唯一实现，入参必须已转世界）

SAMPLE_T = (0.08, 0.22, 0.36, 0.5, 0.64, 0.78, 0.92)   # 去端 7 点（inside / solid / cover）
SAMPLE_T_ENDS = (0.0, 0.25, 0.5, 0.75, 1.0)            # 含端 5 点（parity 的三态对照）

__all__ = [
    "SAMPLE_T", "SAMPLE_T_ENDS", "sample_points", "world_seg", "world_segs",
    "world_verts", "evaluated_world_verts", "world_mesh", "bvh_from_world",
    "bvh_world", "island_of_faces", "shell_closed", "mesh_topology", "axis_frame",
    "point_seg_dist", "pick_armature", "skin_meshes",
]


def sample_points(head, tail, ts=SAMPLE_T):
    """骨段等参采样点 (S,3)：head + (tail-head)*u。输入必须是同一坐标系的点。"""
    h = np.asarray(head, dtype=float)
    t = np.asarray(tail, dtype=float)
    ts = np.asarray(ts, dtype=float)
    return h[None, :] + (t - h)[None, :] * ts[:, None]


def world_seg(arm, bone):
    """骨 → (head_world, tail_world) 两个 ndarray(3)。族内唯一的骨端换算口径。"""
    aw = arm.matrix_world
    return np.array(aw @ bone.head_local, dtype=float), np.array(aw @ bone.tail_local, dtype=float)


def world_segs(arm, bones=None):
    """{骨名: (head_world, tail_world)}；bones 给定时只取这些对象。"""
    src = arm.data.bones if bones is None else bones
    return {b.name: world_seg(arm, b) for b in src}


def pick_armature(default=None):
    """骨族统一选骨架：优先 riglib.pick_armature（形变骨最多且有网格绑定）；
    场景里没有「有绑定网格的骨架」但存在骨架对象时，退回形变骨最多的 ARMATURE；
    一个骨架都没有返回 default。

    2026-12-19 第四轮：族里原来 4 套选法（有的按 DEF- 名字数、有的按 use_deform、
    liveness 直接取场景里第一个 ARMATURE），多骨架场景会各看各的。
    """
    from riglib import pick_armature as _rig_pick
    arm = _rig_pick()
    if arm is not None:
        return arm
    import bpy
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        return default
    return max(arms, key=lambda a: sum(1 for b in a.data.bones if getattr(b, "use_deform", False)))


def skin_meshes(arm, *, require_faces=False, with_stats=False):
    """属于 arm 的**皮肤网格**（参与骨-皮判定的唯一口径）：排除 WGT- 骨骼显示体、
    排除隐藏件（riglib.is_hidden：视口/渲染/集合/层集任一挡住）；require_faces 时去掉无面网格。

    2026-12-19 第六轮：之前 bone_cover / align 过滤了隐藏与 WGT-，bone_inside / bone_solid /
    parity 直接吃 mesh_children(arm)——同一份资产把某件衣服隐藏后再体检，cover 说它不在
    皮里、inside/solid 却把它当皮，结论互相打架。现在族内共用这一份过滤。
    with_stats=True 时返回 (meshes, {"wgt_skipped": n, "hidden_skipped": m})，
    hidden_skipped 只数非 WGT- 的隐藏件（与 bone_cover 的读数口径一致）。
    """
    from riglib import is_hidden, mesh_children
    meshes, n_wgt, n_hid = [], 0, 0
    for m in mesh_children(arm):
        if m.name.startswith("WGT-"):
            n_wgt += 1
            continue
        if is_hidden(m):
            n_hid += 1
            continue
        if require_faces and len(m.data.polygons) == 0:
            continue
        meshes.append(m)
    if with_stats:
        return meshes, {"wgt_skipped": n_wgt, "hidden_skipped": n_hid}
    return meshes


def world_verts(ob):
    """网格顶点 → 世界坐标 (N,3) float64。转发 riglib.rest_coords + xform（全仓唯一换算）。"""
    return riglib.xform(ob.matrix_world, riglib.rest_coords(ob))


def evaluated_world_verts(ob, dg):
    """求值后网格（含修改器/蒙皮）的世界坐标顶点 (N,3)。转发 riglib.world_co（含 to_mesh_clear）。"""
    return riglib.world_co(ob, dg)


def world_mesh(ob):
    """三角化后的世界网格：(verts_world (N,3), tris (M,3) int64)。"""
    me = ob.data
    me.calc_loop_triangles()
    nt = len(me.loop_triangles)
    tri = np.empty(nt * 3, dtype=np.int64)
    if nt:
        me.loop_triangles.foreach_get("vertices", tri)
    return world_verts(ob), tri.reshape(nt, 3)


def bvh_from_world(verts, tris=None, polys=None):
    """世界坐标 BVH：给 tris 按三角面建（all_triangles），给 polys 按多边形建。"""
    from mathutils.bvhtree import BVHTree
    vl = [tuple(float(x) for x in v) for v in verts]
    if tris is not None:
        pl = [tuple(int(i) for i in t) for t in tris]
        return BVHTree.FromPolygons(vl, pl, all_triangles=True, epsilon=0.0)
    pl = [tuple(int(i) for i in f) for f in (polys or [])]
    return BVHTree.FromPolygons(vl, pl)


def bvh_world(ob):
    """网格 → 世界坐标三角面 BVH（只读三角化后的面，不把多边形直接交给 BVH）。"""
    verts, tris = world_mesh(ob)
    return bvh_from_world(verts, tris=tris), verts, tris


def island_of_faces(n_verts, faces):
    """每顶点所属壳 id（0..k-1，纯 Python，便于钉测试）。

    连通性口径与 mesh_topo.component_labels 完全一致：只吃边，不看面朝向。
    """
    from core.mesh_topo import component_labels
    edges = []
    for f in faces:
        k = len(f)
        for a in range(k):
            edges.append((f[a], f[(a + 1) % k]))
    roots = component_labels(n_verts, edges)
    remap, out = {}, []
    for r in roots:
        out.append(remap.setdefault(int(r), len(remap)))
    return out


def _edge_counts(faces):
    ec = {}
    for poly in faces:
        k = len(poly)
        for a in range(k):
            u, v = poly[a], poly[(a + 1) % k]
            key = (u, v) if u < v else (v, u)
            ec[key] = ec.get(key, 0) + 1
    return ec


def shell_closed(faces):
    """一组面（同一壳）是否水密：每条无向边恰好被两个面共用，且至少有一条边。"""
    ec = _edge_counts(faces)
    return bool(ec) and all(c == 2 for c in ec.values())


def mesh_topology(ob):
    """一次遍历拿全「世界顶点 + 壳划分 + 水密标记 + 三角面→壳」。

    返回 dict：
      verts (N,3) 世界 | polys [tuple] 原始多边形 | isl [int] 每顶点壳 id
      faces_by_shell {id: [tuple]} | closed {id: bool}
      tris (M,3) int64 | tri_shell (M,) int64
    """
    verts, tris = world_mesh(ob)
    polys = [tuple(p.vertices) for p in ob.data.polygons]
    isl = island_of_faces(len(verts), polys)
    faces_by_shell = {}
    for poly in polys:
        k = isl[poly[0]]
        faces_by_shell.setdefault(k, []).append(poly)
    closed = {k: shell_closed(fs) for k, fs in faces_by_shell.items()}
    tri_shell = np.fromiter((isl[int(t[0])] for t in tris), dtype=np.int64, count=len(tris))
    return {"verts": verts, "polys": polys, "isl": isl, "faces_by_shell": faces_by_shell,
            "closed": closed, "tris": tris, "tri_shell": tri_shell}


def axis_frame(h, t):
    """骨轴正交基：返回 (ax_unit, e1, e2, length)。e1/e2 张成垂直骨轴的平面。

    退化（head==tail）时返回 (None, None, None, 0.0)；确定性选参考向量，不随调用漂移。
    """
    h = np.asarray(h, dtype=float)
    t = np.asarray(t, dtype=float)
    ax = t - h
    ln = float(np.linalg.norm(ax))
    if ln < 1e-9:
        return None, None, None, ln
    ax = ax / ln
    up = np.array([0.0, 0.0, 1.0]) if abs(ax[2]) < 0.9 else np.array([0.0, 1.0, 0.0])
    e1 = np.cross(ax, up)
    n1 = float(np.linalg.norm(e1))
    e1 = e1 / n1 if n1 > 1e-12 else np.array([1.0, 0.0, 0.0])
    e2 = np.cross(ax, e1)
    return ax, e1, e2, ln