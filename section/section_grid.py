# -*- coding: utf-8 -*-
"""section_grid.py — 把切片格子拼成网格图（纯 PIL，不 import bpy）。

为什么单独一文件：Blender 自带 python 没有 PIL（闸门里 `import PIL` 直接
`No module named 'PIL'`），所以「出格子」留在 Blender 侧、**拼图回到系统 python**。
两个调用方：`section_matrix.py`（手动跑矩阵）与 `run.py bindgate`（判红自动拼）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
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
    # 行按「FAIL 数」降序排：先看坏得最多的骨，别让人自己数
    fail_n = {}
    for r in rows:
        fail_n[r[1]] = fail_n.get(r[1], 0) + (1 if r[4] >= 3.0 else 0)
    bones = sorted(fail_n, key=lambda b: (-fail_n[b], min(r[3] for r in rows if r[1] == b)))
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
    worst = max(rows, key=lambda r: r[4]) if rows else None
    for tag, b, dg, z, p999, spike, n_hot, png in rows:
        col, row = degs.index(dg), bones.index(b)
        x = GUT + PAD + col * (CW + PAD)
        y = TOP + row * (CH + LAB + PAD)
        img.paste(Image.open(png).convert("RGB").resize((CW, CH)), (x, y))
        ok = p999 < 3.0
        c = (25, 115, 45) if ok else (175, 30, 30)
        is_worst = worst is not None and tag == worst[0]
        d.rectangle([x, y, x + CW - 1, y + CH - 1],
                    outline=(190, 30, 30) if is_worst else (228, 228, 228),
                    width=4 if is_worst else 1)
        d.text((x + 4, y + CH + 7), ("OK " if ok else "FAIL ") + "%.2fx" % p999, font=fv, fill=c)
    if worst is not None:
        d.text((W - 12, 12), "红框 = 最坏格 %.2fx" % worst[4], font=F(15),
               fill=(190, 30, 30), anchor="ra")
    img.save(out)
    return out


