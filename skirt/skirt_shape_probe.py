"""skirt_shape_probe.py — 改模型要改多少：外扩多宽 / 下摆加多长才不露腿

    blender -b --factory-startup -P skirt_shape_probe.py -- <blend> <out.blend> [FLARE=1.0] [LEN=1.0]

两个参数都作用在**裙面**（part_7 全部 + part_4 的 z≤0.545 带），绕身高轴做：
  FLARE 下摆外扩倍率：r' = r * (1 + (FLARE-1)*s)，s 是「腰 0 → 摆 1」的平滑权重；
  LEN   下摆加长倍率：z' = z_hi - (z_hi - z) * LEN（腰不动，往下拉）。

为什么只动这两样：45° 露腿的本质是「腿伸到了裙面外侧」，能改的只有两个自由度——
把裙面推远（FLARE）或者把裙口压低（LEN）。加内衬没用：腿是从**外裙**穿出去的，
里面多一层只会一起被穿。

注意：改完几何必须重跑 `skirt_rig.py`（骨位与半径是量 p90 出来的，不重跑就是旧骨配新皮）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, math, os

argv = sys.argv[sys.argv.index("--") + 1:]
src, out = argv[0], argv[1]


def arg(k, d):
    import os as _o, sys as _s
    from core.cli import opt
    return opt(argv, k, d, eq=True)


FLARE = arg("FLARE", 1.0)
FLARE_MM = arg("FLARE_MM", 0.0)    # 绝对外扩（mm），均匀施加在所有高度——用于「上口就撑开」的试验
MODE = arg("MODE", "taper")        # taper=只在摆部外扩；uniform=所有高度同量外扩
LEN = arg("LEN", 1.0)
Z_HI = arg("Z_HI", 0.534)

bpy.ops.wm.open_mainfile(filepath=src)


def smoothstep(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


moved = 0
for name, zcut in (("tripo_part_7", None), ("tripo_part_4", 0.545)):
    ob = bpy.data.objects[name]
    mw = ob.matrix_world
    inv = mw.inverted()
    zs = [(mw @ v.co).z for v in ob.data.vertices]
    z_lo = min(zs)
    span = max(1e-6, Z_HI - z_lo)
    for v in ob.data.vertices:
        w = mw @ v.co
        if zcut is not None and w.z > zcut + 1e-6:
            continue
        if w.z > Z_HI:
            continue
        t = (Z_HI - w.z) / span
        s = smoothstep(t)
        r = math.hypot(w.x, w.y)
        if r > 1e-6:
            if FLARE_MM:
                if MODE == "uniform":
                    add = FLARE_MM / 1000.0
                elif MODE == "top":          # 只撑上口（臀围那圈），下摆不动
                    add = FLARE_MM / 1000.0 * (1.0 - s)
                else:
                    add = FLARE_MM / 1000.0 * s
                k = (r + add) / r
            elif FLARE != 1.0:
                k = 1.0 + (FLARE - 1.0) * s
            else:
                k = 1.0
            w.x *= k
            w.y *= k
        if LEN != 1.0:
            w.z = Z_HI - (Z_HI - w.z) * (1.0 + (LEN - 1.0) * 1.0)
        v.co = inv @ w
        moved += 1
    ob.data.update()
print("SHAPE moved=%d FLARE=%.3f LEN=%.3f" % (moved, FLARE, LEN))
bpy.ops.wm.save_as_mainfile(filepath=out)
print("SHAPE_SAVED", out)
