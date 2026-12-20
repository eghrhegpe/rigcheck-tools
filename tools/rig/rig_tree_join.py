"""rig_tree_join.py — 把多根骨架并成一棵（VRM 导出前置，五十轮）

为什么需要：Rigify 的 IK 父级 helper（`MCH-*.parent`）本来就无父，deform-only 导出又会把
经 MCH/ORG 过桥的 DEF 骨剪成新根 ⇒ Koharu 10 根、芭芭拉 2 根，`vrm_inject` 于是拒绝写文件。
这不是权重问题，是**导出树的形状**问题：不修骨架就出不了 `.vrm`。

做法：只动**非形变根骨**——把它们挂到主根（名字 `root` / `hips` 优先，否则取子节点最多的根）下，
形变骨的 rest 与权重一位不碰（`use_connect=False`，保持原 head/tail）。产物另存，不改工作件。

用法: blender -b in.blend -P tools/rig/rig_tree_join.py -- in.blend out.blend [--json report.json]
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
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
    # 主根选择顺序：名字（root/hips/DEF-spine）→ **形变根骨**（它多半是 hips/センター，
    # 挂到非形变 helper 下会把整棵形变树换个祖先）→ 子节点最多者。
    prefer = [b for b in roots if b.name in ("root", "Root", "hips", "DEF-spine", "センター")]
    # 「形变根骨」还要看**有没有权重**：MMD 的 操作中心/全ての親 都标 deform，但常是 0 权重的
    # 结构骨，把它们当语义根会误拒（芭芭拉实测）。只有真承重的根才需要人拍板。
    wsum = {}
    for o in bpy.data.objects:
        if o.type != 'MESH':
            continue
        for vg in o.vertex_groups:
            wsum[vg.name] = wsum.get(vg.name, 0.0)
        for v in o.data.vertices:
            for g in v.groups:
                nm = o.vertex_groups[g.group].name if g.group < len(o.vertex_groups) else ""
                if nm:
                    wsum[nm] = wsum.get(nm, 0.0) + g.weight
    deform_roots = [b for b in roots if b.use_deform]
    weighted_roots = [b for b in deform_roots if wsum.get(b.name, 0.0) > 1e-3]
    if len(weighted_roots) > 1:
        raise SystemExit("TREE-MULTIROOT-DEFORM 有 %d 根**承重**形变根骨（%s）——该并哪根是人的决定，脚本不猜"
                         % (len(weighted_roots), ", ".join(b.name for b in weighted_roots)))
    weighted_names = {b.name for b in weighted_roots}
    deform_roots = weighted_roots
    # 有形变根骨时**它就是主根**：把形变树挂到非形变 helper 下等于换祖先，语义会漂。
    main_root = (deform_roots[0] if deform_roots
                 else (prefer[0] if prefer else max(roots, key=lambda b: len(b.children))))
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
        if name in weighted_names:
            raise SystemExit("TREE-DEFORM 拒绝改形变根骨 %s 的父子关系（主根=%s）" % (name, main_name))
        moved.append(name)
    bpy.ops.object.mode_set(mode='OBJECT')
    bpy.ops.wm.save_as_mainfile(filepath=out)
    rep = {"arm": arm.name, "main_root": main_name, "moved": moved,
           "roots_before": len(roots), "roots_after": len([b for b in arm.data.bones if b.parent is None])}
    print("TREE main=%s moved=%d roots %d->%d %s" % (main_name, len(moved),
                                                     rep["roots_before"], rep["roots_after"], moved))
    if rep_path:
        write_json(rep_path, rep, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(_argv()))
