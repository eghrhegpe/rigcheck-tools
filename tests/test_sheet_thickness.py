# -*- coding: utf-8 -*-
"""test_sheet_thickness.py — 「无厚度片」判据的标定台

`sheet_comps` 原口径是「对原点的签名体积 ≈ 0」，于是同一片平面平移 0.5 就从 1 变 0、
真正该报的开口薄片反而报不出来（反例见 docs/1048）。本文件用八个合成件把该报和不该报
各钉一遍，判据换成「顶点展布的最小主轴厚度」，与原点、朝向、绕向都无关。

第 1 段是**现状快照**：在旧口径下这几条必须失败（否则说明标定台自己没在测）。
改造完成后把 SNAP 置 False，同一批断言变为必须通过。
"""
import math
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mesh import mesh_topology as mt    # noqa: E402

SNAP = False          # 旧口径快照期；判据换掉后置 False
THIN = 1e-4          # 0.1 mm：薄片判据（与 S3_ZERO_VOL_EPS 无关）

FAIL, N = [], [0]


def ok(name, cond, extra=""):
    N[0] += 1
    if not cond:
        FAIL.append(f"{name}{('：' + extra) if extra else ''}")


def write(p, v, f):
    p.write_text("".join(f"v {a} {b} {c}\n" for a, b, c in v)
                 + "".join("f " + " ".join(map(str, t)) + "\n" for t in f), encoding="utf-8")
    return p


def grid(n, z=0.0, dx=0.0):
    v = [(i * 0.1 + dx, j * 0.1, z) for j in range(n) for i in range(n)]
    f = [(j * n + i + 1, j * n + i + 2, (j + 1) * n + i + 2, (j + 1) * n + i + 1)
         for j in range(n - 1) for i in range(n - 1)]
    return v, f


def cube(s=1.0, t=(0, 0, 0)):
    x0, y0, z0 = t
    v = [(x0 + i * s, y0 + j * s, z0 + k * s) for k in (0, 1) for j in (0, 1) for i in (0, 1)]

    def ix(i, j, k):
        return 1 + (k * 4 + j * 2 + i)

    f = [(ix(0, 0, 0), ix(1, 0, 0), ix(1, 1, 0), ix(0, 1, 0)),
         (ix(0, 0, 1), ix(1, 0, 1), ix(1, 1, 1), ix(0, 1, 1)),
         (ix(0, 0, 0), ix(1, 0, 0), ix(1, 0, 1), ix(0, 0, 1)),
         (ix(0, 1, 0), ix(1, 1, 0), ix(1, 1, 1), ix(0, 1, 1)),
         (ix(0, 0, 0), ix(0, 1, 0), ix(0, 1, 1), ix(0, 0, 1)),
         (ix(1, 0, 0), ix(1, 1, 0), ix(1, 1, 1), ix(1, 0, 1))]
    return v, f


def sheet_count(p):
    return mt.build(str(p)).sheet_comps


with tempfile.TemporaryDirectory() as td:
    td = Path(td)
    v, f = grid(6)
    flat = write(td / "flat.obj", v, f)

    # 同一片平面：原点 / 平移 / 抬 0.5 / 绕 Y 倾斜 45°
    v1, f1 = grid(6, dx=5, z=0.5)
    flat_shift = write(td / "flat_shift.obj", v1, f1)
    c, s = math.cos(math.pi / 4), math.sin(math.pi / 4)
    vt = [(x * c + z * s + 3, y + 3, -x * s + z * c + 3) for x, y, z in v]   # 转 45° 再整体挪开原点
    flat_tilt = write(td / "flat_tilt.obj", vt, f)

    # 开口薄片：带 3×3 洞（语义上仍是「无厚度面」）
    holed = write(td / "holed.obj", v, f[:18] + f[27:])

    # 实心件：1 m 立方、2 cm 立方（都不该算薄片）
    vb, fb = cube()
    solid = write(td / "solid.obj", vb, fb)
    vs, fs = cube(s=0.02, t=(0.5, 0.5, 0.5))
    small = write(td / "small.obj", vs, fs)

    # 开盒（缺底）：有厚度，不该算薄片，异常由 boundary_edges 报
    openbox = write(td / "openbox.obj", vb, [q for i, q in enumerate(fb) if i != 0])

    # 弯曲开口片：弧面有展布，不该算薄片
    n = 8
    arc_v, arc_f = [], []
    for j in range(2):
        for i in range(n):
            a = math.pi * i / (n - 1)
            arc_v.append((math.cos(a), j * 0.1, math.sin(a)))
    arc_f = [(i + 1, i + 2, n + i + 2, n + i + 1) for i in range(n - 1)]
    arc = write(td / "arc.obj", arc_v, arc_f)

    cases = {"平面@原点": flat, "平面平移": flat_shift, "平面倾斜45°挪开": flat_tilt,
             "平面带洞": holed, "实心1m": solid, "实心2cm": small,
             "开盒缺底": openbox, "弧面开口": arc}
    count = {k: sheet_count(p) for k, p in cases.items()}

if SNAP:
    # 现状：只有「正好过原点」的平面被认成薄片；平移就漏，带洞/弧面情况也不对
    ok("现状·原点平面算薄片", count["平面@原点"] == 1, str(count["平面@原点"]))
    ok("现状·平移后漏报", count["平面平移"] == 0, str(count["平面平移"]))
    ok("现状·倾斜后漏报", count["平面倾斜45°挪开"] == 0, str(count["平面倾斜45°挪开"]))
    ok("现状·带洞平面仍算薄片", count["平面带洞"] == 1, str(count["平面带洞"]))
    ok("现状·实心件不误报", count["实心1m"] == 0 and count["实心2cm"] == 0,
       f"{count['实心1m']}/{count['实心2cm']}")
else:
    # 修好之后：八格全部与语义一致
    ok("原点平面算薄片", count["平面@原点"] == 1, str(count["平面@原点"]))
    ok("平移不改判", count["平面平移"] == 1, str(count["平面平移"]))
    ok("倾斜不改判", count["平面倾斜45°挪开"] == 1, str(count["平面倾斜45°挪开"]))
    ok("带洞平面算薄片", count["平面带洞"] == 1, str(count["平面带洞"]))
    ok("实心件不误报", count["实心1m"] == 0 and count["实心2cm"] == 0,
       f"{count['实心1m']}/{count['实心2cm']}")
    ok("开盒不算薄片（交给 boundary_edges）", count["开盒缺底"] == 0, str(count["开盒缺底"]))
    ok("弧面开口不算薄片", count["弧面开口"] == 0, str(count["弧面开口"]))

if FAIL:
    print(f"FAIL {len(FAIL)}/{N[0]}")
    for x in FAIL:
        print("  ×", x)
    sys.exit(1)
print(f"PASS {N[0]} 项（snap={SNAP}）")
