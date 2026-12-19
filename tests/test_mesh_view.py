# -*- coding: utf-8 -*-
"""test_mesh_view.py — 着色器只读自证：图的几何必须与 obj_peek 同源同值

三件事：
  1) 读数对账：同一份 obj，mesh_view 返回的 faces/boundary/nonmanifold 必须与
     obj_peek.peek 完全相等（图不能另解析一套 OBJ）。
  2) 已知结构：干净立方体 0/0；删一面 → 边界边 4；加鳍面 → 非流形边 1。
  3) 出图：PNG 落盘且非空（防止"渲染成功"其实写了 0 字节）。
"""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from mesh import mesh_view              # noqa: E402
from diagnostics.probes import obj_peek             # noqa: E402

FAIL = []
N = [0]


def eq(name, a, b):
    N[0] += 1
    if a != b:
        FAIL.append(f"{name}: {a!r} != {b!r}")


def write(td: Path, name: str, v: list, f: list) -> str:
    p = td / f"{name}.obj"
    p.write_text("\n".join([f"v {x} {y} {z}" for x, y, z in v]
                           + ["f " + " ".join(map(str, fi)) for fi in f]) + "\n", encoding="utf-8")
    return str(p)


V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)]
F = [(1, 4, 3, 2), (5, 6, 7, 8), (1, 2, 6, 5), (2, 3, 7, 6), (3, 4, 8, 7), (4, 1, 5, 8)]

with tempfile.TemporaryDirectory() as td:
    tdp = Path(td)
    cube = write(tdp, "cube", V, F)
    open_box = write(tdp, "open", V, [x for i, x in enumerate(F) if i != 0])
    fin = write(tdp, "fin", V + [(2, 0, 0)], F + [(1, 2, 9)])

    r = mesh_view.render(cube, str(tdp / "cube.png"), 200)
    p = obj_peek.peek(cube)
    eq("干净立方体 面数", r["faces"], p["faces"])
    eq("干净立方体 边界边 0", r["boundary"], 0)
    eq("干净立方体 非流形 0", r["nonmanifold"], 0)

    r2 = mesh_view.render(open_box, str(tdp / "open.png"), 200)
    eq("删一面 边界边 4", r2["boundary"], 4)
    eq("删一面 与 peek 一致", r2["boundary"], obj_peek.peek(open_box)["boundary_edges"])

    r3 = mesh_view.render(fin, str(tdp / "fin.png"), 200)
    eq("加鳍面 非流形 1", r3["nonmanifold"], 1)
    eq("加鳍面 与 peek 一致", r3["nonmanifold"], obj_peek.peek(fin)["nonmanifold_edges"])

    from PIL import Image
    img = Image.open(tdp / "cube.png").convert("RGB")
    eq("出图尺寸", img.size, (200, 200))
    ink = sum(1 for px in img.getdata() if px != (18, 20, 24))
    N[0] += 1
    if ink < img.size[0] * img.size[1] * 0.03:
        FAIL.append(f"画面几乎是空的（非背景像素 {ink}），渲染没真出图")

if FAIL:
    print(f"FAIL {len(FAIL)}")
    for f in FAIL:
        print("  ×", f)
    sys.exit(1)
print(f"PASS {N[0]} 项")
