"""mesh_view.py — 纯 Python 正交着色渲染（不装 Blender、不开浏览器）：把判据画出来

为什么存在：`mesh_render` / `pose_shot` / `shot_turnaround` 都要 `blender -b`，云端这一跳
没有 Blender（`which blender` 空），于是「拿张图看看」在 CI/云端彻底断掉，只剩数字。
而 2026-12-06 实测到两件数字讲不清的事：

  1) 同一片平面只平移 0.5，`sheet_comps` 从 1 变 0（1048）——图上一模一样；
  2) 丛雨 `刀服/…/丛雨-神刀服-v1.obj` 有 5349 条边界边、195 条非流形边，但看上去是
     一件完整的衣服——这些「缺陷」是开放薄壳（单面布料）的衣摆与袖口本身。

两件都说明：判据值必须能和「长什么样」并排看。本工具用 PIL + 正交投影 + 面法线着色
画一张（或多视角拼一张），按判据给边上色：边界边红、非流形边品红、其余灰。

读数自证：返回的 (faces, boundary, nonmanifold) 必须与 `obj_peek.peek()` 同值——
图的几何来自同一份 `load_obj_faces`，不存在第二套解析。

    python _rigcheck/run.py raw mesh_view -- --in x.obj --out y.png [--iso] [--size 520]

只读：不改资产、不写 reports 以外的地方（--out 由调用方给）。
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np                                   # noqa: E402
from PIL import Image, ImageDraw                     # noqa: E402

from rigcheck_util import ensure_utf8_stdio, load_obj_faces   # noqa: E402

ensure_utf8_stdio()

BG = (18, 20, 24)
EDGE_BOUNDARY = (255, 80, 80)
EDGE_NONMANIFOLD = (255, 0, 255)


def _basis(iso: bool, V: np.ndarray):
    if iso:                                          # 3/4 视角：薄片才看得见
        look = np.array([0.62, -1.0, 0.42])
        look = look / np.linalg.norm(look)
        up_w = np.array([0.0, 0.0, 1.0])
        right = np.cross(up_w, look)
        right = right / np.linalg.norm(right)
        up = np.cross(look, right)
        return look, right, up
    span = V.max(0) - V.min(0)
    order = np.argsort(span)
    look_i, up_i = int(order[0]), int(order[2])
    look = np.eye(3)[look_i]
    up = np.eye(3)[up_i]
    right = np.cross(up, look)
    if not right.any():                              # 轴重合时的退化兜底
        right = np.eye(3)[0 if look_i else 1]
    return look, right / np.linalg.norm(right), up


def render(path: str, out: str, size: int = 520, iso: bool = False,
           highlight: str = "boundary") -> dict:
    """渲一张 PNG。返回 {faces, boundary, nonmanifold}（与 obj_peek 同值，供调用方对账）。"""
    nv, (xs, ys, zs), faces, remap, weld_nv, meta = load_obj_faces(path, with_meta=True)
    V = np.vstack([np.zeros((1, 3)), np.stack([xs, ys, zs], 1)])   # face 索引是 1-based
    look, right, up = _basis(iso, V)
    P = np.stack([V @ right, V @ up], 1)
    mn, mx = P.min(0), P.max(0)
    sc = (size * 0.86) / max(1e-9, float((mx - mn).max()))
    Q = np.stack([(P[:, 0] - mn[0]) * sc + size * 0.07,
                  size - ((P[:, 1] - mn[1]) * sc + size * 0.07)], 1)
    depth = V @ look

    use: Counter = Counter()
    for f in faces:
        for i in range(len(f)):
            a, b = f[i], f[(i + 1) % len(f)]
            use[(min(a, b), max(a, b))] += 1
    boundary = sum(1 for n in use.values() if n == 1)
    nonmanifold = sum(1 for n in use.values() if n > 2)

    img = Image.new("RGB", (size, size), BG)
    dr = ImageDraw.Draw(img)
    light = np.array([0.4, -0.7, 0.6])
    light = light / np.linalg.norm(light)
    polys = []
    for f in faces:
        pts = V[list(f)]
        n = np.cross(pts[1] - pts[0], pts[-1] - pts[0])
        nn = float(np.linalg.norm(n))
        shade = 0.25 + 0.75 * max(0.0, float(n @ light) / nn) if nn > 1e-12 else 0.2
        c = int(40 + 150 * shade)
        polys.append((float(depth[list(f)].mean()), [tuple(Q[i]) for i in f], (c, c, int(c * 1.06))))
    for _, poly, col in sorted(polys, key=lambda t: -t[0]):
        dr.polygon(poly, fill=col)
    if highlight != "none":
        for (a, b), n in use.items():
            if n == 1:
                dr.line([tuple(Q[a]), tuple(Q[b])], fill=EDGE_BOUNDARY, width=2)
            elif n > 2:
                dr.line([tuple(Q[a]), tuple(Q[b])], fill=EDGE_NONMANIFOLD, width=2)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    return {"faces": len(faces), "boundary": boundary, "nonmanifold": nonmanifold, "out": out}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="纯 Python 正交着色渲染（判据可视化）")
    ap.add_argument("--in", dest="src", required=True, help=".obj 路径")
    ap.add_argument("--out", required=True, help="PNG 落点")
    ap.add_argument("--size", type=int, default=520)
    ap.add_argument("--iso", action="store_true", help="3/4 视角（平片才看得见）")
    ap.add_argument("--highlight", default="boundary", choices=("boundary", "none"))
    a = ap.parse_args(argv)
    r = render(a.src, a.out, a.size, a.iso, a.highlight)
    print(f"{r['out']}  面 {r['faces']}  边界边 {r['boundary']}  非流形边 {r['nonmanifold']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
