"""weight_foreign_clean.py — 肢体区「异链权重」定点清理：与 foreign_weight_probe 同一套局部链定义。

为什么要与探针共用定义：门禁与修复若各用一套 local（探针含前臂/上臂，旧修复脚本只到腕），
就会出现「修完不绿、绿地不真」——jindoufu 足 R 的 9 个顶点、luhua 手 R 的 6 个顶点都是这么漏的。

清理规则（按质量，不按残差）：
  bad = 对侧权重 + 同侧非本肢权重（躯干/根骨族 TORSO 不动），逐个顶点 bad > CROSS_MIN 即入选；
  移掉这些组 → 剩余权重归一 → 若清空，回填本侧锚骨（DEF-foot / DEF-hand）1.0。

用法： REGION=foot|hand SIDE=L|R APPLY=1 blender -b --factory-startup --python foreign_clean.py -- <blend>
"""
import os
import sys
import bpy
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from tools.weight import weight_foreign_probe as fwp
from core.scene_boot import rig_mesh_rest  # noqa: E402
from core.weight import vertex_weight_dict, group_name_map  # noqa: E402

REGION = os.environ.get("REGION", "hand")
SD = os.environ.get("SIDE", "R")
CROSS_MIN = float(os.environ.get("CROSS_MIN", 0.005))
APPLY = os.environ.get("APPLY") == "1"


def bad_bone(name, sd):
    """→ True 表示这块骨在本肢本侧的顶点上属于外来。"""
    if any(fwp.basename(name).startswith(t) for t in fwp.TORSO):
        return False
    s = fwp.side_of(name)
    if s is not None and s != sd:
        return True
    return not fwp.is_local(name, sd, REGION)


def main():
    path = _argv()[0]
    bpy.ops.wm.open_mainfile(filepath=path)
    fwp.mute_actions(None) if False else None
    rig, mesh = fwp._scene()
    fwp.mute_actions(rig)
    rest_v, _ = rig_mesh_rest(rig, mesh)
    region, n_box, box_med, _low = fwp._region_idx(rig, mesh, rest_v, SD, REGION)
    if len(region) < 30:
        print("SKIP %s 区过小 n=%d（盒 %d）" % (os.path.basename(path), len(region), n_box))
        return 2

    anchor = fwp.pick({b.name for b in rig.data.bones}, fwp.REGIONS[REGION]["anchor"], SD)
    gname = group_name_map(mesh)
    hit, stripped = [], {}
    for i in region:
        w = vertex_weight_dict(mesh.data.vertices[i], gname)
        bad = {n: x for n, x in w.items() if bad_bone(n, SD)}
        if sum(bad.values()) > CROSS_MIN:
            hit.append(i)
            for n, x in bad.items():
                stripped[n] = stripped.get(n, 0.0) + x
    print("CLEAN[%s/%s] %s n=%d 候选 %d" % (REGION, SD, os.path.basename(path), len(region), len(hit)))
    for n, x in sorted(stripped.items(), key=lambda kv: -kv[1])[:6]:
        print("   移 %s 合计 %.3f" % (n, x))
    if not hit:
        print("  已是干净（无需落盘）")
        return 0
    if not APPLY:
        print("  DRY：未落盘（APPLY=1 生效）")
        return 0
    anc = mesh.vertex_groups.get(anchor) if anchor else None
    for i in hit:
        w = vertex_weight_dict(mesh.data.vertices[i], gname)
        keep = {n: x for n, x in w.items() if not bad_bone(n, SD)}
        for n in w:
            if n not in keep:
                g = mesh.vertex_groups.get(n)
                if g:
                    g.remove([i])
        tot = sum(keep.values())
        if tot <= 1e-9 and anc is not None:
            anc.add([i], 1.0, 'REPLACE')
            continue
        for n, x in keep.items():
            mesh.vertex_groups[n].add([i], x / tot, 'REPLACE')
    bpy.ops.wm.save_mainfile()
    print("  SAVED %s（%d 顶点）" % (path, len(hit)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
