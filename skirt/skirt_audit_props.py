"""属性完整性快照：几何 / 权重 / 修改器 / 骨骼 / 弹簧参数，输出 JSON 供跨版本 diff。

用法:
  blender -b <blend> --factory-startup -P skirt/skirt_audit_props.py -- <tag>
仓根运行默认写工具仓 .work/skirt-audit/；其他 cwd 保持原位。
"""
import sys as _rigcheck_sys
from pathlib import Path as _rigcheck_Path
_RIGCHECK_ROOT = _rigcheck_Path(__file__).resolve().parents[1]
if str(_RIGCHECK_ROOT) not in _rigcheck_sys.path:
    _rigcheck_sys.path.insert(0, str(_RIGCHECK_ROOT))
from paths import experiment_output_path  # noqa: E402
from proc_io import write_json  # noqa: E402
from paths_hash import bytes_digest, text_digest  # noqa: E402  摘要唯一实现
import json
import sys

import bpy
import numpy as np

TAG = sys.argv[sys.argv.index("--") + 1] if "--" in sys.argv else "x"


def h(arr):
    return bytes_digest(np.ascontiguousarray(arr).tobytes(), short=16)


out = {"objects": {}, "armature": {}, "spring": {}}

for ob in bpy.data.objects:
    if ob.type == "MESH":
        me = ob.data
        co = np.empty(len(me.vertices) * 3)
        me.vertices.foreach_get("co", co)
        # 权重：按 (顶点, 组名, 权重量化) 三元组哈希，组名而非索引，避免顺序漂移
        rows = []
        for v in me.vertices:
            for g in v.groups:
                rows.append("%d:%s:%.6f" % (v.index, ob.vertex_groups[g.group].name, g.weight))
        rows.sort()
        out["objects"][ob.name] = {
            "v": len(me.vertices),
            "f": len(me.polygons),
            "co": h(co),
            "wt": text_digest("|".join(rows), short=16),
            "mods": [(m.type, getattr(m, "object", None).name if getattr(m, "object", None) else "")
                     for m in ob.modifiers],
            "parent": ob.parent_type,
        }

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
if arm:
    bones = [b.name for b in arm.data.bones]
    rest = []
    for b in arm.data.bones:
        rest.append("%s|%s|%.6f,%.6f,%.6f" % (b.name, b.parent.name if b.parent else "",
                                              b.head_local.x, b.head_local.y, b.head_local.z))
    out["armature"] = {
        "name": arm.name,
        "n_bones": len(bones),
        "bones": text_digest("|".join(sorted(rest)), short=16),
        "constraints": sum(len(b.constraints) for b in arm.pose.bones),
    }
    for k in arm.keys():
        if "spring" in k.lower() or "vrm" in k.lower():
            out["spring"][k] = str(arm[k])[:400]

# 弹簧相关对象/骨骼属性（vrm 插件写在骨骼自定义属性上）
for ob in bpy.data.objects:
    if ob.type == "ARMATURE":
        sb = {}
        for b in ob.pose.bones:
            for k in b.keys():
                if "spring" in k.lower() or "stiff" in k.lower() or "drag" in k.lower() or "gravity" in k.lower():
                    sb[b.name + "." + k] = str(b[k])
        if sb:
            out["spring"]["bones"] = text_digest("|".join("%s=%s" % kv for kv in sorted(sb.items())), short=16)
            out["spring"]["n_bone_props"] = len(sb)

out["actions"] = sorted(a.name for a in bpy.data.actions)
output = experiment_output_path("props_%s.json" % TAG, "skirt-audit", tool_root=_RIGCHECK_ROOT)
write_json(output, out, indent=1, sort_keys=True, ensure_ascii=True)
print("PROPS", TAG, json.dumps(out, sort_keys=True)[:600])
