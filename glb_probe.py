"""glb_probe.py — 量「交付物」而不是「工程」：把 GLB 导回 Blender，用纯 FK 骨架跑 probe_deform

    blender -b --python _rigcheck/glb_probe.py -- --glb x.glb --out r.json [--poses] [--deg 45]

为什么需要这条路径（不是重复 probe_deform）：

  .blend 里量的是带修改器、带控制骨、带约束的工程文件；引擎拿到的是 GLB：
  - 修改器栈不导出（CORRECTIVE_SMOOTH 直接消失）
  - 每顶点 >4 骨被裁剪并重归一化
  - 控制骨 → DEF 骨的 COPY_TRANSFORMS 被烘焙成 FK

  莲实测（2026-11-27，150k 面 / 同一份权重）：
    .blend  68/126 失败，最坏 43.9 mm
    GLB     80/144 失败，最坏 92.7 mm      ← 交付数字差 2 倍

  另一类只有这条路能测：Rigify 这类骨架的 DEF 骨带约束，直接在 .blend 里摆会空转
  （probe_deform 现在会记 BLOCKED_POSES），必须先导出 GLB 再量。

参数原样透传给 probe_deform；报告格式完全一致，`blend` 字段记的是 GLB 路径。
"""
import sys
import runpy

import bpy

HERE = __file__.rsplit("\\", 1)[0].rsplit("/", 1)[0]


def argv_after_ddash():
    return sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def main():
    a = argv_after_ddash()
    if "--glb" not in a or "--out" not in a:
        print("usage: blender -b --python glb_probe.py -- --glb x.glb --out r.json [--poses]")
        return 2
    glb = a[a.index("--glb") + 1]
    out = a[a.index("--out") + 1]
    passthrough = [x for x in a]
    for flag in ("--glb", "--out"):
        i = passthrough.index(flag)
        del passthrough[i:i + 2]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    n_mesh = sum(1 for o in bpy.data.objects if o.type == "MESH")
    n_arm = sum(1 for o in bpy.data.objects if o.type == "ARMATURE")
    print(f"IMPORTED {glb}")
    print(f"SCENE meshes={n_mesh} armatures={n_arm}")
    if not n_arm:
        print("NO_ARMATURE_IN_GLB — 结构闸门应该先 BLOCK，这里不重复判")
        return 2

    sys.argv = ["probe_deform.py", "--", "--out", out] + passthrough
    runpy.run_path(HERE + "/probe_deform.py", run_name="__main__")
    return 0


sys.exit(main())
