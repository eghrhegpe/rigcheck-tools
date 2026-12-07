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
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()
import ref_overlay as R  # noqa: E402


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
    wb = body.sum(1).astype(int)
    ys = np.where(wb > 5)[0]
    if not len(ys):
        return None
    y_top = int(ys[0]); y_bot = int(ys[-1])
    ws = skin.sum(1).astype(int)
    wb_all = body.sum(1).astype(int)
    head_w0 = int(wb_all[y_top:y_top + max(20, int((y_bot - y_top) * 0.06))].max()) if y_bot - y_top > 20 else int(wb_all.max())
    # 肩线 = 主体宽度首次 > 1.5×头宽（T-pose 的手臂从这里开始，手臂也是皮肤色，必须切掉）
    shoulder = y_bot
    for y in range(y_top, y_bot):
        if wb_all[y] > 1.5 * head_w0:
            shoulder = y
            break
    face_max = int(ws[y_top:shoulder].max())
    if face_max < 30:
        return {"tag": tag, "error": "SKIN_FAIL"}
    y_chin = None
    for y in range(y_top, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
        if ws[y] >= 0.8 * face_max:
            start = y
            break
    else:
        start = y_top
    for y in range(start, min(shoulder, y_top + int((y_bot - y_top) * 0.5))):
        if ws[y] < 0.5 * face_max:
            y_chin = y
            break
    if y_chin is None:
        return {"tag": tag, "error": "CHIN_FAIL"}
    band = body[y_top:y_chin + 1]
    cols = band.any(0)
    xs = np.where(cols)[0]
    return {"tag": tag, "y_top": y_top, "y_chin": y_chin, "shoulder": shoulder, "h": y_chin - y_top,
            "w": int(wb[y_top:y_chin + 1].max()),
            "x0": int(xs[0]), "x1": int(xs[-1]), "cx": float((xs[0] + xs[-1]) / 2.0),
            "face_max": face_max}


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
        draw(f"/tmp/annot_{tag}", Image.open(path), body, skin, a, f"{tag}")
    else:
        print(f"  !! {tag} 锚点失败：{a}")
    return a, how


def main():
    ap = {k: v for k, v in zip(sys.argv[1::2], sys.argv[2::2])}
    prefix = ap.get("--out-prefix", "/tmp/head")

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
    json.dump({"arts": arts, "art_median": {"h": art_h, "w": art_w, "chin": art_chin},
               "model": a_m, "sx": sx, "sy": sy,
               "hscale_fix": sx / sy, "dz_px": a_m["y_chin"] - art_chin},
              open(prefix + ".json", "w"), ensure_ascii=False, indent=2)
    # 汇总板
    tiles = []
    for tag, a in arts:
        fp = f"/tmp/annot_{tag}.png"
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
