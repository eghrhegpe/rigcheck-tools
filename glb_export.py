# -*- coding: utf-8 -*-
"""glb_export.py — blend→glb 轻导出（12-04 云端新政策配套，REPO_MAP / docs/742）。

为什么存在：glb 已从所有仓移除（派生产物不入库），但 gate / glb_probe / shots / overlay
全吃 glb。云端或新机 clone 到 blend 后，唯一旧入口 `deliver` 会全链重跑并洗掉
known_limits（AGENTS 出库坑清单明写）。本脚本只做一件事：开 blend、选主蒙皮网格+
骨架、导一份 glb —— 不写 asset.json、不碰 known_limits、不跑任何闸门。

由 run.py `glb-export` 驱动：
    blender -b <blend> --python glb_export.py -- <out.glb> [--mesh NAME] [--arm NAME]

选件与导出参数都不另起口径：
    导出 → riglib.export_glb（交付 GLB 参数唯一实现：deform-only 骨 / ≤4 影响 / Y-up）
    选件 → animlib_export 同款（DEF- 骨最多的骨架 + 顶点最多的蒙皮网格）
"""
import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import bpy  # noqa: E402  （blender_file runner：toollint 规则 15 要求 runner 与 import 一致）
from riglib import export_glb, pick_biggest_mesh  # noqa: E402


def parse_argv():
    """Blender 的 `--` 之后才是我们的参数；缺 `--` 时按空参走 argparse 报用法。"""
    rest = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(prog="glb_export.py")
    ap.add_argument("out", help="输出 .glb 路径")
    ap.add_argument("--mesh", default=None, help="指定主蒙皮网格名（默认顶点数最多）")
    ap.add_argument("--all", action="store_true",
                    help="导出全部蒙皮网格（拆件件多对象交付用；默认只导顶点最多的那件）")
    ap.add_argument("--arm", default=None, help="指定骨架名（默认 DEF- 骨最多）")
    return ap.parse_args(rest)


def main():
    a = parse_argv()

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        print("[glb-export] blend 里没有骨架（ARMATURE），拒绝导出", file=sys.stderr)
        raise SystemExit(2)             # rc=2 才被 run.py 当硬失败（SystemExit(字符串)=1 会假绿）
    arm = (bpy.data.objects.get(a.arm) if a.arm else
           max(arms, key=lambda o: sum(1 for b in o.data.bones if b.name.startswith("DEF-"))))
    if arm is None:
        print(f"[glb-export] 找不到指定骨架 {a.arm}", file=sys.stderr)
        raise SystemExit(2)

    skinned = [o for o in bpy.data.objects if o.type == "MESH"
               and any(m.type == "ARMATURE" for m in o.modifiers)]
    if not skinned:
        print("[glb-export] 没有蒙皮网格（带 ARMATURE 修改器的 MESH），拒绝导出", file=sys.stderr)
        raise SystemExit(2)
    if a.all and a.mesh:
        print("[glb-export] --all 与 --mesh 互斥", file=sys.stderr)
        raise SystemExit(2)
    meshes = skinned if a.all else [bpy.data.objects.get(a.mesh) if a.mesh
                                    else pick_biggest_mesh(skinned)]
    mesh = meshes[0]
    if mesh is None:
        print(f"[glb-export] 找不到指定网格 {a.mesh}", file=sys.stderr)
        raise SystemExit(2)

    # 外部贴图随 glb 走（animlib_export 口径）；缺图只报不拦——有可用 glb 就先跑探针
    packed = failed = 0
    for img in bpy.data.images:
        if img.packed_file is not None or img.source != "FILE":
            continue
        if not Path(bpy.path.abspath(img.filepath)).exists():
            print(f"PACK_FAIL|{img.name}|{img.filepath}")
            failed += 1
            continue
        img.pack()
        packed += 1
    print(f"PACK|packed={packed} failed={failed}")

    bpy.ops.object.select_all(action="DESELECT")
    for m in meshes:
        m.select_set(True)
    arm.select_set(True)
    bpy.context.view_layer.objects.active = arm

    out = Path(a.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    export_glb(str(out))                    # 不在这里另写 bpy.ops.export_scene.gltf
    print(f"EXPORT|{out.name}|{out.stat().st_size if out.exists() else 0} bytes")
    print("DONE|%s|mesh=%s%s|arm=%s" % (out, mesh.name, "" if len(meshes) == 1
                                        else f"(+{len(meshes)-1} 件，共 {len(meshes)})", arm.name))


if __name__ == "__main__":
    main()
