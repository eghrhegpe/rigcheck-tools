"""skirt_pen_core.py — 裙穿透求解族的共用几何核（唯一实现）

口径：裙顶点陷进腿面多深，用「腿闭合体 + 三轴射线奇偶投票 + 最近点距离」量，
单位 mm。调用方负责提供：候选顶点表 `CAND`、腿骨名 `NAMES`、当前姿态的网格快照。

本模块**只在函数里碰 bpy**，模块级零场景状态——所以能被求解器、验收件、校准台
同时 import 而不互相污染（旧实现把 `snap`/`depths` 和场景 bootstrap 写在同一个
脚本里，import 它就会重建一遍 CAND）。

被 `skirt_pen_fix.py` / `skirt_pen_fix2.py` / `skirt_pen_fix_lib.py` 共用；
`skirt_pen_fix_lib.py` 保留场景 bootstrap 与 `L.*` 旧 API，本模块供新件直连。
"""
import math

import bpy
import bmesh
import numpy as np
from mathutils import Quaternion, Vector
from mathutils.bvhtree import BVHTree

WELD_DEFAULT = 5e-5


def closed_tree(vi, fi, h, d, weld=WELD_DEFAULT):
    """腿面 → 以髋平面切开的闭合体 BVH。

    `vi` 顶点、`fi` 面、`(h, d)` 髋平面一点一法线；切掉 `(x-h)·d < 0` 的一侧再补洞，
    这样体内射线计数不会被开放的网格边界骗到。
    """
    me = bpy.data.meshes.new("tmp")
    me.from_pydata([tuple(x) for x in vi], [], [list(map(int, t)) for t in fi])
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
    hv, dv = Vector(tuple(h)), Vector(tuple(d))
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if (v.co - hv).dot(dv) < 0], context="VERTS")
    bmesh.ops.holes_fill(bm, edges=bm.edges, sides=0)
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    VV = [v.co.copy() for v in bm.verts]
    FF = [[v.index for v in f.verts] for f in bm.faces]
    bm.free()
    bpy.data.meshes.remove(me)
    return BVHTree.FromPolygons(VV, FF, all_triangles=False)


def depth(trees, p):
    """点在腿闭合体内的穿深（米）。三轴奇偶投票：至少两轴判「在体内」才量最近距离。"""
    votes = 0
    for dv in ((1.0, 0.0, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)):
        d = Vector(dv)
        o, n, cur = Vector(p), 0, 0.0
        for _ in range(48):
            best = None
            for t in trees:
                hh = t.ray_cast(o + d * cur, d, 60.0 - cur)
                if hh[0] is not None and (best is None or hh[3] < best[3]):
                    best = hh
            if best is None:
                break
            n += 1
            cur += best[3] + 1e-5
        votes += (n % 2)
    if votes < 1.5:
        return 0.0
    dep = None
    for t in trees:
        hh = t.find_nearest(Vector(p))
        if hh[3] is not None:
            dep = hh[3] if dep is None else min(dep, hh[3])
    return dep or 0.0


def leg_segments(arm, names):
    """腿骨（世界系 head/tail 对），缺骨跳过。"""
    segs = []
    for nm in names:
        pb = arm.pose.bones.get(nm)
        if pb:
            segs.append((np.array((arm.matrix_world @ pb.head)[:]), np.array((arm.matrix_world @ pb.tail)[:])))
    return segs


def radial_dir(p, segs):
    """点到最近腿骨段的径向单位向量（朝外）；无骨时给 -Z。"""
    best, bd = None, 1e9
    for h, t in segs:
        u = t - h
        L = np.linalg.norm(u)
        if L < 1e-9:
            continue
        u = u / L
        s = float(np.clip((p - h) @ u, 0, L))
        q = h + u * s
        d = p - q
        nd = np.linalg.norm(d)
        if nd < bd:
            bd, best = nd, (d / max(nd, 1e-9))
    return best if best is not None else np.array([0.0, 0.0, -1.0])


def hip_plane(segs):
    """髋平面：取第一段腿骨（L_Thigh）的 head 与朝向。"""
    h = segs[0][0]
    d = (segs[0][1] - segs[0][0])
    d = d / max(np.linalg.norm(d), 1e-9)
    return h, d


def snap(objs):
    """当前求值网格 → 每个对象的顶点世界坐标 (N,3)。"""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    out = []
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        out.append(np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64))
        ev.to_mesh_clear()
    return out


def legs_snapshot(objs):
    """当前求值网格 → 每个腿对象的 (顶点世界坐标, 三角/多边形索引)。"""
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    out = []
    for ob in objs:
        ev = ob.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        V = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
        F = np.array([[v for v in p.vertices] for p in me.polygons], dtype=np.int64)
        ev.to_mesh_clear()
        out.append((V, F))
    return out


def depths(cand, skirt, legs, arm, names, weld=WELD_DEFAULT):
    """候选顶点逐点穿深（mm）。`cand` = [(obj, [顶点索引])]，顺序与 `skirt` 对齐。"""
    segs = leg_segments(arm, names)
    hp = hip_plane(segs)
    trees = [closed_tree(V, F, hp[0], hp[1], weld) for V, F in legs]
    out = []
    for k, (ob, cand_idx) in enumerate(cand):
        V = skirt[k]
        d = np.zeros(len(V))
        for i in cand_idx:
            d[i] = depth(trees, Vector(V[i])) * 1000.0
        out.append(d)
    return out


def report(tag, ds, thresh):
    """打印并返回 (最大穿深 mm, 超阈点数)。"""
    mx = max((d.max() if len(d) else 0) for d in ds)
    n = sum(int((d > thresh).sum()) for d in ds)
    print("%s max=%.2fmm n=%d" % (tag, mx, n))
    return mx, n


def set_thigh(arm, name, axis, keys, f):
    """按关键帧表线性插出大腿摆角，绕 `axis`（骨局部四元数轴）设到 `name` 骨上。"""
    ang = keys[-1][1]
    for (f0, a0), (f1, a1) in zip(keys, keys[1:]):
        if f0 <= f <= f1:
            ang = a0 + (a1 - a0) * (f - f0) / float(f1 - f0)
            break
    arm.pose.bones[name].rotation_quaternion = Quaternion(axis, math.radians(ang))


def bone_vertex_table(objs, chain_names):
    """每个裙对象 → [(主导裙骨名, 权重, 世界 z)]，按顶点序。

    只认 `chain_names` 里的骨、取最大权重；没有这类权重的顶点主导骨为 None。
    """
    chain = set(chain_names)
    grp = {}
    for ob in objs:
        gi = {g.index: g.name for g in ob.vertex_groups}
        mw = ob.matrix_world
        tbl = []
        for v in ob.data.vertices:
            best, bw = None, 0.0
            for g in v.groups:
                nm = gi[g.group]
                if nm in chain and g.weight > bw:
                    best, bw = nm, g.weight
            p = mw @ v.co
            tbl.append((best, bw, p.z))
        grp[ob.name] = tbl
    return grp


def candidate_table(objs, grp, zmax=0.56, wmin=0.05):
    """从 `bone_vertex_table` 结果筛出「有主导裙骨 + z<zmax + w>wmin」的顶点。"""
    return [(ob, [i for i, (b, w, z) in enumerate(grp[ob.name]) if b and z < zmax and w > wmin])
            for ob in objs]
