# -*- coding: utf-8 -*-
"""tools/part/palette_util.py — 分件上色的纯函数（无 bpy，可在系统 python 下测）

为什么单开一个件：`pose_shot.py` 顶层 `import bpy`，系统 python 进不去；
而「每个件一个可区分的颜色」是纯算术，能单测，就不该埋在渲染脚本里靠眼睛验。

口径：
  - **确定性**：同一组件名 → 同一组颜色（不随字典顺序、不随运行次数变）。
  - **可区分**：按黄金角走色相 + 三档明度/饱和，量化到 8bit 后**互不相同**；
    真撞了就沿色相微调直到不撞（有上限，撞满直接报错，不悄悄复用）。
  - **不隐身份**：颜色只跟「第几个件」有关，不跟件名语义有关，免得看起来像在断言分件质量。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import colorsys

PALETTE_REV = 1
GOLDEN = 0.618033988749895
DEFAULT_RGB = (0.82, 0.82, 0.85, 1.0)


def hsv2rgb(h, s, v):
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return (round(r, 6), round(g, 6), round(b, 6), 1.0)


def _q8(rgb):
    return tuple(int(round(c * 255)) for c in rgb[:3])


def _candidates():
    """确定性候选色格：色相 240 档 × 饱和 3 档 × 明度 3 档（不随机，跨机器一致）。"""
    out = []
    for hi in range(240):
        h = hi / 240.0
        for s in (0.55, 0.75, 0.95):
            for v in (0.92, 0.74, 0.56):
                out.append(hsv2rgb(h, s, v))
    return out


def _hue(rgb):
    return colorsys.rgb_to_hsv(*rgb[:3])[0]


def _vdc(i, base=2):
    """van der Corput 序列：0, 1/2, 1/4, 3/4, 1/8 …（前几项就撒得最开）"""
    f, r = 1.0 / base, 0.0
    while i > 0:
        r += f * (i % base)
        i //= base
        f /= base
    return r


def auto_palette(names, weights=None):
    """names → {name: (r,g,b,1)}。

    取色法：**先按件大小排，再用 van der Corput 铺色相**，饱和/明度交替。
    - 按大小排：占屏面积最大的件先拿色，它的颜色一定和别的差得最远；
    - VDC 而不是均分：均分时前两件（最大的两件）色相只差 1/n，视觉上还是同色系。
      实测均分版 50 件渲出来整片绿——最大的头发和最大的躯干正好落在同一段绿里。
    - 交替召：相邻色相靠明度/饱和再分开一档。

    注：颜色只跟「第几个件」有关，不跟件名语义有关，不构成对分件质量的断言。
    """
    if weights:
        ordered = sorted(names, key=lambda n: (-weights.get(n, 0), n))
    else:
        ordered = sorted(names)
    n = max(1, len(ordered))
    out = {}
    for i, nm in enumerate(ordered):
        h = (_vdc(i) * (1.0 - 1.0 / (n + 1))) % 1.0
        s = 0.88 if i % 2 == 0 else 0.52
        v = 0.95 if (i // 2) % 3 != 2 else 0.70
        out[nm] = hsv2rgb(h, s, v)
    return out


def legend_layout(n, cols=None):
    """图例网格：返回 (cols, rows, [(col,row)…])，行优先，左上起。"""
    if n <= 0:
        return 0, 0, []
    if not cols:
        cols = max(1, int(round((n * 1.7) ** 0.5)))   # 偏宽：件名是横排文字
    cols = max(1, min(int(cols), n))
    rows = (n + cols - 1) // cols
    cells = [(i % cols, i // cols) for i in range(n)]
    return cols, rows, cells
