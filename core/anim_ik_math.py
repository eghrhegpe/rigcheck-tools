# -*- coding: utf-8 -*-
"""core/anim_ik_math.py — 动画步态共享的纯数学内核（不依赖 bpy）。

walk/run 步态生成、clip_suite 的解析 IK 都从这里取：
  - GAIT_SPECS：walk/run 默认参数唯一表（禁止各文件再抄一份常量）
  - solve_knee：解析两骨 IK 的膝点计算（唯一几何解）
  - derive_pole：由脚骨朝向推导膝盖前向 pole（换骨架/脚骨反装不反关节）

只做三元向量算术，入参可用 tuple / list / numpy / mathutils.Vector，返回值统一 tuple。
"""
from __future__ import annotations

import math

# 步态参数唯一表：入口脚本只允许通过 --stride/--lift/--frames 显式覆盖。
GAIT_SPECS = {
    "walk": {"frames": 24, "stride": 0.22, "lift": 0.05, "stance": 0.6,
             "bob": 0.006, "arm": 16.0, "elbow": None,
             "report": "walk_ik.json", "read_tag": "WALK_READ", "action": "walk_ik"},
    "run": {"frames": 24, "stride": 0.26, "lift": 0.11, "stance": 0.40,
            "bob": 0.05, "arm": 32.0, "elbow": 70.0,
            "report": "run_ik.json", "read_tag": "RUN_READ", "action": "run_ik"},
}


def _v(x):
    return (float(x[0]), float(x[1]), float(x[2]))

# 步态验收判据阈值（单源）：生成器与纯判定测试共用，不在脚本里另抄一套。
GAIT_GROUND_TOL_M = 0.002
GAIT_DUAL_GROUND_TOL_M = 0.012
GAIT_SLIDE_TOL_MM = 2.0
GAIT_KNEE_FORWARD_MIN_MM = -5.0
GAIT_MAX_EDGE_RATIO = 1.5
GAIT_SKIRT_TORSO_MAX = 69


def evaluate_gait_verdict(mode, *, sole_max_m, sole_dual_max_m, slide_max_m,
                          skirt_log, base_pt, knee_forward_min_mm=None,
                          max_edge_ratio=None):
    """纯判据：返回 (ok, reasons)。reasons 为空 = 通过；失败时给出可追溯原因。

    - 脚底单/双支撑离地用米；滑步、膝盖前向、裙摆读数用毫米；
    - knee_forward_min_mm / max_edge_ratio 为 None 表示该轮未测（不阻断旧调用）；
    - 保持旧有 walk/run 裙摆口径，不改变正常基线。
    """
    reasons = []
    if sole_max_m > GAIT_GROUND_TOL_M:
        reasons.append("sole_max_mm=%.1f>%.0f" % (sole_max_m * 1000.0, GAIT_GROUND_TOL_M * 1000.0))
    if sole_dual_max_m > GAIT_DUAL_GROUND_TOL_M:
        reasons.append("sole_dual_mm=%.1f>%.0f" % (sole_dual_max_m * 1000.0,
                                                  GAIT_DUAL_GROUND_TOL_M * 1000.0))
    if slide_max_m * 1000.0 > GAIT_SLIDE_TOL_MM:
        reasons.append("slide_mm=%.2f>%.1f" % (slide_max_m * 1000.0, GAIT_SLIDE_TOL_MM))
    if knee_forward_min_mm is not None and knee_forward_min_mm < GAIT_KNEE_FORWARD_MIN_MM:
        reasons.append("knee_forward_min_mm=%.2f<%.1f" % (knee_forward_min_mm,
                                                         GAIT_KNEE_FORWARD_MIN_MM))
    if max_edge_ratio is not None and max_edge_ratio > GAIT_MAX_EDGE_RATIO:
        reasons.append("max_edge_ratio=%.3f>%.2f" % (max_edge_ratio, GAIT_MAX_EDGE_RATIO))
    if not skirt_log:
        reasons.append("skirt_log_empty")
    else:
        leg_max = max(x[1] for x in skirt_log)
        torso_vals = [x[2] for x in skirt_log]
        if leg_max != 0:
            reasons.append("skirt_leg_max=%d>0" % leg_max)
        if mode == "walk":
            if base_pt > GAIT_SKIRT_TORSO_MAX:
                reasons.append("skirt_base_pt=%d>%d" % (base_pt, GAIT_SKIRT_TORSO_MAX))
            if max(torso_vals) != base_pt or min(torso_vals) != base_pt:
                reasons.append("skirt_torso_range=%d..%d!=%d" % (min(torso_vals), max(torso_vals), base_pt))
        elif max(torso_vals) > GAIT_SKIRT_TORSO_MAX:
            reasons.append("skirt_torso_max=%d>%d" % (max(torso_vals), GAIT_SKIRT_TORSO_MAX))
    return (not reasons), reasons


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def _mul(a, k):
    return (a[0] * k, a[1] * k, a[2] * k)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _norm(a):
    return math.sqrt(_dot(a, a))


def _unit(a):
    n = _norm(a)
    return None if n < 1e-12 else _mul(a, 1.0 / n)


def derive_pole(thigh_head, shin_head, foot_vec, fallback=(1.0, 0.0, 0.0)):
    """膝盖前向 pole = 脚骨向量正交投影到腿轴；退化时回退 fallback 再投影。

    与 clip_suite 原实现同口径：脚趾朝哪边膝盖就朝哪边，不硬写 +X。
    """
    hip, knee = _v(thigh_head), _v(shin_head)
    u = _unit(_sub(knee, hip))
    if u is None:
        u = (0.0, 0.0, -1.0)
    f = _v(foot_vec)
    p = _sub(f, _mul(u, _dot(f, u)))
    n = _norm(p)
    if n < 1e-6:
        fb = _v(fallback)
        p = _sub(fb, _mul(u, _dot(fb, u)))
        n = _norm(p)
        if n < 1e-6:
            return _unit((0.0, 0.0, 1.0)) or (0.0, 0.0, 1.0)
    return _mul(p, 1.0 / n)



def horizontal_unit(v, min_len=1e-6):
    """取向量水平分量并单位化；退化返回 None。"""
    x, y = float(v[0]), float(v[1])
    n = math.hypot(x, y)
    if n < min_len:
        return None
    return (x / n, y / n, 0.0)


def resolve_forward(candidates, fallback=(1.0, 0.0, 0.0), agree_dot=0.5, min_len=1e-6):
    """多证据角色前向：候选为 [{'source','vector','weight'}]（或 (source, vector[, weight])）。

    按水平方向单位向量做同向聚类（dot >= agree_dot 视为一致），取总权重最大的簇；
    输出方向、来源、置信度（winner_weight / valid_weight）与冲突来源。退化时回退 fallback。
    """
    normalized = []
    for item in candidates or []:
        if isinstance(item, dict):
            src, vec, wt = item.get("source", "?"), item.get("vector"), float(item.get("weight", 1.0))
        elif len(item) >= 3:
            src, vec, wt = item[0], item[1], float(item[2])
        else:
            src, vec, wt = item[0], item[1], 1.0
        u = horizontal_unit(vec, min_len=min_len) if vec is not None else None
        if u is not None and wt > 0:
            normalized.append((src, u, wt))
    if not normalized:
        fb = horizontal_unit(fallback) or (1.0, 0.0, 0.0)
        return {"vector": fb, "source": "fallback", "confidence": 0.0,
                "conflicts": [], "candidates": []}
    clusters = []
    for src, u, wt in normalized:
        placed = False
        for cl in clusters:
            if _dot(cl["sum"], u) / (_norm(cl["sum"]) or 1.0) >= agree_dot:
                cl["sum"] = _add(cl["sum"], _mul(u, wt))
                cl["weight"] += wt
                cl["sources"].append((src, u, wt))
                placed = True
                break
        if not placed:
            clusters.append({"sum": _mul(u, wt), "weight": wt, "sources": [(src, u, wt)]})
    # 最大权重；并列按簇来源名排序，保证确定性
    winner = sorted(clusters, key=lambda c: (-c["weight"], c["sources"][0][0]))[0]
    vec = _unit(winner["sum"]) or _unit(fallback) or (1.0, 0.0, 0.0)
    total_w = sum(c["weight"] for c in clusters)
    conflicts = sorted(src for c in clusters if c is not winner for src, _u, _w in c["sources"])
    return {"vector": vec, "source": winner["sources"][0][0],
            "confidence": float(winner["weight"] / total_w) if total_w > 0 else 0.0,
            "conflicts": conflicts,
            "candidates": [{"source": src, "vector": u, "weight": wt} for src, u, wt in normalized]}

def collect_forward_candidates(foot_dirs=(), toe_dirs=(), knee_vecs=(), min_knee=0.020):
    """收集角色前向候选（与 rig 无关的纯数据入口）。

    foot/toe 为 (name, vector) 序列，weight=1.0；knee 为 rest 膝相对髋-踝中点的偏移，
    近伸直位水平分量 < min_knee 时退化，不参与投票（weight=0.5）。
    """
    out = []
    for name, vec in foot_dirs or ():
        if vec is not None and horizontal_unit(vec) is not None:
            out.append({"source": name, "vector": vec, "weight": 1.0})
    for name, vec in toe_dirs or ():
        if vec is not None and horizontal_unit(vec) is not None:
            out.append({"source": name, "vector": vec, "weight": 1.0})
    for name, vec in knee_vecs or ():
        if vec is not None and horizontal_unit(vec, min_len=min_knee) is not None:
            out.append({"source": name, "vector": vec, "weight": 0.5})
    return out


def knee_forward_offset(hip, knee, ankle, forward):
    """膝相对「髋-踝连线」在角色前向的垂直偏移（米）。

    不能直接量膝 - 髋踝中点：大腿/小腿不等长时，沿腿轴的位移投影到前向会污染读数
    （lena 大腿 70mm / 小腿 243mm 时，正常前屈膝也会被压成负值）。
    """
    H, K, A, F = _v(hip), _v(knee), _v(ankle), _v(forward)
    line = _sub(A, H)
    den = _dot(line, line)
    if den < 1e-12:
        return _dot(_sub(K, H), F)
    t = _dot(_sub(K, H), line) / den
    closest = _add(H, _mul(line, t))
    return _dot(_sub(K, closest), F)


def solve_knee(hip, ankle, l1, l2, pole, reach_ratio=0.998):
    """解析两骨 IK：返回膝点坐标 tuple；目标超出可达范围或退化返回 None。

    与旧 run.ik2 / clip_suite.two_bone_ik 同解，统一限制 d <= reach_ratio*(l1+l2)。
    """
    H, A = _v(hip), _v(ankle)
    V = _sub(A, H)
    d0 = _norm(V)
    if d0 < 1e-5:
        return None
    d = min(d0, (float(l1) + float(l2)) * float(reach_ratio))
    u = _mul(V, 1.0 / d0)
    x = (float(l1) * float(l1) - float(l2) * float(l2) + d * d) / (2.0 * d)
    h2 = float(l1) * float(l1) - x * x
    h = math.sqrt(max(h2, 0.0))
    p = _v(pole)
    perp = _sub(p, _mul(u, _dot(p, u)))
    pn = _norm(perp)
    if pn < 1e-4:
        fb = _sub((0.0, 0.0, 1.0), _mul(u, u[2]))
        pn = _norm(fb)
        perp = fb if pn >= 1e-4 else (1.0, 0.0, 0.0)
        pn = _norm(perp) or 1.0
    perp = _mul(perp, 1.0 / pn)
    return _add(_add(H, _mul(u, x)), _mul(perp, h))


def ankle_target(phase, stride, stance, lift, ground_z):
    """步态踝目标单源：返回 (x, z, planted)。

    phase∈[0,1)：支撑相从 +stride/2 线性后滑到 -stride/2（z=ground_z），
    摆动相抬弧前摆到 +stride/2（z=ground_z+lift*sin(pi*u)）。
    与 anim_clip_suite.ankle_traj / anim_ik_gait.target 原式等价。
    """
    p = float(phase) % 1.0
    st = min(max(float(stance), 1e-9), 1.0 - 1e-9)
    if p < st:
        k = p / st
        return float(stride) * (0.5 - k), float(ground_z), True
    k = (p - st) / (1.0 - st)
    return float(stride) * (-0.5 + k), float(ground_z) + float(lift) * math.sin(math.pi * k), False

def lateral_spread_mm(ank_xy, rest_xy, lat):
    """岔腿水平侧向位移（mm）：返回 (末帧有符号位移绝对值, 全帧最大绝对位移)。

    LAT 是二维单位向量；ank_xy 必须是水平投影（2D，不是 3D 世界点），
    rest_xy 也应是同一坐标空间的世界水平投影。
    """
    lat0, lat1 = float(lat[0]), float(lat[1])
    r0, r1 = float(rest_xy[0]), float(rest_xy[1])
    vals = [(float(p[0]) - r0) * lat0 + (float(p[1]) - r1) * lat1 for p in ank_xy]
    if not vals:
        return 0.0, 0.0
    return round(abs(vals[-1]) * 1000.0, 1), round(max(abs(v) for v in vals) * 1000.0, 1)

