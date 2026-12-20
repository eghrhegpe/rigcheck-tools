# AI生成
"""diagnostics/probes/repack_scale_probe.py — 同一资产在 1K/2K/4K 重打包：尺度、覆盖、密度会不会随档位漂

**为什么**：前一轮的「第三件样本」是等来的；这一轮是**造**的——档位是我定的，
所以能把 1K/2K/4K 三档一次性都跑出来。三个问题一次回答：

1. `spread` 随档位变吗？→ **变了**（1.33→1.68，+26%）。原因不是布局被重排，而是 gutter 是
   **固定像素数**：1024 档占 0.39% 边长、4096 只占 0.098%，小岛被压得更多 → p5 被拉低 →
   spread 抬高。教训：比值量 ≠ 缩放无关，判据里只要有一个"不随档位缩放的固定项"，跨档位外推就失效。
2. `coverage` 随档位变吗？→ 变（0.529→0.703），且能拆成两半：`c(res) = c∞ − b/res` 拟合出
   **布局空置**（与档位无关，莲 23.7%）与 **gutter 空置**（∝1/res，1K 23.4% / 4K 6.0%）。
   降档只救 gutter 那一半，救不了布局空置——不分列就会把"降档省显存"算得过于乐观。
3. 岛间相对尺度守恒吗？→ 每个岛的 uv 面积占比在 1K 与 4K 之间应该一致；
   漂移大就是 "xatlas 按档位重排岛"（等于 §13.1 那个 423 的坏因）。

用法：
    python _rigcheck/diagnostics/probes/repack_scale_probe.py --all --json-out /tmp/repack.json
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into diagnostics/probes)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, VOLUME_BINDING  # noqa: E402
from paths import volume_root  # noqa: E402
from tools.uv.uv_ledger_probe import util  # noqa: E402
from tex.tex_structure_probe import DIST, density_spread, island_labels, shrink_islands  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

DEFAULT_CASES = {
    # 2026-12-11：小春 obj-8K 件在成品区被清空（§二十.151），实体留在绑定石山，这里指过去。
    "小春·obj8K": str(volume_root(VOLUME_BINDING, root=DIST.parent) / "千恋万花-鞍马小春" / "绑定过程（obj-8K）" / "bind_koharu_obj8k.glb"),  # name-ok: 校准件在石山
    "莲·常服": str(DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo3d-p2）/莲-常服-绑定基线v21.glb"),  # name-ok: 主指针件
}
RES = (1024, 2048, 4096)
PADDING = 4          # 4 texel 物理下限：BC/DXT 4×4 块，低于 4 就渗色
REF_RES = 4096       # k 的参照档：k = 4/4096


def padding_plan(res: int, relative: bool = False) -> int:
    """gutter 像素数。

    `relative=True` 时按挡位等比：k×res，k=4/4096，**但钳在 4 px 下限**——
    4 texel 是 BC 4×4 块的物理下限，等比缩到 4 px 以下就是用渗色换尺度。
    结果：≤4096 三档全被下限钳成 4（等比在这里等于没改），8192 才升到 8。
    """
    if not relative:
        return PADDING
    return max(PADDING, int(round(res * PADDING / REF_RES)))


def _island_area_fractions(verts, faces, uv) -> np.ndarray:
    """每个 UV 岛占整张 UV 面积的比例（与档位无关，应该守恒）。"""
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    t2 = UV[F]
    a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                      - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
    lab, n = island_labels(V, F, UV)
    ids = np.arange(n)
    tot = np.bincount(lab, weights=a2, minlength=n)[ids]
    s = tot.sum()
    return tot / s if s > 0 else tot


def _fit_limit(rows: list[dict]) -> dict:
    """c(res) = c∞ − b/res 拟合：把"gutter 空置"（∝1/res）与"布局空置"（与档位无关）分开。"""
    r = np.array([x["res"] for x in rows], dtype=np.float64)
    c = np.array([x["coverage_geo"] for x in rows], dtype=np.float64)
    A = np.vstack([np.ones_like(r), 1.0 / r]).T
    sol, *_ = np.linalg.lstsq(A, c, rcond=None)
    c_inf = float(sol[0])
    for x in rows:
        x["gutter_empty"] = round(c_inf - x["coverage_geo"], 3)
        x["layout_empty"] = round(1.0 - c_inf, 3)
    return {"coverage_limit": round(c_inf, 3), "layout_empty": round(1.0 - c_inf, 3),
            "b": round(float(sol[1]), 1)}


def run_one(name: str, path: str, padding: int = PADDING, relative: bool = False,
            bad_scale: float | None = None, bad_frac: float = 0.3, brute: bool = False) -> dict:
    import trimesh
    from tools.uv.xatlas_pack import atlas_generate

    sc = trimesh.load(path, process=False)
    g = max(list(sc.geometry.values()), key=lambda x: len(x.faces))
    V = np.asarray(g.vertices, dtype=np.float32)
    F = np.asarray(g.faces, dtype=np.uint32)
    area = float(sum(x.area for x in sc.geometry.values()))

    rows = []
    for res in RES:
        pad = padding_plan(res, relative)
        vm, idx, uv, used = atlas_generate(V, F, resolution=res, padding=pad,
                                          brute_force=brute)
        # xatlas 返回的是重映射后的顶点/面；uv 与 vmapping 对齐
        V2 = V[np.asarray(vm)]
        F2 = np.asarray(idx, dtype=np.int64).reshape(-1, 3)
        u = util(V2, F2, np.asarray(uv))
        ratio, ww = u.pop("_isl_ratio"), u.pop("_isl_w")
        dens_isl = res * np.sqrt(ratio)
        order = np.argsort(dens_isl)
        cum = np.cumsum(ww[order]) / max(ww.sum(), 1e-9)
        dq = {q: float(dens_isl[order][np.searchsorted(cum, q / 100)]) for q in (5, 50)}
        frac = _island_area_fractions(V2, F2, np.asarray(uv))
        spread_clean = round(density_spread(V2, F2, np.asarray(uv)), 2)
        spread_bad = None
        if bad_scale is not None:
            # 自造坏件：打包后再按岛重标定（正是 §13 判定的 Tripo 坏因），不依赖我们拿不到的打包器
            uv_bad = shrink_islands(V2, F2, np.asarray(uv), frac=bad_frac, scale=bad_scale, seed=3)
            spread_bad = round(density_spread(V2, F2, uv_bad), 2)
        rows.append({
            "res": res,
            "islands": u["islands"],
            "coverage": round(u["coverage"], 4),
            "coverage_geo": round(u["coverage_geo"], 4),
            "grid_inflation": round(u["grid_inflation"], 4),
            "overlap": round(u["overlap"], 4),
            "degenerate": round(u["degenerate"], 4),
            "uv_area": round(u["uv_area"], 4),
            "spread": spread_clean,
            "spread_bad": spread_bad,
            "texel_density": round(res * (u["coverage_geo"] / area) ** 0.5, 0),
            "density_p5": round(dq[5]),
            "density_p50": round(dq[50]),
            "starved_frac": round(float(ww[dens_isl < 785].sum() / max(ww.sum(), 1e-9)), 3),
            "padding_px": pad,
            "_frac": frac,
        })
    base = rows[-1]["_frac"]  # 4K 作基准
    for r in rows:
        f = r.pop("_frac")
        n = min(len(f), len(base))
        m = (f[:n] > 0) & (base[:n] > 0)
        drift = np.abs(np.log(f[:n][m] / base[:n][m])) if m.sum() > 10 else np.array([np.nan])
        r["island_frac_p50_drift"] = round(float(np.median(drift)), 3)
        r["island_frac_p95_drift"] = round(float(np.percentile(drift, 95)), 3)
        r["islands_vs_4k"] = int(n)
    lim = _fit_limit(rows)
    return {"name": name, "path": path, "area_m2": round(area, 3),
            "padding": padding, "relative": relative, **lim, "rows": rows}


def transfer_cost(path: str, res: int = 2048, preset: str = "full_1440") -> dict:
    """重烘焙代价：重打包后逐面 texel 密度相对原 UV 的变化（新/旧），按 3D 面积加权。

    - 中位 >1 = 多数面更清晰；<1 = 被稀释。
    - `lost_area` = 新/旧 <0.8 的体表面积占比（这些是原来吃得太肥的岛）。
    - `head` = 头部（高度上方 15%）单独看一遍：脸是注视区，不能被均分牺牲。
    """
    import trimesh
    from diagnostics.probes import viewing_conditions as vc
    from tools.uv.xatlas_pack import atlas_generate

    sc = trimesh.load(path, process=False)
    gobj = max(list(sc.geometry.values()), key=lambda x: len(x.faces))
    V = np.asarray(gobj.vertices, dtype=np.float64)
    F = np.asarray(gobj.faces, dtype=np.int64)
    UV = np.asarray(gobj.visual.uv, dtype=np.float64)

    def dens(V_, F_, UV_, tex):
        t3 = V_[F_]
        a3 = 0.5 * np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1)
        t2 = UV_[F_]
        a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                          - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
        return tex * np.sqrt(a2 / np.maximum(a3, 1e-12)), a3

    tex_old = res
    try:
        img = getattr(gobj.visual.material, "baseColorTexture", None) or getattr(gobj.visual.material, "image", None)
        tex_old = max(res, int(img.size[0]))
    except (AttributeError, TypeError, IndexError, ValueError) as e:
        print(f"贴图尺寸读取失败，退回渲染分辨率: {e}", file=sys.stderr)
    d_old, a3 = dens(V, F, UV, tex_old)
    vm, idx, uv, _ = atlas_generate(V.astype(np.float32), F.astype(np.uint32),
                                    resolution=res, padding=4, brute_force=False)
    uv = np.asarray(uv, dtype=np.float64)
    Uo = np.zeros((len(V), 2))
    Uo[np.asarray(vm)] = uv
    d_new, _ = dens(V, F, Uo, res)
    ratio = d_new / np.maximum(d_old, 1e-9)

    need = vc.px_per_m(preset)
    yl = V[:, 1]
    head = V[F][:, :, 1].mean(1) > (yl.min() + 0.85 * (yl.max() - yl.min()))
    out = {
        "res": res, "tex_old": tex_old, "faces": int(len(F)), "head_faces": int(head.sum()),
        "ratio_p5": round(float(np.percentile(ratio, 5)), 2),
        "ratio_p50": round(float(np.percentile(ratio, 50)), 2),
        "ratio_p95": round(float(np.percentile(ratio, 95)), 2),
        "lost_area": round(float(a3[ratio < 0.8].sum() / a3.sum()), 3),
        "log2_mean": round(float(np.mean(np.log2(np.maximum(ratio, 1e-9)))), 2),
    }
    for nm, d in (("old", d_old), ("new", d_new)):
        val, ww = d[head], a3[head]
        o = np.argsort(val)
        cum = np.cumsum(ww[o]) / ww.sum()
        out[f"head_{nm}_p50"] = round(float(val[o][np.searchsorted(cum, .5)]))
        out[f"head_{nm}_starved"] = round(float(ww[val < need].sum() / ww.sum()), 3)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--padding", type=int, default=PADDING)
    ap.add_argument("--relative", action="store_true", help="gutter 按档位等比（k=4/4096），钳 4px 下限")
    ap.add_argument("--brute", action="store_true",
                    help="brute force 打包：+7% 密度，但单件 33s（1.5s→33.5s，22×）")
    ap.add_argument("--transfer", action="store_true",
                    help="量重烘焙代价：重打包后逐面密度相对原 UV 的变化")
    ap.add_argument("--bad-scale", type=float, default=None,
                    help="自造坏件：打包后随机 30%% 岛缩到该 scale（复现 §13 的按岛重标定）")
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    cases = DEFAULT_CASES if a.all else ({Path(a.glb).stem: a.glb} if a.glb else {})
    if not cases:
        ap.error("给一个 .glb 或 --all")
    if a.transfer:
        for name, p in cases.items():
            r = transfer_cost(p, 2048, "full_1440")
            print(f"\n{name}  {r['tex_old']} → 重打包 {r['res']}（重烘焙代价）")
            print(f"  面 {r['faces']} / 头区 {r['head_faces']}")
            print(f"  新/旧 密度比：p5 {r['ratio_p5']:.2f}  p50 {r['ratio_p50']:.2f}  p95 {r['ratio_p95']:.2f}"
                  f"  均值 {r['log2_mean']:+.2f} 档")
            print(f"  体表面积中密度被稀释(<0.8) {r['lost_area']*100:.1f}%")
            print(f"  头区 p50 密度 旧 {r['head_old_p50']} → 新 {r['head_new_p50']}"
                  f"；不足面积 旧 {r['head_old_starved']*100:.0f}% → 新 {r['head_new_starved']*100:.0f}%")
        return 0
    out = []
    for name, p in cases.items():
        r = run_one(name, p, a.padding, a.relative, a.bad_scale, brute=a.brute)
        out.append(r)
        print(f"\n{name}  面积 {r['area_m2']} m²  padding {a.padding} texel")
        print(f"  {'档位':>6}{'pad':>5}{'岛':>7}{'覆盖':>8}{'重叠':>8}{'spread':>8}{'密度px/m':>10}"
              f"{'spread坏':>10}{'密度px/m':>10}{'p5岛':>8}{'欠面积':>8}{'gutter空':>8}{'布局空':>8}{'岛漂移':>14}")
        for x in r["rows"]:
            bad = f"{x['spread_bad']:>10.2f}" if x.get("spread_bad") else ""
            print(f"  {x['res']:>6}{x['padding_px']:>5}{x['islands']:>7}{x['coverage_geo']:>8.3f}{x['overlap']:>8.3f}"
                  f"{x['spread']:>8.2f}{bad}{x['texel_density']:>10.0f}{x['density_p5']:>8}"
              f"{x['starved_frac']*100:>7.0f}%{x['gutter_empty']:>8.3f}{x['layout_empty']:>8.3f}"
                  f"{x['island_frac_p50_drift']:>12.3f}/{x['island_frac_p95_drift']:.3f}")
        print(f"  → 覆盖极限 {r['coverage_limit']:.3f}：布局空置 {r['layout_empty']:.3f}（档位无关）、"
              f"gutter 空置随 1/res 变化")
    if a.json_out:
        write_json(Path(a.json_out), out, indent=1)
    print("\n读法：spread 随档位降（gutter 固定像素 → 小岛被压更多 → p5 被拉低），不是缩放无关；")
    print("      覆盖 = 覆盖极限 − gutter 空 − 布局空；布局空与档位无关（降档救不了）；")
    print("      岛占比漂移 = 固定 gutter 在低档把岛间相对尺度重排（1K 12.8%）。")
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
