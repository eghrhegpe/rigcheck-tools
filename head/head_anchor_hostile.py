# -*- coding: utf-8 -*-
"""head_anchor_hostile.py — 对头/脸锚点的对抗性输入攻击矩阵（只读，不写盘）。

排序逻辑：**破坏力 × 命中概率**。先打新代码（chin_valley 的五个阈值刚引入），
再打薄壳契约，最后打零成本但没人测过的形状/类型边界。

每条攻击给出：攻击面、预期行为、实际行为。红 = 找到了漏洞。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
for _p in (_HERE, os.path.join(_HERE, "tests", "fixtures")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from head_anchor_core import anchors, chin_valley, profile  # noqa: E402


# ---------- 几何构造器（不依赖 head_synth，攻击要能独立复现） ----------

def _canvas(h, w, dtype=bool):
    return np.zeros((h, w), dtype), np.zeros((h, w), dtype)


def _ellipse(body, skin, cy, cx, a, b, skin_to=None):
    H, W = body.shape
    yy, xx = np.mgrid[0:H, 0:W]
    m = ((yy - cy) / b) ** 2 + ((xx - cx) / a) ** 2 <= 1
    body |= m
    lim = cy + b if skin_to is None else skin_to
    skin |= m & (yy <= lim)
    return m


def case_arm_contamination():
    """P0：宽发饰把 head_w0 撑大 → 肩线判不出来 → 手臂肤色进入 fmax → 谷底阈值整体失真。"""
    H, W = 400, 400
    body, skin = _canvas(H, W)
    _ellipse(body, skin, cy=90, cx=200, a=40, b=55)          # 头宽 80
    body[20:40, 60:340] = True                                # 夸张发饰，宽 280
    skin[20:40, 60:340] = True                                # 发饰也是肤色（假发/面具）
    body[145:400, 120:280] = True                             # 脖子+躯干
    skin[145:200, 180:220] = True                             # 脖子（窄，20px）
    skin[250:320, 20:380] = True                              # 横伸手臂，宽 360
    return body, skin, dict(truth=145)


def case_arms_same_skin():
    """P0：T-pose 手臂与脸同肤色且靠近肩线，手臂宽度 > 脸宽。"""
    H, W = 400, 400
    body, skin = _canvas(H, W)
    _ellipse(body, skin, cy=100, cx=200, a=45, b=60)
    body[160:400, 140:260] = True
    skin[160:175, 140:260] = True                             # 脖子
    body[175:205, 10:390] = True
    skin[175:205, 10:390] = True                              # 手臂，宽 380 >> 脸宽 90
    return body, skin, dict(truth=160)


def case_long_body():
    """P0：躯干极长（腿占 70%），谷底搜索窗可能跨过肩线。"""
    H, W = 900, 300
    body, skin = _canvas(H, W)
    _ellipse(body, skin, cy=120, cx=150, a=45, b=60)
    body[180:900, 105:195] = True                             # 连到画布底
    skin[180:220, 140:160] = True                             # 短脖子
    return body, skin, dict(truth=180)


def case_grayscale_3d():
    """P1：调用方传 (H,W,3) 的 RGB 掩膜 —— 会不会静默算错而不是清晰报错？"""
    H, W = 240, 240
    b, s = _canvas(H, W)
    _ellipse(b, s, cy=70, cx=120, a=35, b=45)
    b2 = np.repeat(b[:, :, None], 3, axis=2)
    s2 = np.repeat(s[:, :, None], 3, axis=2)
    return b2, s2, dict(truth=None)


def case_list_input():
    """P1：传 list（不是 ndarray）。"""
    H, W = 64, 64
    b, s = _canvas(H, W)
    _ellipse(b, s, cy=25, cx=32, a=14, b=18)
    return b.tolist(), s.tolist(), dict(truth=None)


def case_nan_float():
    """P1：float 掩膜里混 NaN/Inf。**加上身体**——此条只测 NaN，不夹带"特写图"这个变量。"""
    H, W = 240, 200
    b, s = _canvas(H, W)
    _ellipse(b, s, cy=70, cx=100, a=35, b=45)
    b[115:240, 80:120] = True
    s[115:140, 90:110] = True
    bf = b.astype(float)
    bf[70, 100] = np.nan
    bf[71, 100] = np.inf
    return bf, s.astype(float), dict(truth=115)


def case_skin_outside_body():
    """P1：肤色像素出现在身体掩膜之外（抠像边缘常见）。"""
    H, W = 200, 200
    b, s = _canvas(H, W)
    _ellipse(b, s, cy=70, cx=100, a=35, b=45)
    s[150:190, 20:180] = True                                 # 体外一大块肤色
    return b, s, dict(truth=115)


def case_head_only():
    """P0：只有头、没有任何身体（人头特写）。谷底搜索窗不能用全身高算。"""
    H, W = 200, 200
    body, skin = _canvas(H, W)
    _ellipse(body, skin, cy=70, cx=100, a=35, b=45)
    return body, skin, dict(truth=115)


def case_head_only_1px():
    """P2：1 行 / 1 列 的退化掩膜。"""
    return np.ones((1, 50), bool), np.ones((1, 50), bool), dict(truth=None)


def case_full_true():
    """P2：满屏全 True（抠图失败）。"""
    H, W = 128, 128
    return np.ones((H, W), bool), np.ones((H, W), bool), dict(truth=None)


def case_tiny_head():
    """P2：脸只有 6px 宽（远景/缩略图），阈值是否还有意义。"""
    H, W = 160, 160
    body, skin = _canvas(H, W)
    _ellipse(body, skin, cy=60, cx=80, a=3, b=4)
    body[64:160, 74:86] = True
    return body, skin, dict(truth=None)


ATTACKS = [
    ("P0", "宽发饰撑大 head_w0 → 手臂污染 fmax", case_arm_contamination),
    ("P0", "T-pose 手臂与脸同肤色、宽于脸", case_arms_same_skin),
    ("P0", "躯干极长（腿占 70%）", case_long_body),
    ("P1", "(H,W,3) RGB 掩膜", case_grayscale_3d),
    ("P1", "list 输入", case_list_input),
    ("P0", "只有头、无身体（特写）", case_head_only),
    ("P1", "float + NaN/Inf", case_nan_float),
    ("P1", "肤色在身体之外", case_skin_outside_body),
    ("P2", "1 行掩膜", case_head_only_1px),
    ("P2", "满屏全 True", case_full_true),
    ("P2", "6px 微脸", case_tiny_head),
]


def _err(a, truth):
    if truth is None or not a.get("ok"):
        return None
    return int(a["y_chin"]) - truth


def run():
    rows = []
    for pri, name, fn in ATTACKS:
        try:
            body, skin, meta = fn()
            t0 = time.time()
            a = anchors(body, skin, "atk")
            dt = (time.time() - t0) * 1000
            rows.append({"pri": pri, "name": name, "outcome": "ok" if a["ok"] else a["error"],
                         "method": a.get("method"), "y_chin": a.get("y_chin"),
                         "err": _err(a, meta.get("truth")), "ms": round(dt, 1),
                         "crashed": None})
        except Exception as e:                                  # noqa: BLE001
            rows.append({"pri": pri, "name": name, "outcome": "CRASH",
                         "method": None, "y_chin": None, "err": None, "ms": None,
                         "crashed": f"{type(e).__name__}: {e}"[:120]})
    return rows


def verdict(r):
    """判红：崩溃、或给出与真值差 >5px 的数、或多通道静默不报。"""
    if r["crashed"]:
        return "红(崩溃)"
    if r["outcome"] == "P0_SHAPE":
        return "绿(拒判)"                 # 契约错误用码表达，不是崩溃也不是静默
    if r["err"] is None and r["outcome"] not in ("P0_SHAPE",) and r["pri"] == "P0":
        return "红(漏判)"                 # P0 里该判出的图被判不出，比判错更隐蔽
    if r["err"] is not None and abs(r["err"]) > 5:
        return "红(偏差)"
    return "绿"


def main(argv=None):
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(prog="head_anchor_hostile")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = run()
    for r in rows:
        r["verdict"] = verdict(r)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0
    hdr = f"{'优先级':7}{'攻击':38}{'结果':10}{'来源':9}{'偏差':>6}{'耗时':>7}  判"
    print(hdr)
    print("-" * 96)
    for r in rows:
        print(f"{r['pri']:7}{r['name'][:36]:38}{str(r['outcome'])[:9]:10}"
              f"{str(r['method'] or '-')[:8]:9}"
              f"{(r['err'] if r['err'] is not None else '-'):>6}{str(r['ms'] or '-'):>7}  {r['verdict']}")
    reds = [r for r in rows if r["verdict"].startswith("红")]
    print(f"\n{len(reds)}/{len(rows)} 条红")
    for r in reds:
        print(f"  × [{r['pri']}] {r['name']} → {r['crashed'] or r['outcome']} err={r['err']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
