"""make_pen_sheet.py — 把 hair_pen_shot.py 的三张渲染拼成带 caption 的取证表。

单独成文件是因为 Blender 自带解释器没有 PIL，必须在系统 python3 里拼
（同 bind_views 的 `_sheet_python` 理由）。
"""
import os
import sys

from PIL import Image, ImageDraw, ImageFont


def main():
    args = sys.argv[1:]
    outdir, pose, n_inside, dmax, min_mm = args[:5]
    mode = args[5] if len(args) > 5 else "刚性摆姿（无弹簧）"
    views = [v for v in ("front", "side", "back") if os.path.exists(os.path.join(outdir, "pen_%s.png" % v))]
    ims = []
    for v in views:
        base = Image.open(os.path.join(outdir, "pen_%s.png" % v)).convert("RGB")
        mp = os.path.join(outdir, "pen_marks_%s.png" % v)
        if os.path.exists(mp):
            mk = Image.open(mp).convert("RGBA")
            # 标记层 85% 叠上去：既保留发丝明暗，又能看见壳内的红点
            mk.putalpha(mk.getchannel("A").point(lambda a: int(a * 0.85)))
            base = Image.alpha_composite(base.convert("RGBA"), mk).convert("RGB")
        ims.append(base)
    w, h = ims[0].size
    cap = 120
    sheet = Image.new("RGB", (w * len(ims), h + cap), (250, 250, 252))
    for k, im in enumerate(ims):
        sheet.paste(im, (k * w, 0))
    d = ImageDraw.Draw(sheet)
    d.line([(0, h + 1), (sheet.width, h + 1)], fill=(200, 200, 205), width=2)
    font = "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc"
    f_big, f_small = ImageFont.truetype(font, 26), ImageFont.truetype(font, 19)
    for k, v in enumerate(views):
        # 头被头发包住，正/背靠肉眼容易判错（45° 低头时更像）。只按相机轴向标，不猜前后。
        d.text((k * w + 12, 8), {"front": "视 A · +X 侧", "side": "视 B · 侧面", "back": "视 C · −X 侧"}[v],
               font=f_small, fill=(40, 40, 48))
    head = "低头 %s · 发丝扎进躯干：%s 个顶点，最深 %s mm" % (pose.replace("Head:", "").replace("X", "°"), n_inside, dmax)
    sub = "红球=穿透点（越大越深，仅标 ≥%smm）；黄尺=最深点 %smm；灰=发件，蓝=上衣+手袖；红点走 X 光叠加（否则被壳挡住）" % (min_mm, dmax)
    sub2 = "口径：%s。弹簧数另见 spring_node/penetrate.mjs / ADR 二十.177" % mode
    d.text((18, h + 14), head, font=f_big, fill=(28, 28, 32))
    d.text((18, h + 52), sub, font=f_small, fill=(70, 70, 78))
    d.text((18, h + 80), sub2, font=f_small, fill=(120, 120, 130))
    out = os.path.join(outdir, "pen_sheet.png")
    sheet.save(out)
    print("SHEET", out)


if __name__ == "__main__":
    main()
