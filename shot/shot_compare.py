# -*- coding: utf-8 -*-
"""shot_compare.py — 固定相机对比报告（基准版 vs 重绑版）

    blender -b --factory-startup -P shot_compare.py -- <glbA> <glbB> <outdir> [--label-a 名字A] [--label-b 名字B]

做什么：
  1. 用**写死的相机预设**（位置=骨点、正交尺度、光照、分辨率）各渲一组对比图，保证逐次可复现；
  2. 每对图算像素差（平均绝对差 + 超阈值像素占比），写进 HTML 报告；
  3. 报告是纯静态 HTML + 相对路径图片，不依赖浏览器自动化。

预设（挪相机只改这里，改了就视为新基准）：
  front        全身正面，正交，scale=1.08×身高
  shoulder_L   左肩特写，正交，scale=0.55 m，相机侧前方 30°
  knee_L       左膝特写，正交，scale=0.34 m，正侧视
  每组可选一个姿态：arm45（DEF-upper_arm.L 绕X 45°）、shin60（DEF-shin.L 绕X 60°）、none

退出码：0 正常；2 参数/导入失败。
"""
from __future__ import annotations

import json
import math
import sys
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from html import escape
from pathlib import Path

import bpy
import numpy as np
from mathutils import Quaternion, Vector

PRESETS = [
    {"name": "front", "pose": "none", "focus": "hips", "scale": 1.08,
     "view": "front", "res": (760, 1000)},
    {"name": "shoulder_L_arm45", "pose": "arm45", "focus": "shoulder", "scale": 0.55,
     "view": "front_left30", "res": (760, 760)},
    {"name": "knee_L_shin60", "pose": "shin60", "focus": "knee", "scale": 0.34,
     "view": "side", "res": (760, 760)},
]
DIFF_THRESHOLD = 0.05      # 单通道 5% 灰阶差才算“可见差”（0..1 浮点）


def _args():
    raw = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {}
    pos = []
    i = 0
    while i < len(raw):
        if raw[i].startswith("--"):
            opts[raw[i][2:].replace("-", "_")] = raw[i + 1]
            i += 2
        else:
            pos.append(raw[i])
            i += 1
    if len(pos) < 3:
        print("用法: blender -b -P shot_compare.py -- <glbA> <glbB> <outdir>")
        raise SystemExit(2)
    return pos[0], pos[1], pos[2], opts.get("label_a", "A"), opts.get("label_b", "B")


def _load(glb):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
              key=lambda a: len(a.data.bones)) if any(o.type == "ARMATURE" for o in bpy.data.objects) else None
    if arm is None:
        raise SystemExit(2)
    body = max([o for o in bpy.data.objects if o.type == "MESH"],
               key=lambda m: len(m.data.vertices))
    return arm, body


def _pose(arm, kind):
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()
    if kind == "none":
        bpy.context.view_layer.update()
        return
    spec = {"arm45": ("DEF-upper_arm.L", 45), "shin60": ("DEF-shin.L", 60)}[kind]
    pb = arm.pose.bones.get(spec[0])
    if pb is None:
        return
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = Quaternion((1.0, 0.0, 0.0), math.radians(spec[1]))
    bpy.context.view_layer.update()


def _focus(arm, body, p):
    bones = arm.pose.bones
    key = p["focus"]
    if key == "knee":
        b = bones.get("DEF-shin.L") or bones.get("shin.L")
    elif key == "shoulder":
        b = bones.get("DEF-shoulder.L") or bones.get("shoulder.L")
    else:
        b = bones.get("DEF-spine") or bones.get("hips")
    if b:
        w = arm.matrix_world @ b.head
        return Vector((w.x, w.y, w.z))
    # 兜底：包围盒中心
    pts = [body.matrix_world @ Vector(c) for c in body.bound_box]
    zs = [q.z for q in pts]
    return Vector((0.0, 0.0, (min(zs) + max(zs)) / 2))


def _camera(focus, p, body):
    cam = bpy.data.cameras.new("CAM")
    cam.type = "ORTHO"
    if p["focus"] == "hips":
        pts = [body.matrix_world @ Vector(c) for c in body.bound_box]
        zs = [q.z for q in pts]
        xs = [q.x for q in pts]
        height = max(zs) - min(zs)
        span = max(height, max(xs) - min(xs))
        cam.ortho_scale = span * p["scale"]
        ctr = Vector(((min(xs) + max(xs)) / 2, 0.0, (min(zs) + max(zs)) / 2))
    else:
        cam.ortho_scale = p["scale"]
        ctr = Vector((focus.x, 0.0, focus.z))
    co = bpy.data.objects.new("CAM", cam)
    bpy.context.scene.collection.objects.link(co)
    if p["view"] == "side":
        co.location = (ctr.x + 3.0, ctr.y, ctr.z)
        co.rotation_euler = (math.radians(90), 0.0, math.radians(90))
    elif p["view"] == "front_left30":
        co.location = (ctr.x + 1.5, 3.0, ctr.z)
        co.rotation_euler = (math.radians(90), 0.0, math.radians(180 - 26))
    else:
        co.location = (ctr.x, 3.0, ctr.z)
        co.rotation_euler = (math.radians(90), 0.0, math.radians(180))
    bpy.context.scene.camera = co


def _render(path, p):
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.render.resolution_x, sc.render.resolution_y = p["res"]
    sc.render.film_transparent = False
    sc.render.image_settings.file_format = "PNG"
    sc.render.filepath = str(path)
    bpy.ops.render.render(write_still=True)


def _pixels(path):
    img = bpy.data.images.load(str(path), check_existing=False)
    w, h = img.size
    arr = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)[..., :3]
    bpy.data.images.remove(img)
    return arr


def main() -> int:
    glb_a, glb_b, outdir, label_a, label_b = _args()
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for p in PRESETS:
        files = {}
        for tag, glb in (("a", glb_a), ("b", glb_b)):
            arm, body = _load(glb)
            _pose(arm, p["pose"])
            focus = _focus(arm, body, p)
            _camera(focus, p, body)
            f = out / f"{p['name']}_{tag}.png"
            _render(f, p)
            files[tag] = f
        A, B = _pixels(files["a"]), _pixels(files["b"])
        if A.shape != B.shape:
            rows.append({"preset": p["name"], "mad": None, "changed": None, "note": "尺寸不一致"})
            continue
        d = np.abs(A - B)
        mad = float(d.mean()) * 100.0
        changed = float((d.max(axis=2) > DIFF_THRESHOLD).mean()) * 100.0
        rows.append({"preset": p["name"], "pose": p["pose"], "mad": round(mad, 3),
                     "changed": round(changed, 2), "files": [files["a"].name, files["b"].name]})

    html = [f"<!doctype html><meta charset='utf-8'><title>对比报告</title>",
            "<style>body{font:14px/1.5 -apple-system,Segoe UI,sans-serif;margin:24px;color:#222}"
            "table{border-collapse:collapse;margin:12px 0}td,th{border:1px solid #ccc;padding:6px 10px}"
            "img{width:360px;border:1px solid #ddd;margin:4px}"
            ".row{display:flex;gap:8px;margin:14px 0}</style>",
            f"<h1>{escape(label_a)} vs {escape(label_b)}</h1>",
            "<p>固定相机预设渲染；差异=逐像素平均绝对差（%）与超过 5% 灰阶的像素占比。相机/光照参数写死在 shot_compare.py PRESETS。</p>",
            "<table><tr><th>预设</th><th>姿态</th><th>平均差 %</th><th>可见差像素 %</th></tr>"]
    for r in rows:
        mad = "—" if r.get("mad") is None else r["mad"]
        ch = "—" if r.get("changed") is None else r["changed"]
        html.append(f"<tr><td>{r['preset']}</td><td>{r.get('pose','')}</td><td>{mad}</td><td>{ch}</td></tr>")
    html.append("</table>")
    for r in rows:
        if "files" not in r:
            continue
        html.append(f"<h2>{r['preset']}</h2><div class='row'>")
        for fn in r["files"]:
            html.append(f"<img src='{fn}' alt='{fn}'>")
        html.append(f"</div><p>{escape(label_a)}（左） / {escape(label_b)}（右）</p>")
    report = out / "compare_report.html"
    report.write_text("\n".join(html), encoding="utf-8")
    (out / "compare_metrics.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    print("REPORT", report)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
