# -*- coding: utf-8 -*-
"""uv_semantic_seam.py — 语义切缝生成与局部 LSCM 重摊共享原语（纯 numpy；Blender 仅用于重摊）。

从莲·休闲裙的 v22/v23 轮实验脚本（`v22_semantic_unwrap/*`、`v23_semantic_other/seam_unwrap.py` 等）
抽出的领域无关部分，用来把「按部位语义的 UV」做成可复用流程：

  1) `build_local_mesh` / `edge_info` / `boundary_loops`：面集合 → 局部网格与边界环；
  2) `fit_axis_centerline` / `axis_theta_fn`：管状部位（腿、袖）的中心线与极角；
  3) `dijkstra_seam` / `tube_seam`：角度罚权 Dijkstra，沿指定极角从一端环切到另一端环
     （腿背面 θ=0、袖底 θ=-π/2 等「隐蔽侧切缝」）；
  4) `cylinder_strip_uv`：圆柱条带 UV（u = 极角×R(y)，v = 轴向坐标，缝在 theta0）；
  5) `split_faces_by_plane`：按轴/平面阈值分片（左右腿、上衣前后片）；
  6) `write_submesh_obj`：把子面集合写成独立 OBJ（可带重算 UV 角点）；
  7) `run_blender_lscm_unwrap`：把已标缝的局部网格交给 Blender ANGLE_BASED(LSCM) 重摊 + pack，
     产出 OBJ（供后续 `uv_seam_metrics` / `uv_injectivity` / `uv_legalize` 审计）。

不含策略：部位如何选、缝在哪个 θ、是否采用某候选，由调用方（资产实验脚本/策略层）决定；
本模块不做质量门禁、不改 3D 几何、不写正式资产。
口径与 `uv_semantic_core` 一致：V/VT/F/FT 0-based，F/FT 为逐面角列表。
"""
import os as _rc_os, sys as _rc_sys  # noqa: E402  run_capture 引导：确保 _rigcheck 在 sys.path
_rc_sys.path.insert(0, _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__)))))  # noqa: E402
from proc_io import run_capture  # noqa: E402
from core.blender_path import blender_argv  # noqa: E402
from core import uv_params as _uv_params  # noqa: E402

import collections
import heapq
import json
import math
import os
import subprocess
import sys
import tempfile

import numpy as np
from proc_io import write_json  # noqa: E402


# ------------------------------------------------------------------ 局部网格与边界
def wrap_angle(a):
    """把角度归一到 (-π, π]。"""
    r = (a + math.pi) % (2 * math.pi) - math.pi
    return math.pi if r == -math.pi else r


def build_local_mesh(V, F, face_ids):
    """取面集合的局部网格：返回 (verts, faces, vmap[global_v → local_v])。"""
    face_ids = list(face_ids)
    vids = sorted({int(v) for fi in face_ids for v in F[fi]})
    vmap = {v: i for i, v in enumerate(vids)}
    verts = np.asarray([V[v] for v in vids], float)
    faces = [[vmap[int(v)] for v in F[fi]] for fi in face_ids]
    return verts, faces, vmap


def edge_info(faces):
    """逐边计数：返回 (counts{edge:(a,b)→n}, edges[(a,b)] 首见序, boundary[(a,b)] 计数==1)。"""
    counts = collections.Counter()
    edges = []
    for f in faces:
        n = len(f)
        for k in range(n):
            a, b = int(f[k]), int(f[(k + 1) % n])
            key = (min(a, b), max(a, b))
            if key not in counts:
                edges.append(key)
            counts[key] += 1
    boundary = [e for e in edges if counts[e] == 1]
    return counts, edges, boundary


def boundary_loops(nv_or_verts, boundary):
    """边界边按顶点连通的环/链（返回顶点下标列表的列表）。顶点数只用于校验上界。"""
    nv = len(nv_or_verts)
    adj = collections.defaultdict(list)
    for a, b in boundary:
        a, b = int(a), int(b)
        if not (0 <= a < nv and 0 <= b < nv):
            raise ValueError("boundary edge out of range")
        adj[a].append(b)
        adj[b].append(a)
    seen = set()
    loops = []
    for v in adj:
        if v in seen:
            continue
        st = [v]
        seen.add(v)
        comp = []
        while st:
            u = st.pop()
            comp.append(u)
            for w in adj[u]:
                if w not in seen:
                    seen.add(w)
                    st.append(w)
        loops.append(comp)
    return loops


# ------------------------------------------------------------------ 管状部位轴与极角
def fit_axis_centerline(verts, axis=1, plane=(0, 2)):
    """沿 `axis` 线性拟合中心线：plane 两轴各为 c(t)=a*t+b（最小二乘）。返回 (coefs, radial)。"""
    P = np.asarray(verts, float)
    t = P[:, axis]
    A = np.c_[t, np.ones(len(t))]
    coefs = {}
    for p in plane:
        coefs[p] = tuple(float(x) for x in np.linalg.lstsq(A, P[:, p], rcond=None)[0])
    d0 = P[:, plane[0]] - (coefs[plane[0]][0] * t + coefs[plane[0]][1])
    d1 = P[:, plane[1]] - (coefs[plane[1]][0] * t + coefs[plane[1]][1])
    radial = np.hypot(d0, d1)
    return coefs, radial


def axis_theta_fn(verts, coefs, axis=1, plane=(0, 2)):
    """逐顶点极角 atan2(plane[1] 偏移, plane[0] 偏移)（弧度 (-π, π]）。"""
    P = np.asarray(verts, float)
    t = P[:, axis]
    a0, b0 = coefs[plane[0]]
    a1, b1 = coefs[plane[1]]
    dx = P[:, plane[0]] - (a0 * t + b0)
    dy = P[:, plane[1]] - (a1 * t + b1)
    return np.arctan2(dy, dx)


def _edge_angle_dev(theta, a, b, t0):
    """一条边两端极角相对 t0 的平均偏差（跨 ±π 安全）。"""
    ra = wrap_angle(float(theta[a]) - t0)
    rb = wrap_angle(float(theta[b]) - t0)
    if abs(ra - rb) > math.pi:   # 两端在接缝两侧
        if ra > 0:
            ra -= 2 * math.pi
        else:
            rb -= 2 * math.pi
    # 折叠后均值可能越过 -π（如 ra=2.0, rb=-2.5 → 均值 -3.39），须 wrap 回短弧；
    # 否则角度偏差可超过 π，把「近正对面」的边按比实际更大的角差罚权。
    return abs(wrap_angle(0.5 * (ra + rb)))


def dijkstra_seam(verts, edges, weight_fn, start, end):
    """在局部网格边上跑 Dijkstra（`edges` 为局部下标边表，`weight_fn(a,b)→w`）。
    返回 (seams[(min,max)] 首尾排序的顶点对列表, path[start…end])。"""
    V = np.asarray(verts, float)
    adj = collections.defaultdict(list)
    for a, b in edges:
        w = float(weight_fn(a, b))
        adj[a].append((b, w))
        adj[b].append((a, w))
    dist = {start: 0.0}
    prev = {}
    pq = [(0.0, start)]
    while pq:
        d, u = heapq.heappop(pq)
        if d != dist.get(u):
            continue
        if u == end:
            break
        for v, w in adj[u]:
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if end not in prev and start != end:
        raise ValueError("dijkstra_seam: start/end 不连通")
    path = [end]
    while path[-1] != start:
        path.append(prev[path[-1]])
    path = path[::-1]
    seams = [(min(a, b), max(a, b)) for a, b in zip(path[:-1], path[1:])]
    return seams, path


def _nearest_on_loop(loop, theta, t0):
    return int(min(loop, key=lambda v: abs(wrap_angle(float(theta[v]) - t0))))


def tube_seam(verts, faces, loop_start, loop_end, theta, t0, edges=None, angle_penalty=150.0):
    """管状部位沿极角 `t0` 从 `loop_start` 到 `loop_end` 切一条纵向缝。
    边权 = 边长 × (1 + angle_penalty·Δθ²)，Δθ=边中点极角相对 t0 的偏差。
    返回 (seams, path)。"""
    if edges is None:
        _, edges, _ = edge_info(faces)
    V = np.asarray(verts, float)
    s = _nearest_on_loop(loop_start, theta, t0)
    e = _nearest_on_loop(loop_end, theta, t0)

    def wf(a, b):
        ln = float(np.linalg.norm(V[a] - V[b]))
        dev = _edge_angle_dev(theta, a, b, t0)
        return ln * (1.0 + float(angle_penalty) * dev * dev)

    return dijkstra_seam(V, edges, wf, s, e)


# ------------------------------------------------------------------ 圆柱条带 UV
def _radius_fn(t, radial, mode="binned", nb=12):
    """半径 profile：'median' 常数 / 'binned' 等宽分箱中位插值 / 'poly2' 二次多项式。"""
    if mode == "median":
        rc = float(np.median(radial))
        return lambda x: rc
    if mode == "poly2":
        coef = np.polyfit(t, radial, 2)
        return lambda x: float(np.polyval(coef, x))
    if mode == "binned":
        tmin, tmax = float(t.min()), float(t.max())
        cen, rad = [], []
        for i in range(int(nb)):
            lo = tmin + (tmax - tmin) * i / nb
            hi = tmin + (tmax - tmin) * (i + 1) / nb
            m = (t >= lo) & (t <= hi)
            if int(m.sum()) > 3:
                cen.append(float(np.mean(t[m])))
                rad.append(float(np.median(radial[m])))
        if len(cen) < 2:
            rc = float(np.median(radial))
            return lambda x: rc
        return lambda x: float(np.interp(x, cen, rad))
    raise ValueError("unknown radius_mode: %r" % (mode,))


_CYLINDER_STRIP_UV_DEFAULTS = {
    "theta0": 0.0, "axis": 1, "plane": (0, 2),
    "radius_mode": "binned", "nb": 12, "scale": 1.0,
}
_CYLINDER_STRIP_UV_LEGACY_KEYS = (
    "theta0", "axis", "plane", "radius_mode", "nb", "scale",
)
normalize_cylinder_strip_uv_params = _uv_params.make_param_normalizer(
    _CYLINDER_STRIP_UV_DEFAULTS, "cylinder_strip_uv")


def cylinder_strip_uv(V, F, face_ids, *legacy, **options):
    """把一个管状面集合展成圆柱条带 UV（缝在极角 theta0）。
    返回 {global_face_id: [(u, v)]（与面角序一致）}；结果平移至 min=(0,0) 并乘 scale。"""
    cfg = _uv_params.bind_legacy_options(
        normalize_cylinder_strip_uv_params, _CYLINDER_STRIP_UV_LEGACY_KEYS,
        legacy, options, "cylinder_strip_uv")
    theta0, axis, plane = cfg["theta0"], cfg["axis"], cfg["plane"]
    radius_mode, nb, scale = cfg["radius_mode"], cfg["nb"], cfg["scale"]
    face_ids = list(face_ids)
    verts, faces, vmap = build_local_mesh(V, F, face_ids)
    coefs, radial = fit_axis_centerline(verts, axis=axis, plane=plane)
    theta = axis_theta_fn(verts, coefs, axis=axis, plane=plane)
    tcoord = verts[:, axis]
    rf = _radius_fn(tcoord, radial, mode=radius_mode, nb=nb)
    rel = np.mod(theta - theta0, 2 * math.pi)      # [0, 2π)：缝在 theta0，跨缝面自然出现 u 跳变
    vals = {}
    for k, f in enumerate(faces):
        ang = np.array([float(rel[v]) for v in f])
        pts = []
        for v, a in zip(f, ang):
            y = float(verts[v][axis])
            pts.append((float(a) * rf(y) * scale, y * scale))
        vals[face_ids[k]] = pts
    arr = np.array([p for pts in vals.values() for p in pts], float)
    mn = arr.min(0)
    return {fi: [(float(u - mn[0]), float(v - mn[1])) for u, v in pts] for fi, pts in vals.items()}


def split_faces_by_plane(V, F, face_ids, axis=1, threshold=0.0):
    """按面质心在 `axis` 轴上的值与 threshold 比较分片，返回 (below_or_eq, above)。"""
    P = np.asarray(V, float)
    lo, hi = [], []
    for fi in face_ids:
        c = float(P[list(F[fi]), axis].mean())
        (lo if c <= threshold else hi).append(fi)
    return lo, hi


# ------------------------------------------------------------------ 子网格写回（可带新 UV）
def write_submesh_obj(path, V, VT, F, FT, face_ids, new_uv=None):
    """把 `face_ids` 写成独立 OBJ。`new_uv` 给 {face_id: [(u,v)] 面角序} 时用新 UV，否则沿用 VT[FT]。
    顶点/UV 去重后写 `v`/`vt`/`f v/vt`（1-based），固定 6 位小数。"""
    P = np.asarray(V, float)
    VT = np.asarray(VT, float) if VT is not None and len(VT) else np.zeros((0, 2))
    face_ids = list(face_ids)
    usedv = sorted({int(v) for fi in face_ids for v in F[fi]})
    vmap = {v: i for i, v in enumerate(usedv)}
    vtlist, vtd = [], {}
    face_uvs = []
    for fi in face_ids:
        idxs = []
        for j in range(len(F[fi])):
            if new_uv is not None:
                u, v = new_uv[fi][j]
            else:
                t = int(FT[fi][j])
                if t < 0:
                    raise ValueError("face %d corner %d has no vt and new_uv is None" % (fi, j))
                u, v = VT[t]
            key = (round(float(u), 6), round(float(v), 6))
            if key not in vtd:
                vtd[key] = len(vtlist)
                vtlist.append(key)
            idxs.append(vtd[key])
        face_uvs.append(idxs)
    lines = ["o sub", "usemtl none"]
    lines += ["v %.6f %.6f %.6f" % tuple(P[v]) for v in usedv]
    lines += ["vt %.6f %.6f" % uv for uv in vtlist]
    for fi, idxs in zip(face_ids, face_uvs):
        vs = F[fi]
        lines.append("f " + " ".join("%d/%d" % (vmap[int(v)] + 1, t + 1) for v, t in zip(vs, idxs)))
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    return path


# ------------------------------------------------------------------ Blender LSCM 重摊
_BLENDER_LSCM_SCRIPT = r'''
import bpy, sys, json, os
argv = sys.argv[sys.argv.index('--') + 1:]
inp, out, method = os.path.abspath(argv[0]), os.path.abspath(argv[1]), argv[2]
margin = float(argv[3]) if len(argv) > 3 and argv[3] not in ('', 'None') else 0.002
do_pack = (argv[4] == '1') if len(argv) > 4 else True
pack_rot = (argv[5] == '1') if len(argv) > 5 else True
d = json.load(open(inp))
verts, faces = d['verts'], d['faces']
seams = {tuple(sorted(e)) for e in d['seams']}
bpy.ops.wm.read_factory_settings(use_empty=True)
me = bpy.data.meshes.new('m')
me.from_pydata([tuple(v) for v in verts], [], [tuple(f) for f in faces])
me.update()
ob = bpy.data.objects.new('o', me)
bpy.context.collection.objects.link(ob)
bpy.context.view_layer.objects.active = ob
ob.select_set(True)
nset = 0
for e in me.edges:
    a, b = e.vertices
    if (min(a, b), max(a, b)) in seams:
        e.use_seam = True
        nset += 1
print('verts', len(verts), 'faces', len(faces), 'seam_edges_set', nset, '/', len(seams), flush=True)
bpy.ops.object.mode_set(mode='EDIT')
bpy.ops.mesh.select_all(action='SELECT')
bpy.context.scene.tool_settings.use_uv_select_sync = True
bpy.ops.uv.unwrap(method=method, margin=margin)
if do_pack:
    try:
        bpy.ops.uv.pack_islands(rotate=pack_rot, shape_method='CONCAVE', margin_method='SCALED', margin=margin)
    except Exception as e:
        print('PACKERR', e, flush=True)
bpy.ops.object.mode_set(mode='OBJECT')
uvl = me.uv_layers.active.data
lines = ['o sub', 'usemtl none'] + ['v %.6f %.6f %.6f' % tuple(v.co) for v in me.vertices]
vt, face_lines = [], []
for poly in me.polygons:
    idx = []
    for li in poly.loop_indices:
        u, v = uvl[li].uv
        vt.append((u, v))
        idx.append(len(vt) - 1)
    face_lines.append((list(poly.vertices), idx))
lines += ['vt %.6f %.6f' % (u, v) for u, v in vt]
for vs, idx in face_lines:
    lines.append('f ' + ' '.join('%d/%d' % (v + 1, t + 1) for v, t in zip(vs, idx)))
open(out, 'w').write('\n'.join(lines) + '\n')
print('saved', out, flush=True)
'''


def _default_blender():
    try:
        from core import blender_path
        exe = blender_path.find()
    except Exception:
        exe = None
    return exe or os.environ.get("RIGCHECK_BLENDER") or None


_RUN_BLENDER_LSCM_UNWRAP_DEFAULTS = {
    "method": "ANGLE_BASED", "margin": 0.002, "blender": None,
    "pack": True, "pack_rotate": True, "timeout": 300,
}
_RUN_BLENDER_LSCM_UNWRAP_LEGACY_KEYS = (
    "method", "margin", "blender", "pack", "pack_rotate", "timeout",
)
normalize_run_blender_lscm_unwrap_params = _uv_params.make_param_normalizer(
    _RUN_BLENDER_LSCM_UNWRAP_DEFAULTS, "run_blender_lscm_unwrap")


def run_blender_lscm_unwrap(verts, faces, seams, out_obj, *legacy, **options):
    """用 Blender 对局部网格按 `seams`（局部顶点对）标缝并做 LSCM 重摊（可选 pack），导出到 `out_obj`。"""
    cfg = _uv_params.bind_legacy_options(
        normalize_run_blender_lscm_unwrap_params,
        _RUN_BLENDER_LSCM_UNWRAP_LEGACY_KEYS, legacy, options,
        "run_blender_lscm_unwrap")
    method, margin = cfg["method"], cfg["margin"]
    blender, pack = cfg["blender"], cfg["pack"]
    pack_rotate, timeout = cfg["pack_rotate"], cfg["timeout"]
    blender = blender or _default_blender()
    if not blender or not os.path.exists(blender):
        raise RuntimeError("run_blender_lscm_unwrap: 找不到 Blender（可传 blender=… 或设 RIGCHECK_BLENDER）")
    with tempfile.TemporaryDirectory(prefix="uvsem_seam_") as td:
        inp = os.path.join(td, "in.json")
        scr = os.path.join(td, "lscm.py")
        write_json(inp, {"verts": [[float(x) for x in p] for p in verts],
                       "faces": [[int(x) for x in f] for f in faces],
                       "seams": [[int(a), int(b)] for a, b in seams]})
        with open(scr, "w", encoding="utf-8") as fh:
            fh.write(_BLENDER_LSCM_SCRIPT)
        cmd = blender_argv(blender, scr, inp, out_obj, method, str(margin), "1" if pack else "0", "1" if pack_rotate else "0", factory_startup=True, exit_code="1", python_flag='--python')
        r = run_capture(cmd, timeout=timeout)
        if r.returncode != 0 or not os.path.exists(out_obj) or os.path.getsize(out_obj) == 0:
            tail = [ln for ln in (r.stdout + "\n" + r.stderr).splitlines() if ln.strip()][-4:]
            raise RuntimeError("Blender LSCM 重摊失败：%s" % " | ".join(tail))
    return out_obj