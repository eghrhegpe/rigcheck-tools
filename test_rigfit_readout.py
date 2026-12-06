# -*- coding: utf-8 -*-
"""test_rigfit_readout.py — s3gate 共享 peek/parts 给 rigfit 后，rigfit 判定不变（2026-12-06）"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import obj_peek  # noqa: E402
import part_peek  # noqa: E402
import rigfit  # noqa: E402

FAIL = []


def eq(name, a, b):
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

src = (HERE / "s3gate.py").read_text(encoding="utf-8")
if 'readout={"peek": pk, "parts": pa}' not in src:
    FAIL.append("s3gate 未把 pk/pa 共享给 rigfit")

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print("PASS 2 项")
