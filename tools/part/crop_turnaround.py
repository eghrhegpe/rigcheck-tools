"""把 T 姿势三视图拼图裁成单视角图（Blender 内置 numpy，无 PIL 依赖）。

用法：
  blender -b --factory-startup -P _rigcheck/crop_turnaround.py -- \
    --sheet <拼图路径> --out-dir <输出目录> --prefix <文件名前缀> \
    --split <切分像素x1>,<切分像素x2> [--height-px H]

输入 PNG 尺寸 1536x1024，三视图并排。输出 front/side/back 三张 PNG。
"""
# path bootstrap: repo root + script dir (moved into tools/part)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import os
import sys

import bpy
import numpy as np


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    p = argparse.ArgumentParser()
    p.add_argument("--sheet", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--prefix", required=True)
    p.add_argument("--split", required=True, help="两个切分 x 坐标，逗号分隔")
    p.add_argument("--height-px", type=int, default=0, help="裁掉底部多少像素（可选）")
    return p.parse_args(argv)


def main():
    args = parse_args()
    x1, x2 = [int(v) for v in args.split.split(",")]
    img = bpy.data.images.load(args.sheet, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    px = buf.reshape(h, w, 4)

    # Blender 像素原点在左下：行号 0 = 画面最底部。
    # 裁掉底部 height_px 像素 = 保留 [height_px, h) 这些行（上部）。
    y_begin = args.height_px if args.height_px > 0 else 0
    slices = [
        ("front", 0, x1),
        ("side", x1, x2),
        ("back", x2, w),
    ]
    os.makedirs(args.out_dir, exist_ok=True)
    print(f"SHEET {w}x{h} split=({x1},{x2}) y_begin={y_begin}")
    for name, xa, xb in slices:
        crop = px[y_begin:h, xa:xb, :]
        ch, cw = crop.shape[:2]
        out = bpy.data.images.new(name=f"crop_{name}", width=cw, height=ch, alpha=True)
        out.pixels.foreach_set(crop.ravel())
        out.filepath_raw = os.path.join(args.out_dir, f"{args.prefix}_{name}.png")
        out.file_format = "PNG"
        out.save()
        print(f"WROTE {out.filepath_raw} ({cw}x{ch})")
        bpy.data.images.remove(out)


if __name__ == "__main__":
    main()
