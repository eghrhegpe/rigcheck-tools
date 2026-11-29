"""anim_probe_glb.py — 在 **GLB** 上跑逐帧动作形变测量（anim_probe 的 GLB 版）。

    blender -b --python anim_probe_glb.py -- --glb x.glb --out anim.json [--step 4]

为什么要有这个：
  - `anim_probe.py` 只吃 .blend（`blender -b x.blb` 会报「File format is not supported」，
    GLB 得在脚本里 import）。
  - **.blend 与 GLB 的权重不一样**：交付导出用了 `export_influence_nb=4`，
    即顶点权重在 GLB 里被裁到 4 个影响骨，而 .blend 里留着 heat 的**弥散权重**
    （实测一个顶点能同时挂 6 根骨、每根 0.10~0.18，剩下半截散在几十根 0.02 以下的骨上）。
    弥散权重会把「上臂的转动」渗进「颈后」这种根本不该被手臂驱动的顶点 → 边被拉长。
  - AGENTS 的规矩：**交付数字只认 GLB**。动作逐帧读数同样是交付数字，
    以前在 .blend 上量 → 读的是没裁过权重的版本。

用法与 anim_probe 完全同口径（身高、gate、动作/NLA 处理都复用 anim_probe 本身）：
本脚本只负责「把 GLB 导进空场景」，然后 runpy 跑 anim_probe 的 main()。
"""
import os
import runpy
import sys

import bpy

ANIM_PROBE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "anim_probe.py")


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if "--glb" not in a or "--out" not in a:
        print("usage: blender -b --python anim_probe_glb.py -- --glb x.glb --out r.json [--step 4]")
        return 2
    glb = a[a.index("--glb") + 1]
    out = a[a.index("--out") + 1]
    extra = []
    if "--step" in a:
        extra = ["--step", a[a.index("--step") + 1]]
    if "--height-pct" in a:
        extra += ["--height-pct", a[a.index("--height-pct") + 1]]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=glb)
    print(f"[anim_probe_glb] imported {glb}")

    # 把 argv 换成像 anim_probe 直接被调用时的样子
    sys.argv = [ANIM_PROBE, "--", "--out", out] + extra
    runpy.run_path(ANIM_PROBE, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main())
