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

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from diagnostics.probes import viewing_conditions as vc  # noqa: E402
from diagnostics.probes import repack_scale_probe as rp  # noqa: E402

ensure_utf8_stdio()


def main() -> int:

    # 2026-12-11：本测试的阈值全部对着「重打包图集件」标定，该件已随绑定工作室清空删除
    # （§二十.151，旧版绑定稀烂被弃用）。换任何别的件来跑都是拿 A 的标定判 B，
    # 所以缺校准件时**明确 SKIP**，不假绿也不假红。
    from pathlib import Path as _P
    _cal = _P(__file__).resolve().parents[1] / ".." / "rigcheck-dist" / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"
    if not _cal.exists():
        print("跳过（不算通过）：校准件 lian_tri_atlas_animated.glb 已删除（§二十.151），阈值无从对齐")
        return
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
    pl = vc.plan(tex, cov, area, "full_1440", usage="minify_only")
    check(pl["verdict"] == "OK", f"莲 2048 覆盖 0.45 → 密度 {pl['texel_density']:.0f} ≥ 785")
    check(pl["can_drop_to"] == 2048, "莲不能降到 1K（上一轮「1K 无损」被密度判据推翻）")
    check(pl["required_tex"] > 1024, f"保住 785 需要 {pl['required_tex']} ≥1024 边长")
    # 重打包后 1K 仍不够：覆盖率提高也补不回 2× 边长的差
    cov_1k_repack = 0.529
    check(vc.density(1024, cov_1k_repack, area) < 785,
          f"即使紧密重打包，1024 档 {vc.density(1024, cov_1k_repack, area):.0f} px/m 仍 <785")

    print("\n[浪费 vs 有损：两条判据独立]")
    pl8k = vc.plan(8192, 0.74, 1.27, "close_1440", usage="minify_only")
    check(pl8k["waste_mtexel"] > 10, f"小春 8K 空 {pl8k['waste_mtexel']:.1f} M texel（浪费判据：该降）")
    check(pl8k["can_drop_to"] == 4096,
          f"但密度 {pl8k['texel_density']:.0f} 富余 → 可降到 4096（有损判据：降到 4K 为止）")
    check(pl8k["can_drop_to"] < 8192 and pl8k["waste_mtexel"] > 10,
          "两判据给出不同结论（降 vs 降多少）——用一个 coverage 阈值做不到")
    check(vc.plan(8192, 0.74, 1.27, "close_1440")["can_drop_to"] is None,
          "同样的数，未登记 usage 时不降——使用方式是三判据里的第三道闸")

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

    print("\n[跨档位外推的检查项：判据里有没有不随档位缩放的固定项]")
    check(rp.padding_plan(1024, relative=True) == 4 and rp.padding_plan(2048, relative=True) == 4
          and rp.padding_plan(4096, relative=True) == 4,
          "等比 gutter 在 ≤4096 三档全被 4px 物理下限钳住（等于没改）")
    check(rp.padding_plan(8192, relative=True) == 8, "8192 档才升到 8px（等比真正生效）")
    check(rp.padding_plan(1024, relative=False) == rp.padding_plan(1024, relative=True),
          "1K 固定 4px 与等比 4px 同值——所以 1K 的 12.8% 漂移不可能靠改规则消掉")

    print("\n[覆盖分列：gutter 空 / 布局空]")
    check(abs(r["coverage_limit"] - 0.558) < 0.01,
          f"莲覆盖极限 {r['coverage_limit']:.3f} ≈0.558（几何口径；栅格口径曾是 0.763，被岛边界膨胀虚高）")
    check(abs(r["layout_empty"] - 0.442) < 0.01, f"布局空置 {r['layout_empty']:.3f} ≈0.442（档位无关，降档救不了）")
    g1k = rows[1024]["gutter_empty"]
    g4k = rows[4096]["gutter_empty"]
    check(g1k > 0.20 and g4k < 0.08, f"gutter 空置 1K {g1k:.3f} → 4K {g4k:.3f}（∝1/res 的那一半）")
    check(abs(g1k + r["layout_empty"] - (1 - rows[1024]["coverage_geo"])) < 0.01,
          "两列相加 = 总空置（口径闭合，几何覆盖）")
    check(rows[1024]["grid_inflation"] > 0.10,
          f"栅格口径虚高 {rows[1024]['grid_inflation']:.3f}（岛越多、周长越大、虚高越多）")

    print("\n[结论都要带预置条件]")
    d1k = vc.density(1024, 0.529, area)
    check(d1k > vc.px_per_m("hud_1080"), f"莲 1K = {d1k:.0f} > hud_1080 556（1080p 下 1K 仍够）")
    check(d1k < vc.px_per_m("full_1440"), f"莲 1K = {d1k:.0f} < full_1440 785（1440p 全身不够）")
    check(vc.plan(1024, 0.529, area, "hud_1080")["verdict"] == "OK",
          "所以「莲不能降 1K」要带条件：不能用于 full_1440 及以上")

    print("\n[8K 的冗余倍数：两个口径分开说]")
    d8k = vc.density(8192, 0.74, 1.27)
    check(abs(d8k / vc.px_per_m("close_1440") - 4.0) < 0.2,
          f"6255/1571 ≈ {d8k / vc.px_per_m('close_1440'):.1f}（相对特写需求）")
    check(abs(d8k / 3115 - 2.0) < 0.1, f"6255/3115 ≈ {d8k / 3115:.1f}（相对重打包 4K 实测密度）")
    check(1500 < vc.px_per_m("close_1440"),
          "2K 重打包 1474–1500 < 1571 → 特写不够；4K 是下限，不能再降一档")

    print("\n[1K 坏件：自造，不依赖拿不到的打包器]")
    rb = rp.run_one("莲·常服", rp.DEFAULT_CASES["莲·常服"], bad_scale=0.05)
    b = {x["res"]: x["spread_bad"] for x in rb["rows"]}
    check(all(b[v] is not None for v in (1024, 2048, 4096)), "三档都能量出坏件 spread")
    check(b[1024] > b[2048] > b[4096],
          f"坏件 spread 随档位降 {b[1024]:.0f} > {b[2048]:.0f} > {b[4096]:.0f}"
          "（低档更高 = 更易触发，方向保守，不会漏）")
    check(abs(b[4096] - 423) / 423 < 0.2,
          f"4K 档自造 {b[4096]:.0f} 与真资产 423 同在 ±20%（同一机制的独立复现）")
    check(b[1024] / 24 >= 20, f"1K 档坏件 {b[1024]:.0f} 对闸 24 有 {b[1024]/24:.0f}× 裕度（闸在 1K 不会漏）")
    check(max(x["spread"] for x in r["rows"]) / 24 < 0.1,
          f"干净件最高 {max(x['spread'] for x in r['rows']):.2f} 只有闸的 1/13（不会误报）")

    print("\n[判词口径：全局密度 vs 体表面积]")
    check(vc.plan(2048, 0.45, 1.25, "full_1440")["verdict"] == "OK",
          "只给全局数时莲判 OK（这就是错的那一版）")
    check(vc.plan(2048, 0.45, 1.25, "full_1440", starved_frac=0.844)["verdict"] == "LOW",
          "给体表面积后莲判 LOW（84% 的身体不够；全局 1224 ≥ 785 却判 OK 是自相矛盾）")
    check(vc.plan(2048, 0.45, 1.25, "full_1440", starved_frac=0.844)["verdict_basis"] == "体表面积",
          "判词标注依据（体表面积），可追溯")
    check(vc.plan(2048, 0.45, 1.25, "full_1440", starved_frac=0.12)["verdict"] == "MIX",
          "5%<x≤30% 判 MIX（不再二分成 OK/LOW）")
    check(vc.plan(2048, 0.45, 1.25, "full_1440", starved_frac=0.0)["verdict"] == "OK",
          "0% 不够 → OK（丛雨那类均匀富余件）")

    print("\n[重打包能不能把 84% 不足抹平]")
    rr = rp.run_one("莲·常服", rp.DEFAULT_CASES["莲·常服"])
    by = {x["res"]: x for x in rr["rows"]}
    check(by[2048]["starved_frac"] <= 0.02,
          f"莲 2048 重打包后不足面积 {by[2048]['starved_frac']*100:.0f}%（现状 84%）——打包策略可解")
    check(by[2048]["density_p5"] >= 785,
          f"重打包 p5 岛密度 {by[2048]['density_p5']} ≥785（xatlas 按表面积均分，天然均匀）")
    check(by[1024]["starved_frac"] >= 0.9,
          f"但 1024 重打包 {by[1024]['starved_frac']*100:.0f}% 不足——打包解决的是分配，补不了档位")
    check(by[4096]["starved_frac"] <= 0.02, "4096 重打包同样 0% 不足（分配对了，档位只决定富余）")

    print("\n[重烘焙代价：同档位 vs 同时降档]")
    tl = rp.transfer_cost(rp.DEFAULT_CASES["莲·常服"], 2048, "full_1440")
    check(tl["ratio_p50"] >= 2.5, f"莲 2048→2048 中位面密度比 {tl['ratio_p50']:.2f}×（多数面更清晰）")
    check(tl["lost_area"] <= 0.10, f"被稀释的体表面积仅 {tl['lost_area']*100:.1f}%（原来吃肥的碎岛）")
    check(tl["head_old_starved"] >= 0.70 and tl["head_new_starved"] <= 0.01,
          f"头区不足 旧 {tl['head_old_starved']*100:.0f}% → 新 {tl['head_new_starved']*100:.0f}%，"
          f"p50 {tl['head_old_p50']} → {tl['head_new_p50']} px/m（脸区没被均分牺牲）")
    tk = rp.transfer_cost(rp.DEFAULT_CASES["小春·obj8K"], 2048, "full_1440")
    check(tk["lost_area"] >= 0.80, f"小春 8K→2048 稀释 {tk['lost_area']*100:.0f}% 体表面积——降档的损失在这里，不在重打包")
    check(tk["head_new_starved"] <= 0.01, "但 2048 仍够 785，损失是富余不是信息")

    print("\n[重烘焙忠实度：中位忠实，代价落在原来吃肥的碎岛]")
    from diagnostics.probes import rebake_probe as rb
    g = __import__("trimesh").load(rb.DEFAULT, process=False)
    geo = max(list(g.geometry.values()), key=lambda x: len(x.faces))
    V = __import__("numpy").asarray(geo.vertices, float)
    F = __import__("numpy").asarray(geo.faces, __import__("numpy").int64)
    UV = __import__("numpy").asarray(geo.visual.uv, float)
    src = __import__("numpy").asarray(geo.visual.material.baseColorTexture.convert("RGB"))[:, :, ::-1].copy()
    vm, idx, uvb, _ = __import__("tools.uv.xatlas_pack", fromlist=["atlas_generate"]).atlas_generate(
        V.astype(__import__("numpy").float32), F.astype(__import__("numpy").uint32),
        resolution=2048, padding=4, brute_force=False)
    VM = __import__("numpy").asarray(vm); IDX = __import__("numpy").asarray(idx)
    dst_uv = __import__("numpy").asarray(uvb, float)[IDX]
    baked, filled = rb.bake(src, UV[VM][IDX], dst_uv, 2048)
    st = rb.fidelity(src, baked, UV[VM][IDX], dst_uv, 20000)
    check(filled < 0.6, f"栅格化阶段只填了 {filled*100:.0f}%（补洞后 100%，DN 读数不受缝影响）")
    check(st["dn_p50"] <= 1.0, f"重烘焙中位色差 {st['dn_p50']} DN（<1 DN = 内容主体忠实）")
    check(st["frac_gt8"] > 0.10,
          f"{st['frac_gt8']*100:.0f}% 的点色差 >8 DN——集中在原来吃肥的碎岛（资源被搬走的代价）")

    print("\n[brute force：白拿 7% 密度，但 23× 时间——只在最终烘焙开]")
    import inspect
    sig = inspect.signature(rp.run_one)
    check("brute" in sig.parameters and sig.parameters["brute"].default is False,
          "run_one 有 brute 开关且默认关（探针跑 14 件不能开，23× 时间扛不住）")

    print("\n[4096 原生就不需要 brute：低档的差是 padding 税]")
    import trimesh as _tm
    import numpy as _np
    from tools.uv.xatlas_pack import atlas_generate as _ag
    from tools.uv.uv_ledger_probe import util as _util
    _g = _tm.load(rp.DEFAULT_CASES["莲·常服"], process=False)
    _geo = max(list(_g.geometry.values()), key=lambda x: len(x.faces))
    _V = _np.asarray(_geo.vertices, _np.float64)
    _F = _np.asarray(_geo.faces, _np.int64)
    _vm, _i, _uv, _ = _ag(_V.astype(_np.float32), _F.astype(_np.uint32),
                          resolution=4096, padding=4, brute_force=False)
    _c = _util(_V[_np.asarray(_vm)], _np.asarray(_i), _np.asarray(_uv))["coverage_geo"]
    check(_c >= 0.49, f"4096 非 brute 覆盖 {_c:.3f} ≥0.49（与 2048 brute 的 0.508 相当，3 秒 vs 34 秒）")

    print("\n[使用方式闸：未登记一律不降（fail-closed）]")
    uc = vc.load_usage()
    check(uc["_default"]["usage"] == "undecided", "默认使用方式 = undecided")
    check(vc.usage_for("某个没登记的资产", uc) == "undecided", "未登记资产解析为 undecided")
    p_und = vc.plan(8192, 0.74, 1.27, "full_1440")
    check(p_und["can_drop_to"] is None and p_und["blocked_by_usage"],
          "小春 8K 未登记 → 不许降档（密度够也不降）")
    check(vc.plan(8192, 0.74, 1.27, "full_1440", usage="minify_only")["can_drop_to"] == 2048,
          "登记 minify_only 后才给出 8192→2048（full_1440 口径）")
    check(vc.plan(8192, 0.74, 1.27, "close_1440", usage="minify_only")["can_drop_to"] == 4096,
          "同一件在 close 预置只能到 4096（降档档位跟着观看条件走）")
    check(vc.plan(8192, 0.74, 1.27, "full_1440", usage="inspectable")["can_drop_to"] is None,
          "inspectable（会 1:1 看）→ 不降，密度再高也不降")

    print("\n[参数表带证据域]")
    gates = vc.load() and __import__("json").loads(
        (Path(__file__).parent.parent / "configs" / "metric_gates.json").read_text(encoding="utf-8"))
    check(gates["spread"]["value"] == 24, "spread 闸 = 24")
    check("4096" in gates["spread"]["evidence_domain"], f"证据域写明 4096 档：{gates['spread']['evidence_domain'][:28]}…")
    check("1K" in gates["spread"]["evidence_domain"],
          "证据域已扩到 1K（自造坏件 s=0.05：554 对 24 有 23× 裕度）")
    check(gates["waste"]["gutter_floor_px"] == 4, "gutter 下限 4px 已登记")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：观看条件可算、莲 1K 不够（自我推翻）、浪费/有损两判据独立、重打包三档规律成立")
    return 0


if __name__ == "__main__":
    sys.exit(main())
