# -*- coding: utf-8 -*-
"""obj_xform.py — 给 obj 施加已知刚体变换（做鲁棒性负向用例用）

    python _rigcheck/obj_xform.py <in.obj> <out.obj> [--shift dx,dy,dz]
                                   [--roty 度] [--rotz 度] [--scale s] [--json gt.json]

  轴：**tripo/混元 导出的 obj 是 Y-up**（身高在 y 上），所以「把角色转个朝向」是 `--roty`；
  `--rotz` 转的是深度轴，等于把人整体**侧倾**——那是另一类负向用例，不是朝向。

为什么需要（2026-12-11）：
  「骨在不在角色上」最容易在**位置不规整**的资产上翻车：角色被放在场景角落、
  手拿道具、整体旋转、导出时缩放过。要证明对齐算法扛得住，必须拿**已知真值**的
  变换去撞它，而不是拿一件恰好居中的网格自我感觉良好。

  `--json` 写出该变换的 4x4 矩阵（行优先），供后续把干净解的骨位变换到扰动坐标系做对账。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
import json
import math
import sys


def main():
    argv = sys.argv[1:]
    if len(argv) < 2 or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    src, dst = argv[0], argv[1]
    sh = (0.0, 0.0, 0.0)
    rotz = 0.0
    roty = 0.0
    sc = 1.0
    js = None
    i = 2
    while i < len(argv):
        a = argv[i]
        if a == "--shift":
            sh = tuple(float(x) for x in argv[i + 1].split(","))
            if len(sh) != 3:
                print("OBJXFORM-BAD-SHIFT 需要 dx,dy,dz")
                return 2
            i += 2; continue
        if a == "--rotz":
            rotz = float(argv[i + 1]); i += 2; continue
        if a == "--roty":
            roty = float(argv[i + 1]); i += 2; continue
        if a == "--scale":
            sc = float(argv[i + 1]); i += 2; continue
        if a == "--json":
            js = argv[i + 1]; i += 2; continue
        i += 1

    th = math.radians(rotz)
    ca, sa = math.cos(th), math.sin(th)
    tb = math.radians(roty)
    cb, sb = math.cos(tb), math.sin(tb)
    out = []
    n = 0
    with open(src, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("v "):
                p = line.split()
                x, y, z = float(p[1]), float(p[2]), float(p[3])
                x, y, z = x * sc, y * sc, z * sc
                x, z = x * cb + z * sb, -x * sb + z * cb      # 绕 Y（身高轴）= 转朝向
                x, y = x * ca - y * sa, x * sa + y * ca       # 绕 Z（深度轴）= 侧倾
                x, y, z = x + sh[0], y + sh[1], z + sh[2]
                out.append("v %.6f %.6f %.6f\n" % (x, y, z))
                n += 1
            else:
                out.append(line)
    with open(dst, "w", encoding="utf-8") as f:
        f.writelines(out)

    # 4x4 行优先：M = T * Rz * S
    S = [[sc, 0, 0, 0], [0, sc, 0, 0], [0, 0, sc, 0], [0, 0, 0, 1]]
    R = [[ca, -sa, 0, 0], [sa, ca, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
    T = [[1, 0, 0, sh[0]], [0, 1, 0, sh[1]], [0, 0, 1, sh[2]], [0, 0, 0, 1]]
    M = [[sum(T[r][k] * R[k][c2] for k in range(4)) for c2 in range(4)] for r in range(4)]
    M = [[sum(M[r][k] * S[k][c2] for k in range(4)) for c2 in range(4)] for r in range(4)]
    print("OBJXFORM %s -> %s verts=%d shift=%s roty=%.1f rotz=%.1f scale=%.3f" % (
        src.split("/")[-1], dst.split("/")[-1], n, sh, roty, rotz, sc))
    if js:
        write_json(js, dict(shift=sh, roty=roty, rotz=rotz, scale=sc, matrix_rowmajor=M), indent=1)
        print("OBJXFORM gt json -> " + js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
