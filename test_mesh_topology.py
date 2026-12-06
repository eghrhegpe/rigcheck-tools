# -*- coding: utf-8 -*-
"""test_mesh_topology.py — 共享拓扑内核与 obj_peek/part_peek 等价（2026-12-06）"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import mesh_topology  # noqa: E402
import obj_peek  # noqa: E402
import part_peek  # noqa: E402

FAIL = []


def eq(name, a, b):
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

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 4 项")
