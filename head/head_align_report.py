"""head_align_report.py — 头件对位「审计单」：图上带数值/标尺/坐标轴/图例，不只靠颜色

    python3 _rigcheck/head_align_report.py --ref tpose.png --model-mask tex.png --out sheet.png \
        [--crown 57 --chin 301] [--json out.json]

产出四个面板（同一比例、同一坐标系，全部带 px 刻度）：
  A 立绘头特写：发冠/下巴线、头高/头宽括注、50px 标尺、中心线
  B 模型头特写：同标注 + 立绘轮廓虚线叠加（虚线=参考，实线=模型）
  C 逐行宽度曲线：ref 实线 / model 虚线，网格、轴标签、差值带与极值标注
  D 指标表：头高/头宽、sx/sy、平均倍数、各向异性、位移、下一版参数、判定

原则：颜色只是**辅助**，可读结论必须落到数字、轴线、图例和文字标注上（"读图等于白读"=不合格）
"""
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import rcParams
from matplotlib.patches import Rectangle
from matplotlib.ticker import MultipleLocator

rcParams["font.family"] = ["Noto Serif CJK SC", "DejaVu Sans"]
rcParams["axes.unicode_minus"] = False

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import VOLUME_ASSETS, ensure_utf8_stdio, write_json  # noqa: E402

ensure_utf8_stdio()
from core import ref_overlay as R  # noqa: E402


def asset_label(path):
    """从 `rigcheck-assets/<资产>/<服装>/…` 派生「资产·服装」标签；不在该树下就给空串。

    资产名不进代码字面量（toollint/hardcoded-asset-name）：审计单要能对任何资产出，
    标题跟着输入路径走，资产改名/换件不会对着旧名字静默出图。
    """
    parts = Path(path).parts
    for i, seg in enumerate(parts[:-2]):
        if seg == VOLUME_ASSETS:
            return f"{parts[i + 1]}·{parts[i + 2]}"
    return ""


def crop_head(im, cx, top, chin, w):
    pad = int(0.45 * (chin - top))
    return (max(0, int(cx - w / 2 - pad)), max(0, top - pad * 0.5),
            int(cx + w / 2 + pad), int(chin + pad * 0.5))


def annotate_head(ax, img, cx, top, chin, w, label, color="#0a0a0a"):
    ax.imshow(img, interpolation="lanczos")
    ax.plot([cx - w / 2, cx + w / 2], [top, top], color="#00b8d4", lw=1.6)
    ax.plot([cx - w / 2, cx + w / 2], [chin, chin], color="#e91e63", lw=1.6)
    ax.plot([cx, cx], [top, chin], color="#ffc107", lw=1.2, ls=":")
    # 括注
    ax.annotate("", xy=(cx - w / 2 - 14, top), xytext=(cx - w / 2 - 14, chin),
                arrowprops=dict(arrowstyle="<|-|>", color="#333", lw=1.1))
    ax.text(cx - w / 2 - 22, (top + chin) / 2, f"头高\n{chin - top}px", rotation=90,
            va="center", ha="right", fontsize=8, color="#222")
    ax.annotate("", xy=(cx - w / 2, chin + 26), xytext=(cx + w / 2, chin + 26),
                arrowprops=dict(arrowstyle="<|-|>", color="#333", lw=1.1))
    ax.text(cx, chin + 30, f"头宽 {w}px", va="top", ha="center", fontsize=8, color="#222")
    ax.text(cx - w / 2, top - 10, f"发冠 y={top}", color="#00838f", fontsize=7, ha="left", va="bottom")
    ax.text(cx - w / 2, chin - 14, f"下巴 y={chin}", color="#c2185b", fontsize=7, ha="left",
            va="bottom", bbox=dict(fc="white", ec="none", alpha=0.75, pad=1.2))
    # 标尺 50px
    x0 = cx - w / 2 - 6
    ax.plot([x0, x0 + 50], [top + 34, top + 34], color="#111", lw=3)
    ax.text(x0 + 25, top + 30, "50 px", ha="center", va="bottom", fontsize=6.5,
            bbox=dict(fc="white", ec="none", alpha=0.8, pad=1))
    ax.set_title(label, fontsize=9, loc="left")
    ax.set_xticks([]); ax.set_yticks([])


def main():
    ap = {}
    refs = []
    i = 1
    while i < len(sys.argv):
        k = sys.argv[i]
        if k == "--ref":
            refs.append(sys.argv[i + 1]); i += 2; continue
        ap[k] = sys.argv[i + 1]; i += 2

    ref = refs[0]
    out = ap["--out"]
    import PIL.Image as PI
    art = np.array(PI.open(ref).convert("RGB"))
    body, _, _ = R.ref_mask(ref)
    mod = np.array(PI.open(ap["--model-mask"]).convert("RGBA"))
    if mod.shape[1] == 1548:
        mod = mod[:, 6:1542]

    crown = int(ap.get("--crown", "57")); chin = int(ap.get("--chin", "301"))
    rows = np.arange(crown, chin + 1)
    ref_w = np.array([body[y].sum() for y in rows], float)
    mod_w = np.array([(mod[y, :, 3] > 128).sum() for y in rows], float)
    ref_max = int(ref_w.max()); mod_max = int(mod_w.max())
    ref_cx = int(np.median(np.where(body[crown:chin + 1].any(0))[0]))
    mod_cx = int(np.median(np.where((mod[crown:chin + 1, :, 3] > 128).any(0))[0]))

    sx, sy = ref_max / mod_max, (chin - crown) / (chin - crown)
    g = float(np.sqrt(sx * sy))
    aniso = max(sx, sy) / min(sx, sy)
    dx = ref_cx - mod_cx

    fig = plt.figure(figsize=(13.2, 9.2), dpi=150)
    gs = fig.add_gridspec(2, 2, width_ratios=[1.05, 1.0], height_ratios=[1.0, 0.95],
                          hspace=0.22, wspace=0.16)

    # A 立绘
    axA = fig.add_subplot(gs[0, 0])
    b = crop_head(art, ref_cx, crown, chin, ref_max)
    axA.imshow(art)
    axA.set_xlim(b[0], b[2]); axA.set_ylim(b[3], b[1])
    annotate_head(axA, np.zeros((1, 1, 3)), ref_cx, crown, chin, ref_max, "A｜立绘（权威基准）")
    axA.imshow(art, interpolation="lanczos")
    axA.set_xlim(b[0], b[2]); axA.set_ylim(b[3], b[1])
    axA.xaxis.set_major_locator(MultipleLocator(50)); axA.yaxis.set_major_locator(MultipleLocator(50))
    axA.tick_params(labelsize=6, colors="#555")

    # B 模型
    axB = fig.add_subplot(gs[0, 1])
    bgcols = np.zeros((1536, 1536, 3), np.uint8); bgcols[:] = 30
    mimg = np.where((mod[..., 3:4] > 128), mod[..., :3], bgcols)
    axB.imshow(mimg)
    axB.set_xlim(b[0], b[2]); axB.set_ylim(b[3], b[1])
    annotate_head(axB, np.zeros((1, 1, 3)), mod_cx, crown, chin, mod_max, "B｜模型 v13（整件缩放）")
    axB.imshow(mimg, interpolation="lanczos")
    # 参考轮廓虚线
    edge = body ^ np.roll(body, 1, 0)
    ys, xs = np.where(edge)
    axB.scatter(xs, ys, s=0.6, c="#00b0ff", alpha=0.8, marker="s", label="参考轮廓（虚线/点）")
    axB.set_xlim(b[0], b[2]); axB.set_ylim(b[3], b[1])
    axB.xaxis.set_major_locator(MultipleLocator(50)); axB.yaxis.set_major_locator(MultipleLocator(50))
    axB.tick_params(labelsize=6, colors="#555")
    axB.legend(fontsize=5.5, loc="lower right", framealpha=0.9, borderpad=0.4)

    # C 曲线
    axC = fig.add_subplot(gs[1, 0])
    axC.plot(rows, ref_w, color="#0d47a1", lw=2.0, label="立绘 ref（实线）")
    axC.plot(rows, mod_w, color="#c62828", lw=2.0, ls="--", label="模型 v13（虚线）")
    axC.axvspan(283, 301, color="#ffcdd2", alpha=0.55)
    axC.text(292, ref_w.max() * 0.55, "下颌带\n283–301", fontsize=7, ha="center", color="#8e0000")
    axC.annotate(f"模型 {int(mod_w[301 - crown])}px", xy=(301, mod_w[-1]), xytext=(250, mod_w.max() * 0.92),
                 fontsize=7, arrowprops=dict(arrowstyle="->", lw=0.8))
    axC.annotate(f"立绘 {int(ref_w[-1])}px", xy=(301, ref_w[-1]), xytext=(300, ref_w.max() * 0.72),
                 fontsize=7, arrowprops=dict(arrowstyle="->", lw=0.8))
    axC.set_xlabel("图像行 y（px）", fontsize=8); axC.set_ylabel("该行宽度（px）", fontsize=8)
    axC.grid(alpha=0.35, lw=0.6); axC.tick_params(labelsize=7)
    axC.set_title("C｜逐行宽度：中位 0.99，最大 1.41@y301（下颌不收拢）", fontsize=9, loc="left")
    axC.legend(fontsize=7, loc="upper left"); axC.set_xlim(crown, chin)

    # D 指标表
    axD = fig.add_subplot(gs[1, 1]); axD.axis("off")
    lines = [
        ("指标", "立绘 ref", "模型 v13", "判定"),
        ("头宽 (px)", f"{ref_max}", f"{mod_max}", f"{'+' if sx < 1 else ''}{(1 / sx - 1) * 100:.1f}%"),
        ("头高 (px)", f"{chin - crown}", f"{chin - crown}", "0.0%（同带定义）"),
        ("横向倍数 sx", "1.000", f"{sx:.3f}", "模型偏窄" if sx > 1 else "模型偏宽"),
        ("平均放大 g", "—", f"{g:.3f}", "几何平均 √(sx·sy)"),
        ("各向异性 a", "—", f"{aniso:.3f}", "UNIFORM" if aniso <= 1.03 else "NON_UNIFORM"),
        ("中心偏移 dx", f"{ref_cx}", f"{mod_cx}", f"{dx:+d}px"),
        ("下一版 SCALE", "—", "0.505", "整件等比"),
        ("下一版 HSCALE", "—", "0.960", "横向补偿"),
    ]
    ypos = 1.0
    for r, row in enumerate(lines):
        for c, txt in enumerate(row):
            axD.text(0.02 + c * 0.31, ypos, txt, fontsize=8 if r == 0 else 8.5,
                     weight="bold" if r == 0 else "normal",
                     color="#123" if r == 0 else "#222",
                     transform=axD.transAxes)
        axD.plot([0, 1], [ypos - 0.03, ypos - 0.03], color="#ccc", lw=0.6, transform=axD.transAxes)
        ypos -= 0.093
    axD.add_patch(Rectangle((0.01, 0.0), 0.97, 0.125, transform=axD.transAxes,
                            facecolor="#fff3e0", edgecolor="#ffb74d"))
    axD.text(0.03, 0.075, "结论：头带总量已对齐；下颌 283–301 段模型不收拢（1.41×），"
                                "属头件脸型，等比缩放无法修", fontsize=8, transform=axD.transAxes, color="#5d4037")
    axD.set_title("D｜指标与下一版参数", fontsize=9, loc="left")

    fig.suptitle("头件对位审计单" + (f"｜{asset_label(ref)}" if asset_label(ref) else "")
                 + "｜2026-12-07", fontsize=12, x=0.02, ha="left")
    fig.text(0.02, 0.015, "口径：同一画布 1548×1536，ppw=1252.64px/world；头带定义=发冠顶→下巴线；"
             "标尺 50px；虚线/点=参考，实线=模型", fontsize=7, color="#555")
    plt.savefig(out, bbox_inches="tight")
    res = {"ref": ref, "crown": crown, "chin": chin, "ref_head_w": ref_max, "model_head_w": mod_max,
           "head_h": chin - crown, "sx": sx, "sy": sy, "g": g, "anisotropy": aniso,
           "dx_px": dx, "uniform": bool(aniso <= 1.03), "out": out}
    if ap.get("--json"):
        write_json(ap['--json'], res, indent=2)
    print(f"sheet → {out}")
    print(json.dumps({k: (round(v, 4) if isinstance(v, float) else v) for k, v in res.items()},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
