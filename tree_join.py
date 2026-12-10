"""把多根骨架并成一棵（VRM 导出前置，五十轮）

为什么需要：Rigify 的 IK 父级 helper（`MCH-*.parent`）本来就无父，deform-only 导出又会把
经 MCH/ORG 过桥的 DEF 骨剪成新根 ⇒ Koharu 10 根、芭芭拉 2 根，`vrm_inject` 于是拒绝写文件。
这不是权重问题，是**导出树的形状**问题：不修骨架就出不了 `.vrm`。

做法：只动**非形变根骨**——把它们挂到主根（名字 `root` / `hips` 优先，否则取子节点最多的根）下，
形变骨的 rest 与权重一位不碰（`use_connect=False`，保持原 head/tail）。产物另存，不改工作件。

用法: blender -b in.blend -P tree_join.py -- in.blend out.blend [--json report.json]
"""
import json
import sys

import bpy


def main(argv):
    src, out = argv[0], argv[1]
    rep_path = argv[argv.index("--json") + 1] if "--json" in argv else ""
    bpy.ops.wm.open_mainfile(filepath=src)
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform and b.name.startswith("DEF-")))
    roots = [b for b in arm.data.bones if b.parent is None]
    root_names = [b.name for b in roots]          # 切进 EDIT 后原 Bone 引用失效（.name 会读脏内存）
    if not roots:
        print("TREE no-root")
        return 0
    prefer = [b for b in roots if b.name in ("root", "Root", "hips", "DEF-spine")]
    main_root = prefer[0] if prefer else max(roots, key=lambda b: len(b.children))
    main_name = main_root.name
    moved = []
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode='EDIT')
    eb = arm.data.edit_bones
    for name in root_names:
        if name == main_name:
            continue
        e = eb[name]
        head, tail = e.head.copy(), e.tail.copy()
        e.parent = eb[main_root.name]
        e.use_connect = False
        e.head, e.tail = head, tail          # 保持 rest 不动
        if arm.data.bones[name].use_deform:
            raise SystemExit("TREE-DEFORM 拒绝改形变根骨 %s 的父子关系" % b.name)
        moved.append(name)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out)
    rep = {"arm": arm.name, "main_root": main_name, "moved": moved,
           "roots_before": len(roots), "roots_after": len([b for b in arm.data.bones if b.parent is None])}
    print("TREE main=%s moved=%d roots %d->%d %s" % (main_name, len(moved),
                                                     rep["roots_before"], rep["roots_after"], moved))
    if rep_path:
        open(rep_path, "w").write(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[sys.argv.index("--") + 1:]))
