# AI生成
"""eye_diag_core.py — eyediag 的纯逻辑核（不 import bpy，可被系统 python 与测试直接读）。

为什么单独拆出来：
  eyediag.py 是 Blender 脚本，跑一次要开场景 35s；判据（哪些码算 FAIL、行程怎么算够）
  藏在 Blender 进程里就测不了，只能"跑一遍看看"。拆出来以后，判据可以用**合成读数**
  逐条打（见 test_eyediag_core.py 的注入矩阵），不用起 Blender。

边界（写死，别扩）：
  - 这里只放"读数 → 码/判词"的纯函数，以及与渲染无关的几何小工具（有符号深度、屏幕凸包）。
  - 开场景、取 evaluated 顶点、渲图一律留在 eyediag.py（Blender 侧）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

# 判据阈值：改这里 = 改口径，必须同步 docs/842 与 test_eyediag_core.py 的注入矩阵。
MIN_MOVE_PX = 0.5          # 骨旋转位移低于此 = 骨没在驱动
MIN_SHIFT_MM = 0.5         # 骨平移低于此 = location 通道被锁（而旋转正常时）
MIN_EMERGE_MM = 0.3
MAX_METHOD_DIFF_MM = 1.0   # 两法（最近面 vs 射线）允许的最大分歧
MIN_RELIABLE_PCT = 0.8
SWEEP_MIN_COVER = 0.05     # 起效判定：该档覆盖达到 5% 变化即视为"画面上开始看得到"     # 一致顶点占比低于此，整件聚合值不可用        # gap_max + 设定行程 低于此 = 行程不够，露不出来

LEVELS = ("FAIL", "WARN", "INFO")


def signed_depth_mm(q, hit, nrm) -> float:
    """点到最近面的有符号距离（mm）：正 = 沿件法线朝外，负 = 埋在壳内。

    入参都是可做减法的三维点（Blender 的 Vector 或 (x,y,z) 都行）。
    这是唯一的符号口径：翻转法线必须翻符号，平移两侧必须不变——
    两条都由 test_eyediag_core 的 known-answer 用例钉住。
    """
    d = (q[0] - hit[0], q[1] - hit[1], q[2] - hit[2])
    dist = (d[0] ** 2 + d[1] ** 2 + d[2] ** 2) ** 0.5
    sign = 1.0 if (d[0] * nrm[0] + d[1] * nrm[1] + d[2] * nrm[2]) >= 0 else -1.0
    return sign * dist * 1000.0


def net_emerge_mm(gap_mm: float, shift_mm: float | None) -> float:
    """净露出量：静止深度（负=在内）+ 行程。"""
    return round(gap_mm + (shift_mm or 0.0), 3)


def classify(readings, pose_deg: float, shift_mm: float | None) -> dict:
    """读数 → 判据码 + 判词。纯函数，输入是 eyediag.py 落盘的 readings 形状。

    返回 {"ok": bool, "verdict": str, "codes": [{"level","code","msg"}], "emerge": {part: mm}}
    """
    codes = []
    emerge = {}
    if not readings:
        codes.append({"level": "FAIL", "code": "EYE_PARTS_NONE",
                      "msg": "没找到 eye/eyelid 前缀件（--parts 指定）"})

    for r in readings:
        name = r.get("part", "?")
        move_px = r.get("bone_move_px")
        shift = r.get("shift_mm")
        if shift is None:
            shift = shift_mm
        if r.get("bone") is None or move_px is None:
            codes.append({"level": "WARN", "code": "BONE_UNRESOLVED",
                          "msg": f"{name}：未解析到驱动骨（件可能是静态摆放）"})
        elif move_px < MIN_MOVE_PX:
            codes.append({"level": "FAIL", "code": "BONE_CHANNEL_DEAD",
                          "msg": f"{name} 骨 {r.get('bone')} 转 {pose_deg}° 位移 {move_px}px"
                                 f"（{r.get('bone_move_mm')}mm）——骨在但形变没生效"})
        elif shift is not None and shift < MIN_SHIFT_MM:
            codes.append({"level": "FAIL", "code": "BONE_TRANSLATE_LOCKED",
                          "msg": f"{name} 骨 {r.get('bone')} 转得动（{move_px}px）但推不动"
                                 f"（{shift}mm，use_connect={r.get('connected')}）——location 通道被锁"})

        rp = r.get("reliable_pct")
        if rp is not None and rp < MIN_RELIABLE_PCT:
            codes.append({"level": "WARN", "code": "DEPTH_LOW_RELIABILITY",
                          "msg": f"{name}：两法一致的顶点只占 {rp:.0%}（< {MIN_RELIABLE_PCT:.0%}），"
                                 f"整件深度只代表这一小撮顶点"})
        if r.get("sweep"):
            on = onset_offset(r["sweep"], SWEEP_MIN_COVER)
            r["onset_mm"] = on
            if on is None:
                codes.append({"level": "FAIL", "code": "SWEEP_NO_ONSET",
                              "msg": f"{name}：{len(r['sweep'])} 档渲染都没到 {SWEEP_MIN_COVER:.0%} 变化——"
                                     f"推得再远画面也不变，别当它盖上了"})
        rd = r.get("ray_diff_max")
        if rd is not None and rd > MAX_METHOD_DIFF_MM:
            codes.append({"level": "WARN", "code": "DEPTH_METHOD_DISAGREE",
                          "msg": f"{name}：最近面与射线两法最大分歧 {rd}mm（> {MAX_METHOD_DIFF_MM}）"
                                 f"——凹面/遮挡/法线翻转，读数先别信"})
        if r.get("gap_max") is None:
            codes.append({"level": "FAIL", "code": "DEPTH_UNAVAILABLE",
                          "msg": f"{name}：没拿到深度（无目标壳或 BVH 构建失败）——不要当成 0mm 通过"})

        gap_max = r.get("gap_max")
        channel_ok = (r.get("bone") is not None and move_px is not None
                      and move_px >= MIN_MOVE_PX and shift is not None
                      and shift >= MIN_SHIFT_MM)
        if gap_max is not None and gap_max < 0:
            codes.append({"level": "INFO", "code": "PART_BURIED_REST",
                          "msg": f"{name} 静止全在脸壳内（max {gap_max}mm）——靠骨前移露出，属设计"})
            if shift is not None:
                net = net_emerge_mm(gap_max, shift)
                emerge[name] = net
                # 只在骨通道健康时判行程：推不动/没骨时"行程不够"是同一症状的复述，
                # 会把根因埋在第二条码后面（注入测试就是这么抓到的）。
                if channel_ok and net < MIN_EMERGE_MM:
                    codes.append({"level": "FAIL", "code": "TRAVEL_SHORT",
                                  "msg": f"{name} 设定行程 {shift}mm 仍露不出（净 {net}mm）"})

    ok = not any(c["level"] == "FAIL" for c in codes)
    return {"ok": ok, "verdict": "EYEDIAG_OK" if ok else "EYEDIAG_FAIL",
            "codes": codes, "emerge": emerge}


def hull2d(points):
    """屏幕点集凸包（Andrew monotone chain）；<=2 点时原样返回。"""
    ps = sorted((float(p[0]), float(p[1])) for p in points)
    if len(ps) <= 2:
        return ps

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lo = []
    for p in ps:
        while len(lo) >= 2 and cross(lo[-2], lo[-1], p) <= 0:
            lo.pop()
        lo.append(p)
    up = []
    for p in reversed(ps):
        while len(up) >= 2 and cross(up[-2], up[-1], p) <= 0:
            up.pop()
        up.append(p)
    return lo[:-1] + up[:-1]


def cover_ratio(changed_px: int, hull_px: int) -> float:
    """件投影框里"真的有卡"的像素占比；框退化（<1px）时回 0，不编数。"""
    if hull_px <= 0:
        return 0.0
    return round(min(1.0, max(0.0, changed_px / hull_px)), 3)


def onset_offset(sweep, min_cover: float = 0.05):
    """逐档覆盖曲线 → 起效行程：第一个 cover >= min_cover 的档位；都不达标回 None。

    sweep 形如 [{"offset_mm": -3.0, "cover": 0.0}, ...]，按 offset 升序也要能容忍乱序。
    """
    usable = [s for s in (sweep or []) if s.get("cover") is not None]
    for s in sorted(usable, key=lambda x: x["offset_mm"]):
        if s["cover"] >= min_cover:
            return s["offset_mm"]
    return None


def dominant_hit(hit_counts) -> dict:
    """深度最近面命中的壳分布 → {"对象": 占比}，只回前 3，供"到底谁在挡"用。"""
    total = sum(hit_counts.values()) if hit_counts else 0
    if not total:
        return {}
    top = sorted(hit_counts.items(), key=lambda kv: -kv[1])[:3]
    return {k: round(v / total, 3) for k, v in top}


REQUIRED_READING_KEYS = ("part", "faces", "verts", "gap_min", "gap_max", "gap_mean", "pts")


def validate(payload) -> list[str]:
    """读数 schema 校验（落盘件与外脚本消费用）；返回问题列表，空=通过。"""
    bad = []
    if not isinstance(payload, dict):
        return ["顶层不是对象"]
    for k in ("rev", "ok", "verdict", "codes", "stats", "readings"):
        if k not in payload:
            bad.append(f"缺字段 {k}")
    stats = payload.get("stats") or {}
    for k in ("head", "parts", "pose_deg", "cam"):
        if k not in stats:
            bad.append(f"stats 缺 {k}")
    for i, r in enumerate(payload.get("readings") or []):
        for k in REQUIRED_READING_KEYS:
            if k not in r:
                bad.append(f"readings[{i}] 缺 {k}")
        for j, p in enumerate(r.get("pts") or []):
            if not isinstance(p.get("px"), (list, tuple)) or len(p["px"]) != 2:
                bad.append(f"readings[{i}].pts[{j}].px 不是二元组")
                break
    return bad
