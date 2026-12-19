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
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from tex.tex_structure_probe import DIST, island_labels  # noqa: E402
from diagnostics.probes import viewing_conditions as vc  # noqa: E402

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


def _island_count(g, uv) -> int:
    F = np.asarray(g.faces, dtype=np.int64)
    V = np.asarray(g.vertices, dtype=np.float64)
    return island_labels(V, F, np.asarray(uv, dtype=np.float64))[1]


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
    t3 = V[F]
    a3 = 0.5 * np.linalg.norm(np.cross(t3[:, 1] - t3[:, 0], t3[:, 2] - t3[:, 0]), axis=1)
    t2 = UV[F]
    a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                      - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
    lab, n = island_labels(V, F, UV)
    i2 = np.bincount(lab, weights=a2, minlength=n)
    i3 = np.bincount(lab, weights=a3, minlength=n)
    ok = i3 > 0
    dens = np.zeros(n)
    dens[ok] = tex * np.sqrt(i2[ok] / i3[ok])
    # 按 3D 面积加权的分位
    w = i3[ok]
    d = dens[ok]
    order = np.argsort(d)
    cum = np.cumsum(w[order]) / w.sum()
    q = {f"p{p}": float(d[order][np.searchsorted(cum, p / 100)]) for p in (5, 50, 95)}
    return dens[lab], a3, {"islands": int(n), **{k: round(v) for k, v in q.items()},
                           "global": round(tex * np.sqrt(i2.sum() / i3.sum())),
                           "_dens_isl": dens[ok], "_w_isl": i3[ok],
                           "_uv_isl": i2[ok], "need": None}


def _panel_base(img, tex: int | None) -> Image.Image:
    if img is not None:
        return img.convert("RGB").resize((S, S), Image.LANCZOS)
    return Image.new("RGB", (S, S), (24, 24, 24))


def render(glb: str, preset: str = "full_1440", title: str | None = None) -> Image.Image:
    g, uv, img, tex, area = _load(glb)
    dens_per_face, a3, stat = _island_density(g, uv, tex or 2048)
    need = vc.px_per_m(preset)
    w, dd = stat["_w_isl"], stat["_dens_isl"]
    uv_isl = stat["_uv_isl"]
    tiny = (w / max(w.sum(), 1e-9)) < 0.01
    stat["uv_on_tiny"] = float(uv_isl[tiny].sum() / max(uv_isl.sum(), 1e-9))
    stat["starved_frac"] = float(w[dd < need].sum() / max(w.sum(), 1e-9))
    stat["over_frac"] = float(w[dd > 4 * need].sum() / max(w.sum(), 1e-9))

    F = np.asarray(g.faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)

    # 1) 贴图 + 线框
    stat_isl = int(_island_count(g, uv))
    A = _panel_base(img, tex).point(lambda v: int(v * 0.82))   # 压暗，线才看得见
    dr = ImageDraw.Draw(A, "RGBA")
    # 只画**岛边界**（相邻面不属于同一岛的那条边）：画全三角会把内容埋掉
    V = np.asarray(g.vertices, dtype=np.float64)
    lab_f, _n = island_labels(V, F, UV)
    ecount: dict[tuple[int, int], list[int]] = {}
    for fi, f in enumerate(F):
        for a, b in ((f[0], f[1]), (f[1], f[2]), (f[2], f[0])):
            ecount.setdefault((min(a, b), max(a, b)), []).append(int(lab_f[fi]))
    for (a, b), labs in ecount.items():
        if len(labs) == 2 and labs[0] == labs[1]:
            continue
        p = [(float(UV[a, 0]) * S, (1 - float(UV[a, 1])) * S),
             (float(UV[b, 0]) * S, (1 - float(UV[b, 1])) * S)]
        dr.line([p[0], p[1]], fill=(18, 18, 18, 120 if stat_isl > 3000 else 190), width=1)

    # 2) 密度热力（每面按所属岛上色）
    B = Image.new("RGB", (S, S), (18, 18, 18))
    db = ImageDraw.Draw(B)
    # 每个岛的 3D 面积份额 → 明度系数：占身体越多的岛越亮，碎噪声块暗下去
    lab_f, _n = island_labels(np.asarray(g.vertices, dtype=np.float64), F, UV)
    share = np.bincount(lab_f, weights=a3, minlength=_n)
    share = share / max(share.sum(), 1e-9)
    k = np.clip(np.power(np.maximum(share, 1e-6) / max(np.max(share), 1e-9), 0.30), 0.55, 1.0)
    kmap = k[lab_f]
    for f, d, kk in zip(F, dens_per_face, kmap):
        p = [(float(UV[i, 0]) * S, (1 - float(UV[i, 1])) * S) for i in f]
        c = _color_for(float(d))
        # 明度权重只做"往背景灰收"，不直接乘：乘出来会黑成一片，色相也丢了
        bg = (18, 18, 18)
        db.polygon(p, fill=tuple(int(c[i] * kk + bg[i] * (1 - kk)) for i in range(3)))
    # 阈值参考线（竖直白虚线，位于颜色轴上 need 的位置 → 画在色标里）

    # 3) 空置 / 重叠
    # 逐三角形精确栅格（bbox + 重心坐标），比 256 格上采样清楚得多
    pix = UV[F] * S
    pix[:, :, 1] = S - pix[:, :, 1]
    occ = np.zeros((S, S), dtype=np.uint8)
    for tri in pix:
        x0, y0 = np.floor(tri.min(0)).astype(int), None
        x0i, y0i = int(np.floor(tri[:, 0].min())), int(np.floor(tri[:, 1].min()))
        x1i, y1i = int(np.ceil(tri[:, 0].max())), int(np.ceil(tri[:, 1].max()))
        x0i, y0i = max(x0i, 0), max(y0i, 0)
        x1i, y1i = min(x1i, S - 1), min(y1i, S - 1)
        if x1i <= x0i or y1i <= y0i:
            continue
        yy, xx = np.mgrid[y0i:y1i + 1, x0i:x1i + 1]
        px, py = xx + 0.5, yy + 0.5
        d = ((tri[1, 1] - tri[2, 1]) * (tri[0, 0] - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (tri[0, 1] - tri[2, 1]))
        if abs(d) < 1e-9:
            continue
        w0 = ((tri[1, 1] - tri[2, 1]) * (px - tri[2, 0]) + (tri[2, 0] - tri[1, 0]) * (py - tri[2, 1])) / d
        w1 = ((tri[2, 1] - tri[0, 1]) * (px - tri[2, 0]) + (tri[0, 0] - tri[2, 0]) * (py - tri[2, 1])) / d
        w2 = 1 - w0 - w1
        inside = (w0 >= 0) & (w1 >= 0) & (w2 >= 0)
        occ[yy[inside], xx[inside]] += 1
    rgb = np.zeros((S, S, 3), dtype=np.uint8)
    rgb[occ > 0] = (60, 170, 90)
    rgb[occ > 1] = (214, 56, 190)
    # 与②同一套口径：只服务 <1% 身体的碎岛压暗，别让"贴图占得多"冒充"身体重要"
    lab_of_face, _nn = island_labels(np.asarray(g.vertices, dtype=np.float64), F, UV)
    sh = np.bincount(lab_of_face, weights=a3, minlength=_nn)
    kf = np.clip(np.power(np.maximum(sh, 1e-6) / max(np.max(sh), 1e-9), 0.30), 0.55, 1.0)[lab_of_face]
    Wm = Image.new("L", (S, S), 0)
    dwm = ImageDraw.Draw(Wm)
    for f, kv in zip(F, kf):
        p3 = [(float(UV[i, 0]) * S, (1 - float(UV[i, 1])) * S) for i in f]
        dwm.polygon(p3, fill=int(kv * 255))
    wf = np.asarray(Wm, dtype=np.float32)[..., None] / 255.0
    rgb = (rgb.astype(np.float32) * wf).astype(np.uint8)
    C = Image.fromarray(rgb)

    # ① 角标：最糊的那块岛，按原生 1:1 裁一个 340px 窗口贴上去（不缩放=能看见真实像素）
    if img is not None:
        INSET = 340
        lab_isl, n_isl = lab_f, _n
        area_w = np.bincount(lab_isl, weights=a3, minlength=n_isl)
        dens_all = np.array([float(dens_per_face[lab_f == i][0]) if (lab_f == i).any() else 1e9
                             for i in range(n_isl)])
        # 选"最大的一块糊岛"：密度低于要求的岛里，3D 面积最大那块；没有这类岛就取密度最低的
        starved_ids = np.where((dens_all < need) & (area_w > 0.01))[0]
        if len(starved_ids):
            worst = int(starved_ids[int(np.argmax(area_w[starved_ids]))])
            picked = "最大糊岛"
        else:
            big = np.where(area_w > np.percentile(area_w[area_w > 0], 90))[0]
            worst = int(big[int(np.argmax(area_w[big]))]) if len(big) else 0
            picked = "样本岛"
        if True:
            m = lab_f == worst
            uv_w = UV[F[m]].reshape(-1, 2)
            cx_u, cy_u = uv_w[:, 0].mean(), uv_w[:, 1].mean()
            T = img.size[0]
            cx, cy = int(cx_u * T), int((1 - cy_u) * T)
            half = INSET // 2
            x0 = int(np.clip(cx - half, 0, T - INSET))
            y0 = int(np.clip(cy - half, 0, T - INSET))
            crop = img.convert("RGB").crop((x0, y0, x0 + INSET, y0 + INSET))
            A.paste(crop, (S - INSET - 14, 14))
            dd = ImageDraw.Draw(A)
            ddw = float(dens_all[worst])
            bx, by = S - INSET - 16, 12
            dd.rectangle([bx, by, S - 2, by + INSET + 62], outline=(255, 220, 60), width=3)
            dd.rectangle([bx + 2, by + INSET + 4, S - 4, by + INSET + 60], fill=(16, 16, 16))
            dd.text((bx + 8, by + INSET + 8), f"1:1 原生 {INSET}px",
                    font=_font(20), fill=(255, 220, 60))
            dd.text((bx + 8, by + INSET + 32),
                    f"{picked} {ddw:.0f} px/m · {area_w[worst] * 1e4:.0f} cm²",
                    font=_font(18), fill=(232, 232, 232))

    # 合成
    HIST = 150
    W = S * 3 + 40 * 2
    out = Image.new("RGB", (W, HDR + S + HIST + BAR + 56), (14, 14, 14))
    out.paste(A, (20, HDR))
    out.paste(B, (20 + S + 20, HDR))
    out.paste(C, (20 + (S + 20) * 2, HDR))

    d = ImageDraw.Draw(out)
    d.text((20, 10), title or Path(glb).stem, font=_font(34), fill=(236, 236, 236))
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
    for i, (lab, x) in enumerate((("① 贴图 + UV 岛边界（角标 1:1）", 20), ("② 密度热力（UV 空间）", 20 + S + 20),
                                  ("③ 空置/重叠（同按 3D 份额压暗）", 20 + (S + 20) * 2))):
        d.text((x, HDR - 30), lab, font=_font(20), fill=(150, 150, 150))

    # 3D 面积加权直方图（贴在②下方）：UV 里看着一片青，不代表身体不糊——口径按 3D 算才对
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

    # 色标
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
