# -*- coding: utf-8 -*-
"""stereo_pair.py — 把 L/R 视差对做成三种观看形态（PIL，系统 python）

    python _rigcheck/stereo_pair.py --dir DIR --tag T [--view q34] [--state now] [--size 900]

三种形态，按用途挑：

1. **平行眼/交叉眼并排图**（`*_sbs.png`）：两张并排，靠眼睛自己“合像”。不戴任何设备，
   是评审截图里最省事的一版；缺点是没练过的人看不出来。
2. **红青立体图**（`*_anaglyph.png`）：左帧取 R、右帧取 G/B 合成，红青眼镜直接能看；
   打印/发群里也不会失真。
3. **抖动 GIF**（`*_wiggle.gif`）：两帧来回切，靠运动视差判前后——**最不挑观看条件**，
   在手机上一眼就能看出裙片谁压谁，且不需要任何眼镜。

为什么还要这一套：2026-12-09 用户反馈「空间构图看不清楚远近关系」，单张静止图哪怕加了
地面和透视，深度仍然只能靠遮挡与阴影推断；视差是直接给「前后位移」的方法。
"""
# architecture: 工具下沉到 tools/rig 后，把工具仓根放回 sys.path 供根级公共层 import。
import os as _arch_os, sys as _arch_sys
_ARCH_ROOT = _arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.dirname(_arch_os.path.abspath(__file__))))
if _ARCH_ROOT not in _arch_sys.path:
    _arch_sys.path.insert(0, _ARCH_ROOT)
import argparse, os
from PIL import Image


def load(d, tag, state, view, sfx):
    p = os.path.join(d, "%s_%s_%s_%s.png" % (tag, state, view, sfx))
    if not os.path.exists(p):
        raise SystemExit("缺帧：%s" % p)
    return Image.open(p).convert("RGB")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True)
    ap.add_argument("--tag", required=True)
    ap.add_argument("--view", default="q34")
    ap.add_argument("--state", default="now")
    ap.add_argument("--size", type=int, default=900)
    a = ap.parse_args()

    L = load(a.dir, a.tag, a.state, a.view, "L").resize((a.size, a.size))
    R = load(a.dir, a.tag, a.state, a.view, "R").resize((a.size, a.size))

    # 1) 并排（平行眼：左帧在左）
    sbs = Image.new("RGB", (a.size * 2 + 12, a.size), (18, 20, 26))
    sbs.paste(L, (0, 0)); sbs.paste(R, (a.size + 12, 0))
    p1 = os.path.join(a.dir, "%s_%s_%s_sbs.png" % (a.tag, a.state, a.view))
    sbs.save(p1)

    # 2) 红青：左帧 R 通道 + 右帧 G/B（红青眼镜左红右青）
    lr, lg, lb = L.split()
    rr, rg, rb = R.split()
    ana = Image.merge("RGB", (lr, rg, rb))
    p2 = os.path.join(a.dir, "%s_%s_%s_anaglyph.png" % (a.tag, a.state, a.view))
    ana.save(p2)

    # 3) 抖动 GIF（两帧循环，0.35s/帧）
    gif = os.path.join(a.dir, "%s_%s_%s_wiggle.gif" % (a.tag, a.state, a.view))
    small = [im.resize((a.size, a.size), Image.LANCZOS).convert("P", palette=Image.ADAPTIVE, colors=128)
             for im in (L, R)]
    small[0].save(gif, save_all=True, append_images=small[1:], duration=350, loop=0, optimize=True)
    print("STEREO %s | %s | %s" % (p1, p2, gif))


if __name__ == "__main__":
    main()
