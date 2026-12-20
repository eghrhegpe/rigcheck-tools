# -*- coding: utf-8 -*-
"""test_mesh_topology.py — 共享拓扑内核与 obj_peek/part_peek 等价（2026-12-06）"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from mesh import mesh_topology    # noqa: E402
from tools.geometry import obj_facing  # noqa: E402
from diagnostics.probes import obj_peek  # noqa: E402
from tools.part import part_peek    # noqa: E402

FAIL = []
N = 0


def eq(name, a, b):
    global N
    N += 1
    if a != b:
        FAIL.append(f"{name}: 不一致")


with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "two_tetra.obj"
    verts = [(0, 0, 0), (0.01, 0, 0), (0, 0.01, 0), (0.005, 0.005, 0.01),
             (0.02, 0, 0), (0.03, 0, 0), (0.02, 0.01, 0), (0.025, 0.005, 0.01)]
    lines = [f"v {x} {y} {z}" for x, y, z in verts]
    for b in (0, 4):
        for f in ((1, 2, 3), (1, 2, 4), (2, 3, 4), (1, 3, 4)):
            lines.append(f"f {b + f[0]} {b + f[1]} {b + f[2]}")
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")

    topo = mesh_topology.build(str(p))
    eq("原始连通块", topo.components, 2)
    eq("焊后连通块", topo.weld_components, 2)
    eq("obj_peek 带/不带 topo", obj_peek.peek(str(p)), obj_peek.peek(str(p), topo=topo))
    eq("part_peek 带/不带 topo", part_peek.analyze(str(p)), part_peek.analyze(str(p), topo=topo))
    cloud0 = obj_facing.load_cloud(str(p))
    cloud1 = obj_facing.load_cloud(str(p), topo=topo)
    eq("cloud 带/不带 topo：点", cloud0[0].tolist(), cloud1[0].tolist())
    eq("cloud 带/不带 topo：面", cloud0[1], cloud1[1])
    m0, m1 = dict(cloud0[2]), dict(cloud1[2])
    m0.pop("_comp_ids", None)
    m1.pop("_comp_ids", None)
    eq("cloud 带/不带 topo：读数", m0, m1)

# 元信息同遍读取：vt/vn/mtllib 不能因 with_meta 少算或多算
with tempfile.TemporaryDirectory() as td:
    p = Path(td) / "meta.obj"
    p.write_text("mtllib mat.mtl\nv 0 0 0\nv 1 0 0\nv 0 1 0\n"
                 "vt 0 0\nvt 1 0\nvn 0 1 0\nf 1/1/1 2/2/1 3/1/1\n",
                 encoding="utf-8")
    topo = mesh_topology.build(str(p))
    eq("mtllib", topo.mtllib, "mat.mtl")
    eq("vt 计数", topo.nvt, 2)
    eq("vn 计数", topo.nvn, 1)

# 翻转边：两面共享边同向 = 1 条；反向 = 0 条（flags 位运算不能把同向读成反向）
with tempfile.TemporaryDirectory() as td:
    for name, second, want in (("same", "f 1 2 4", 1), ("opp", "f 2 1 4", 0)):
        p = Path(td) / f"{name}.obj"
        p.write_text("v 0 0 0\nv 1 0 0\nv 0 1 0\nv 0 0 1\n"
                     "f 1 2 3\n" + second + "\n", encoding="utf-8")
        topo = mesh_topology.build(str(p))
        eq(f"翻转边 {name}", topo.flip_edges, want)

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N} 项")
