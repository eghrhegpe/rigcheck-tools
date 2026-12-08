# -*- coding: utf-8 -*-
"""shot_engine.py — 单镜头引擎（Blender 侧，T6 的第一个 vertical slice）

    blender -b --factory-startup --python-exit-code 2 -P shot_engine.py -- <spec.json>

只做 spec 说的事：load → shade → frame → render → meta。
**不判**（判据在 metrics/gate 侧）：这里只保证「同一份 spec 渲出同一张图」。
取景公式唯一来自 `shotlib.frame_span`，相机对象唯一来自 `render_common.create_ortho_cam`，
出图唯一经过 `render_common.render_to`（含空图/裁边守门）。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import render_common   # noqa: E402
import shotlib as S    # noqa: E402

ENGINE = "shot-engine/0.1"
_AXIS = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0)}


def _sha(path: Path, n=16) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:n]


def _load(spec: dict) -> list:
    src = Path(spec["source"])
    if not src.is_absolute():
        src = (Path(__file__).resolve().parent.parent / src).resolve()
    if not src.exists():
        raise FileNotFoundError(src)
    if src.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(src))
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if src.suffix.lower() in (".glb", ".gltf"):
            bpy.ops.import_scene.gltf(filepath=str(src))
        elif src.suffix.lower() == ".obj":
            bpy.ops.wm.obj_import(filepath=str(src))
        else:
            raise ValueError(f"不认识的源格式：{src.suffix}")
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.polygons)]
    if not meshes:
        raise RuntimeError("NO_MESH")
    for o in bpy.data.objects:
        o.hide_render = o.type != "MESH"
    return meshes


def _bounds(meshes: list, min_verts: int = 100) -> tuple[np.ndarray, np.ndarray]:
    """世界包围盒；<100 顶点的碎屑不参与取景（shot_turnaround 的实测教训）。"""
    pts = []
    keep = []
    for o in meshes:
        mw = np.array(o.matrix_world)
        corners = np.array([list(c) for c in o.bound_box])
        w = corners @ mw[:3, :3].T + mw[:3, 3]
        pts.append(w)
        keep.append(len(o.data.vertices))
    big = [w for w, n in zip(pts, keep) if n >= min_verts]
    P = np.vstack(big if big else pts)
    return P.min(0), P.max(0)


def _dirs(front_axis: str) -> dict[str, tuple]:
    f = np.array(_AXIS[front_axis], float)
    side = np.array([-f[1], f[0], 0.0])
    return {
        "front": tuple(f), "back": tuple(-f),
        "right": tuple(side), "left": tuple(-side),
        "q34": tuple((f * 0.72 + side * 0.62).tolist()),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec")
    ap.add_argument("--outdir", default="")
    ap.add_argument("--size", type=int, default=0)
    ap.add_argument("--only", default="", help="逗号分隔视角，覆盖 spec.views（诊断用）")
    a = ap.parse_args(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:])
    t0 = time.time()
    spec = json.loads(Path(a.spec).read_text(encoding="utf-8"))
    size = a.size or int(spec.get("size", 512))
    views = [v for v in (a.only.split(",") if a.only else spec.get("views", ["front"])) if v]

    meshes = _load(spec)
    scene = bpy.context.scene
    shading = spec.get("shading", "gray")
    if shading == "gray":
        render_common.setup_gray_workbench(scene, size, size)
    elif shading in ("tex", "cel"):
        render_common.setup_tex_eevee(scene, size, size)
        render_common.relink_missing_images()
    else:
        raise ValueError(f"未知 shading={shading}")

    cam, cam_data = render_common.create_ortho_cam(scene, "shot")
    lo, hi = _bounds(meshes)
    center = tuple(float(x) for x in (lo + hi) / 2)
    spans = hi - lo
    dirs = _dirs(spec.get("front_axis", "-Y"))
    mult = float(spec.get("mult", 1.15))
    aspect = size / size
    outdir = Path(a.outdir or spec.get("output", "reports/shots_spec"))
    if not outdir.is_absolute():
        outdir = (Path(__file__).resolve().parent.parent / outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    cams, files = {}, []
    for v in views:
        if v not in dirs:
            raise ValueError(f"未知视角 {v}（可用 {sorted(dirs)}）")
        # 正交框只看与视线垂直的两轴：正/背面用 x 跨度，侧面用 y 跨度
        dx = float(spans[1] if v in ("left", "right") else spans[0])
        span = S.frame_span(dx, float(spans[2]), aspect, mult, spec.get("mode", "auto"))
        d = np.array(dirs[v], float) * max(span, 1.0) * 3.0
        S.place(cam, center, span, tuple(d.tolist()))
        cams[v] = {"ortho_scale": round(float(span), 6),
                   "loc": [round(float(x), 6) for x in cam.location],
                   "matrix": [round(float(x), 6) for row in cam.matrix_world for x in row]}
        fp = outdir / f"{spec['name']}_{v}.png"
        render_common.render_to(scene, str(fp), guard=("crop" in spec.get("gates", ["crop"])))
        files.append(str(fp))

    engine_ver = (f"blender={bpy.app.version_string}|bpy={bpy.app.version_string}"
                  f"|code={spec.get('_engine_sha', 'unknown')}")
    spec_sha = _sha(Path(a.spec))
    src = Path(spec["source"])
    src_sha = _sha(src) if src.exists() else ""
    # CAS 口径（§4.3）：任一环节变（spec / 资产字节 / 引擎三元组）都必须换 id，不许撞
    cas_id = hashlib.sha256(f"{spec_sha}|{src_sha}|{engine_ver}".encode()).hexdigest()[:16]
    meta = {
        "engine": ENGINE, "engine_ver": engine_ver, "cas_id": cas_id,
        "name": spec["name"], "spec_sha": spec_sha,
        "source": spec["source"], "source_sha": src_sha,
        "size": size, "shading": shading, "views": views, "cameras": cams,
        "front_axis": spec.get("front_axis", ""),
        "elapsed_s": round(time.time() - t0, 2), "files": files,
    }
    (outdir / f"{spec['name']}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"SHOT_OK {outdir} views={views} {meta['elapsed_s']}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
