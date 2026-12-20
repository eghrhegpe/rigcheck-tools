# -*- coding: utf-8 -*-
"""test_weight_util.py — 逐顶点权重读法的判据（纯 python，不开 Blender）

    python3 _rigcheck/test_weight_util.py

钉住三件旧实现里容易改坏的事：
① 并列取先出现的那个（`>` 而非 `>=`）；
② 权重 0 的组不算「主导」（初始阈值 0.0）；
③ allow 过滤后，被排除的组不能继续抢主导权（莲的 SEL_Hair 事故）。
"""
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from tools.weight.weight_util import chain_weight, dominant  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()


def vert(i, *pairs):
    return SimpleNamespace(index=i, groups=[SimpleNamespace(group=g, weight=w) for g, w in pairs])


def main() -> int:
    bad = 0
    names = ["DEF-thigh.L", "DEF-shin.L", "SEL_Hair"]
    verts = [
        vert(0, (0, 0.6), (1, 0.4)),          # 主导 thigh
        vert(1, (1, 0.7), (0, 0.3)),          # 主导 shin
        vert(2, (0, 0.5), (1, 0.5)),          # 并列 → 取先出现的 thigh
        vert(3, (2, 1.0)),                    # 只有选区组
        vert(4, (0, 0.0), (1, 0.0)),          # 全 0 → 无主导
    ]
    dom = dominant(names, verts)
    cases = [
        ("主导 thigh", int(dom[0]), 0),
        ("主导 shin", int(dom[1]), 1),
        ("并列取先出现", int(dom[2]), 0),
        ("选区组", int(dom[3]), 2),
        ("全 0 无主导", int(dom[4]), -1),
        ("allow 排除选区组", int(dominant(names, verts, allow=["DEF-thigh.L", "DEF-shin.L"])[3]), -1),
    ]
    w = chain_weight(names, verts, lambda n: n.startswith("DEF-"))
    cases += [
        ("链权重和 thigh+shin", round(float(w[2]), 3), 1.0),
        ("链权重和 排除选区", round(float(w[3]), 3), 0.0),
    ]
    for name, got, want in cases:
        if got != want:
            bad += 1
            print(f"  [FAIL] {name}: got={got!r} want={want!r}")
        else:
            print(f"  [OK] {name}")
    print(f"判词: {'WEIGHTUTIL_FAIL' if bad else 'WEIGHTUTIL_OK'} ({len(cases) - bad}/{len(cases)})")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
