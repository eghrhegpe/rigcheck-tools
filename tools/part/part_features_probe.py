# -*- coding: utf-8 -*-
"""part_features 的语义量对拍与攻击（只读，不写盘，不需要 Blender）。

`features_for` 里有两类量：
  A. 直接从坐标算的（bbox / zspan / xspan）—— 算术上自证，错不了；
  B. **语义量**（crosses_mid / side）—— 靠阈值和均值猜"这件在左还是右、是否跨中线"，
     这类才可能"能跑但结论错"，也正是 part_roles 做语义判定的输入。

本工具给 B 类造带真值的合成件：
  真值 = 由点的几何分布直接定义（是否真有 x<0 与 x>0 的成分；重心在哪一侧）。

攻击面按"破坏力 × 命中概率"：
  P0 尺度不变性（0.001m 与 100m 的同一件）
  P0 跨中线件被强行判成 L/R（躯干/头没有左右可言）
  P0 顶点密度把 side 带偏（左件但多数顶点在右）
  P1 H=0 / 单点 / 退化
  P2 权重全 0 / 负权重
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import types

import numpy as np

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
sys.modules.setdefault("bpy", types.ModuleType("bpy"))   # 只要模块能 import；几何不碰 bpy

from tools.part import part_features as PF  # noqa: E402  分层后真源在 part/


# ---------- 最小 Blender 对象替身 ----------

class _Mat:
    def __init__(self, m=None):
        self.m = np.array(m if m is not None else np.eye(4), float)

    def __matmul__(self, v):
        return (self.m @ np.append(np.asarray(v, float), 1.0))[:3]


class _Group:
    def __init__(self, i, w):
        self.group, self.weight = i, w


class _Vert:
    def __init__(self, co, groups=()):
        self.co = np.asarray(co, float)
        self.groups = list(groups)


class _Data:
    def __init__(self, verts):
        self.vertices = verts


class _Mesh:
    def __init__(self, name, pts, weights=None, groups=("spine",)):
        """pts: (N,3)；weights: (N,G) 或 None。"""
        self.name = name
        self.matrix_world = _Mat()
        vs = []
        if weights is None:
            weights = np.zeros((len(pts), 1))
        for p, row in zip(pts, weights):
            vs.append(_Vert(p, [_Group(i, float(w)) for i, w in enumerate(row) if w != 0]))
        self.data = _Data(vs)
        self.vertex_groups = [types.SimpleNamespace(index=i, name=n) for i, n in enumerate(groups)]


def _box(cx, cy, cz, sx, sy, sz, n=200):
    """长方体表面的确定性点云。"""
    rng = np.random.default_rng(20261212)
    pts = rng.uniform([-0.5, -0.5, -0.5], [0.5, 0.5, 0.5], size=(n, 3))
    pts = pts * [sx, sy, sz] + [cx, cy, cz]
    return pts


def truth_side(pts):
    """side 的**契约**不是"居中件给 M"：part_roles 对 crosses_mid 的件会强制归一为 L
    （两侧全给实测更差 2.72× vs 1.72×，见 part_roles.py 注释）。
    所以这里只要求：非跨中线件的 side 与 bbox 中心一致。跨中线件不判 side。"""
    x = pts[:, 0]
    if x.min() < 0 < x.max():
        return "ANY"
    return "L" if (x.min() + x.max()) / 2 > 0 else "R"


# ---------- 攻击用例 ----------

def case_scale_mid():
    """P0：同一件跨中线的躯干，尺度 1 / 0.001 / 100。真值都是 crosses_mid=True。"""
    out = []
    for s in (1.0, 0.001, 100.0):
        pts = _box(0, 0, 0, 0.4 * s, 0.2 * s, 0.6 * s)
        out.append((f"torso@{s}", pts, None, True))
    return out


def case_side_density():
    """P0：左件，但 95% 顶点挤在中线右侧 —— mean 会被带走。真值 L（bbox 在右）？"""
    rng = np.random.default_rng(7)
    dense = rng.uniform([0.001, -0.05, -0.5], [0.02, 0.05, 0.5], size=(950, 3))   # 靠中线右侧，密集
    sparse = rng.uniform([0.10, -0.05, -0.2], [0.14, 0.05, 0.2], size=(50, 3))    # 真正的外侧
    pts = np.vstack([dense, sparse])
    return [("left_arm_dense", pts, None, True)]


def case_mid_parts():
    """P0：头/躯干/裙这类居中件，side 不该给 L/R。"""
    return [("head", _box(0, 0, 1.6, 0.18, 0.16, 0.22), None, True),
            ("skirt", _box(0, 0, 1.0, 0.36, 0.24, 0.30), None, True)]


def case_zero_h():
    """P1：身高 H=0（调用方传错）→ zspan 除零。"""
    return [("h0", _box(0, 0, 0, 0.2, 0.2, 0.2), None, True)]


def case_single_point():
    """P1：单顶点件。"""
    return [("dot", np.array([[0.02, 0.0, 1.0]]), None, True)]


def case_all_same():
    """P1：全部顶点重合（导出器塌缩）。"""
    return [("collapsed", np.zeros((30, 3)), None, True)]


def case_zero_weights():
    """P2：权重全 0 → top_bones 的比例应该都是 0，而不是 NaN。"""
    pts = _box(0.1, 0, 1.0, 0.1, 0.1, 0.3)
    w = np.zeros((len(pts), 2))
    return [("w0", pts, w, True)]


def case_negative_weight():
    """P2：负权重（不该出现，但要能说明）。"""
    pts = _box(0.1, 0, 1.0, 0.1, 0.1, 0.3)
    w = np.full((len(pts), 1), -1.0)
    return [("wneg", pts, w, False)]


ATTACKS = [
    ("P0", "跨中线件 × 尺度 1/0.001/100", case_scale_mid),
    ("P0", "左件但 95% 顶点挤在右侧", case_side_density),
    ("P0", "头/裙这类居中件的 side", case_mid_parts),
    ("P1", "H=0", case_zero_h),
    ("P1", "单顶点", case_single_point),
    ("P1", "顶点全重合", case_all_same),
    ("P2", "权重全 0", case_zero_weights),
    ("P2", "负权重", case_negative_weight),
]


def _run_one(name, pts, weights, H, bones=("spine", "arm_L", "arm_R")):
    m = _Mesh(name, pts, weights, groups=list(bones))
    return PF.features_for(m, H, set(bones))


def run():
    rows = []
    for pri, label, fn in ATTACKS:
        try:
            items = fn()
        except Exception as e:                              # noqa: BLE001
            rows.append({"pri": pri, "case": label, "item": "-", "verdict": f"用例构造失败 {e}"})
            continue
        for name, pts, w, _unused in items:
            H = 0.0 if "h0" in name else 1.7
            try:
                t0 = time.time()
                f = _run_one(name, pts, w, H)
                ms = (time.time() - t0) * 1000
                if f is None:
                    rows.append({"pri": pri, "case": label, "item": name,
                                 "side": "-", "cross": "-", "verdict": "返回 None"})
                    continue
                exp = truth_side(pts)
                exp_cross = bool(pts[:, 0].min() < 0 < pts[:, 0].max())
                rows.append({"pri": pri, "case": label, "item": name,
                             "side": f.get("side"), "cross": f.get("crosses_mid"),
                             "zspan": f.get("zspan"), "ms": round(ms, 2),
                             "exp_side": exp, "exp_cross": exp_cross})
            except Exception as e:                          # noqa: BLE001
                rows.append({"pri": pri, "case": label, "item": name,
                             "side": "-", "cross": "-", "verdict": f"CRASH {type(e).__name__}: {e}"[:90]})
    return rows


def verdict(r):
    if "verdict" in r:
        return "红(崩溃)" if "CRASH" in r["verdict"] else "红(未返回)"
    if r.get("exp_cross") is not None and r.get("cross") != r["exp_cross"]:
        return "红(跨中线)"
    if r["exp_side"] == "ANY":
        return "绿"                       # 跨中线件的 side 由 part_roles 归一，不在此判
    if r["exp_side"] in ("L", "R") and r.get("side") != r["exp_side"]:
        return "红(侧别错)"
    return "绿"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="part_features_probe")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = run()
    for r in rows:
        r["verdict"] = verdict(r)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    hdr = f"{'优先级':7}{'件':20}{'side':6}{'跨中线':7}{'zspan':>9}  判"
    print(hdr)
    print("-" * 74)
    for r in rows:
        print(f"{r['pri']:7}{r['item'][:18]:20}{str(r.get('side','-')):6}"
              f"{str(r.get('cross','-')):7}{str(r.get('zspan','-')):>9}  {r['verdict']}")
    reds = [r for r in rows if r["verdict"].startswith("红")]
    print(f"\n{len(reds)}/{len(rows)} 条红")
    for r in reds:
        print(f"  × [{r['pri']}] {r['item']}：{r['verdict']}"
              f"（side={r.get('side')} cross={r.get('cross')} 期望 side={r.get('exp_side')} cross={r.get('exp_cross')}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
