"""weight_audit.py — 权重分布体检（无头 Blender）

    blender -b asset.blend --python weight_audit.py

回答：权重是「硬分段」还是「平滑过渡」？
  - 每顶点影响骨数直方图（1 / 2 / 3 / 4 / >4）
  - 单骨 100% 顶点占比
  - 世界包围盒 / 场景单位 / 物体缩放（确认 mm 换算对不对）
  - 每根骨影响的最大权重和顶点数
"""
import sys

import bpy
from mathutils import Vector


def main():
    print(f"UNITS scale_length={bpy.context.scene.unit_settings.scale_length} "
          f"system={bpy.context.scene.unit_settings.system}")
    for ob in [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices) > 1000]:
        ws = [ob.matrix_world @ v.co for v in ob.data.vertices]
        mn = Vector((min(p.x for p in ws), min(p.y for p in ws), min(p.z for p in ws)))
        mx = Vector((max(p.x for p in ws), max(p.y for p in ws), max(p.z for p in ws)))
        size = mx - mn
        print(f"MESH {ob.name} verts={len(ob.data.vertices)} scale={tuple(round(s, 4) for s in ob.scale)} "
              f"loc={tuple(round(s, 4) for s in ob.location)}")
        print(f"  world_bbox min={tuple(round(s, 4) for s in mn)} max={tuple(round(s, 4) for s in mx)} "
              f"size={tuple(round(s, 4) for s in size)}")
        hist = {}
        single = 0
        bone_max = {}
        for v in ob.data.vertices:
            gs = [(ob.vertex_groups[g.group].name, g.weight) for g in v.groups if g.weight > 1e-6]
            n = len(gs)
            hist[n] = hist.get(n, 0) + 1
            if n == 1:
                single += 1
            for name, w in gs:
                cur = bone_max.get(name, 0.0)
                if w > cur:
                    bone_max[name] = w
        total = len(ob.data.vertices)
        print("  influences_per_vertex: " + ", ".join(f"{k}骨={v}({v * 100.0 / total:.1f}%)" for k, v in sorted(hist.items())))
        print(f"  单骨100%占比 {single * 100.0 / total:.1f}%  ({single}/{total})")
        top = sorted(bone_max.items(), key=lambda kv: -kv[1])[:20]
        print("  per_bone_max_weight: " + ", ".join(f"{k}:{w:.3f}" for k, w in top))
    return 0


if __name__ == "__main__":
    sys.exit(main())
