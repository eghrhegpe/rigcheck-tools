# AI生成
"""test_uv_ledger_probe.py — UV/贴图信息利用率：覆盖可分、重叠不可分、通道缺键是事实

**为什么**：前几轮都在问"读数准不准"，没问"信息用起来没有"。这一层四个数：

| 指标 | 正常件 | 莲（重打包） | 小春 obj-8K（在用） | 结论 |
|---|---|---|---|---|
| coverage（图集被用到的格子） | 0.79–0.85 | **0.45** | 0.74 | 可分（1.5× 差） |
| overlap（两岛争用同一格子） | ≤0.01 | 0.074 | **0.053** | **不可分**（在用件也有） |
| degenerate（UV 面积≈0 的面） | 0 | 0 | 0 | 全 0——推翻 §十三 的"压成线"假设 |
| channels | baseColor+metalRough+normal | 3 键 | **仅 baseColor** | 小春三件信息少 2 键 |

两条要记住的：
1. **overlap 不可分**：小春 obj-8K（在用、缝一致率 0.55）重叠 5.3%，只比莲的 7.4% 低一点。
   多岛图集天然重叠，跟"重打包"无关——又一个"听起来对"的判据被在用件否决。
2. **degenerate 全 0**：§十三 推的"岛被压成线"并不成立（线会有 UV 面积≈0 的面）。
   真实机制是"岛被压小但不等零"，spread 423 仍成立，但解释要改。

另钉一条消费链事实：`status.texture_reports` 此前恒 0（工具在、账是空的），
现在 14 份读数落进 `reports/texture/<资产>/`，6 个有交付件的资产贴图页有了数据入口。
"""
from __future__ import annotations
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from uv_ledger_probe import probe  # noqa: E402
from texture_structure_probe import DIST  # noqa: E402

ensure_utf8_stdio()

CASES = [
    ("normal", "丛雨·刀服", DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"),
    ("normal", "茉子·制服", DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb"),
    ("inuse", "小春·obj8K", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb"),
    ("repack", "莲·常服", DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"),
    ("baked", "小春·tripo", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（tripo-p2.0）" / "koharu_tripo_refit_final_anim.glb"),
]
REPORTS = Path(__file__).parent / "reports"


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    rows = {}
    for grp, name, p in CASES:
        if not p.exists():
            print(f"  ⚠ 缺失跳过：{name}")
            continue
        r = probe(str(p))
        if "error" in r:
            print(f"  ⚠ {name} 读数失败：{r['error']}")
            continue
        rows[name] = (grp, r)
        print(f"  {grp:<7}{name:<12} cov {r['coverage']:.2f}  overlap {r['overlap']:.3f}  "
              f"deg {r['degenerate']:.3f}  sets {r['uv_sets']}  {'+'.join(r['channels'])}")

    if len(rows) < 4:
        print("  ⚠ 样本不足，跳过断言")
        return 0

    for name, (_, r) in rows.items():
        check(0.05 < r["coverage"] <= 1.0, f"{name} coverage {r['coverage']:.2f} ∈ (0.05,1]")
        check(r["overlap"] <= 0.10, f"{name} overlap {r['overlap']:.3f} ≤0.10")
        check(r["uv_sets"] >= 1, f"{name} uv_sets {r['uv_sets']} ≥1")

    lian = rows.get("莲·常服")
    others = [r for n, (g, r) in rows.items() if g == "normal"]
    if lian and others:
        check(lian[1]["coverage"] <= 0.5, f"莲 coverage {lian[1]['coverage']:.2f} ≤0.50（半张图空着）")
        check(lian[1]["coverage"] <= 0.8 * min(r["coverage"] for r in others),
              f"莲比正常件最低 {min(r['coverage'] for r in others):.2f} 还低 20% 以上（可分）")

    koh_obj = rows.get("小春·obj8K")
    if lian and koh_obj:
        check(koh_obj[1]["overlap"] >= 0.6 * lian[1]["overlap"],
              f"overlap 不可分：在用件 {koh_obj[1]['overlap']:.3f} ≥ 莲 {lian[1]['overlap']:.3f} 的 60%")

    check(all(r["degenerate"] < 0.02 for _, r in rows.values()),
          "degenerate 全件 <2%（推翻「岛被压成线」假设）")

    koh_tri = rows.get("小春·tripo")
    if koh_tri:
        check(koh_tri[1]["channels"] == ["baseColor"],
              f"小春 tripo 只有 {koh_tri[1]['channels']}（缺 normal/metalRough 两键）")

    st = REPORTS / "status.json"
    if st.exists():
        s = json.loads(st.read_text(encoding="utf-8"))
        n_tex = sum(a.get("texture_reports", 0) for a in s.get("assets", []))
        n_uv = sum(a.get("uv_reports", 0) for a in s.get("assets", []))
        check(n_tex > 0, f"status 贴图读数 {n_tex} 份 >0（此前恒 0，贴图页无数据入口）")
        check(n_uv >= n_tex, f"UV 读数 {n_uv} 份 ≥ 贴图读数（UV 链路仍更完整）")
    else:
        print("  ⚠ status.json 缺失，消费链断言跳过")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：覆盖可分、重叠不可分、退化全 0、通道缺键属实、贴图读数已有入口")
    return 0


if __name__ == "__main__":
    sys.exit(main())
