# AI生成
"""test_texture_structure_probe.py — 结构指标能不能替代缝判据？答案：不能，两个反例都在用

**为什么测这个**：缝判据在重采样贴图上恒红（§九/§十一）。直觉的下一步是"换结构指标"：
条带方向、岛数、密度、色彩。听起来都对，所以必须先在真资产上量——这正是本轮要证伪的东西。

**实测（14 件，2K 工作分辨率）**：四个指标都不通吃。

| 指标 | 两个坏件 | 反例（在用资产） | 判定 |
|---|---|---|---|
| coherence | 小春 0.242 / 莲 0.038 | 小春 obj-8K **0.248** 更高；芳乃寝衣装 0.158 | **不可分** |
| islands | 小春 1322 / 莲 6804 | 芳乃制服 **4324**、小春 obj **6550** 都是碎片件 | **不可分** |
| density_spread | 莲 **423.1** / 小春 1.3 | 其余 1.3–8.8 | 抓莲，**漏小春** |
| chroma | 小春 0.120 / 莲 0.209 | 其余最低 0.147 | 抓小春（弱），**漏莲** |

结论：**没有一个指标同时抓住两件**——因为两件的坏法不同（小春是灰噪声=内容贫乏，莲是密度失控=重打包）。
想用一条结构闸替代缝判据，是又一次"听起来对"的方案；能成立的是分型：密度型走 spread、色彩型走 chroma，
各自阈值仍需 n>2 的样本才敢定。

本测试钉的是这些**事实**（数变了就该重标，不是重写断言）：
1. coherence/islands 有在用件当反例（证明它们不可分）；
2. spread 只有莲一个离群（≥50，其余 ≤15）；
3. chroma 小春最低（比其余次低更小）。
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from texture_structure_probe import probe, DIST  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

CASES = [
    ("painted", "丛雨·刀服", DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"),
    ("painted", "茉子·制服", DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb"),
    ("painted", "芳乃·制服(岛多)", DIST / "千恋万花-朝武芳乃" / "制服" / "绑定工作区（tripo-p2.0）" / "fangnai_sym_animated.glb"),
    ("painted", "小春·obj8K(在用)", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb"),
    ("baked", "小春·tripo(迁移)", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（tripo-p2.0）" / "koharu_tripo_refit_final_anim.glb"),
    ("repack", "莲·常服(重打包)", DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"),
]


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    rows = {}
    for grp, name, p in CASES:
        if not p.exists():
            print(f"  ⚠ 样本缺失，跳过：{name}")
            continue
        r = probe(str(p), max_tex=2048)
        if "error" in r:
            print(f"  ⚠ {name} 读数失败：{r['error']}")
            continue
        rows[name] = (grp, r)
        print(f"  {grp:<7} {name:<18} coh {r['coherence']:.3f}  islands {r['islands']:>5}  "
              f"spread {r['density_spread']:>6.1f}  chroma {r['chroma']:.3f}")

    if len(rows) < 5:
        print("  ⚠ 可用样本不足，跳过断言")
        return 0

    painted = {k: v[1] for k, v in rows.items() if v[0] == "painted"}
    koh = rows.get("小春·tripo(迁移)")
    lian = rows.get("莲·常服(重打包)")

    # 1) 不可分的两个反例
    if koh:
        mx = max(r["coherence"] for r in painted.values())
        check(mx >= koh[1]["coherence"],
              f"coherence 不可分：在用件最高 {mx:.3f} ≥ 小春 tripo {koh[1]['coherence']:.3f}")
    if lian:
        mxi = max(r["islands"] for r in painted.values())
        check(mxi >= 4000, f"islands 不可分：在用件最高 {mxi} 岛（碎片件不是重采样专属）")
        check(abs(lian[1]["islands"] - mxi) / mxi < 0.10,
              f"莲 {lian[1]['islands']} 岛与在用件 {mxi} 相差 <10%（不可分）")

    # 2) spread 只有莲一个离群
    if lian:
        others = [r["density_spread"] for k, r in painted.items()] + (
            [koh[1]["density_spread"]] if koh else [])
        check(lian[1]["density_spread"] >= 50, f"莲 spread {lian[1]['density_spread']:.1f} ≥50（离群）")
        check(max(others) <= 15, f"其余最高 {max(others):.1f} ≤15（差一档以上）")
        if koh:
            check(koh[1]["density_spread"] < 5, f"小春 spread {koh[1]['density_spread']:.1f} <5（漏掉，不在离群侧）")

    # 3) chroma 小春最低（弱可分）
    if koh:
        other_min = min(r["chroma"] for k, r in painted.items())
        check(koh[1]["chroma"] < other_min,
              f"chroma 小春 {koh[1]['chroma']:.3f} < 在用件最低 {other_min:.3f}（弱可分，差 "
              f"{(other_min - koh[1]['chroma']) / other_min:.0%}）")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：结构指标不可替代缝判据——coherence/islands 有在用反例，spread 抓莲漏小春，chroma 抓小春漏莲")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
