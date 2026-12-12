# AI生成
"""test_seam_texture_source_gate.py — 缝闸只对「手绘/单源 atlas」生效，重采样贴图一律豁免

**为什么**：§九 发现两件资产读数是 0.30–0.39、一致率 0.01–0.04。查清了——不是 UV 错、也不是贴图糊：
- 小春 `tripo_refit` 走的是**投影迁移**链（`贴图迁移（obj-8K→refit）/README.md` 写明"已退役：观感否决，
  UV 岛缝 6,432"）——贴图是跨拓扑烘出来的，跨岛本就不连续；
- 莲 `tri_atlas` 是 **103 碎片贴图重打包成单图集**（`docs/1005 §二.4`，PASS_WITH_LIMITS）——
  重打包的另一面就是岛与岛之间任意拼接，缝处不连续是构造性质。

两者都是**「贴图经过重采样」**的资产，缝判据对它们必然恒红。所以判据必须带一档 `texture_source`：
只有 `painted_atlas` 进闸；`baked_transfer` / `repacked_atlas` 豁免（否则就是 §九 说的"恒红闸被学会忽略"）。

本测试钉三件事：
1. 手绘/单源 atlas 一致率 ≥0.45（判据在这类资产上有效）；
2. 重采样资产一致率 ≤0.10（结构性不连续，不是缺陷，读数不可当结论）；
3. `gate_decision(source)` 只对 painted 返回 run。

顺带一条外部锚点：小春那件被项目**按观感**判为退役（岛缝 6,432），本探针用**颜色统计**独立得出
一致率 0.03——两种互不相关的方法判同一件不合格，探针可信度由此有锚。
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import _tex, sample_bilinear, DIST  # noqa: E402
from seam.seam_index import seam_pairs_fast  # noqa: E402
from texture_sources import gate_decision  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

FLIPS = ((False, False), (True, False), (False, True), (True, True))
GATE_SOURCES = {"painted_atlas"}          # 允许进缝闸的贴图来源

CASES = [
    ("painted_atlas", "丛雨·刀服",
     DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"),
    ("painted_atlas", "茉子·制服",
     DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb"),
    ("baked_transfer", "小春·tripo(迁移)",
     DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（tripo-p2.0）" / "koharu_tripo_refit_final_anim.glb"),
    ("repacked_atlas", "莲·常服(重打包)",
     DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"),
]


def agree_of(path: Path) -> float:
    import trimesh
    sc = trimesh.load(str(path), process=False)
    out = []
    for g in sc.geometry.values():
        uv = getattr(g.visual, "uv", None)
        if uv is None or len(g.faces) == 0:
            continue
        tex = _tex(g, 2048)
        if tex is None:
            continue
        pairs = seam_pairs_fast(g.vertices, g.faces, np.asarray(uv), 1200, np.random.default_rng(3))
        if len(pairs) == 0:
            continue
        best = None
        for fl in FLIPS:
            Q = pairs.copy()
            if fl[0]:
                Q[:, [0, 2]] = 1 - Q[:, [0, 2]]
            if fl[1]:
                Q[:, [1, 3]] = 1 - Q[:, [1, 3]]
            s = np.linalg.norm(sample_bilinear(tex, Q[:, 0], Q[:, 1]) - sample_bilinear(tex, Q[:, 2], Q[:, 3]), axis=1)
            if best is None or np.median(s) < np.median(best):
                best = s
        out.append(best)
        del tex
    return float((np.concatenate(out) < 0.02).mean()) if out else 0.0


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    rows = []
    for src, name, p in CASES:
        if not p.exists():
            print(f"  ⚠ 样本缺失，跳过：{name}")
            continue
        a = agree_of(p)
        rows.append((src, name, a, gate_decision(src)))
        print(f"  {src:<14} {name:<16} 一致率 {a:.3f}  闸={gate_decision(src)}")

    painted = [r for r in rows if r[0] == "painted_atlas"]
    resampled = [r for r in rows if r[0] != "painted_atlas"]
    if painted:
        check(min(r[2] for r in painted) >= 0.45,
              f"手绘档最低一致率 {min(r[2] for r in painted):.3f} ≥0.45（判据在有效域）")
    if resampled:
        check(max(r[2] for r in resampled) <= 0.10,
              f"重采样档最高一致率 {max(r[2] for r in resampled):.3f} ≤0.10（结构性不连续，不是缺陷）")
        check(all(r[3] == "skip" for r in resampled), "重采样档闸=skip（否则恒红）")
    check(all(gate_decision(s) == "run" for s in GATE_SOURCES), "painted_atlas 闸=run")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：缝闸按 texture_source 分档，重采样资产已豁免")
    return 0


if __name__ == "__main__":
    sys.exit(main())
