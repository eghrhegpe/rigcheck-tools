# -*- coding: utf-8 -*-
"""test_palette_util.py — 分件调色板纯函数（系统 python 可直接跑）"""
import math
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from tools.part import palette_util as pu  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

OK = 0
BAD = []


def check(name, cond, detail=""):
    global OK
    if cond:
        OK += 1
    else:
        BAD.append((name, detail))


def q(rgb):
    return tuple(int(round(c * 255)) for c in rgb[:3])


names = ["body_%02d" % i for i in range(1, 14)] + ["head_%02d" % i for i in range(1, 25)] \
        + ["hand_%02d" % i for i in range(1, 6)] + ["foot_01"]

# 1 数量对齐
pal = pu.auto_palette(names)
check("件数一致", len(pal) == len(names), "%d vs %d" % (len(pal), len(names)))

# 2 8bit 后互不相同（这就是「一片橙」的反面）
qs = [q(pal[n]) for n in names]
check("50 件颜色互不相同", len(set(qs)) == len(qs), "唯一 %d/%d" % (len(set(qs)), len(qs)))

# 3 确定性：顺序不同的同一集合 → 同一组颜色
pal2 = pu.auto_palette(list(reversed(names)))
check("对顺序不敏感", all(pal[n] == pal2[n] for n in names))

# 4 每个颜色都不是灰（饱和/明度真的分开了）
def sat(rgb):
    h, s, v = math.nan, 0.0, 0.0
    m, M = min(rgb[:3]), max(rgb[:3])
    s = 0.0 if M < 1e-9 else (M - m) / M
    return s
check("全部有彩度", all(sat(pal[n]) > 0.2 for n in names),
      "min sat %.3f" % min(sat(pal[n]) for n in names))

# 5 色相均分：任意两件的色相间隔 >= 0.6/n（这就是「一片橙」的钉子）
def hue(rgb):
    import colorsys
    return colorsys.rgb_to_hsv(*rgb[:3])[0]
hs = sorted(hue(pal[n]) for n in names)
gap = min(min(hs[i + 1] - hs[i] for i in range(len(hs) - 1)), 1.0 - (hs[-1] - hs[0]))
check("色相均分（无撞色相）", gap >= 0.6 / len(names), "最小间隔 %.4f（需 >= %.4f）"
      % (gap, 0.6 / len(names)))

# 5b 按大小排色：最大的两件色相必须拉开（否则最大件同色系 → 又是「一片橙」）
w = {n: 10000 - i * 37 for i, n in enumerate(sorted(names))}
big = sorted(names, key=lambda n: -w[n])
pw = pu.auto_palette(names, weights=w)
h0, h1 = hue(pw[big[0]]), hue(pw[big[1]])
dh = min(abs(h0 - h1), 1 - abs(h0 - h1))
check("最大两件色相差 > 0.30", dh > 0.30, "%.3f（%s vs %s）" % (dh, big[0], big[1]))
check("VDC 前 8 项撒开", len({round(pu._vdc(i), 4) for i in range(8)}) == 8,
      str([round(pu._vdc(i), 3) for i in range(8)]))

# 6 撞色时微调而不是复用：同名再算一次结果稳定
check("重算稳定", pu.auto_palette(names) == pal)

# 7 图例网格
c, r, cells = pu.legend_layout(50)
check("图例 50 件排得下", len(cells) == 50 and c * r >= 50, "%dx%d" % (c, r))
check("图例坐标不重复", len(set(cells)) == 50)
check("图例左上起行优先", cells[0] == (0, 0) and cells[1] == (1, 0))
c0, r0, e0 = pu.legend_layout(0)
check("0 件不炸", c0 == 0 and r0 == 0 and e0 == [])

if BAD:
    print("FAIL %d 项：" % len(BAD))
    for n, d in BAD:
        print("  -", n, d)
    sys.exit(1)
print("OK %d 项（调色板 50 件互异、最小色距/确定性/图例网格）" % OK)

# 成功路径也出结论：上面没退出就走这条（rc 语义不变，只多一行 RESULT）
raise SystemExit(emit_rc(0))
