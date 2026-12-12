"""逐顶点权重数审计：VRM 0.x 只解析每顶点 4 个权重（2026-12-10 四十一轮）

用法: ... -- <blend> [--max 4] [--json out.json]

为什么要单独一道：离线 gate 全绿不代表实时端一致。超过 4 个影响骨的顶点在 Blender 里形变正确，
导到只读 4 权重的运行时会被截断（截断规则各家不同），于是"离线绿、运行态变形不一致"。
Torpedo 岛这种多链软分配的件最容易踩。

口径：只数 `weight > 1e-4` 的影响数（与 `weight_ops.WEIGHT_FLOOR` 对齐），
归一化后重算——GS 归一化会把浮点余量变成一堆 1e-6 的伪影响，不先归一化会虚报。

退出码：0 = 全部 ≤max；1 = 有超限顶点（打印件名与最大影响数）。
"""
import json
import sys
from pathlib import Path

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
from rigcheck_util import write_json  # noqa: E402


def main(argv):
    if not argv:
        print(__doc__)
        return 2
    src = argv[0]
    o = {"max": 4, "json": "", "floor": 1e-4}
    i = 1
    while i < len(argv):
        k = argv[i]
        if k == "--max":
            o["max"] = int(argv[i + 1])
            i += 2
            continue
        if k == "--json":
            o["json"] = argv[i + 1]
            i += 2
            continue
        i += 1
    bpy.ops.wm.open_mainfile(filepath=src)
    # 只数**骨**：mmd_edge_scale / mmd_vertex_order 这类元数据顶点组不算影响（docs/1071 五十四轮）
    import sys as _sys
    _sys.path.insert(0, str(Path(__file__).resolve().parent))
    from weight_ops import armature_of, bone_names
    rows, bad = [], 0
    for ob in bpy.data.objects:
        if ob.type != 'MESH' or not len(ob.data.vertices):
            continue
        bones = bone_names(armature_of(ob))
        gi = {g.index: g.name for g in ob.vertex_groups}
        mx, over = 0, 0
        for v in ob.data.vertices:
            ws = [g.weight for g in v.groups if g.weight > o["floor"]
                  and gi.get(g.group, "") in bones]
            tot = sum(ws) or 1.0
            n = sum(1 for w in ws if w / tot > o["floor"])
            mx = max(mx, n)
            if n > o["max"]:
                over += 1
        if over:
            bad += over
            rows.append({"part": ob.name, "verts": len(ob.data.vertices),
                         "max_infl": mx, "over": over})
    rows.sort(key=lambda r: -r["over"])
    for r in rows[:12]:
        print("WI %-22s max_infl=%d over=%d/%d" % (r["part"], r["max_infl"], r["over"], r["verts"]))
    print("WI total over=%d parts=%d max=%d" % (bad, len(rows), o["max"]))
    if o["json"]:
        write_json(o['json'], {'max': o['max'], 'over_total': bad, 'parts': rows}, indent=1)
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
