# -*- coding: utf-8 -*-
"""weight_format_check.py — 交付口径「权重 100% 格式化」体检。

    blender -b x.blend --python weight_format_check.py -- [--out r.json] [--glb 1]

判据（全部是硬条件，任何一条不满足即 NOT-OK）：
  1. 每个顶点 1–4 个影响（>4 在 glTF 里会被截断，§二十.52）；
  2. 权重和 == 1（|Σ-1| ≤ 1e-6）；
  3. 不存 0 权重（0 值组占槽位，Blender/引擎都可能把它当影响）；
  4. 每个顶点至少绑到一根 **变形骨**（DEF-/ORG-/MCH- 之外的 use_deform 骨）；
  5. 组名都能对上骨架里的骨。

`--glb 1` 时先导出（LIMIT TOTAL=4）再重导入，量的是**引擎看到的数**：
  此时 JOINTS_0/WEIGHTS_0 已被导出器归一化，和 2 的差异只可能来自量化。
"""
import os, tempfile
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from proc_io import write_json  # noqa: E402

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

EPS = 1e-6


def parse_argv():
    from core.cli import spec   # 本地导入：脚本自举顺序不受影响
    return spec(defaults={'out': '', 'glb': False, 'top': 4}, options={'out': 'out', 'top': 'top'}, flags={'glb': ('glb', True)}, casts={'top': int})


def pick_arm():
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE"]
    return max(arms, key=lambda a: sum(1 for m in bpy.data.objects
                                       if m.type == "MESH" and m.parent == a)) if arms else None


def check(meshes, arm, top=4):
    bones = {b.name for b in arm.data.bones}
    deform = {b.name for b in arm.data.bones if b.use_deform} or bones
    n_v = n_over = n_sum = n_zero = n_unbound = n_badname = 0
    worst_sum = (1.0, 1.0)
    per_part = []
    for m in meshes:
        gname = {g.index: g.name for g in m.vertex_groups}
        v_over = v_sum = v_zero = v_unbound = v_bad = 0
        sums = []
        for v in m.data.vertices:
            gs = [(gname[g.group], g.weight) for g in v.groups]
            live = [(g, w) for g, w in gs if w > 0]
            if len(live) > top:
                v_over += 1
            if len(live) == 0 or not any(g in deform for g, _ in live):
                v_unbound += 1
            if any(g not in bones for g, _ in gs):
                v_bad += 1
            if any(w == 0.0 for _, w in gs):
                v_zero += 1
            s = sum(w for _, w in live)
            sums.append(s)
            if abs(s - 1.0) > EPS:
                v_sum += 1
        if sums:
            worst_sum = (min(worst_sum[0], min(sums)), max(worst_sum[1], max(sums)))
        n_v += len(m.data.vertices)
        n_over += v_over; n_sum += v_sum; n_zero += v_zero
        n_unbound += v_unbound; n_badname += v_bad
        per_part.append({"part": m.name, "v": len(m.data.vertices), "over": v_over,
                         "sum_bad": v_sum, "zero": v_zero, "unbound": v_unbound,
                         "badname": v_bad})
    ok = not any((n_over, n_sum, n_zero, n_unbound, n_badname))
    return {"ok": ok, "verts": n_v, "over4": n_over, "sum_ne1": n_sum, "zero": n_zero,
            "unbound": n_unbound, "badname": n_badname,
            "sum_range": [round(worst_sum[0], 6), round(worst_sum[1], 6)],
            "parts": per_part}


def main():
    o = parse_argv()
    tag = Path(bpy.data.filepath).name if bpy.data.filepath else "(new)"
    if o["glb"]:
        bpy.ops.export_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "wfc.glb"), export_format="GLB",
                                  export_skins=True, export_all_influences=(o["top"] > 4),
                                  export_materials="NONE", use_selection=False)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=os.path.join(tempfile.gettempdir(), "wfc.glb"))
    arm = pick_arm()
    meshes = [m for m in bpy.data.objects if m.type == "MESH" and m.parent == arm
              and len(m.vertex_groups)]
    r = check(meshes, arm, o["top"])
    r["asset"] = tag
    r["scale"] = "glb" if o["glb"] else "blend"
    print("WFC %-8s %-28s v=%d  影响数>%d %d｜和≠1 %d｜0权 %d｜未绑 %d｜错名 %d｜和域 [%.6f, %.6f]"
          % ("%s" % ("OK" if r["ok"] else "NOT-OK"), r["asset"], r["verts"], o["top"],
             r["over4"], r["sum_ne1"], r["zero"], r["unbound"], r["badname"],
             r["sum_range"][0], r["sum_range"][1]))
    if o["out"]:
        write_json(o["out"], r, indent=1)


if __name__ == "__main__":
    main()
