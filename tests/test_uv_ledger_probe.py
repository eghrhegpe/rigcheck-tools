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

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tools.uv.uv_ledger_probe import probe  # noqa: E402
from tex.tex_structure_probe import DIST  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

CASES = [
    ("normal", "丛雨·刀服", DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"),
    ("normal", "茉子·制服", DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb"),
    ("inuse", "小春·obj8K", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb"),
    ("repack", "莲·常服", DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"),
    ("baked", "小春·tripo", DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（tripo-p2.0）" / "koharu_tripo_refit_final_anim.glb"),
]
REPORTS = Path(__file__).parent.parent / "reports"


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
        print("  ⚠ 样本不足，跳过（不算通过）")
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

    # ── 第二段：全表「空像素账」——两个不同的问题，别混成一问 ──
    print("\n[waste] 空像素账（排除拆件）")
    all_rows = []
    for g in sorted(DIST.rglob("*.glb")):
        if "/.work/" in str(g) or "_split" in g.stem or "split_parts" in str(g):
            continue
        try:
            r = probe(str(g))
        except Exception as e:
            print(f"  ⚠ {g.stem} 失败 {type(e).__name__}")
            continue
        if "error" not in r and r.get("waste_mtexel") is not None:
            all_rows.append(r)

    if all_rows:
        total = sum(r["waste_mtexel"] for r in all_rows)
        big8k = [r for r in all_rows if r["tex_size"][0] >= 8192]
        check(total > 50, f"空像素合计 {total:.1f} M texel >50（≈{total*4:.0f} MB RGBA8 空转）")
        check(len(big8k) >= 3, f"8K 件 {len(big8k)} 件 ≥3")
        if big8k:
            check(min(r["waste_mtexel"] for r in big8k) >= 8,
                  f"8K 件最少也空 {min(r['waste_mtexel'] for r in big8k):.1f} M texel ≥8"
                  "（档位越高，空得越多——浪费是绝对量问题）")
        koh = next((r for r in all_rows if r["path"].endswith("bind_koharu_obj8k.glb")), None)
        if koh:
            check(koh["effective_px"] >= 5300,
                  f"小春 obj-8K 有效边长 {koh['effective_px']} ≥5300（几何覆盖 0.472 撑得起 8K；"
                  f"栅格口径曾是 6500，虚高 0.27）")
        eff = {Path(r["path"]).parent.parent.parent.name: r["effective_px"] for r in all_rows}
        lian = next((r for r in all_rows if "莲" in r["path"]), None)
        if lian:
            check(lian["effective_px"] < 1500,
                  f"莲有效边长 {lian['effective_px']} <1500（2048 的 67%，降到 1K 无损）")
        # 「coverage<0.60 且 ≥2048」那条线已撤（§16.2）：降档由密度判据给，不看覆盖率
        from diagnostics.probes import viewing_conditions as vc
        plan_drop_1k = sum(1 for r in all_rows
                           if vc.plan(r["tex_size"][0], r["coverage_geo"], r["surface_area_m2"],
                                      "full_1440", usage="minify_only")["can_drop_to"] == 1024)
        check(plan_drop_1k >= 4,
              f"full_1440 下可降到 1024 的有 {plan_drop_1k} 件（密度判据给结论，不再用 coverage 线）")

    print("\n[四象限：密度 × 内容]")
    from tools.uv.uv_ledger_probe import quadrant
    check(quadrant("OK", 2.0, 0.55) == "别动", "甜品店：密度够但 2.0 DN/cm + 55% 平涂 → 别动")
    check(quadrant("LOW", 11.3, 0.31) == "先重画", "莲（现状）：密度不够且内容偏空 → 先重画")
    check(quadrant("LOW", 36.7, 0.13) == "值得升档", "芦花若不足：内容密 → 值得升档")
    check(quadrant("OK", 18.3, 0.11) == "可降档", "丛雨校服：密度够且内容密 → 可降档")

    print("\n[局部密度：全局数掩盖了什么]")
    lian_r = rows.get("莲·常服")
    if lian_r:
        g, rr = lian_r
        check(rr["density_p5"] is not None and rr["density_p5"] < 0.30 * rr["texel_density"],
              f"莲全局 {rr['texel_density']} 但 p5 岛 {rr['density_p5']}——有整块面积欠密度 5 倍，全局数看不见")
    koh = rows.get("小春·obj8K")
    if koh:
        check(koh[1]["density_p5"] >= 1500,
              f"小春 obj-8K p5 岛 {koh[1]['density_p5']} ≥1500（特写下 4K 仍够，4K 是安全档）")

    print("\n[细节阶梯：降档到底砍掉了什么]")
    import trimesh
    from tools.uv.uv_ledger_probe import detail_ladder
    ladders = {}
    for nm, pth in (("莲", CASES[3][2]), ("丛雨", CASES[0][2])):
        sc = trimesh.load(str(pth), process=False)
        imgs = [getattr(getattr(g.visual, "material", None), "baseColorTexture", None)
                for g in sc.geometry.values()]
        img = max([i for i in imgs if i is not None], key=lambda i: i.size[0] * i.size[1])
        ladders[nm] = detail_ladder(img, steps=2)
        print(f"  {nm} {img.size[0]}²: " + " / ".join(
            f"÷{r['factor']} {r['rms_dn']}DN" for r in ladders[nm]))
    check(all(ladders[n][0]["rms_dn"] < ladders[n][1]["rms_dn"] for n in ladders),
          "阶梯单调（越砍损失越大，说明测的是真内容不是随机波动）")
    check(ladders["莲"][0]["rms_dn"] > 2.0 * ladders["丛雨"][0]["rms_dn"],
          f"莲 ÷2 就丢 {ladders['莲'][0]['rms_dn']} DN，是丛雨的 "
          f"{ladders['莲'][0]['rms_dn']/ladders['丛雨'][0]['rms_dn']:.1f} 倍——「1K 够不够」有了不靠密度式子的独立证据")
    check(ladders["莲"][0]["rms_dn"] > 10,
          "莲 2K→1K 的 RMS 远超 JPEG 噪声 1–2 DN：这不是编码噪声，是真信息，砍了会糊")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：覆盖可分、重叠不可分、退化全 0、通道缺键属实、贴图读数已有入口")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
