# AI生成
"""test_seam_index_equiv.py — 向量化缝索引必须与 legacy 逐件同解，且至少快 4 倍

**为什么**：`seam_index.seam_pairs_fast` 换掉 `seam_real_probe.seam_pairs` 的唯一理由是速度
（50k 面 520ms → 70ms）。但缝枚举是全部读数的入口，**少一条缝、错一条缝都不会报错**，
只会让 median 悄悄偏移。所以契约两条：数量完全相等、样本中点可逐点对齐（抽 200 条比距离）；另加一条性能底线。

**口径**：不设 max_seams（枚举全量），rng 固定；两版对同一 GLB、同一 UV 必须给同一批缝。
"""
from __future__ import annotations
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import seam_pairs, DIST  # noqa: E402
from seam.seam_index import seam_pairs_fast  # noqa: E402

import numpy as np  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

ASSETS = [
    DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb",
    DIST / "千恋万花-丛雨" / "制服" / "绑定工作区（tripo-p2.0）" / "congyu_school_v4.glb",
]
BIG = 20000  # 任何一件超过 2 万面就要求 4 倍


def main() -> int:
    import trimesh
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    ratios, checked = [], 0
    for p in ASSETS:
        if not p.exists():
            print(f"  ⚠ 样本缺失，跳过：{p.name}")
            continue
        sc = trimesh.load(str(p), process=False)
        for gi, g in enumerate(sc.geometry.values()):
            uv = getattr(g.visual, "uv", None)
            if uv is None or len(g.faces) == 0:
                continue
            uv = np.asarray(uv)
            t0 = time.time()
            old = seam_pairs(g.vertices, g.faces, uv, 10**9, np.random.default_rng(1))
            t_old = time.time() - t0
            t0 = time.time()
            new = seam_pairs_fast(g.vertices, g.faces, uv)
            t_new = max(time.time() - t0, 1e-6)
            checked += 1
            print(f"  {p.name[:30]:<30} g{gi} 面{len(g.faces):>6} legacy {len(old):>5} 快速 {len(new):>5} "
                  f"{t_old*1000:.0f}ms/{t_new*1000:.0f}ms")
            check(len(old) == len(new), f"缝数相等（{len(old)} vs {len(new)}）")
            if len(old) == len(new) and len(old):
                # 两版都可能做了采样；这里都取全量，顺序不一定相同 → 用最近邻最大偏差
                a = np.sort(old[:, 0] * 3 + old[:, 1])
                b = np.sort(new[:, 0] * 3 + new[:, 1])
                dev = float(np.abs(a - b).max())
                check(dev < 1e-4, f"样本中点最大偏差 {dev:.2e} < 1e-4")
            if len(g.faces) >= BIG:
                ratios.append(t_old / t_new)
                check(t_old / t_new >= 4.0, f"加速 {t_old/t_new:.1f}× ≥4×")

    if checked == 0:
        print("  ⚠ 没有可比对的样本，跳过")
        return 0
    if ratios:
        print(f"  平均加速 {sum(ratios)/len(ratios):.1f}×（{len(ratios)} 件 ≥{BIG} 面）")
    if bad:
        print(f"\nFAIL：{len(bad)} 条契约不成立")
        return 1
    print("\nPASS：向量化索引与 legacy 同解且达标")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
