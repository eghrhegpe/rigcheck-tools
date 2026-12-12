# -*- coding: utf-8 -*-
"""shot_engine.py — 单镜头引擎（Blender 侧，T6 的第一个 vertical slice）

    blender -b --factory-startup --python-exit-code 2 -P shot_engine.py -- <spec.json>

只做 spec 说的事：load → shade → frame → render → meta。
**不判**（判据在 metrics/gate 侧）：这里只保证「同一份 spec 渲出同一张图」。
取景公式唯一来自 `shotlib.frame_span`，相机对象唯一来自 `render_common.create_ortho_cam`，
出图唯一经过 `render_common.render_to`（含空图/裁边守门）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib

import argparse
import hashlib
import json
import os
import sys
import time
from pathlib import Path

import bpy
import numpy as np

import render_common   # noqa: E402
import shotlib as S    # noqa: E402
import sidecar_contract as SC  # noqa: E402

ENGINE = "shot-engine/0.1"
_AXIS = {"+X": (1, 0, 0), "-X": (-1, 0, 0), "+Y": (0, 1, 0), "-Y": (0, -1, 0)}


def _sha(path, n=16):
    return riglib.sha256_file(path, n)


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
    res = tuple(int(x) for x in (spec.get("res") or (size, size)))
    views = [v for v in (a.only.split(",") if a.only else spec.get("views", ["front"])) if v]

    meshes = _load(spec)
    scene = bpy.context.scene
    if spec.get("lying"):
        # 横躺测试位（1165/1166 的已知场景）：整棵根节点挂空物体转 90°，只用于取景口径 fixture
        ctr = np.mean([np.array(o.matrix_world.translation) for o in meshes], axis=0)
        emp = bpy.data.objects.new("lying_pivot", None)
        scene.collection.objects.link(emp)
        emp.location = tuple(float(x) for x in ctr)
        for o in [x for x in bpy.data.objects if x.parent is None and x.type in ("MESH", "ARMATURE")]:
            o.parent = emp
            o.matrix_parent_inverse = emp.matrix_world.inverted()
        emp.rotation_euler.x = np.pi / 2
        bpy.context.view_layer.update()
    shading = spec.get("shading", "gray")
    if shading == "gray":
        render_common.setup_gray_workbench(scene, res[0], res[1])
    elif shading in ("tex", "cel"):
        render_common.setup_tex_eevee(scene, res[0], res[1])
        render_common.relink_missing_images()
    else:
        raise ValueError(f"未知 shading={shading}")

    cam, cam_data = render_common.create_ortho_cam(scene, "shot")
    # frame_span 的语义是「竖向跨度」；默认 sensor_fit=AUTO 在横幅画幅下会把 ortho_scale
    # 映射到横向 → 高个主体上下被裁（16:9 实测）。钉 VERTICAL 后语义在所有画幅成立。
    cam_data.sensor_fit = "VERTICAL"
    lo, hi = _bounds(meshes)
    center = tuple(float(x) for x in (lo + hi) / 2)
    spans = hi - lo
    dirs = _dirs(spec.get("front_axis", "-Y"))
    mult = float(spec.get("mult", 1.15))
    aspect = res[0] / res[1]
    outdir = Path(a.outdir or spec.get("output", "reports/shots_spec"))
    if not outdir.is_absolute():
        outdir = (Path(__file__).resolve().parent.parent / outdir).resolve()
    outdir.mkdir(parents=True, exist_ok=True)

    cams, cams_meta, files = {}, {}, []
    for v in views:
        if v not in dirs:
            raise ValueError(f"未知视角 {v}（可用 {sorted(dirs)}）")
        # 正交框只看与视线垂直的两轴：正/背面用 x 跨度，侧面用 y 跨度
        dx = float(spans[1] if v in ("left", "right") else spans[0])
        span = S.frame_span(dx, float(spans[2]), aspect, mult, spec.get("mode", "auto"))
        d = np.array(dirs[v], float) * max(span, 1.0) * 3.0
        S.place(cam, center, span, tuple(d.tolist()))
        matrix = [round(float(x), 6) for row in cam.matrix_world for x in row]
        cams[v] = matrix
        cams_meta[v] = {"ortho_scale": round(float(span), 6),
                        "loc": [round(float(x), 6) for x in cam.location],
                        "sensor_fit": cam_data.sensor_fit}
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
        "size": list(res), "shading": shading, "views": views, "cameras": cams_meta,
        "front_axis": spec.get("front_axis", ""), "lying": bool(spec.get("lying")),
        "subject_span_m": [round(float(x), 4) for x in spans],
        "subject_center_m": [round(float(x), 4) for x in center],
        "elapsed_s": round(time.time() - t0, 2), "files": files,
    }
    (outdir / f"{spec['name']}_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")

    # 与 legacy 共用 canonical sidecar：没有它，spec 路由在 run.py 里会被判 SIDECAR_MISS，
    # baseline/view_signature 也无从谈起。pose_hash 无骨架时允许为空，不冒充 REST。
    try:
        from pose import pose_hash as _ph
        pose_info = _ph.pose_hash()
    except BaseException as e:
        pose_info = {"pose_hash": None, "error": str(e)}
    front = SC.axis_vec(spec.get("front_axis", "-Y"))
    sidecar = {
        "pose_hash": pose_info.get("pose_hash"),
        "pose_error": pose_info.get("error"),
        "blender_version": bpy.app.version_string,
        "engine": scene.render.engine,
        "resolution": [int(scene.render.resolution_x), int(scene.render.resolution_y)],
        "seed": 0,
        "frame": int(scene.frame_current),
        "pose_mode": "as-saved",
        "front_dir": [float(x) for x in front],
        "front_source": f"spec({spec.get('name')}:{spec.get('front_axis')})",
        "front_source_kind": "spec",
        "manual_override": False,
        "film_transparent": bool(scene.render.film_transparent),
        "cams": cams,
        "cams_meta": cams_meta,
        "source": spec.get("source"),
    }
    (outdir / "pose_sidecar.json").write_text(
        json.dumps(sidecar, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"POSE_SIDECAR {outdir / 'pose_sidecar.json'}")
    print(f"SHOT_OK {outdir} views={views} {meta['elapsed_s']}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
