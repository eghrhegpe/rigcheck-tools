"""head_align_viz.py — U1c 对位：锚点检测 + **把怎么算的画出图**

    python3 _rigcheck/head_align_viz.py --ref tpose.png --model-mask tex_full.png --out-prefix out/head \
        [--ref2 副装=/path/tpose.png] [--ref3 权威=/path/立绘.jpg]

多参考是可选输入（`--ref2/--ref3` 给 `标签=路径`），资产名不进代码字面量：
工具对任何资产都能出，换资产只改命令行。

要点（对应 references/head-align-search.md）：
  * 发冠顶 = 主体掩膜最上一行（连续≥5px 才算）
  * 下巴线 = **脸皮肤掩膜**逐行宽度的塌陷行（< 0.5×脸色带最大宽），不是"最窄一行"，
    也不是主体掩膜——头发侧发会盖住下颌，用主体掩膜找下巴一定掉到脖子
  * 头宽 = 发冠顶→下巴线之间主体掩膜的最大行宽；头高 = 下巴线−发冠顶
  * 两侧候选各算一遍，离散度 >15% 判 UNSTABLE
输出：<prefix>.png（左：锚点画在原图上；右：两条宽度曲线 + 选中行）、<prefix>.json
"""
import tempfile
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio, write_json  # noqa: E402

ensure_utf8_stdio()
from core import ref_overlay as R  # noqa: E402
from head_anchor_core import anchors as _core_anchors  # 锚点唯一实现（2026-12-12 合并）


def skin_mask_art(rgb, body):
    """立绘肤色：暖调（G−B≥5、R−G<75）把白围裙/白衣排除掉。
    注意：T-pose 的手臂也是皮肤色，所以后面还要用肩线把手臂切出去。"""
    Rr, Gg, Bb = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    return body & (Rr > 232) & ((Gg - Bb) >= 5) & ((Rr - Gg) < 75)


def skin_mask_model(rgba):
    c = rgba[..., :3].astype(int)
    a = rgba[..., 3] > 128
    mx = c.max(2); mn = c.min(2)
    return (mx - mn < 20) & (mx > 110) & a       # 灰皮肤：低饱和 + 中高亮度（发色饱和≥40）


def anchors(body, skin, tag):
    """唯一实现见 head_anchor_core：本脚本原来缺前置守卫与退化梯子，会在
    "空掩膜 / 头顶贴边" 的参考上照样给出一组锚点数字（画出来很像对的）。
    现在与 head_align_apply 同一套判据、同一组码（P1_*／P3_*）。"""
    a = _core_anchors(body, skin, tag)
    if not a["ok"]:
        return {"tag": tag, "error": a["error"], "why": a["why"]}
    if "edge_warn" in a:
        print(f"  !! {a['edge_warn']}")
    return {k: a[k] for k in ("tag", "y_top", "y_chin", "shoulder", "h", "w", "x0", "x1", "cx", "face_max")}


def draw(prefix, img, body, skin, a, title):
    """左：原图裁头部 + 三条线（发冠顶/下巴线/头宽标尺）；右：宽度曲线。"""
    img = img.convert("RGB")
    W, H = img.size
    pad = 40
    y0, y1 = max(0, a["y_top"] - 30), min(H, a["y_chin"] + 90)
    x0, x1 = max(0, int(a["cx"]) - 190), min(W, int(a["cx"]) + 190)
    crop = img.crop((x0, y0, x1, y1))
    sc = 2
    crop = crop.resize((crop.width * sc, crop.height * sc), Image.LANCZOS)
    d = ImageDraw.Draw(crop)

    def X(v): return int((v - x0) * sc)
    def Y(v): return int((v - y0) * sc)
    d.line([(X(a["cx"] - a["w"] / 2), Y(a["y_top"])), (X(a["cx"] + a["w"] / 2), Y(a["y_top"]))],
           fill=(0, 200, 255), width=3)
    d.line([(X(a["cx"] - a["w"] / 2), Y(a["y_chin"])), (X(a["cx"] + a["w"] / 2), Y(a["y_chin"]))],
           fill=(255, 60, 120), width=3)
    d.line([(X(a["cx"]), Y(a["y_top"])), (X(a["cx"]), Y(a["y_chin"]))], fill=(255, 255, 0), width=2)
    d.text((8, 6), f"{title} 发冠y={a['y_top']} 下巴y={a['y_chin']} h={a['h']} w={a['w']}",
           fill=(255, 255, 255))
    d.text((8, Y(a["y_chin"]) - 24), "下巴线(红)", fill=(255, 90, 140))
    d.text((8, Y(a["y_top"]) + 4), "发冠顶(青)", fill=(0, 220, 255))

    # 右：宽度曲线
    ph, pw = crop.height, 420
    prof = Image.new("RGB", (pw, ph), (22, 22, 24))
    pd = ImageDraw.Draw(prof)
    wmax = max(int(body.sum(1)[y0:y1].max()), 1)
    for i, y in enumerate(range(y0, y1)):
        yy = int(i * ph / max(1, (y1 - y0)))
        bw = int(body.sum(1)[y]) / wmax * (pw - 60)
        sw = int(skin.sum(1)[y]) / wmax * (pw - 60)
        if bw: pd.line([(30, yy), (30 + bw, yy)], fill=(120, 120, 130))
        if sw: pd.line([(30, yy), (30 + sw, yy)], fill=(255, 190, 120))
    for y, col in ((a["y_top"], (0, 220, 255)), (a["y_chin"], (255, 60, 120))):
        yy = int((y - y0) * ph / max(1, (y1 - y0)))
        pd.line([(0, yy), (pw, yy)], fill=col, width=2)
    pd.text((6, 6), "灰=主体宽  橙=脸皮肤宽", fill=(200, 200, 200))
    out = Image.new("RGB", (crop.width + pw, ph), (0, 0, 0))
    out.paste(crop, (0, 0)); out.paste(prof, (crop.width, 0))
    out.save(prefix + ".png")


def one_ref(path, tag):
    rgb = np.array(Image.open(path).convert("RGB")).astype(int)
    body, how, _ = R.ref_mask(path)
    skin = skin_mask_art(rgb, body)
    a = anchors(body, skin, tag)
    if a and "h" in a:
        draw(_os.path.join(tempfile.gettempdir(), f"annot_{tag}"), Image.open(path), body, skin, a, f"{tag}")
    else:
        print(f"  !! {tag} 锚点失败：{a}")
    return a, how


def main():
    ap = {k: v for k, v in zip(sys.argv[1::2], sys.argv[2::2])}
    prefix = ap.get("--out-prefix", _os.path.join(tempfile.gettempdir(), "head"))

    refs = [("主参考", ap.get("--ref", ""))]
    for spec in (ap.get("--ref2", ""), ap.get("--ref3", "")):
        tag, _, p = spec.partition("=")          # --ref2 副装=/path/tpose.png
        if p:
            refs.append((tag or "副参考", p))
    arts = []
    print("== 立绘侧（多参考海选）==")
    for tag, p in refs:
        if not p:
            continue
        a, how = one_ref(p, tag)
        print(f"  {tag:14s} {a}")
        if a and "h" in a:
            arts.append((tag, a))

    mm = np.array(Image.open(ap["--model-mask"]).convert("RGBA"))
    if mm.shape[1] == 1548:
        mm = mm[:, 6:1542]
    body_m = mm[..., 3] > 128
    a_m = anchors(body_m, skin_mask_model(mm), "model")
    print("== 模型侧 ==")
    print("  model", a_m)
    if "h" in a_m:
        draw(prefix + "_model", Image.fromarray(mm), body_m, skin_mask_model(mm), a_m, "model")
    else:
        print("  !! model 锚点失败（灰皮肤口径抓不住脸，改走顶点路线）:", a_m)

    if not arts or not a_m or "h" not in a_m:
        print("锚点不成立 → 按规则 UNSTABLE，不出 sx/sy")
        return 2
    art_h = float(np.median([a["h"] for _, a in arts]))
    art_w = float(np.median([a["w"] for _, a in arts]))
    art_chin = float(np.median([a["y_chin"] for _, a in arts]))
    spread = (max(a["h"] for _, a in arts) - min(a["h"] for _, a in arts)) / art_h
    sx, sy = art_w / a_m["w"], art_h / a_m["h"]
    print(f"立绘中位 h={art_h:.0f} w={art_w:.0f} chin_y={art_chin:.0f} 头高离散度={spread:.1%}")
    print(f"sx={sx:.3f} sy={sy:.3f}  HSCALE修正={sx / sy:.3f}  dz={(a_m['y_chin'] - art_chin):+.0f}px(需上移为负)")
    write_json(prefix + '.json', {'arts': arts, 'art_median': {'h': art_h, 'w': art_w, 'chin': art_chin}, 'model': a_m, 'sx': sx, 'sy': sy, 'hscale_fix': sx / sy, 'dz_px': a_m['y_chin'] - art_chin}, indent=2)
    # 汇总板
    tiles = []
    for tag, a in arts:
        fp = _os.path.join(tempfile.gettempdir(), f"annot_{tag}.png")
        if Path(fp).exists():
            tiles.append(Image.open(fp))
    tiles.append(Image.open(prefix + "_model.png"))
    tw = max(t.width for t in tiles)
    sheet = Image.new("RGB", (tw, sum(t.height for t in tiles) + 10 * len(tiles)), (255, 255, 255))
    yy = 0
    for t in tiles:
        sheet.paste(t, (0, yy)); yy += t.height + 10
    sheet.save(prefix + "_sheet.png")
    print("画布 →", prefix + "_sheet.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())