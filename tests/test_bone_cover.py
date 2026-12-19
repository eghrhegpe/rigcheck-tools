# -*- coding: utf-8 -*-
"""test_bone_cover.py — 方位覆盖法的最小可判测试（纯函数，不需要 blender）"""
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from bone import bone_cover as bc    # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

FAIL = []


def eq(name, got, want, tol=1e-6):
    ok = (abs(got - want) <= tol) if isinstance(got, float) else (got == want)
    if not ok:
        FAIL.append(f"{name}: got {got} want {want}")


def truth(name, cond):
    if not cond:
        FAIL.append(f"{name}: false")


# ── 1. auto_radius：指骨不该和股骨用同一个半径
eq("radius 指骨 8mm", bc.auto_radius(8.0), bc.R_MIN_MM)
eq("radius 手骨 200mm", bc.auto_radius(200.0), bc.R_MAX_MM)
eq("radius 中段 100mm", bc.auto_radius(100.0), 60.0, 1e-6)
truth("radius 单调", bc.auto_radius(30) < bc.auto_radius(60) < bc.auto_radius(200))

# ── 2. azimuth_profile：满圈 / 半圈 / 空 / 单侧
H = (0.0, 0.0, 0.0)
T = (0.0, 0.0, 0.1)          # 轴 = +z，长 100mm
R = 30.0


def ring(n, deg0=0.0, deg1=360.0, r=0.028):   # 0.028 而非 0.03：浮点会让 r*cos 略超半径
    pts = []
    for i in range(n):
        a = math.radians(deg0 + (deg1 - deg0) * i / n)
        pts.append((r * math.cos(a), r * math.sin(a), 0.05))
    return pts


cov, med, n = bc.azimuth_profile(ring(48), H, T, R, bins=12)
eq("满圈 cover", cov, 1.0)
truth("满圈 n", n == 48)
eq("满圈 med_r", med, 28.0, 0.5)

cov, _m, _n = bc.azimuth_profile(ring(24, 0, 180), H, T, R, bins=12)
truth("半圈 cover 在 0.4~0.6", 0.4 <= cov <= 0.6)

cov, med, n = bc.azimuth_profile([], H, T, R, bins=12)
eq("空 cover", cov, 0.0)
truth("空 med None", med is None)
truth("空 n 0", n == 0)

cov, _m, _n = bc.azimuth_profile(ring(10, 0, 20), H, T, R, bins=12)
truth("单侧 cover 很低", cov <= 0.2)

# 半径外的点不算
far = [(0.5, 0.5, 0.05)] * 10
cov, _m, n = bc.azimuth_profile(far, H, T, R, bins=12)
eq("半径外 cover", cov, 0.0)
eq("半径外 n", n, 0)

# 轴外的点（超出 [-0.05, len+0.05]）不算
off = [(0.03, 0.0, 0.5)] * 10
cov, _m, n = bc.azimuth_profile(off, H, T, R, bins=12)
eq("轴外 n", n, 0)

# ── 3. cover_verdict：分档边界
eq("v 0.59", bc.cover_verdict(0.59, 30), "EXPOSED")
eq("v 0.60", bc.cover_verdict(0.60, 30), "PARTIAL")
eq("v 0.89", bc.cover_verdict(0.89, 30), "PARTIAL")
eq("v 0.90", bc.cover_verdict(0.90, 30), "COVERED")
eq("v FAR", bc.cover_verdict(1.0, 200), "FAR")
eq("v 恰好 150 不算 FAR", bc.cover_verdict(1.0, 150), "COVERED")
eq("v med None 且满圈", bc.cover_verdict(1.0, None), "COVERED")

# ── 4. 与实测锚点一致（docs/782 的四件读数，不许回归）
truth("芦花 hand 1.00 → COVERED", bc.cover_verdict(1.00, 27.7) == "COVERED")
truth("丛雨 hand 0.42 → EXPOSED", bc.cover_verdict(0.42, 89.6) == "EXPOSED")
truth("莲 hand 0.58 → EXPOSED", bc.cover_verdict(0.58, 25.8) == "EXPOSED")

# ── 5. 源码守卫：不许退回「最近距离 + 法线符号」那条假绿老路
src = (Path(__file__).resolve().parent.parent / "bone/bone_cover.py").read_text(encoding="utf-8")
truth("不许用 find_nearest 做判定", "find_nearest" not in src)
truth("不许判定用有符号距离", ".dot(nrm)" not in src and ".dot(nor)" not in src)
truth("必须用方位分桶", "azimuth_profile" in src and "arctan2" in src)
truth("必须跳过细骨", "THIN_BONE" in src and "MIN_LEN_MM" in src)

# ── 6. 源码守卫：隐藏件不许进统计、隔离后只判本区间的骨（docs/788）
truth("必须过滤隐藏对象（第六轮：唯一皮肤网格口径 bone_geom.skin_meshes）", "skin_meshes" in src)
truth("收网格必须走皮肤网格口径", "skin_meshes(arm" in src)
truth("必须输出 hidden_skipped", "hidden_skipped" in src)
truth("必须有区间隔离", "isolate" in src and "in_scope" in src)
truth("隔离外必须标 SKIPPED 而非 EXPOSED", "SKIPPED" in src)
truth("隔离必须按主导骨筛顶点", "keep_groups" in src and "max(v.groups" in src)


# ── 7. 2026-12-19 审查 P1：轴向容差相对化 / FAR 可达 / 二维覆盖场
# 反例（评审）：骨长 100mm，12 顶点全在骨起点后方 40mm、环半径 10mm → 旧版 ±50mm 容差给 100% 覆盖
back = [(0.010 * math.cos((i + 0.5) * 2 * math.pi / 12),
         0.010 * math.sin((i + 0.5) * 2 * math.pi / 12), -0.040) for i in range(12)]
cov_b, med_b, n_b = bc.azimuth_profile(back, (0, 0, 0), (0, 0, 0.1), 20.0, bins=12)
eq("骨段外顶点不计覆盖", cov_b, 0.0)
truth("骨段外 n=0", n_b == 0)
truth("axial_margin 相对骨长", abs(bc.axial_margin(0.1) - 0.025) < 1e-9 and abs(bc.axial_margin(0.04) - 0.01) < 1e-9)
truth("FAR 半径相对可达", bc.cover_verdict(1.0, 90.0, radius_mm=110.0) == "FAR")
truth("FAR 半径相对边界", bc.cover_verdict(1.0, 80.0, radius_mm=110.0) == "COVERED")
truth("不传半径保持旧 150 门限", bc.cover_verdict(1.0, 150.0) == "COVERED")

def stack(zs=(0.02, 0.05, 0.08), deg0=0.0, deg1=360.0, r=0.028, nseg=48):
    out = []
    for z in zs:
        for i in range(nseg):
            a = math.radians(deg0 + (deg1 - deg0) * i / nseg)
            out.append((r * math.cos(a), r * math.sin(a), z))
    return out

fld = bc.coverage_field(stack(), H, T, R, bins=12)
eq("覆盖场-满圈最小", fld["slice_min"], 1.0)
truth("覆盖场三段", len(fld["slice_cover"]) == 3)
fld2 = bc.coverage_field(stack(deg0=0, deg1=180), H, T, R, bins=12)
truth("覆盖场-半圈每片 ~0.5", all(0.4 <= c <= 0.6 for c in fld2["slice_cover"]))
truth("覆盖场落盘字段", "slice_cover" in src and "slice_min" in src)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 30 项")

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
