# -*- coding: utf-8 -*-
"""pose_sweep.py — 摇摆扫描：把一条手臂绕肩「上下 × 前后」扫一遍，找最坏的那一格。

    blender -b 02_reheat.blend -P _rigcheck/pose_sweep.py -- \
        [--bone DEF-upper_arm.L] [--x -60,60,30] [--z -60,60,30] \
        [--refine 24 --refine-top 3] [--refine-mode legacy|risk|uniform] \
        [--out sweep.json] [--shots 3 --shotdir shots/]

为什么要有（2026-12-06 夜）：
  `bind_audit` 的姿态表是**六条定值**（`upper_arm_fk.R` 40° 一类），一次只动一根骨、一个方向。
  袖筒/振袖这类壳的坏点不在「某个 40°」，而在**扫过去的某一段**：袖子被从下往上顶、被向后拽时
  才是拉伸峰值。定值表天生看不见这些格子（同一件资产上，定值表给 2.41×，扫描给 3.6×）。

做法：
  1. 对每条臂骨（默认 `DEF-upper_arm.<side>`），在局部欧拉 X（上下）与 Z（前后）上取网格，
     每格只动这一根骨，其余 `matrix_basis` 清零。
  2. 每格测**所有边**的摆后/摆前长度比，按件分到 skin / hair / cloth 三档取最大。
  3. 输出最坏的若干格；`--shots N` 把最坏的 N 格渲出来（同一机位，便于对照）。
  4. `--refine N` 可选加密，最多补 N 个点；不传时与网格扫描完全一致。
     `--refine-mode legacy|risk|uniform` 分别对应第一代按类 p99.9 种子加密、
     第二代姿态聚合+分类配额+梯度/探索混合风险搜索、同预算 Halton 均匀补点。
     规划纯逻辑在 `core/sweep.py`，本文件只负责姿态测量。

口径边界：
  - 只动一根骨，不含 IK 目标、不含肘/腕的联动；它是**压力扫描**，不是动作可用性验证。
  - 角度是**局部欧拉**，同一度数在左右臂上的方向可能相反；看结论请按 `bone` 分别读。
  - 判据沿用 `RIG_PARAMS`：只报数、给判词，不改闸门阈值。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根（core 上一级）

import riglib
from core.pose_prims import (  # noqa: F401  re-export：姿态原语唯一实现在 core.pose_prims
    BASE, _co, _flush, _clear, _pose2, _pose2_xyz, _edges, tpose_base, set_tpose,
    klass,
)
from core import partclass as _pc, sweep as _cs, cli as _cli   # 分类/判词/区间（批23）
from core import metrics as mm                                   # 边长/尖刺/p999 内核（批23 搬进 core.metrics）
from core.part_features import enable_role_classification as _pf_enable_role_classification  # noqa: E402
from core import pose as _cp                                    # 底姿铺开/叠角（批22）
from core import pose_state as _pose_state                      # 统一旋转模式保护（退出路径恢复）


import functools
import math

try:                       # mathutils 只在 bpy 里；纯函数测试要在系统 python 下能 import
    import mathutils
except ModuleNotFoundError:    # pragma: no cover
    mathutils = None
import os
import sys
import time

import numpy as np

try:
    import bpy
except ModuleNotFoundError:            # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))

from rigcheck_util import parse_kv_argv, write_json  # noqa: E402
from core import pose_util  # noqa: E402  （摆骨前静音约束：rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨）
from core import rig_profile as rp                          # noqa: E402
from core import bind_scope as _bs                            # noqa: E402

# 2026-12-11 修复：批23 把 mm/MIN_EDGE 搬进 core.metrics、SWEEP_REV 在重构里丢了，
# 但下方 8 处仍在读旧名 → 跑到就是 NameError（toollint/unbound-name 只报数不修）。
MIN_EDGE = mm.MIN_EDGE          # 只认原始边长 ≥ 2 mm 的边（退化边会把比值放大成噪声）
SWEEP_REV = 1                   # 写进产物 tool_rev，历史值（aac010c）

# 前缀分类必须认「历史件命名」，否则 skin/hair 会静默落进 cloth 桶、按更宽阈值放过：
# 小春 `body`（z0–0.69 含腿脚）原来被当 cloth，G7 的 hair 穿透判据也因「无 hair 类件」整段 SKIP。
# 判据见 ADR §十七。
SKIN = _pc.SKIN          # 唯一实现：core/partclass.py（批23 收口，别再本地写表）
HAIR = _pc.HAIR
CONTROL = _pc.CONTROL


def parse_range(s, default):
    """`"lo,hi,step"` → 等距列表；坏值静默退回 default（唯一实现：core.cli.parse_range）。"""
    return _cli.parse_range(s, default)


def select_arm_meshes(objs=None):
    """选主骨架与其绑定网格：多骨架文件（Metarig + Rig）不再盲取第一条 ARMATURE。

    优先 core.bind_scope.pick_targets（按 Armature modifier 实际绑定顶点数，忽略 WGT- 等辅助体）；
    没有任何绑定关系时退回旧口径（第一条 ARMATURE + 全部 MESH），保持单骨架历史资产行为。
    """
    objs = list(objs if objs is not None else bpy.data.objects)
    arm, meshes = _bs.pick_targets(objs)
    if arm is not None and meshes:
        return arm, meshes
    arm = next(x for x in objs if x.type == "ARMATURE")
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    return arm, meshes


def enable_role_classification(meshes, arm, *, tag="SWEEP"):
    """按几何 role 重分类（开关 `--roles`）：共享实现见 core.part_features。"""
    return _pf_enable_role_classification(meshes, arm, tag=tag)


def worst_rows(rows, key="ratio", k=5, klass_filter=None):
    """按读数取最坏 k 行（唯一实现：core.sweep.worst_rows，批23）。"""
    return _cs.worst_rows(rows, key=key, k=k, klass_filter=klass_filter)


def spike_max(rows, klass):
    """该类**全部行**的最高尖刺占比（唯一实现：core.sweep.spike_max，批23）。"""
    return _cs.spike_max(rows, klass)


def verdict(rows, limits, spike_limits=None):
    """三档取最坏 → (worst, 判词)（唯一实现：core.sweep.verdict，批23）。"""
    return _cs.verdict(rows, limits, spike_limits)


# ---------------- bpy 侧 ----------------
def _preserve_pose(fn):
    """扫描/取证退出（含异常）时恢复进入前的完整姿态（matrix_basis/mode/约束/IK_FK）并刷新依赖图。"""
    @functools.wraps(fn)
    def wrapper(arm, *args, **kwargs):
        with _pose_state.preserve_pose_transform(arm, flush=_flush):
            return fn(arm, *args, **kwargs)
    return wrapper



@_preserve_pose
def _tpose_jump(arm, meshes):
    """rest（交叉手）→ T 这一大步的边长比，按档取最大；只用来判断「能不能摆开」。"""
    _clear(arm)
    rest = {o.name: _co(o) for o in meshes}
    _pose_base_only(arm)
    cur = {o.name: _co(o) for o in meshes}
    best = {"skin": 0.0, "hair": 0.0, "cloth": 0.0}
    for o in meshes:
        e = np.array([x.vertices[:] for x in o.data.edges]) if len(o.data.edges) else None
        if e is None or not len(e):
            continue
        b = np.linalg.norm(rest[o.name][e[:, 0]] - rest[o.name][e[:, 1]], axis=1)
        k = b >= MIN_EDGE
        if not k.any():
            continue
        e2 = e[k]
        L = np.linalg.norm(cur[o.name][e2[:, 0]] - cur[o.name][e2[:, 1]], axis=1)
        r = float(mm.quantile(L / b[k], 0.999))
        c = klass(o.name)
        best[c] = max(best[c], r)
    _clear(arm)
    return best


def _pose_base_only(arm):
    """只铺底姿、不静音（唯一实现：core.pose.apply_base，批22）。"""
    _clear(arm)
    _cp.apply_base(arm, BASE)
    _flush()


def _refine_points(rows, xs, zs, n, top_k, mode, limits, spike_limits, ablate=None):
    mode = str(mode or "v1").lower()
    if mode in ("v1", "legacy", "adaptive"):
        return _cs.refine_plan(rows, xs, zs, top_k=top_k, max_points=n)
    if mode in ("risk", "v2"):
        ab = {str(x).strip().lower() for x in (ablate or []) if str(x).strip()}
        return _cs.refine_plan_risk(
            rows, xs, zs, top_k=top_k, max_points=n, limits=limits,
            spike_limits=spike_limits, fair_budget=("fair" not in ab),
            use_spike=("spike" not in ab), use_gradient=("gradient" not in ab),
            use_explore=("explore" not in ab))
    if mode == "uniform":
        return _cs.uniform_refine_plan(rows, xs, zs, max_points=n)
    if mode == "sobol":
        return _cs.sobol_refine_plan(rows, xs, zs, max_points=n)
    if mode == "direct":
        return _cs.direct_next_points(rows, xs, zs, count=n, limits=limits,
                                      spike_limits=spike_limits)
    raise ValueError("unknown refine_mode: %s" % mode)

def _refine_measure_loop(arm, rows, measure, bones, xs, zs, refine, refine_top,
                         refine_mode, limits, spike_limits, ablate, prof):
    """执行补点测量（含 DIRECT 顺序迭代），返回 (refined_n, poses_added)。"""
    if int(refine or 0) <= 0:
        return 0, 0
    poses_added = 0
    refined_n = 0
    mode_l = str(refine_mode or "v1").lower()
    if mode_l == "direct":
        used = set()
        for _ in range(int(refine)):
            tplan = time.perf_counter()
            nxt = _refine_points(rows, xs, zs, 1, refine_top, refine_mode,
                                 limits, spike_limits, ablate)
            prof["plan_s"] += time.perf_counter() - tplan
            if not nxt:
                break
            bone, ax, az = nxt[0]
            key = (bone, round(float(ax), 6), round(float(az), 6))
            if key in used or bone not in arm.pose.bones:
                break
            used.add(key)
            rows.extend(measure(bone, ax, az))
            poses_added += 1
            refined_n += 1
        return refined_n, poses_added
    tplan = time.perf_counter()
    plan = _refine_points(rows, xs, zs, int(refine), refine_top, refine_mode,
                          limits, spike_limits, ablate)
    prof["plan_s"] += time.perf_counter() - tplan
    for bone, ax, az in plan:
        if bone not in arm.pose.bones:
            continue
        rows.extend(measure(bone, ax, az))
        poses_added += 1
    return len(plan), poses_added


@_preserve_pose
def sweep(arm, meshes, bones, xs, zs, shotdir=None, shots=0, refine=0, refine_top=3,
          refine_mode="v1", limits=None, spike_limits=None, stats=None, ablate=None):
    t0 = time.perf_counter()
    _clear(arm)
    if BASE:
        _cp.apply_base(arm, BASE)
        _flush()
    rest = {o.name: _co(o) for o in meshes}   # 有 BASE 时这就是「T 姿态」的几何
    edges = _edges(meshes)
    # 只统计**原始边长 ≥ MIN_EDGE** 的边：0.1 mm 的退化边涨到 3 mm 就是 30×，
    # 那是网格噪声不是形变（第一轮扫出 leg 28× 就是这么来的）
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    keep = {n: mm.keep_mask(b) for n, b in base.items()}
    # 把所有件的有效边拼成一套全局边集（顶点按 edges 顺序偏移）：每个姿态只需一次
    # gather+norm，而不是 103 件逐件调用（原来每格 103 次 numpy 小调用）。
    part_items = []
    off = 0
    for n, e in edges.items():
        k = keep[n]
        if not k.any():
            continue
        e2 = e[k]
        b0 = base[n][k]
        part_items.append((n, e2, b0, off, off + len(e2)))
        off += len(e2)
    edge_order = list(edges)
    vert_off = {}
    vo = 0
    for n in edge_order:
        vert_off[n] = vo
        vo += len(rest[n])
    if part_items:
        E0 = np.concatenate([e2[:, 0] + vert_off[n] for n, e2, _b0, _lo, _hi in part_items])
        E1 = np.concatenate([e2[:, 1] + vert_off[n] for n, e2, _b0, _lo, _hi in part_items])
        base_all = np.concatenate([b0 for _n, _e2, b0, _lo, _hi in part_items])
        mid_all = np.concatenate([0.5 * (rest[n][e2[:, 0]] + rest[n][e2[:, 1]])
                                  for n, e2, _b0, _lo, _hi in part_items])
    else:
        E0 = E1 = np.zeros(0, dtype=np.int64)
        base_all = np.zeros(0)
        mid_all = np.zeros((0, 3))
    prof = {"setup_s": time.perf_counter() - t0, "pose_s": 0.0, "extract_s": 0.0,
            "measure_s": 0.0, "plan_s": 0.0}

    def _measure(bone, ax, az):
        tp = time.perf_counter()
        if not _pose2(arm, bone, ax, az):
            prof["pose_s"] += time.perf_counter() - tp
            return []
        te = time.perf_counter()
        prof["pose_s"] += te - tp
        cur = {o.name: _co(o) for o in meshes}
        tm = time.perf_counter()
        prof["extract_s"] += tm - te
        if not part_items:
            return []
        cat = np.concatenate([cur[n] for n in edge_order])
        L_all = np.linalg.norm(cat[E0] - cat[E1], axis=1)
        out = []
        for n, e2, b0, lo, hi in part_items:
            L = L_all[lo:hi]
            r = L / b0
            # 尖刺口径交给内核（ADR §十六/§二十.9）：比>2.5 且 伸长>10mm
            sp = int(((r > mm.SPIKE_RATIO) & (L - b0 > mm.SPIKE_ABS_MM * 1e-3)).sum())
            i = int(r.argmax())
            mid = mid_all[lo + i]
            we = e2[i]
            out.append({"bone": bone, "x": ax, "z": az, "part": n,
                        "worst_edge": [int(we[0]), int(we[1])],
                        "class": klass(n), "ratio": round(float(r.max()), 3),
                        "p999": round(float(mm.quantile(r, mm.P999_Q)), 3),
                        "els": round(float(np.abs(r - 1.0).mean()), 4),
                        "abs_p999_mm": round(float(mm.quantile((L - b0) * 1000.0, mm.P999_Q)), 2),
                        "abs_max_mm": round(float((L - b0).max() * 1000.0), 2),
                        "spikes": sp,
                        "n": int(len(r)),
                        "spike_rate": round(float(sp) / max(len(r), 1), 5),
                        "at": [round(float(v), 3) for v in mid]})
        prof["measure_s"] += time.perf_counter() - tm
        return out

    rows = []
    poses_n = 0
    for bone in bones:
        if bone not in arm.pose.bones:
            print("SWEEP 缺骨 %s" % bone)
            continue
        for ax in xs:
            for az in zs:
                if ax == 0 and az == 0:
                    continue
                rows.extend(_measure(bone, ax, az))
                poses_n += 1
    refined_n, added = _refine_measure_loop(
        arm, rows, _measure, bones, xs, zs, refine, refine_top, refine_mode,
        limits, spike_limits, ablate, prof)
    poses_n += added
    if stats is not None:
        prof["total_s"] = round(time.perf_counter() - t0, 3)
        for k, v in prof.items():
            stats[k] = round(v, 4) if isinstance(v, float) else v
        stats["refined_points"] = refined_n
        stats["poses_scanned"] = poses_n
        stats["eval_count"] = poses_n
        stats["unique_poses"] = len({(r["bone"], round(float(r["x"]), 6), round(float(r["z"]), 6))
                                     for r in rows})
        stats["duplicate_eval_count"] = max(0, poses_n - stats["unique_poses"])
        stats["elapsed_s"] = round(time.perf_counter() - t0, 3)
    return rows


@_preserve_pose
def sweep_union(arm, meshes, bones, xs, zs, klass_filter=None, klass_override=None,
                refine=0, refine_top=3, refine_mode="v1", limits=None, spike_limits=None,
                stats=None, ablate=None):
    """并集口径扫：同一格内把同类件的边**合成一套读数**，不分件取百分位。

    与 `sweep` 的唯一差别是账本：`sweep` 逐件出 p99.9 再按件取最坏（闸门旧口径），
    这里把所有件（按 skin/hair/cloth 类分组）的边拼起来算一个 p99.9/max/尖刺。
    拆件、改拓扑前后只有这一口径可比（ADR §二十.24：matsuri 3.256 vs 3.45 全是分组差）。

    返回行形如 {"part": "*union*", "class": c, "part_worst": 件名, ...}；
    `part_worst` 是全局最坏边所在件，留给判红自动切面/矩阵定位用。
    """
    t0 = time.perf_counter()
    _clear(arm)
    if BASE:
        _cp.apply_base(arm, BASE)
        _flush()
    rest = {o.name: _co(o) for o in meshes}
    edges = _edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    keep = {n: mm.keep_mask(b) for n, b in base.items()}
    prof = {"setup_s": time.perf_counter() - t0, "pose_s": 0.0, "extract_s": 0.0,
            "measure_s": 0.0, "plan_s": 0.0}

    def _measure_union(bone, ax, az):
        tp = time.perf_counter()
        if not _pose2(arm, bone, ax, az):
            prof["pose_s"] += time.perf_counter() - tp
            return []
        te = time.perf_counter()
        prof["pose_s"] += te - tp
        cur = {o.name: _co(o) for o in meshes}
        tm = time.perf_counter()
        prof["extract_s"] += tm - te
        # klass_override：把全部件塞进同一个桶（`--union all`）。件名/分件边界变了、
        # 但边集没变时，只有这一档能读出同一个数（ADR §二十.24 的 matsuri 2.92 基线）。
        groups = {}          # class -> [(part, l0, l1, r)]
        for n, e in edges.items():
            k = keep[n]
            if not k.any():
                continue
            e2 = e[k]
            b0 = base[n][k]
            L = np.linalg.norm(cur[n][e2[:, 0]] - cur[n][e2[:, 1]], axis=1)
            groups.setdefault(klass_override or klass(n), []).append((n, b0, L, L / b0))
        out = []
        for c, parts in groups.items():
            if klass_filter and c != klass_filter:
                continue
            u = mm.union_metrics([(b0, L) for _n, b0, L, _r in parts])
            flat = np.concatenate([p[3] for p in parts])
            i = int(flat.argmax())
            pw, m = parts[0][0], 0
            for nm, b0, L, rr in parts:
                if i < m + len(rr):
                    pw = nm
                    break
                m += len(rr)
            j = i - m
            we = edges[pw][keep[pw]][j]
            mid = 0.5 * (rest[pw][we[0]] + rest[pw][we[1]])
            out.append({"part": "*union*", "class": c, "part_worst": pw,
                        "worst_edge": [int(we[0]), int(we[1])],
                        "bone": bone, "x": ax, "z": az,
                        "ratio": round(float(flat.max()), 3),
                        "p999": round(u["p999"], 3),
                        "els": round(u.get("els", 0.0), 4),
                        "abs_p999_mm": round(u.get("abs_p999_mm", 0.0), 2),
                        "abs_max_mm": round(u.get("abs_max_mm", 0.0), 2),
                        "spikes": u["spikes"],
                        "n": int(u.get("n", 0)),
                        "spike_rate": round(u["spike_rate"], 5),
                        "at": [round(float(v), 3) for v in mid]})
        prof["measure_s"] += time.perf_counter() - tm
        return out

    rows = []
    poses_n = 0
    for bone in bones:
        if bone not in arm.pose.bones:
            print("SWEEP 缺骨 %s" % bone)
            continue
        for ax in xs:
            for az in zs:
                if ax == 0 and az == 0:
                    continue
                rows.extend(_measure_union(bone, ax, az))
                poses_n += 1
    refined_n, added = _refine_measure_loop(
        arm, rows, _measure_union, bones, xs, zs, refine, refine_top, refine_mode,
        limits, spike_limits, ablate, prof)
    poses_n += added
    if stats is not None:
        prof["total_s"] = round(time.perf_counter() - t0, 3)
        for k, v in prof.items():
            stats[k] = round(v, 4) if isinstance(v, float) else v
        stats["refined_points"] = refined_n
        stats["poses_scanned"] = poses_n
        stats["eval_count"] = poses_n
        stats["unique_poses"] = len({(r["bone"], round(float(r["x"]), 6), round(float(r["z"]), 6))
                                     for r in rows})
        stats["duplicate_eval_count"] = max(0, poses_n - stats["unique_poses"])
        stats["elapsed_s"] = round(time.perf_counter() - t0, 3)
    return rows


def _tear_marks_impl(arm, meshes, bone, ax, az, limit=2.75, cap=4000):
    """返回「摆到这一格时边长比 > limit」的边中点（世界坐标），不负责清姿态。"""
    if not _pose2(arm, bone, ax, az):
        return np.zeros((0, 3))
    pts = []
    for o in meshes:
        me = o.data
        if not len(me.edges):
            continue
        e = np.array([x.vertices[:] for x in me.edges])
        n = len(me.vertices)
        a = np.empty(n * 3, dtype=np.float32)
        me.vertices.foreach_get("co", a)
        mw = np.array(o.matrix_world, dtype=np.float32)
        rest = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
        base = np.linalg.norm(rest[e[:, 0]] - rest[e[:, 1]], axis=1)
        k = base >= 0.002
        if not k.any():
            continue
        e2 = e[k]
        cur = _co(o)
        r = np.linalg.norm(cur[e2[:, 0]] - cur[e2[:, 1]], axis=1) / base[k]
        bad = e2[r > limit]
        if len(bad):
            pts.append(0.5 * (rest[bad[:, 0]] + rest[bad[:, 1]]))
    if not pts:
        return np.zeros((0, 3))
    P = np.vstack(pts)[:cap]
    return P


@_preserve_pose
def tear_marks(arm, meshes, bone, ax, az, limit=2.75, cap=4000):
    """返回「摆到这一格时边长比 > limit」的边中点；退出时清姿态并恢复旋转模式。"""
    return _tear_marks_impl(arm, meshes, bone, ax, az, limit=limit, cap=cap)


def render_tear(arm, meshes, bone, ax, az, path, views="front", limit=2.75):
    """把超线边打成红点，灰模 X-Ray 出图（顶点色在 Workbench 上不可靠，改画几何）。"""
    with _pose_state.preserve_pose_transform(arm, flush=_flush):
        return _render_tear_now(arm, meshes, bone, ax, az, path, views, limit)


def _render_tear_now(arm, meshes, bone, ax, az, path, views="front", limit=2.75):
    import math as _m

    from mathutils import Vector
    from core import render_common as rc

    P = _tear_marks_impl(arm, meshes, bone, ax, az, limit=limit)
    if not len(P):
        print("TEAR 无超线边")
        return []
    s = 0.0018
    verts, faces = [], []
    for c in P:
        o = len(verts)
        for dx in (-s, s):
            for dy in (-s, s):
                for dz in (-s, s):
                    verts.append((float(c[0]) + dx, float(c[1]) + dy, float(c[2]) + dz))
        q = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
        faces.extend([tuple(o + i for i in f) for f in q])
    me = bpy.data.meshes.new("tear")
    me.from_pydata(verts, [], faces)
    me.update()
    ob = bpy.data.objects.new("tear", me)
    bpy.context.scene.collection.objects.link(ob)
    ob.color = (1.0, 0.15, 0.1, 1.0)
    scene = bpy.context.scene
    rc.setup_gray_workbench(scene, 700, 900)
    sh = scene.display.shading
    sh.color_type = "OBJECT"
    sh.show_xray = True
    sh.xray_alpha = 0.28
    for o in meshes:
        o.color = (0.82, 0.82, 0.84, 1)
    cam, cd = rc.create_ortho_cam(scene, "tear")
    cd.ortho_scale = 0.55
    out = []
    for tag in [v for v in views.split(",") if v]:
        if tag == "front":
            cam.location = (0.0, 3.0, 0.72)
            cam.rotation_euler = (_m.pi / 2, 0, _m.pi)
        else:
            cam.location = (3.0, 0.10, 0.72)
            cam.rotation_euler = (_m.pi / 2, 0, _m.pi / 2)
        scene.render.filepath = path.replace(".png", "_%s.png" % tag)
        bpy.ops.render.render(write_still=True)
        out.append(scene.render.filepath)
    print("TEAR %d 条超线边 → %s" % (len(P), path))
    return out


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    bones = [b for b in str(o.get("bone", "DEF-upper_arm.L,DEF-upper_arm.R")).split(",") if b]
    xs = parse_range(o.get("x", "-60,60,30"), (-60, 60, 30))
    zs = parse_range(o.get("z", "-60,60,30"), (-60, 60, 30))
    arm, meshes = select_arm_meshes(bpy.data.objects)
    pose_snap = _pose_state.capture_pose_transform(arm)
    try:
        role_diff = []
        if o.get("roles"):
            role_diff = enable_role_classification(meshes, arm)
        tpose = str(o.get("tpose", "0")) not in ("0", "false", "no")
        if tpose:
            # 输入 blend 是「已摆姿势」版（见 tpose_base 的更正说明）：摆骨架到 T，再在 T 之上扫。
            # 扫描基线也随之改成 T 姿态几何——否则「rest 交叉手 → T」这一大步会被算进每一格。
            got = set_tpose(arm, bones, down_deg=float(o.get("tpose-down", 0)))
            print("TPOSE 摆开 %d 骨：%s" % (len(got), ", ".join(sorted(got))))
            conv = _tpose_jump(arm, meshes)
            for c in ("skin", "hair", "cloth"):
                print("TPOSEJUMP %-5s 最坏 %.2fx（rest→T，只作参考，不计入判词）" % (c, conv[c]))
        refine = int(o.get("refine", 0) or 0)
        refine_top = int(o.get("refine-top", 3) or 3)
        refine_mode = str(o.get("refine-mode", "legacy")).lower()
        ablate = [x for x in str(o.get("ablate", "")).split(",") if x.strip()]
        stats = {}
        limits = {"skin": float(o.get("limit-skin", rp.ACCEPT_STRETCH_SKIN)),
                  "hair": float(o.get("limit-hair", rp.ACCEPT_STRETCH_HAIR)),
                  "cloth": float(o.get("limit-cloth", rp.ACCEPT_STRETCH_CLOTH))}
        rows = sweep(arm, meshes, bones, xs, zs, refine=refine, refine_top=refine_top,
                     refine_mode=refine_mode, limits=limits, stats=stats, ablate=ablate)
        worst, v = verdict(rows, limits)
        for c in ("skin", "hair", "cloth"):
            w = worst[c]
            if w:
                print("SWEEP %-5s 最坏 %.2fx（p99.9 %.2fx）@%s  bone=%s x=%+.0f z=%+.0f"
                      % (c, w["ratio"], w["p999"], w["part"], w["bone"], w["x"], w["z"]))
        top = worst_rows(rows, k=8)
        for r in top:
            print("SWEEPTOP %.2fx p999 %.2fx %-6s %-14s %s x=%+.0f z=%+.0f at%s"
                  % (r["ratio"], r["p999"], r["class"], r["part"], r["bone"], r["x"], r["z"], r["at"]))
        print("SWEEPV %s (%d 格 × %d 件)" % (v, len(xs) * len(zs), len(meshes)))
        if refine > 0:
            print("SWEEP adaptive +%d 格（mode=%s top=%d/类 poses=%d elapsed=%.2fs）" % (
                stats.get("refined_points", 0), refine_mode, refine_top,
                stats.get("poses_scanned", 0), stats.get("elapsed_s", 0.0)))
        res = {"tool_rev": SWEEP_REV, "bones": bones, "x": xs, "z": zs,
               "limits": limits, "worst": worst, "verdict": v, "top": top,
               "role_class": {"enabled": bool(o.get("roles")), "diff": role_diff}}
        if refine > 0:
            mode_label = ("adaptive" if refine_mode in ("v1", "legacy", "adaptive")
                          else ("risk" if refine_mode in ("risk", "v2")
                                else ("sobol" if refine_mode == "sobol"
                                      else ("direct" if refine_mode == "direct" else "uniform"))))
            res["sampling"] = {"mode": mode_label, "refine_mode": refine_mode,
                               "coarse_grid": [len(xs), len(zs)],
                               "refined_top": refine_top,
                               "refined_points": stats.get("refined_points", 0),
                               "poses_scanned": stats.get("poses_scanned", 0),
                               "elapsed_s": stats.get("elapsed_s", 0.0)}
            if ablate:
                res["sampling"]["ablate"] = ablate
        if o.get("out"):
            print("json → %s" % write_json(str(o["out"]), res, indent=1))
        if o.get("heat"):
            w = worst["cloth"]
            if w:
                for p in render_tear(arm, meshes, w["bone"], w["x"], w["z"], str(o["heat"]),
                                     limit=limits["cloth"]):
                    print("SHOT %s" % p)
        shotdir = o.get("shotdir")
        if shotdir and int(o.get("shots", 0) or 0) > 0:
            os.makedirs(str(shotdir), exist_ok=True)
            for i, r in enumerate(top[:int(o["shots"])]):
                with _pose_state.preserve_pose_transform(arm, flush=_flush):
                    if not _pose2(arm, r["bone"], r["x"], r["z"]):
                        continue
                    from core.bone_render import _shoot as shoot_bones   # noqa: E402
                    p = os.path.join(str(shotdir), "sweep_%02d_%s_x%+d_z%+d.png"
                                     % (i, r["bone"].replace("DEF-upper_arm.", ""), r["x"], r["z"]))
                    print("SHOT " + " ".join(shoot_bones(arm, meshes, [], p, "front")))
        return 1 if v != "OK" else 0
    finally:
        _pose_state.restore_pose_transform(arm, pose_snap, flush=_flush)

if __name__ == "__main__":
    sys.exit(main())
