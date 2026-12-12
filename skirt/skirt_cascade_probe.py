"""skirt_cascade_probe.py — 裙骨级联摆角探针：层间相对转角下的边长膨胀（单骨 ROOT 测不到）

    blender -b --factory-startup -P skirt_cascade_probe.py -- <in.blend|in.glb> <out.json> [--strict]

为什么要有
  现有的 6 个压力姿势（rest/arms_up/torso_twist/deep_squat/stride/skirt_45）里，
  只有 skirt_45 动裙骨，而它让整裙绕 SKIRT-ROOT 一个点转——层间**没有相对位移**，
  因此看不出各层裙骨之间的权重分配。spring 是每根骨独立响应，层间必然有相对转角。
  实测 v23：blend 侧级联 wave_fwd 只有 3.02mm，但 **glb 导入后是 11.76mm**（导出截断到 4 影响）。
  单骨 SKIRT-ROOT 45° 只报 5.31mm，完全掩盖了这个问题。

四个用例
  wave_fwd   SKIRT-ROOT 15° + 8 列 × 3 层同向（12/9/6°）—— 顺风掀起
  wave_back  同上反向 —— 逆风
  wave_alt   交错正负 —— 涡流
  root60     单骨 SKIRT-ROOT 60° —— 保留单骨口径作对照

判词
  edge_max_mm 与 rigcheck_util.gate_mm 比；--strict 时任一用例超 gate → 退出 1。
  注意这是**检测器**，口径受 calib_metrics 校准（edge_delta_mm 已入 30 例）。

历史读数（v23，gate 9.0）
  blend 原版 3.02 / 3.01 / 7.53 / 11.43
  v23.glb   11.76 / 12.13 / 14.77 / 12.71   ← 交付件在级联下超 gate，已知限制
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Matrix

import rigcheck_util as ru
import skirt_metrics as SM

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if len(argv) < 2:
    sys.stderr.write("usage: skirt_cascade_probe.py -- <in.blend|in.glb> <out.json> [--strict]\n")
    raise SystemExit(2)
SRC, OUT = argv[0], argv[1]
STRICT = "--strict" in argv

if SRC.lower().endswith((".glb", ".gltf")):
    bpy.ops.import_scene.gltf(filepath=SRC)
else:
    bpy.ops.wm.open_mainfile(filepath=SRC)

obj = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
MW = obj.matrix_world
E = np.array([[e.vertices[0], e.vertices[1]] for e in obj.data.edges])
bones = {b.name for b in arm.pose.bones}


def reset_pose():
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
    bpy.context.view_layer.update()


def rot_w(name, ax, deg):
    pb = arm.pose.bones.get(name)
    if pb is None:
        return
    M = arm.matrix_world @ pb.matrix
    h = M.translation.copy()
    M2 = (Matrix.Translation(h) @ Matrix.Rotation(math.radians(deg), 4, ax) @ Matrix.Translation(-h) @ M)
    pb.matrix = arm.matrix_world.inverted() @ M2
    bpy.context.view_layer.update()


def eval_world():
    dg = bpy.context.evaluated_depsgraph_get()
    ev = obj.evaluated_get(dg)
    m = ev.to_mesh()
    V = np.array([MW @ v.co for v in m.vertices])
    ev.to_mesh_clear()
    return V


def wave(sign, base, d0, d1, d2, alt=False):
    ops = [("SKIRT-ROOT", "X", sign * base)] if "SKIRT-ROOT" in bones else []
    for i in range(8):
        s = (-1 if (alt and i % 2) else 1) * sign
        for lvl, d in ((0, d0), (1, d1), (2, d2)):
            nm = f"SKIRT-{i}-{lvl}"
            if nm in bones:
                ops.append((nm, "X", s * d))
    return ops


CASES = {
    "wave_fwd": wave(1, 15, 12, 9, 6),
    "wave_back": wave(-1, 15, 12, 9, 6),
    "wave_alt": wave(1, 10, 14, 10, 7, alt=True),
    "root60": [("SKIRT-ROOT", "X", 60)] if "SKIRT-ROOT" in bones else [],
}

reset_pose()
V0 = eval_world()
GATE = round(ru.gate_mm(float(V0[:, 2].max() - V0[:, 2].min())), 2)
max_inf = 0
for v in obj.data.vertices:
    max_inf = max(max_inf, sum(1 for g in v.groups if g.weight > 1e-6))

rows = {}
for name, ops in CASES.items():
    if not ops:
        continue
    reset_pose()
    for op in ops:
        rot_w(*op)
    V = eval_world()
    ad = np.abs(SM.edge_delta_mm(V0, V, E)[0])
    rows[name] = {
        "edge_max_mm": round(float(ad.max()), 2),
        "edge_over_gate": int((ad > GATE).sum()),
        "edge_over_5": int((ad > 5).sum()),
        "disp_max_mm": round(float(np.linalg.norm(V - V0, axis=1).max() * 1000), 1),
    }
    print("CASE", name, json.dumps(rows[name], ensure_ascii=False))

reset_pose()
res = {"src": os.path.basename(SRC), "gate_mm": GATE, "max_influences": max_inf,
       "n_bones": len(bones), "n_edges": int(len(E)), "cases": rows}
over = [k for k, v in rows.items() if v["edge_max_mm"] > GATE]
res["verdict"] = "FAIL" if over else "PASS"
res["over_cases"] = over
os.makedirs(os.path.dirname(os.path.abspath(OUT)) or ".", exist_ok=True)
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(res, f, ensure_ascii=False, indent=1)
print("RESULT", json.dumps({k: res[k] for k in ("src", "gate_mm", "max_influences", "verdict", "over_cases")},
                           ensure_ascii=False))
if STRICT and over:
    raise SystemExit(2)
