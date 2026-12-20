"""rig_anatomy.py — 权重解剖：每根骨背多少权重，主骨是不是空的。

    blender -b --factory-startup --python _rigcheck/rig_anatomy.py -- <file.blend|file.glb> [--json out.json]

为什么需要（2026-11-29，芳乃 FBX 实测）：
  Tripo 自带绑定「结构齐全」——41 骨、Skin、BindPose、63 帧动画，fbx_gate 一路 PASS。
  但权重全压在 twist 子骨上，L_Thigh / L_Calf / L_Upperarm / L_Forearm 四个主骨**零权重**。
  后果：四肢只能整块刚性转，没有肘膝铰链过渡。

  而 glb_probe 量的是**边长拉伸**——刚性整体转动拉伸为 0，所以这种坏绑定在探针上
  反而「很干净」（手臂 241–344 条超线边，比自家 Rigify 的 1083–1876 条还少）。
  **单看探针会把坏绑定判成好绑定。** 本脚本补的就是这条缺失的证据。

判词口径（实现全在 `rig_families.py`，与 `glb_gate` 共用一份，勿在此另写）：
  - 主骨自身权重 <1% 且同族 twist/tweak 子骨 >5% → `TWIST_FED`（FAIL 仅 CORE 铰链）
    （形变由子骨代偿，主骨转动无直接作用，铰链处无混合）
  - 整族 0 权重 → `EMPTY_CHAIN`（主链 FAIL / 末梢 WARN；这条链不动）
  - 单骨权重占比 > 40% → `TOO_DOMINANT`（整片糊在一根骨上，只 WARN）
"""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parent))
from proc_io import write_json  # noqa: E402
from rig_families import verdict as anatomy_verdict, FAMILIES  # noqa: E402
from riglib import pick_biggest_mesh  # noqa: E402  （主网格挑选唯一实现）


def load(path: Path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if path.suffix.lower() in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(path))
    elif path.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(path))
    elif path.suffix.lower() in (".blend",):
        bpy.ops.wm.open_mainfile(filepath=str(path))
    else:
        print(f"不认识的格式：{path.suffix}", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）


def analyse(mesh_obj, arm_obj):
    deform = {b.name for b in arm_obj.data.bones} if arm_obj else set()
    gname = {g.index: g.name for g in mesh_obj.vertex_groups}
    mass, verts = Counter(), Counter()
    total = 0.0
    vert_count = 0
    inf_max = 0
    unweighted = 0
    for v in mesh_obj.data.vertices:
        vert_count += 1
        n = 0
        for g in v.groups:
            if g.weight <= 1e-5:
                continue
            bn = gname.get(g.group)
            if bn is None or (deform and bn not in deform):
                continue
            mass[bn] += g.weight
            verts[bn] += 1
            total += g.weight
            n += 1
        if n == 0:
            unweighted += 1
        inf_max = max(inf_max, n)

    # 族表/判词统一走 rig_families（与 glb_gate 同一份口径，见该模块 docstring）；
    # names 传全骨架：0 权重的骨不在 mass 里，但它们决定脊柱链长度与头颈回退判定。
    res = anatomy_verdict(dict(mass), total=total,
                          names=[b.name for b in arm_obj.data.bones] if arm_obj else None)
    rows, flags = res["families"], res["flags"]

    return {
        "mesh": mesh_obj.name,
        "verts": vert_count,
        "bones_deform": len(deform),
        "bones_weighted": len(mass),
        "unweighted_verts": unweighted,
        "max_influences": inf_max,
        "top10": [{"bone": b, "pct": round(100 * w / total, 2), "verts": verts[b]}
                  for b, w in mass.most_common(10)],
        "families": rows,
        "flags": flags,
        "findings": res["findings"],
        "verdict": res["verdict"],
    }


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not a:
        print("用法: blender -b --factory-startup --python rig_anatomy.py -- <file.blend|glb|fbx> [--json out]", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    src = Path(a[0])
    out = Path(a[a.index("--json") + 1]) if "--json" in a else None

    load(src)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"
              and any(m.type == "ARMATURE" for m in o.modifiers)]
    if not meshes:
        print("没有带骨架修改器的网格", file=sys.stderr)
        raise SystemExit(2)   # rc=1 会被 run.py 当"软失败"放过（R19-F4）
    arm = next((m.modifiers["Armature"].object for m in meshes
                if "Armature" in m.modifiers), None)
    arm = arm or next(o for o in bpy.data.objects if o.type == "ARMATURE")

    m = max(meshes, key=lambda o: len(o.data.vertices))
    rep = analyse(m, arm)
    rep["file"] = str(src)

    if out:
        write_json(out, rep, indent=1)

    print(f"\n=== {src.name} | mesh {rep['mesh']} {rep['verts']} 顶点 | "
          f"{rep['bones_weighted']}/{rep['bones_deform']} 骨有权重 | "
          f"未加权 {rep['unweighted_verts']} | 最多影响 {rep['max_influences']}")
    print(f"{'族':10s} {'主骨自身%':>10s} {'twist子骨%':>11s}")
    for r in rep["families"]:
        if r["own_pct"] or r["helper_pct"]:
            print(f"{r['family']:10s} {r['own_pct']:10.2f} {r['helper_pct']:11.2f}")
    print("前 5 重骨:")
    for t in rep["top10"][:5]:
        print(f"   {t['bone']:24s} {t['pct']:6.2f}%  {t['verts']:6d} 顶点")
    print(f"判词 {rep['verdict']}")
    for f in rep["flags"]:
        print(f"   ! {f}")
    if out:
        print(f"report → {out}")


if __name__ == "__main__":
    main()
