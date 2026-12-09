# -*- coding: utf-8 -*-
"""sect_grid.py — 把切片格子拼成网格图（纯 PIL，不 import bpy）。

为什么单独一文件：Blender 自带 python 没有 PIL（闸门里 `import PIL` 直接
`No module named 'PIL'`），所以「出格子」留在 Blender 侧、**拼图回到系统 python**。
两个调用方：`section_matrix.py`（手动跑矩阵）与 `run.py bindgate`（判红自动拼）。
"""
from pathlib import Path
def compose_grid(rows, out, title, subtitle="", degs=None):
    """把格子拼成网格（PIL）：行=骨、列=角度，每格下标 OK/FAIL + p999。"""
    from PIL import Image, ImageDraw, ImageFont
    def F(sz):
        for fp in ("/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
                   "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                   "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
            if Path(fp).exists():
                return ImageFont.truetype(fp, sz)
        return ImageFont.load_default()
    bones = sorted({r[1] for r in rows}, key=lambda x: [r[1] for r in rows].index(x))
    degs = degs or sorted({r[2] for r in rows})
    CW, CH, PAD, TOP, LAB, GUT = 296, 236, 8, 104, 36, 76
    W = GUT + PAD + len(degs) * (CW + PAD)
    H = TOP + len(bones) * (CH + LAB + PAD)
    img = Image.new("RGB", (W, H), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.text((GUT, 12), title, font=F(21), fill=(20, 20, 20))
    if subtitle:
        d.text((GUT, 44), subtitle, font=F(14), fill=(95, 95, 95))
    for i, dg in enumerate(degs):
        d.text((GUT + PAD + i * (CW + PAD) + CW // 2, TOP - 18), "%+.0f°" % dg,
               font=F(16), fill=(40, 40, 40), anchor="ma")
    fv = F(16)
    for r, b in enumerate(bones):
        d.text((GUT // 2, TOP + r * (CH + LAB + PAD) + CH // 2), b.replace("DEF-spine.", "sp."),
               font=F(14), fill=(60, 60, 60), anchor="mm")
    for tag, b, dg, z, p999, spike, n_hot, png in rows:
        col, row = degs.index(dg), bones.index(b)
        x = GUT + PAD + col * (CW + PAD)
        y = TOP + row * (CH + LAB + PAD)
        img.paste(Image.open(png).convert("RGB").resize((CW, CH)), (x, y))
        ok = p999 < 3.0
        c = (25, 115, 45) if ok else (175, 30, 30)
        d.rectangle([x, y, x + CW - 1, y + CH - 1], outline=(228, 228, 228))
        d.text((x + 4, y + CH + 7), ("OK " if ok else "FAIL ") + "%.2fx" % p999, font=fv, fill=c)
    img.save(out)
    return out


