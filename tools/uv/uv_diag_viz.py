# AI生成
"""uv_diag_viz.py — UV 诊断三联图：贴图+线框 / 密度热力 / 空置与重叠

**为什么重做**：之前的 UV 叠加图（`docs/assets/2026-12-08_uv_overlay_*.png`）只有一层白线框，
900px，只能看出"岛在哪"，看不出"哪块糊"。判据早就量出了岛级密度（p5 233 vs 全局 1224），
但没人能看见它。可视化要解决的就是这件事：**让欠密度的地方自己红出来**。

三栏（同一比例尺，可直接横向比）：

1. **贴图 + 线框**：看内容落在哪、线是否压到细节（原先那一版只有这栏）。
2. **岛级密度热力**：每面按"所属岛的 px/m"上色，对数色阶，红色 = 低于该预置要求。
   色标固定在 `100–3200 px/m`，跨资产可比；预置阈值画成白色参考刻度。
3. **空置 / 重叠**：黑 = 贴图空着，绿 = 用了，洋红 = 两个以上岛争用同一格。

口径：密度 = `tex × √(岛 UV 面积 ÷ 岛 3D 面积)`，与 `uv_ledger_probe` 同一式子。

用法：
    python _rigcheck/uv_diag_viz.py <glb> --preset full_1440 --out docs/assets/x.png
    python _rigcheck/uv_diag_viz.py --all --out-dir docs/assets/
"""

from __future__ import annotations
import argparse
import collections
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tex.tex_structure_probe import DIST, island_labels  # noqa: E402
from core import viewing_conditions as vc  # noqa: E402
from core import uv_geom as _geom  # noqa: E402

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

ensure_utf8_stdio()

S = 1024                 # 每栏边长
HDR = 118                # 顶部说明区高度
BAR = 64                 # 色标高度
FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
D_MIN, D_MAX = 100.0, 3200.0   # 热力色阶固定范围（px/m，对数）


def _font(sz: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(FONT, sz)
    except Exception:
        return ImageFont.load_default()


def _color_for(d: float) -> tuple[int, int, int]:
    """对数色阶：低密度红，高密度青。中间 785 附近黄绿。"""
    t = np.clip((np.log10(max(d, 1.0)) - np.log10(D_MIN)) / (np.log10(D_MAX) - np.log10(D_MIN)), 0, 1)
    # 红(0) → 黄(0.35) → 绿(0.6) → 青(1)
    stops = [(0.0, (208, 48, 40)), (0.35, (232, 176, 48)), (0.6, (96, 186, 88)), (1.0, (56, 160, 200))]
    for i in range(len(stops) - 1):
        a, ca = stops[i]
        b, cb = stops[i + 1]
        if t <= b:
            k = (t - a) / (b - a)
            return tuple(int(ca[j] + (cb[j] - ca[j]) * k) for j in range(3))
    return stops[-1][1]


def _load(glb: str):
    import trimesh
    sc = trimesh.load(glb, process=False)
    geoms = list(sc.geometry.values())
    g = max(geoms, key=lambda x: len(x.faces))
    uv = np.asarray(getattr(g.visual, "uv", None))
    if uv is None or len(g.faces) == 0:
        raise ValueError("该 GLB 没有 UV")
    img = getattr(getattr(g.visual, "material", None), "baseColorTexture", None)
    tex = int(img.size[0]) if img is not None else None
    area = float(sum(x.area for x in geoms))
    return g, uv, img, tex, area


def _island_density(g, uv, tex: int) -> tuple[np.ndarray, np.ndarray, dict]:
    V = np.asarray(g.vertices, dtype=np.float64)
    F = np.asarray(g.faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    a3 = _geom.face_areas3(V, F)
    a2 = _geom.abs_area2(UV[F])
    lab, n = island_labels(V, F, UV)
    i2 = np.bincount(lab, weights=a2, minlength=n)
    i3 = np.bincount(lab, weights=a3, minlength=n)
    ok = i3 > 0
    dens = np.zeros(n)
    dens[ok] = tex * np.sqrt(i2[ok] / i3[ok])
    # 按 3D 面积加权的分位
    q = _weighted_quantiles(dens[ok], i3[ok])
    return dens[lab], a3, {"islands": int(n), **{k: round(v) for k, v in q.items()},
                           "global": round(tex * np.sqrt(i2.sum() / i3.sum())),
                           "_dens_isl": dens[ok], "_w_isl": i3[ok],
                           "_uv_isl": i2[ok], "_lab": lab, "_n": int(n), "need": None}


def _weighted_quantiles(d, w):
    """按权重 w 对 d 求 p5/p50/p95 分位。"""
    order = np.argsort(d)
    cum = np.cumsum(w[order]) / w.sum()
    return {f"p{p}": float(d[order][np.searchsorted(cum, p / 100)]) for p in (5, 50, 95)}


def _panel_base(img, tex: int | None) -> Image.Image:
    if img is not None:
        return img.convert("RGB").resize((S, S), Image.LANCZOS)
    return Image.new("RGB", (S, S), (24, 24, 24))


_GeomBundle = collections.namedtuple("_GeomBundle", "F UV a3 lab_f n_isl")


def _island_brightness(lab_f, a3, n_isl: int) -> np.ndarray:
    """按岛 3D 面积份额生成明度系数：占身体越多的岛越亮，碎噪声块压暗。"""
    share = np.bincount(lab_f, weights=a3, minlength=n_isl)
    share = share / max(share.sum(), 1e-9)
    k = np.clip(np.power(np.maximum(share, 1e-6) / max(np.max(share), 1e-9), 0.30), 0.55, 1.0)
    return k[lab_f]


def _panel_wireframe(img, tex, geom: _GeomBundle) -> Image.Image:
    """① 贴图压暗 + 只画岛边界线框。"""
    A = _panel_base(img, tex).point(lambda v: int(v * 0.82))
    dr = ImageDraw.Draw(A, "RGBA")
    ecount: dict[tuple[int, int], list[int]] = {}
    for fi, f in enumerate(geom.F):
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            ecount.setdefault((min(a, b), max(a, b)), []).append(int(geom.lab_f[fi]))
    for (a, b), labs in ecount.items():
        if len(labs) == 2 and labs[0] == labs[1]:
            continue
        p = [(float(geom.UV[a, 0]) * S, (1 - float(geom.UV[a, 1])) * S),
             (float(geom.UV[b, 0]) * S, (1 - float(geom.UV[b, 1])) * S)]
        dr.line([p[0], p[1]], fill=(18, 18, 18, 120 if geom.n_isl > 3000 else 190), width=1)
    return A


def _panel_density(geom: _GeomBundle, dens_per_face) -> Image.Image:
    """② 密度热力：每面按所属岛密度上色，按 3D 面积份额调明度。"""
    B = Image.new("RGB", (S, S), (18, 18, 18))
    db = ImageDraw.Draw(B)
    kmap = _island_brightness(geom.lab_f, geom.a3, geom.n_isl)
    for f, d, kk in zip(geom.F, dens_per_face, kmap):
        p = [(float(geom.UV[i, 0]) * S, (1 - float(geom.UV[i, 1])) * S) for i in f]
        c = _color_for(float(d))
        bg = (18, 18, 18)
        db.polygon(p, fill=tuple(int(c[i] * kk + bg[i] * (1 - kk)) for i in range(3)))
    return B


def _accumulate_triangle(occ, tri):
    """把单个三角形的像素覆盖累加进占用栅格（像素中心重心判定）。"""
    x0i, y0i = int(np.floor(tri[:, 0].min())), int(np.floor(tri[:, 1].min()))
    x1i, y1i = int(np.ceil(tri[:, 0].max())), int(np.ceil(tri[:, 1].max()))
    x0i, y0i = max(x0i, 0), max(y0i, 0)
    x1i, y1i = min(x1i, S - 1), min(y1i, S - 1)
    if x1i <= x0i or y1i <= y0i:
        return
    yy, xx = np.mgrid[y0i:y1i + 1, x0i:x1i + 1]
    px, py = xx + 0.5, yy + 0.5
    d = ((tri[1, 1] - tri[2, 1]) * (tri[0, 0] - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (tri[0, 1] - tri[2, 1]))
    if abs(d) < 1e-9:
        return
    w0 = ((tri[1, 1] - tri[2, 1]) * (px - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (py - tri[2, 1])) / d
    w1 = ((tri[2, 1] - tri[0, 1]) * (px - tri[2, 0]) + (tri[0, 0] - tri[2, 0]) * (py - tri[2, 1])) / d
    w2 = 1 - w0 - w1
    inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
    occ[yy[inside], xx[inside]] += 1


def _occupancy_rgb(occ):
    """占用计数 -> 空置黑 / 覆盖绿 / 重叠洋红。"""
    rgb = np.zeros((S, S, 3), dtype=np.uint8)
    rgb[occ > 0] = (60, 170, 90)
    rgb[occ > 1] = (214, 56, 190)
    return rgb


def _island_brightness_map(F, UV, kf):
    """逐面按岛面积份额画明度蒙版并归一为 0–1 数组。"""
    Wm = Image.new("L", (S, S), 0)
    dwm = ImageDraw.Draw(Wm)
    for f, kv in zip(F, kf):
        p3 = [(float(UV[i, 0]) * S, (1 - float(UV[i, 1])) * S) for i in f]
        dwm.polygon(p3, fill=int(kv * 255))
    return np.asarray(Wm, dtype=np.float32)[..., None] / 255.0


def _panel_occupancy(geom: _GeomBundle) -> Image.Image:
    """③ 空置 / 重叠：逐三角形精确栅格，按 3D 面积份额压暗碎岛。"""
    F, UV, a3, lab_f, n_isl = geom
    pix = UV[F] * S
    pix[:, :, 1] = S - pix[:, :, 1]
    occ = np.zeros((S, S), dtype=np.uint8)
    for tri in pix:
        _accumulate_triangle(occ, tri)
    rgb = _occupancy_rgb(occ)
    kf = _island_brightness(lab_f, a3, n_isl)
    wf = _island_brightness_map(F, UV, kf)
    return Image.fromarray((rgb.astype(np.float32) * wf).astype(np.uint8))


def _pick_inset_island(lab_f, a3, dens_per_face, need, n_isl):
    """选角标岛：密度不达标且 3D 面积最大的糊岛；否则取大面积样本岛。"""
    area_w = np.bincount(lab_f, weights=a3, minlength=n_isl)
    dens_all = np.full(n_isl, 1e9)
    dens_all[lab_f] = dens_per_face
    starved_ids = np.where((dens_all < need) & (area_w > 0.01))[0]
    if len(starved_ids):
        worst = int(starved_ids[int(np.argmax(area_w[starved_ids]))])
        picked = "最大糊岛"
    else:
        big = np.where(area_w > np.percentile(area_w[area_w > 0], 90))[0]
        worst = int(big[int(np.argmax(area_w[big]))]) if len(big) else 0
        picked = "样本岛"
    return worst, picked, area_w, dens_all


def _add_worst_island_inset(A, img, geom: _GeomBundle, dens_per_face, need: float) -> None:
    """在①角标贴最糊岛的 1:1 原生像素窗口。"""
    F, UV, a3, lab_f, n_isl = geom
    inset = 340
    worst, picked, area_w, dens_all = _pick_inset_island(
        lab_f, a3, dens_per_face, need, n_isl)
    m = lab_f == worst
    uv_w = UV[F[m]].reshape(-1, 2)
    cx_u, cy_u = uv_w[:, 0].mean(), uv_w[:, 1].mean()
    T = img.size[0]
    cx, cy = int(cx_u * T), int((1 - cy_u) * T)
    half = inset // 2
    x0 = int(np.clip(cx - half, 0, T - inset))
    y0 = int(np.clip(cy - half, 0, T - inset))
    crop = img.convert("RGB").crop((x0, y0, x0 + inset, y0 + inset))
    A.paste(crop, (S - inset - 14, 14))
    dd = ImageDraw.Draw(A)
    ddw = float(dens_all[worst])
    bx, by = S - inset - 16, 12
    dd.rectangle([bx, by, S - 2, by + inset + 62], outline=(255, 220, 60), width=3)
    dd.rectangle([bx + 2, by + inset + 4, S - 4, by + inset + 60], fill=(16, 16, 16))
    dd.text((bx + 8, by + inset + 8), f"1:1 原生 {inset}px",
            font=_font(20), fill=(255, 220, 60))
    dd.text((bx + 8, by + inset + 32),
            f"{picked} {ddw:.0f} px/m · {area_w[worst] * 1e4:.0f} cm²",
            font=_font(18), fill=(232, 232, 232))


def _draw_header(out, label: str, tex, stat, need: float) -> None:
    d = ImageDraw.Draw(out)
    d.text((20, 10), label, font=_font(34), fill=(236, 236, 236))
    d.text((20, 52), f"{tex}²  {stat['islands']} 岛  ·  密度 px/m："
                    f"p5 {stat['p5']} / p50 {stat['p50']} / p95 {stat['p95']} · 全局 {stat['global']}",
           font=_font(22), fill=(176, 176, 176))
    frac = stat["starved_frac"]
    badge = f"低于 {need:.0f} 的身体面积：{frac * 100:.0f}%"
    col = (208, 48, 40) if frac > 0.5 else ((232, 176, 48) if frac > 0.2 else (96, 186, 88))
    d.text((20 + S + 20, 14), badge, font=_font(30), fill=col)
    d.text((20 + S + 20, 52), f"富余 4× 以上的面积：{stat['over_frac'] * 100:.0f}%",
           font=_font(22), fill=(150, 150, 150))
    ut = stat["uv_on_tiny"]
    d.text((20 + (S + 20) * 2, 14), f"贴图面积 {ut * 100:.0f}% 服务 <1% 的身体",
           font=_font(28), fill=(232, 176, 48) if ut > 0.3 else (150, 150, 150))
    d.text((20 + (S + 20) * 2, 52), "（③ 里这些碎岛已压暗；亮绿=真占身体）",
           font=_font(20), fill=(140, 140, 140))
    _draw_panel_labels(d)


def _draw_panel_labels(d) -> None:
    """三栏底部的固定栏目标题。"""
    for lab, x in (("① 贴图 + UV 岛边界（角标 1:1）", 20), ("② 密度热力（UV 空间）", 20 + S + 20),
                   ("③ 空置/重叠（同按 3D 份额压暗）", 20 + (S + 20) * 2)):
        d.text((x, HDR - 30), lab, font=_font(20), fill=(150, 150, 150))


def _draw_histogram(out, stat, need: float) -> None:
    HIST = 150
    hx0, hy0, hw, hh = 20 + S + 20, HDR + S + 6, S, HIST - 34
    dh = ImageDraw.Draw(out)
    bins = np.linspace(np.log10(D_MIN), np.log10(D_MAX), 41)
    dvals = stat.get("_dens_isl")
    wvals = stat.get("_w_isl")
    if dvals is not None and len(dvals):
        idx = np.clip(np.digitize(np.log10(np.maximum(dvals, 1e-6)), bins) - 1, 0, 39)
        mass = np.bincount(idx, weights=wvals, minlength=40)
        mass = mass / mass.sum() if mass.sum() > 0 else mass
        for i in range(40):
            h = int(mass[i] / max(mass.max(), 1e-9) * hh)
            cx = 10 ** ((bins[i] + bins[i + 1]) / 2)
            dh.rectangle([hx0 + i * (hw / 40), hy0 + hh - h, hx0 + (i + 1) * (hw / 40) - 2, hy0 + hh],
                         fill=_color_for(cx))
        xn = hx0 + int(np.clip((np.log10(need) - bins[0]) / (bins[-1] - bins[0]), 0, 1) * hw)
        dh.line([xn, hy0, xn, hy0 + hh], fill=(255, 255, 255), width=2)
        dh.text((hx0 + 6, hy0 - 2), f"3D 面积加权密度分布（白线=预置要求 {need:.0f}）",
                font=_font(18), fill=(170, 170, 170))


def _draw_colorbar(out, preset: str, need: float) -> None:
    HIST = 150
    d = ImageDraw.Draw(out)
    y0 = HDR + S + HIST + 8
    seg = (S - 120) // 60
    for i in range(60):
        dd = 10 ** (np.log10(D_MIN) + (np.log10(D_MAX) - np.log10(D_MIN)) * i / 59)
        d.rectangle([20 + i * seg, y0, 20 + (i + 1) * seg, y0 + 18], fill=_color_for(dd))
    xneed = 20 + int(np.clip((np.log10(need) - np.log10(D_MIN)) /
                             (np.log10(D_MAX) - np.log10(D_MIN)), 0, 1) * (S - 120))
    d.line([xneed, y0 - 4, xneed, y0 + 24], fill=(255, 255, 255), width=3)
    d.text((20, y0 + 24), f"色阶 {int(D_MIN)}→{int(D_MAX)} px/m（对数）；白刻度 = {preset} 要求 {need:.0f}",
           font=_font(20), fill=(190, 190, 190))
    d.text((20, y0 + 50), "红=低于要求（糊）　黄=临界　绿/青=富余　黑=贴图空着　洋红=两岛争用同格",
           font=_font(20), fill=(160, 160, 160))
    d.text((20, y0 + 74), "注意两套面积口径：②按 UV 像素看（谁占贴图）；直方图按 3D 面积看（谁占身体）"
                          "——两者不一致，就是密度差本身",
           font=_font(20), fill=(140, 140, 140))


def _apply_stat_fractions(stat: dict, need: float) -> None:
    """把预置要求换算成三块面积占比读数：碎岛贴图占比、欠密度占比、4× 富余占比。"""
    w, dd, uv_isl = stat["_w_isl"], stat["_dens_isl"], stat["_uv_isl"]
    tiny = (w / max(w.sum(), 1e-9)) < 0.01
    stat["uv_on_tiny"] = float(uv_isl[tiny].sum() / max(uv_isl.sum(), 1e-9))
    stat["starved_frac"] = float(w[dd < need].sum() / max(w.sum(), 1e-9))
    stat["over_frac"] = float(w[dd > 4 * need].sum() / max(w.sum(), 1e-9))


def render(glb: str, preset: str = "full_1440", title: str | None = None) -> Image.Image:
    g, uv, img, tex, _area = _load(glb)
    dens_per_face, a3, stat = _island_density(g, uv, tex or 2048)
    lab_f, n_isl = stat["_lab"], stat["_n"]
    need = vc.px_per_m(preset)
    _apply_stat_fractions(stat, need)

    geom = _GeomBundle(np.asarray(g.faces, dtype=np.int64), np.asarray(uv, dtype=np.float64),
                       a3, lab_f, n_isl)
    A = _panel_wireframe(img, tex, geom)
    B = _panel_density(geom, dens_per_face)
    C = _panel_occupancy(geom)
    if img is not None:
        _add_worst_island_inset(A, img, geom, dens_per_face, need)

    HIST = 150
    W = S * 3 + 40 * 2
    out = Image.new("RGB", (W, HDR + S + HIST + BAR + 56), (14, 14, 14))
    out.paste(A, (20, HDR))
    out.paste(B, (20 + S + 20, HDR))
    out.paste(C, (20 + (S + 20) * 2, HDR))
    _draw_header(out, title or Path(glb).stem, tex, stat, need)
    _draw_histogram(out, stat, need)
    _draw_colorbar(out, preset, need)
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--preset", default="full_1440")
    ap.add_argument("--out")
    ap.add_argument("--out-dir")
    a = ap.parse_args(argv)
    if a.all:
        cases = {
            "莲·常服": DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb",
            "丛雨·刀服": DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb",
            "小春·tripo": DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（tripo-p2.0）" / "koharu_tripo_refit_final_anim.glb",
        }
        outdir = Path(a.out_dir or "docs/assets")
        outdir.mkdir(parents=True, exist_ok=True)
        for n, p in cases.items():
            img = render(str(p), a.preset, f"{n}   [{a.preset}]")
            dst = outdir / f"2026-12-09_uv_diag_{n.split('·')[0]}_{n.split('·')[1]}.png"
            img.save(dst)
            print(f"→ {dst}  {img.size[0]}x{img.size[1]}")
        return 0
    if not a.glb:
        ap.error("给一个 .glb 或 --all")
    img = render(a.glb, a.preset)
    dst = Path(a.out or (Path(a.glb).with_suffix(".diag.png")))
    img.save(dst)
    print(f"→ {dst}  {img.size[0]}x{img.size[1]}")
    return 0


if __name__ == "__main__":
    from rigcheck_util import exit_cli
    sys.exit(exit_cli(main))
