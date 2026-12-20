# -*- coding: utf-8 -*-
"""test_rigfit_readout.py — g1gate 共享 peek/parts 给 rigfit 后，rigfit 判定不变（2026-12-06）"""
import math
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from joint import joint_loops  # noqa: E402
from tools.geometry import obj_facing  # noqa: E402
from diagnostics.probes import obj_peek  # noqa: E402
from tools.part import part_peek    # noqa: E402
from tools.rig import rigfit  # noqa: E402

FAIL = []
N = 0


def eq(name, a, b):
    global N
    N += 1
    if a != b:
        FAIL.append(f"{name}: 不一致")


with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "tetra.obj"
    verts = [(0, 0, 0), (0.01, 0, 0), (0, 0.01, 0), (0.005, 0.005, 0.01),
             (0.02, 0, 0), (0.03, 0, 0), (0.02, 0.01, 0), (0.025, 0.005, 0.01)]
    lines = [f"v {x} {y} {z}" for x, y, z in verts]
    for b in (0, 4):
        for f in ((1, 2, 3), (1, 2, 4), (2, 3, 4), (1, 3, 4)):
            lines.append(f"f {b + f[0]} {b + f[1]} {b + f[2]}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    base = rigfit.fit(str(p))
    shared = rigfit.fit(str(p), readout={"peek": obj_peek.peek(str(p)),
                                          "parts": part_peek.analyze(str(p))})
    eq("rows/verdict 与旧路径一致", base, shared)
    skip = rigfit.fit(str(p), readout={"peek": obj_peek.peek(str(p)),
                                        "parts": part_peek.analyze(str(p)),
                                        "skip_uv": True})
    eq("skip_uv 只少 UV 行", [r for r in base[0] if r[1] != "UV"], skip[0])

# 朝向 / 关节带共用 cloud + geom：用 >500 点的球，确保 geom 分支真的走到
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "sphere.obj"
    lat, lon = 24, 26
    verts = []
    for i in range(lat + 1):
        th = math.pi * i / lat
        for j in range(lon):
            ph = 2 * math.pi * j / lon
            verts.append((math.sin(th) * math.cos(ph), math.cos(th), math.sin(th) * math.sin(ph)))
    faces = []
    for i in range(lat):
        for j in range(lon):
            a = i * lon + j + 1
            b = i * lon + (j + 1) % lon + 1
            c = (i + 1) * lon + j + 1
            d = (i + 1) * lon + (j + 1) % lon + 1
            faces += [(a, b, d), (a, d, c)]
    p.write_text("\n".join([f"v {x} {y} {z}" for x, y, z in verts]
                           + [f"f {a} {b} {c}" for a, b, c in faces]) + "\n", encoding="utf-8")
    cloud = obj_facing.load_cloud(str(p))
    f0 = obj_facing.analyze(str(p))
    f1 = obj_facing.analyze(str(p), cloud=cloud, return_geom=True)
    geom = f1.pop("_geom", None)
    eq("朝向：cloud/geom 路径与自读一致", f0, f1)
    if geom is None:
        FAIL.append("朝向未返回 _geom，关节带复用没生效")
    j0 = joint_loops.analyze(str(p))
    j1 = joint_loops.analyze(str(p), cloud=cloud, geom=geom)
    eq("关节带：geom 路径与自读一致", j0, j1)

# quad_ok：3x3 顶点、2x2 四边面，每格有两条内部边 → 四格都应判贯通
fx = joint_loops.face_index([[1, 2, 5, 4], [2, 3, 6, 5],
                             [4, 5, 8, 7], [5, 6, 9, 8]])
eq("quad_ok 2x2 四格全真", int(fx["quad_ok"].sum()), 4)

src = (HERE / "tools/gate/g1gate.py").read_text(encoding="utf-8")
for needle in ('"peek": pk', '"parts": pa', '"topo": topo'):
    if needle not in src:
        FAIL.append(f"g1gate 未把共享读数 {needle} 传给 rigfit")
rig = (HERE / "tools/rig/rigfit.py").read_text(encoding="utf-8")
for needle in ('return_geom=True', 'geom=_geom'):
    if needle not in rig:
        FAIL.append(f"rigfit 缺共享调用 {needle}")

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N} 项")
