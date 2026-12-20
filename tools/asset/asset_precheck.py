"""资产前置体检（四十九轮·共享性）：工具能不能跑，先看资产满足哪些前提，而不是跑崩了再猜。

输出的每一项都对应一组脚本的硬前提：
  · rigs / chosen        —— `rig_snapshot`、`bind_gate` 取「DEF- 形变骨最多的骨架」；多于一根时 `[0]` 会取错
  · roots                —— `vrm_inject` 要求单根（Humanoid 要 hips 是全体祖先）；>1 直接拒绝写文件
  · def_deform / bones   —— `chain_bones` 的落点匹配、`pose_transfer` 的 21 对 DEF↔MMD 映射覆盖面
  · meshes / verts       —— `glb_export --all` 的件数、`rig_snapshot` 的分母
  · over4 / max_infl     —— `weight_prune4` 是否需要裁 4
  · has_tags_bones       —— 标签表里登记的链骨在本资产是否存在（不存在就别声称"链已建"）

用法: blender -b x.blend -P asset_precheck.py -- x.blend [--json out.json]
"""
import json
import os
import sys

import bpy
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from core.weight import group_name_map  # noqa: E402


def main(argv):
    blend = argv[0]
    out = argv[argv.index("--json") + 1] if "--json" in argv else ""
    bpy.ops.wm.open_mainfile(filepath=blend)
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    rows = []
    for a in arms:
        rows.append({
            "name": a.name, "bones": len(a.data.bones),
            "def_deform": sum(1 for b in a.data.bones if b.use_deform),
            "def_named": sum(1 for b in a.data.bones if b.use_deform and b.name.startswith("DEF-")),
            "roots": [b.name for b in a.data.bones if b.parent is None],
        })
    chosen = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform and b.name.startswith("DEF-"))) if arms else None
    all_meshes = [o for o in bpy.data.objects if o.type == 'MESH']
    # 件数口径（五十轮 Koharu 实测）：场景里的 MESH 含**骨形控件**（`WGT-*`，0 顶点组、
    # 无 armature 修改器），它们不进 glb、也不是件的分母。混在一列里会让"142 件"读成"导出 142 件"，
    # 而实际是 62 蒙皮件 + 80 控件。这里拆开报，并给"会进 glb 的件数"这一列。
    if not arms:
        # 无骨架资产（医学生物扫描/器官标本/道具）：**所有网格都是资产**。
        # 旧逻辑按"有 armature 修改器"分件，会把整件判成 0 件 0 顶点（=筛到 0 个还静默通过）。
        meshes = all_meshes
        widgets = []
        print("PRE NO-ARMATURE 无骨架：只做网格体检与静态导出，VRM/humanoid 线不适用")
    else:
        meshes = [o for o in all_meshes if any(m.type == 'ARMATURE' for m in o.modifiers)]
        widgets = [o for o in all_meshes if o not in meshes]
    # 影响数只数**骨**（mmd_edge_scale / mmd_vertex_order 是元数据组，不算骨；
    # 按全部组数会把芭芭拉 15,069 顶点误报成超 4，见 docs/1071 五十三轮）
    bones = {b.name for b in chosen.data.bones} if chosen else set()
    gname = {}
    over4, mx, tot, over4_all = 0, 0, 0, 0
    for m in meshes:
        gi = group_name_map(m)
        for v in m.data.vertices:
            live = [gi[g.group] for g in v.groups if g.weight > 1e-4]
            n = sum(1 for b in live if b in bones)
            tot += 1
            if n > 4:
                over4 += 1
            if len(live) > 4:
                over4_all += 1
            mx = max(mx, n)
    rep = {
        "blend": blend, "rigs": rows,
        "chosen": chosen.name if chosen else "",
        "roots": len([b for b in chosen.data.bones if b.parent is None]) if chosen else 0,
        "meshes": len(meshes), "verts": tot, "over4": over4, "max_infl": mx,
        "over4_all_groups": over4_all,
        "meshes_all": len(all_meshes), "widgets": len(widgets),
        "widget_verts": sum(len(o.data.vertices) for o in widgets),
    }
    print("PRE meshes=%d widgets=%d (scene_total=%d, widget_verts=%d)"
          % (rep["meshes"], rep["widgets"], rep["meshes_all"], rep["widget_verts"]))
    if over4_all != over4:
        print("PRE over4_bones=%d over4_all_groups=%d（差值是 mmd_* 元数据组，'=%d' 不是骨影响数）"
              % (over4, over4_all, over4_all))
    print("PRE rigs=%d chosen=%s bones=%d roots=%d meshes=%d verts=%d over4=%d max_infl=%d"
          % (len(rows), rep["chosen"], next((r["bones"] for r in rows if r["name"] == rep["chosen"]), 0),
             rep["roots"], rep["meshes"], rep["verts"], rep["over4"], rep["max_infl"]))
    if rep["roots"] > 1:
        print("PRE WARN 多根骨架：vrm_inject 会拒绝写文件（Humanoid 要求 hips 为全体祖先）")
    if out:
        write_json(out, rep, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(_argv()))
