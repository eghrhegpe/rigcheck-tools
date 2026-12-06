# -*- coding: utf-8 -*-
"""test_head_follow.py — 「头到底跟不跟颈」判据钉住（docs/1003 §十·补）

纯函数测试，不启 Blender。钉的是判词优先级：颈被吃掉的资产不许被「躯干/头自己都正常」
掩盖成 OK —— 这是 2026-12-06 丛雨拆件后才显形的那条（颈 30° → 头 0.00°）。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import head_follow as h  # noqa: E402


def test_ok():
    assert h.verdict(30.0, 30.0, 30.0) == "OK"
    assert h.verdict(25.0, 25.0, 25.0) == "OK"


def test_neck_eaten_first():
    """颈没吃到旋转时，即使躯干和头单独都合格，也必须报 NECK_EATEN。"""
    assert h.verdict(0.0, 30.0, 30.0) == "NECK_EATEN"
    assert h.verdict(24.9, 30.0, 30.0) == "NECK_EATEN"


def test_torso_and_head_regressions():
    """修颈不许把「躯干带不带头」「头还能不能自己转」弄坏。"""
    assert h.verdict(30.0, 20.0, 30.0) == "TORSO_BROKEN"
    assert h.verdict(30.0, 30.0, 20.0) == "HEAD_BROKEN"


def test_rev_pinned():
    assert h.HEAD_FOLLOW_REV == 1


def main():
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for fn in fns:
        fn()
        print(f"ok  {fn.__name__}")
    print(f"\nhead_follow 判据 {len(fns)} 项全过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
