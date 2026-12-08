# AI生成
"""test_resolution_plan.py — 观看条件、浪费/有损两判据、多档位重打包的契约

**这一轮要钉住的四件事**（每条都对应一个"之前靠感觉"的决策）：

1. 观看条件可算：556 / 785 / 1571 px/m 三个预置，都是"屏幕像素 × 占屏 ÷ 身高"的除法。
2. **我上一轮说"莲 1369 有效边长，降到 1K 无损"是错的**：按密度算，1K 重打包 666 px/m
   < 785（1440p 全身），不够。判据从 coverage 阈值换成密度后，自己的结论被推翻一次。
3. 浪费与有损是两条独立判据：小春 obj-8K 覆盖 0.74（浪费 17.3M）但密度 6255（8K 富余），
   两条判据分别说"该降"和"可降到 4K"——用一个 coverage 阈值永远得不到这个组合。
4. 重打包三档：coverage 随档位升（gutter 相对变便宜）、spread 随档位降（小岛被 gutter 压得更多）、
   岛占比漂移在 1K 达 12.8%——**spread 不是"对缩放免疫"**（我先验猜错），只是漂移远小于坏件量级。
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
import viewing_conditions as vc  # noqa: E402
import repack_scale_probe as rp  # noqa: E402

ensure_utf8_stdio()


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    print("[观看条件]")
    cfg = vc.load()
    for p in ("hud_1080", "full_1440", "close_1440"):
        pr = cfg["presets"][p]
        calc = pr["screen_h"] * pr["char_frac"] / cfg["character_height_m"]
        check(abs(calc - vc.px_per_m(p)) < 0.5, f"{p} = {vc.px_per_m(p):.0f} px/m（配置与除法一致）")
    check(vc.px_per_m("close_1440") > vc.px_per_m("full_1440") > vc.px_per_m("hud_1080"),
          "预置单调：hud < full < close")

    print("\n[莲：1K 到底够不够]")
    tex, cov, area = 2048, 0.45, 1.25
    pl = vc.plan(tex, cov, area, "full_1440")
    check(pl["verdict"] == "OK", f"莲 2048 覆盖 0.45 → 密度 {pl['texel_density']:.0f} ≥ 785")
    check(pl["can_drop_to"] == 2048, "莲不能降到 1K（上一轮「1K 无损」被密度判据推翻）")
    check(pl["required_tex"] > 1024, f"保住 785 需要 {pl['required_tex']} ≥1024 边长")
    # 重打包后 1K 仍不够：覆盖率提高也补不回 2× 边长的差
    cov_1k_repack = 0.529
    check(vc.density(1024, cov_1k_repack, area) < 785,
          f"即使紧密重打包，1024 档 {vc.density(1024, cov_1k_repack, area):.0f} px/m 仍 <785")

    print("\n[浪费 vs 有损：两条判据独立]")
    pl8k = vc.plan(8192, 0.74, 1.27, "close_1440")
    check(pl8k["waste_mtexel"] > 10, f"小春 8K 空 {pl8k['waste_mtexel']:.1f} M texel（浪费判据：该降）")
    check(pl8k["can_drop_to"] == 4096,
          f"但密度 {pl8k['texel_density']:.0f} 富余 → 可降到 4096（有损判据：降到 4K 为止）")
    check(pl8k["can_drop_to"] < 8192 and pl8k["waste_mtexel"] > 10,
          "两判据给出不同结论（降 vs 降多少）——用一个 coverage 阈值做不到")

    print("\n[多档位重打包：莲]")
    r = rp.run_one("莲·常服", rp.DEFAULT_CASES["莲·常服"])
    rows = {x["res"]: x for x in r["rows"]}
    check(all(x["islands"] == rows[4096]["islands"] for x in r["rows"]),
          f"三档岛数一致 = {rows[4096]['islands']}（打包没按档位重排岛）")
    check(rows[1024]["coverage"] < rows[2048]["coverage"] < rows[4096]["coverage"],
          f"覆盖随档位升 {rows[1024]['coverage']:.3f} < {rows[2048]['coverage']:.3f} < {rows[4096]['coverage']:.3f}")
    check(rows[1024]["spread"] > rows[2048]["spread"] > rows[4096]["spread"],
          f"spread 随档位降 {rows[1024]['spread']:.2f} > {rows[2048]['spread']:.2f} > {rows[4096]['spread']:.2f}"
          "（先验「对缩放免疫」被证伪）")
    check(rows[1024]["island_frac_p50_drift"] > 0.10,
          f"1K 岛占比漂移 p50 = {rows[1024]['island_frac_p50_drift']:.3f} >0.10"
          "（固定 4 texel gutter 在小岛上传导为相对尺度重排）")
    check(rows[2048]["island_frac_p50_drift"] < 0.05,
          f"2K 漂移降到 {rows[2048]['island_frac_p50_drift']:.3f} <0.05（2K 档保尺度可用）")
    check(rows[1024]["spread"] / rows[4096]["spread"] < 1.5,
          "档位引起的 spread 漂移 <1.5x，而坏件/好件差 38x（423 vs 11）→ 单阈值仍可用，只需留裕度")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：观看条件可算、莲 1K 不够（自我推翻）、浪费/有损两判据独立、重打包三档规律成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
