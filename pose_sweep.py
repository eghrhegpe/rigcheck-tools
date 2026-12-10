# -*- coding: utf-8 -*-
"""pose_sweep.py — 摇摆扫描：把一条手臂绕肩「上下 × 前后」扫一遍，找最坏的那一格。

    blender -b 02_reheat.blend -P _rigcheck/pose_sweep.py -- \
        [--bone DEF-upper_arm.L] [--x -60,60,30] [--z -60,60,30] \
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

口径边界：
  - 只动一根骨，不含 IK 目标、不含肘/腕的联动；它是**压力扫描**，不是动作可用性验证。
  - 角度是**局部欧拉**，同一度数在左右臂上的方向可能相反；看结论请按 `bone` 分别读。
  - 判据沿用 `RIG_PARAMS`：只报数、给判词，不改闸门阈值。
"""
import math

try:                       # mathutils 只在 bpy 里；纯函数测试要在系统 python 下能 import
    import mathutils
except ModuleNotFoundError:    # pragma: no cover
    mathutils = None
import os
import sys

import numpy as np

try:
    import bpy
except ModuleNotFoundError:            # pragma: no cover
    bpy = None

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from rigcheck_util import parse_kv_argv, write_json  # noqa: E402
import pose_util  # noqa: E402  （摆骨前静音约束：rigify 的 COPY_TRANSFORMS 会盖掉直接摆骨）
import rig_profile as rp                        # noqa: E402

# 前缀分类必须认「历史件命名」，否则 skin/hair 会静默落进 cloth 桶、按更宽阈值放过：
# 小春 `body`（z0–0.69 含腿脚）原来被当 cloth，G7 的 hair 穿透判据也因「无 hair 类件」整段 SKIP。
# 判据见 ADR §十七。
SKIN = ("leg_", "body", "head_", "arm_", "hand_", "foot_",
        "face", "neck_head", "eye", "brow", "lash", "mouth", "iris", "glint")
HAIR = ("hair_long", "hair_tail", "hair_bun", "hair_cap")
SWEEP_REV = 1
import measure_metrics as mm   # 边过滤/尖刺口径的唯一真源（ADR §二十.9）
MIN_EDGE = mm.MIN_EDGE         # 兼容旧引用：值仍来自内核，别在本地再写字面量


def parse_range(s, default):
    """"-60,60,30" → [-60,-30,0,30,60]；空/坏值退回 default。"""
    try:
        lo, hi, step = [float(x) for x in str(s).split(",")]
    except (TypeError, ValueError):
        lo, hi, step = default
    if step <= 0 or hi < lo:
        lo, hi, step = default
    n = int(round((hi - lo) / step))
    return [lo + i * step for i in range(n + 1)]


CONTROL = ("wgt", "control", "ctrl", "empty")


def klass(name):
    """件 → 形变桶；控点/空件单独成 `control`，不进 skin/hair/cloth。

    为什么（ADR §十九）：前缀表把 `WGT-RIG-*` 这类 32 顶点控点算成 cloth，
    每资产 132 件，clotп 桶的 worst 被零形变件稀释（gate 里出现过 p99.9 1.000 的假绿）。
    """
    n = name.lower()
    if n.startswith(CONTROL):
        return "control"
    if n.startswith(HAIR):
        return "hair"
    # `head`（拆件后的件名，matsuri/unicorn 都是裸名）必须算皮肤：旧表只有 `head_` 前缀，
    # 裸 `head` 掉进 cloth 桶，脊柱弯折下的颈部皮肤撕裂被当成「布料撕裂」判红
    # （ADR §二十.24：matsuri G6t 3.36 的 99/108 条热边全在 head）。
    if n == "head" or n.startswith(SKIN):
        return "skin"
    return "cloth"


def worst_rows(rows, key="ratio", k=5, klass_filter=None):
    """按读数取最坏的 k 行（同分时按件名稳定排序）。"""
    pool = [r for r in rows if klass_filter is None or r["class"] == klass_filter]
    return sorted(pool, key=lambda r: (-r[key], r["part"]))[:k]


def worst_rows(rows, key="ratio", k=5, klass_filter=None):
    """按读数取最坏的 k 行（同分时按件名稳定排序）。"""
    pool = [r for r in rows if klass_filter is None or r["class"] == klass_filter]
    return sorted(pool, key=lambda r: (-r[key], r["part"]))[:k]


def spike_max(rows, klass):
    """该类别里**全部行**的最高尖刺占比（2026-12-10 三十六轮补）。

    为什么要单独算：判词原来只在「p99.9 最坏的那一行」上查 spike_rate。于是
    A 件 p99.9 2.0 / 尖刺 0、B 件 p99.9 1.2 / 尖刺 2% 时，B 永远选不中，
    尖刺这道判据形同虚设——G6t 写着"尖刺占比≤0.50%"，实际只查了一行。
    """
    v = 0.0
    for r in rows:
        if r["class"] != klass:
            continue
        v = max(v, float(r.get("spike_rate", 0.0) or 0.0))
    return v


def verdict(rows, limits, spike_limits=None):
    """三档取最坏，返回 (worst dict, 判词)。

    spike_limits：可选 {class: 上限占比}，与 p99.9 双判（ADR §十六）。
    p99.9 用「最坏那一行」判；尖刺用**该类全部行的最大值**判（见 spike_max）。
    """
    worst = {}
    for c in ("skin", "hair", "cloth"):
        # 必须按 **p99.9** 取最坏行（2026-12-09 实测）：`worst_rows` 默认按 `ratio`（单边最大值）
        # 排序，一条退化边就能让某行 ratio 9× 而 p99.9 仍是 1.0，于是 verdict 读到 1.0 判 OK——
        # 正是「验证通过但东西已经坏」那种假绿。判词既然看 p99.9，取行也得看 p99.9。
        top = worst_rows(rows, key="p999", k=1, klass_filter=c)
        worst[c] = top[0] if top else None
    # 判词看 **p99.9**，不看单边最大值：一条退化边的比值会把整件资产判死（第一轮 28× 就是这个）
    sp_lim = spike_limits or {}
    bad = [c for c in ("skin", "hair", "cloth")
           if worst[c] and (worst[c]["p999"] > limits[c]
                            or (c in sp_lim and spike_max(rows, c) > sp_lim[c]))]
    return worst, ("FAIL " + "+".join(b.upper() for b in bad) if bad else "OK")


# ---------------- bpy 侧 ----------------

def _flush(n=3):
    for _ in range(n):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def _co(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    a = np.empty(len(me.vertices) * 3, dtype=np.float32)
    me.vertices.foreach_get("co", a)
    ev.to_mesh_clear()
    return a.reshape(-1, 3)


def _clear(arm):
    pose_util.unmute_all()          # 先还原约束，再清姿势（顺序反了会把静音状态带进下一格）
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    _flush()


BASE = {}          # bone -> 局部四元数：把 arm 摆到 T 姿态的「底姿」


def tpose_base(arm, bone, out_dir=1.0, down_deg=0.0):
    """算「把这根骨从 rest（丛雨是交叉手）摆到 T 姿态」所需的**局部**旋转四元数。

    做法：取骨的 rest 世界朝向 d（bone 的 Y 轴），目标 t = 向外水平（±X，带 --tpose-down 下垂），
    世界空间旋转 R = d→t；局部 basis B 满足 世界旋转 = M·B·M⁻¹，所以 B = M⁻¹·R·M。
    这样不会碰任何几何，只把骨架摆开。
    ⚠ 2026-12-07 更正：**原版 Tripo OBJ 本来是 T 姿态**（152,868 顶点，臂尖 y=±0.39 @ z 0.73）。
    我们这条 flow 的输入是 `congyu_sym_animated.blend`（25,901 顶点、501 骨、5 个 action）——
    **已经被摆过姿势的版本**（手抬到嘴边）。所以 「rest 交叉手」是输入资产的姿势，不是模型原貌；
    T 姿态不该靠摆，应该直接拿 T 原版 OBJ 绑。见 docs/1003 §十六之八。
    """
    import mathutils
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return None
    M = (arm.matrix_world @ pb.bone.matrix_local).to_3x3()
    d = (M @ mathutils.Vector((0.0, 1.0, 0.0))).normalized()
    hx = (arm.matrix_world @ pb.bone.head_local).x
    sx = 1.0 if hx >= 0 else -1.0
    t = mathutils.Vector((sx * math.cos(math.radians(down_deg)), 0.0,
                          -math.sin(math.radians(down_deg)))).normalized()
    R = d.rotation_difference(t).to_matrix()
    B = M.inverted() @ R @ M
    return B.to_quaternion()


def set_tpose(arm, bones, down_deg=0.0):
    BASE.clear()
    for b in bones:
        q = tpose_base(arm, b, down_deg=down_deg)
        if q is not None:
            BASE[b] = q
    return dict(BASE)


def _pose2(arm, bone, ax_deg, az_deg):
    _clear(arm)
    for b, q in BASE.items():          # 底姿对所有手臂骨一起生效，否则另一条臂还交叉着
        ob = arm.pose.bones.get(b)
        if ob is not None:
            pose_util.mute(ob)         # 否则底姿被 COPY_TRANSFORMS 盖回 rest
            ob.rotation_mode = "QUATERNION"
            ob.rotation_quaternion = q
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    pose_util.mute(pb)
    base = BASE.get(bone)
    if base is None:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (math.radians(ax_deg), 0.0, math.radians(az_deg))
    else:
        # 底姿（T）之上再叠扫描角：绕**摆开后的骨**转，所以 q = base · q_delta
        pb.rotation_mode = "QUATERNION"
        qd = mathutils.Euler((math.radians(ax_deg), 0.0, math.radians(az_deg)), "XYZ").to_quaternion()
        pb.rotation_quaternion = base @ qd
    _flush()
    return True


def _pose2_xyz(arm, bone, ax_deg, ay_deg, az_deg):
    """同 _pose2，但允许三轴（沿用 _pose2 的底姿与约束静音口径）。"""
    _clear(arm)
    for b, q in BASE.items():
        ob = arm.pose.bones.get(b)
        if ob is not None:
            pose_util.mute(ob)
            ob.rotation_mode = "QUATERNION"
            ob.rotation_quaternion = q
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    pose_util.mute(pb)
    base = BASE.get(bone)
    if base is None:
        pb.rotation_mode = "XYZ"
        pb.rotation_euler = (math.radians(ax_deg), math.radians(ay_deg), math.radians(az_deg))
    else:
        pb.rotation_mode = "QUATERNION"
        qd = mathutils.Euler((math.radians(ax_deg), math.radians(ay_deg),
                              math.radians(az_deg)), "XYZ").to_quaternion()
        pb.rotation_quaternion = base @ qd
    _flush()
    return True


def _edges(meshes):
    out = {}
    for o in meshes:
        e = np.array([x.vertices[:] for x in o.data.edges]) if len(o.data.edges) else None
        if e is not None and len(e):
            out[o.name] = e
    return out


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
        r = float(np.quantile(L / b[k], 0.999))
        c = klass(o.name)
        best[c] = max(best[c], r)
    _clear(arm)
    return best


def _pose_base_only(arm):
    _clear(arm)
    for b, q in BASE.items():
        pb0 = arm.pose.bones.get(b)
        if pb0 is not None:
            pb0.rotation_mode = "QUATERNION"
            pb0.rotation_quaternion = q
    _flush()


def sweep(arm, meshes, bones, xs, zs, shotdir=None, shots=0):
    if BASE:
        _clear(arm)
        for b, q in BASE.items():
            pb0 = arm.pose.bones.get(b)
            if pb0 is not None:
                pb0.rotation_mode = "QUATERNION"
                pb0.rotation_quaternion = q
        _flush()
    else:
        _clear(arm)
    rest = {o.name: _co(o) for o in meshes}   # 有 BASE 时这就是「T 姿态」的几何
    edges = _edges(meshes)
    # 只统计**原始边长 ≥ MIN_EDGE** 的边：0.1 mm 的退化边涨到 3 mm 就是 30×，
    # 那是网格噪声不是形变（第一轮扫出 leg 28× 就是这么来的）
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    keep = {n: mm.keep_mask(b) for n, b in base.items()}
    rows = []
    for bone in bones:
        if bone not in arm.pose.bones:
            print("SWEEP 缺骨 %s" % bone)
            continue
        for ax in xs:
            for az in zs:
                if ax == 0 and az == 0:
                    continue
                if not _pose2(arm, bone, ax, az):
                    continue
                cur = {o.name: _co(o) for o in meshes}
                for n, e in edges.items():
                    k = keep[n]
                    if not k.any():
                        continue
                    e2 = e[k]
                    L = np.linalg.norm(cur[n][e2[:, 0]] - cur[n][e2[:, 1]], axis=1)
                    r = L / base[n][k]
                    b0 = base[n][k]
                    # 尖刺口径交给内核（ADR §十六/§二十.9）：比>2.5 且 伸长>10mm
                    sp = int(((r > mm.SPIKE_RATIO) & (L - b0 > mm.SPIKE_ABS_MM * 1e-3)).sum())
                    i = int(r.argmax())
                    mid = 0.5 * (rest[n][e2[i, 0]] + rest[n][e2[i, 1]])
                    rows.append({"bone": bone, "x": ax, "z": az, "part": n,
                                 "class": klass(n), "ratio": round(float(r.max()), 3),
                                 "p999": round(float(np.quantile(r, mm.P999_Q)), 3),
                                 "els": round(float(np.abs(r - 1.0).mean()), 4),
                                 "abs_p999_mm": round(float(np.quantile((L - b0) * 1000.0, mm.P999_Q)), 2),
                                 "abs_max_mm": round(float((L - b0).max() * 1000.0), 2),
                                 "spikes": sp,
                                 "n": int(len(r)),
                                 "spike_rate": round(float(sp) / max(len(r), 1), 5),
                                 "at": [round(float(v), 3) for v in mid]})
    _clear(arm)
    return rows


def sweep_union(arm, meshes, bones, xs, zs, klass_filter=None, klass_override=None):
    """并集口径扫：同一格内把同类件的边**合成一套读数**，不分件取百分位。

    与 `sweep` 的唯一差别是账本：`sweep` 逐件出 p99.9 再按件取最坏（闸门旧口径），
    这里把所有件（按 skin/hair/cloth 类分组）的边拼起来算一个 p99.9/max/尖刺。
    拆件、改拓扑前后只有这一口径可比（ADR §二十.24：matsuri 3.256 vs 3.45 全是分组差）。

    返回行形如 {"part": "*union*", "class": c, "part_worst": 件名, ...}；
    `part_worst` 是全局最坏边所在件，留给判红自动切面/矩阵定位用。
    """
    if BASE:
        _clear(arm)
        for b, q in BASE.items():
            pb0 = arm.pose.bones.get(b)
            if pb0 is not None:
                pb0.rotation_mode = "QUATERNION"
                pb0.rotation_quaternion = q
        _flush()
    else:
        _clear(arm)
    rest = {o.name: _co(o) for o in meshes}
    edges = _edges(meshes)
    base = {n: np.linalg.norm(rest[n][e[:, 0]] - rest[n][e[:, 1]], axis=1) for n, e in edges.items()}
    keep = {n: mm.keep_mask(b) for n, b in base.items()}
    rows = []
    for bone in bones:
        if bone not in arm.pose.bones:
            print("SWEEP 缺骨 %s" % bone)
            continue
        for ax in xs:
            for az in zs:
                if ax == 0 and az == 0:
                    continue
                if not _pose2(arm, bone, ax, az):
                    continue
                cur = {o.name: _co(o) for o in meshes}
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
                    mid = 0.5 * (rest[pw][edges[pw][keep[pw]][j, 0]]
                                 + rest[pw][edges[pw][keep[pw]][j, 1]])
                    rows.append({"part": "*union*", "class": c, "part_worst": pw,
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
    _clear(arm)
    return rows


def tear_marks(arm, meshes, bone, ax, az, limit=2.75, cap=4000):
    """返回「摆到这一格时边长比 > limit」的边中点（世界坐标），用来打红点。"""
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


def render_tear(arm, meshes, bone, ax, az, path, views="front", limit=2.75):
    """把超线边打成红点，灰模 X-Ray 出图（顶点色在 Workbench 上不可靠，改画几何）。"""
    import math as _m

    from mathutils import Vector
    import render_common as rc

    P = tear_marks(arm, meshes, bone, ax, az, limit=limit)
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
    arm = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
    meshes = [x for x in bpy.context.view_layer.objects if x is not None and x.type == "MESH"]
    tpose = str(o.get("tpose", "0")) not in ("0", "false", "no")
    if tpose:
        # 输入 blend 是「已摆姿势」版（见 tpose_base 的更正说明）：摆骨架到 T，再在 T 之上扫。
        # 扫描基线也随之改成 T 姿态几何——否则「rest 交叉手 → T」这一大步会被算进每一格。
        got = set_tpose(arm, bones, down_deg=float(o.get("tpose-down", 0)))
        print("TPOSE 摆开 %d 骨：%s" % (len(got), ", ".join(sorted(got))))
        conv = _tpose_jump(arm, meshes)
        for c in ("skin", "hair", "cloth"):
            print("TPOSEJUMP %-5s 最坏 %.2fx（rest→T，只作参考，不计入判词）" % (c, conv[c]))
    rows = sweep(arm, meshes, bones, xs, zs)
    limits = {"skin": float(o.get("limit-skin", rp.ACCEPT_STRETCH_SKIN)),
              "hair": float(o.get("limit-hair", rp.ACCEPT_STRETCH_HAIR)),
              "cloth": float(o.get("limit-cloth", rp.ACCEPT_STRETCH_CLOTH))}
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
    res = {"tool_rev": SWEEP_REV, "bones": bones, "x": xs, "z": zs,
           "limits": limits, "worst": worst, "verdict": v, "top": top}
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
            if not _pose2(arm, r["bone"], r["x"], r["z"]):
                continue
            from bone_inside import _shoot as shoot_bones   # noqa: E402
            p = os.path.join(str(shotdir), "sweep_%02d_%s_x%+d_z%+d.png"
                             % (i, r["bone"].replace("DEF-upper_arm.", ""), r["x"], r["z"]))
            print("SHOT " + " ".join(shoot_bones(arm, meshes, [], p, "front")))
    return 1 if v != "OK" else 0


if __name__ == "__main__":
    sys.exit(main())
