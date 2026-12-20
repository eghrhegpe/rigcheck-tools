"""b1probe.repack — 固定 B1 v3 几何，重排 12 个 part 的 UV cell 并重烘 atlas。

目标（2026-12-08 v3-tex-1.6x）：
- 眼壳几何完全不动；
- 两个眼 cell 从 0.25×0.333 扩到 0.40×0.50，虹膜在 cell 内放大 1.6×，留出完整弧形下缘；
- 其余 10 件移到上方 5×2 的 0.20×0.25 cells；
- 只改 `vt` 与 atlas，不改 `v` / `f`；输出 OBJ 的几何 sha 与输入不同，但 vertex 坐标逐字继承。

用法（系统 python）：
  python -m b1probe.repack --obj b1_v3_features.obj --atlas b1_v3_atlas.png \
      --parts b1_parts12.json --out-obj b1_v3tex16_features.obj \
      --out-atlas b1_v3tex16_atlas.png --eye-scale 1.6
"""
from __future__ import annotations

import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json, write_json  # noqa: E402

import argparse
import json
from pathlib import Path

import numpy as np
import sys as _sys
if str(Path(__file__).resolve().parent.parent) not in _sys.path:
    _sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
_ROOT = TOOL_REPO_ROOT
from core.topo import components as _components  # noqa: E402  并查集唯一实现
from PIL import Image  # noqa: E402

try:
    from . import atlas as atlas_mod
except ImportError:
    from b1probe import atlas as atlas_mod

# 新的 cell 布局；eyeL/eyeR 用下方大 cell，其余 10 件用上方 5×2
NEW_CELLS = {
    "eyeL": [0.0, 0.0, 0.40, 0.57],
    "eyeR": [0.40, 0.0, 0.80, 0.57],
}
_TOP_PARTS = ["mouth", "chin", "browL", "browR", "lidL",
              "lidR", "lashLout", "lashLin", "lashRin", "lashRout"]
for i, name in enumerate(_TOP_PARTS):
    row, col = divmod(i, 5)  # row 0: v 0.50-0.75；row 1: v 0.75-1.00
    NEW_CELLS[name] = [col * 0.20, 0.57 + row * 0.215,
                       (col + 1) * 0.20, 0.785 + row * 0.215]


def _cell_px(cell, w, h):
    """UV cell（v 向上）→ 图像像素 bbox（top-down）。"""
    u0, v0, u1, v1 = cell
    return (round(u0 * w), round((1 - v1) * h),
            round(u1 * w), round((1 - v0) * h))


def _parse_obj(path):
    v, vt, f = [], [], []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == "v":
            v.append(p[1:4])
        elif p[0] == "vt":
            vt.append(p[1:3])
        elif p[0] == "f":
            f.append(p[1:])
    return v, vt, f


def _face_centroid(v, face):
    ids = [int(t.split("/")[0]) - 1 for t in face]
    return np.array([float(x) for x in v[ids[0]]]) * 0 + np.mean(
        np.array([[float(x) for x in v[i]] for i in ids]), axis=0)


def _find_part(centroid, parts):
    z, y = float(centroid[1]), float(centroid[2])  # OBJ x,y,z → part z=idx2? 见下方修正
    # 注意：b1_parts12 的 z 对应 OBJ z（下标 2），y 对应 OBJ y（下标 1）
    z, y = float(centroid[2]), float(centroid[1])
    for p in parts:
        zb, yb = p["z"], p["y"]
        if zb[0] <= z <= zb[1] and yb[0] <= y <= yb[1]:
            return p
    return None


def _assign_components(v, f, parts):
    """按顶点连通域切 12 壳，再按壳中心匹配 part；返回每个 face 的 part 名。"""
    n = len(v)
    # 2026-12-14：面内顶点成对 union → core.topo（面共享顶点口径，不是 me.edges）。
    face_v = []
    for face in f:
        face_v.append([int(t.split("/")[0]) - 1 for t in face])
    _lab, _ = _components(n, [(a, b) for ids in face_v for a, b in zip(ids, ids[1:])])
    comps = {}
    for fi, ids in enumerate(face_v):
        comps.setdefault(int(_lab[ids[0]]), []).append(fi)
    shells = []
    for root, fs in comps.items():
        ids = sorted({i for fi in fs for i in face_v[fi]})
        zz = [float(v[i][2]) for i in ids]
        yy = [float(v[i][1]) for i in ids]
        shells.append({"faces": fs, "z": (min(zz), max(zz)), "y": (min(yy), max(yy)),
                       "center": (sum(zz) / len(zz), sum(yy) / len(yy))})
    # 每个 part 选中心最近的壳；若冲突，用全局距离最小优先
    scored = []
    for pi, p in enumerate(parts):
        pz = (p["z"][0] + p["z"][1]) / 2
        py = (p["y"][0] + p["y"][1]) / 2
        for si, sh in enumerate(shells):
            d = ((pz - sh["center"][0]) ** 2 + (py - sh["center"][1]) ** 2) ** 0.5
            scored.append((d, pi, si))
    scored.sort()
    used_parts, used_shells, assign = set(), set(), {}
    for d, pi, si in scored:
        if pi in used_parts or si in used_shells:
            continue
        assign[pi] = si
        used_parts.add(pi)
        used_shells.add(si)
    face_to_part = [None] * len(f)
    for pi, si in assign.items():
        for fi in shells[si]["faces"]:
            face_to_part[fi] = parts[pi]["name"]
    if any(x is None for x in face_to_part):
        raise RuntimeError("some faces not assigned to a part")
    if len(shells) != len(parts):
        raise RuntimeError(f"expected {len(parts)} shells, got {len(shells)}")
    return face_to_part


def _assign_by_uv(vt, f, parts):
    """按旧 UV cell 归属 part；B1 的 12 壳是三角汤，不能按顶点连通域分。"""
    out = []
    for face in f:
        us, vs = [], []
        for tok in face:
            ti = int(tok.split("/")[1]) - 1
            us.append(float(vt[ti][0]))
            vs.append(float(vt[ti][1]))
        u, v = sum(us) / len(us), sum(vs) / len(vs)
        best, bestd = None, 1e9
        for p in parts:
            u0, v0, u1, v1 = p["cell"]
            du = max(u0 - u, 0, u - u1)
            dv = max(v0 - v, 0, v - v1)
            d = (du * du + dv * dv) ** 0.5
            if d < bestd:
                best, bestd = p["name"], d
        out.append(best)
    return out


def _remap_uv(vt, face, old_cell, new_cell):
    ou0, ov0, ou1, ov1 = old_cell
    nu0, nv0, nu1, nv1 = new_cell
    for tok in face:
        parts = tok.split("/")
        ti = int(parts[1]) - 1
        u, v = float(vt[ti][0]), float(vt[ti][1])
        un = nu0 + (u - ou0) / (ou1 - ou0) * (nu1 - nu0)
        vn = nv0 + (v - ov0) / (ov1 - ov0) * (nv1 - nv0)
        vt[ti] = [f"{un:.6f}", f"{vn:.6f}"]


def _resize_cell(img, old_cell, new_cell, size):
    w, h = img.size
    box = _cell_px(old_cell, w, h)
    crop = img.crop(box)
    nw = max(1, round((new_cell[2] - new_cell[0]) * size))
    nh = max(1, round((new_cell[3] - new_cell[1]) * size))
    return crop.resize((nw, nh), Image.LANCZOS), _cell_px(new_cell, size, size)


def _expand_cell_iris(cell_img, scale):
    """在单个 cell 图内放大虹膜；返回新图和 meta。cell 图没有 UV 语义，直接像素处理。"""
    arr = np.asarray(cell_img.convert("RGB"), dtype=np.float32) / 255.0
    m = atlas_mod.iris_mask(arr)
    lab, n = atlas_mod.ndi.label(m)
    if n == 0:
        return cell_img, {"found": 0}
    sizes = atlas_mod.ndi.sum(m, lab, range(1, n + 1))
    i = int(np.argmax(sizes)) + 1
    mm = atlas_mod.ndi.binary_fill_holes(lab == i)
    mm = atlas_mod.ndi.binary_dilation(mm, iterations=2)
    ys, xs = np.where(mm)
    y0, y1 = max(0, int(ys.min()) - 8), min(cell_img.height, int(ys.max()) + 9)
    x0, x1 = max(0, int(xs.min()) - 8), min(cell_img.width, int(xs.max()) + 9)
    cm = mm[y0:y1, x0:x1]
    cell_arr = np.asarray(cell_img).copy()
    bgm = ~atlas_mod.ndi.binary_dilation(cm, iterations=6)
    bg = np.median(cell_arr[y0:y1, x0:x1][bgm], axis=0) if bgm.any() else np.array([242, 233, 223])
    cell_arr[y0:y1, x0:x1][cm] = bg.astype(np.uint8)
    im = Image.fromarray(cell_arr)
    crop = cell_img.crop((x0, y0, x1, y1))
    cmask = Image.fromarray((cm * 255).astype(np.uint8))
    nw, nh = max(1, round(crop.width * scale)), max(1, round(crop.height * scale))
    sc = crop.resize((nw, nh), Image.LANCZOS)
    sm = cmask.resize((nw, nh), Image.LANCZOS)
    cx, cy = int(round(xs.mean())), int(round(ys.mean()))
    px, py = cx - nw // 2, cy - nh // 2
    # 目标 bbox 不得越出 cell；越出时整体平移回 cell 内（不缩放，保持 1.6×）
    px = max(1, min(px, cell_img.width - nw - 1))
    py = max(1, min(py, cell_img.height - nh - 2))
    im.paste(sc, (px, py), sm)
    target = [px, py, px + nw - 1, py + nh - 1]
    im = _curve_iris_bottom(im, target)
    edge = px < 2 or py < 2 or px + nw > cell_img.width - 2 or py + nh > cell_img.height - 2
    return im, {"found": 1, "target_bbox": target, "edge_touch": bool(edge)}


def _curve_iris_bottom(cell_img, bbox):
    """把虹膜下缘修成椭圆弧：只替换下半部的平直底边，保留上半部。"""
    x0, y0, x1, y1 = bbox
    arr = np.asarray(cell_img).copy()
    h, w = arr.shape[:2]
    cx = (x0 + x1) / 2.0
    cy = (y0 + y1) / 2.0
    a = max(1.0, (x1 - x0) / 2.0)
    b = max(1.0, (y1 - y0) / 2.0 * 0.82)
    yy, xx = np.mgrid[0:h, 0:w]
    dx = np.clip((xx - cx) / a, -1, 1)
    boundary = cy + b * np.sqrt(np.maximum(0, 1 - dx * dx))
    out = (yy > boundary) & (xx >= x0) & (xx <= x1) & (yy >= cy) & (yy <= y1 + 3)
    # 取 cell 底部非虹膜像素作为眼白底色
    bottom = arr[max(0, y1 - 8):min(h, y1 + 4), x0:x1 + 1].reshape(-1, 3)
    bg = np.median(bottom, axis=0) if len(bottom) else np.array([245, 240, 235])
    arr[out] = bg.astype(np.uint8)
    return Image.fromarray(arr)


def _shift_cell(cell_img, meta, dy):
    """把整张 eye cell 内容垂直平移 dy 像素（正=向下），用于校准 L/R UV 岛的纵向不对称。"""
    if not dy:
        return cell_img, meta
    w, h = cell_img.size
    new = Image.new("RGB", (w, h), (245, 245, 245))
    new.paste(cell_img, (0, dy))
    b = meta.get("target_bbox")
    if b:
        meta = dict(meta)
        meta["target_bbox"] = [b[0], b[1] + dy, b[2], b[3] + dy]
        meta["edge_touch"] = (meta["target_bbox"][0] < 2 or meta["target_bbox"][1] < 2
                              or meta["target_bbox"][2] > w - 2 or meta["target_bbox"][3] > h - 2)
    meta["shift_y"] = dy
    return new, meta


def repack(obj_path, atlas_path, parts_path, out_obj, out_atlas, eye_scale=1.6, eye_shift=0):
    parts = read_json(parts_path)["parts"]
    v, vt, f = _parse_obj(obj_path)
    img = Image.open(atlas_path).convert("RGB")
    new = Image.new("RGB", img.size, (245, 245, 245))

    meta = {"parts": {}, "eye_scale": eye_scale}
    face_to_part = _assign_by_uv(vt, f, parts)
    for p in parts:
        name = p["name"]
        old_cell, new_cell = p["cell"], NEW_CELLS[name]
        cell_img, box = _resize_cell(img, old_cell, new_cell, img.width)
        if name in ("eyeL", "eyeR"):
            cell_img, eye_meta = _expand_cell_iris(cell_img, eye_scale)
            if name == "eyeL" and eye_shift:
                cell_img, eye_meta = _shift_cell(cell_img, eye_meta, eye_shift)
            meta["parts"][name] = {"old_cell": old_cell, "new_cell": new_cell,
                                   "box": box, **eye_meta}
        else:
            meta["parts"][name] = {"old_cell": old_cell, "new_cell": new_cell, "box": box}
        new.paste(cell_img, (box[0], box[1]))

        for fi, part_name in enumerate(face_to_part):
            if part_name != name:
                continue
            _remap_uv(vt, f[fi], old_cell, new_cell)

    new.save(out_atlas)
    lines = ["o baked"]
    lines += ["v " + " ".join(x) for x in v]
    lines += [f"vt {u} {vv}" for u, vv in vt]
    lines += [f"f {' '.join(face)}" for face in f]
    Path(out_obj).write_text("\n".join(lines) + "\n", encoding="utf-8")
    meta["out_obj"] = str(out_obj)
    meta["out_atlas"] = str(out_atlas)
    write_json(Path(str(out_obj) + ".json"), meta, indent=2)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="B1 UV eye-cell repack, geometry fixed")
    ap.add_argument("--obj", required=True)
    ap.add_argument("--atlas", required=True)
    ap.add_argument("--parts", required=True)
    ap.add_argument("--out-obj", required=True)
    ap.add_argument("--out-atlas", required=True)
    ap.add_argument("--eye-scale", type=float, default=1.6)
    ap.add_argument("--eye-shift-y", type=int, default=0)
    ns = ap.parse_args(argv)
    print(json.dumps(repack(ns.obj, ns.atlas, ns.parts,
                            ns.out_obj, ns.out_atlas, ns.eye_scale, ns.eye_shift_y),
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
