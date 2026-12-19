# 摘自 rigcheck-binding/千恋万花-朝武芳乃/绑定过程石山/side_audit.py（绑定区清空，2026-12-10 抽入工具仓）
"""左右标注审计：把指针件里每根 DEF 骨的**命名侧**与**实际所在侧**对照。

背景：docs/125 §四发现芳乃骨架 `.L` 标注内部不一致
（`DEF-thigh.L` 在 +X 而 `DEF-foot.L` 在 −X）。本脚本量化这件事：
对每根骨取 head 位置 + 其权重顶点的加权重心，两者都与身体中线比较。

**映射教训（2026-11-29 修）**：顶点组索引 ≠ `arm.data.bones` 的枚举序号！
Rigify 生成骨架里第一根是 `root`（还有 VIS_* 辅助骨），顶点组只有 73 个 DEF 骨，
两者顺序差一位 → 早期版本把所有骨的权重重心算到了隔壁骨头上。
现按**名字**建映射（顶点组 name ↔ 骨 name），与顺序无关。

读法：
  - 命名侧 = 名字里的 .L/.R
  - 实际侧 = 权重重心相对中线（pelvis 骨 x）的符号
  - 命名侧与实际侧不一致 → **标注错**（权重和几何是一套，只是名字反了）
  - 同一链上 .L/.R 落在同一侧 → **整体错链**（该侧肢体整条贴到另一边）
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
import bpy
import sys
import json
from collections import defaultdict

argv = _argv()
glb = argv[0] if argv else ""
out = argv[1] if len(argv) > 1 else ""

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.import_scene.gltf(filepath=glb)

arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
if arm is None:
    print("no armature", file=sys.stderr)
    raise SystemExit(2)

# ---- 身体中线：用 pelvis / spine 的 head x 作为中线参考 ----
mid = None
for n in ("DEF-pelvis", "DEF-spine", "DEF-spine.001", "DEF-spine.002"):
    b = arm.pose.bones.get(n)
    if b is not None:
        mid = b.head.x
        break
if mid is None:
    xs = [b.head.x for b in arm.pose.bones if b.name.startswith("DEF-")]
    mid = sum(xs) / len(xs)

# ---- 每根 DEF 骨的权重重心（按**名字**映射顶点组 → 骨） ----
wsum = defaultdict(float)
wx = defaultdict(float)
for ob in bpy.data.objects:
    if ob.type != "MESH":
        continue
    for v in ob.data.vertices:
        for g in v.groups:
            name = ob.vertex_groups[g.group].name
            wsum[name] += g.weight
            wx[name] += g.weight * v.co.x

rows = []
for b in arm.pose.bones:
    if not b.name.startswith("DEF-"):
        continue
    nm = b.name
    side = "L" if nm.endswith(".L") else ("R" if nm.endswith(".R") else "-")
    hx = b.head.x
    g = wsum.get(nm, 0.0)
    cx = (wx.get(nm, 0.0) / g) if g > 1e-6 else None
    geo_side = "-" if hx is None else ("L" if hx < mid else "R")
    wt_side = "-" if cx is None else ("L" if cx < mid else "R")
    rows.append({
        "name": nm,
        "label": side,
        "head": [round(b.head.x, 4), round(b.head.y, 4), round(b.head.z, 4)],
        "geo_side": geo_side,
        "weight_side": wt_side,
        "weight_sum": round(g, 2),
    })

doc = {"glb": glb, "mid_x": round(mid, 4), "bones": rows}

mismatch = [r["name"] for r in rows if r["label"] != "-" and r["weight_side"] != "-"
            and r["label"] != r["weight_side"]]
geo_mismatch = [r["name"] for r in rows if r["label"] != "-" and r["label"] != r["geo_side"]]

pairs = defaultdict(dict)
for r in rows:
    if r["label"] == "-":
        continue
    pairs[r["name"][:-2]][r["label"]] = r
same_side_pairs = []
for base, d in sorted(pairs.items()):
    if "L" in d and "R" in d:
        if d["L"]["weight_side"] == d["R"]["weight_side"] and d["L"]["weight_side"] != "-":
            same_side_pairs.append((base, d["L"]["weight_side"], d["L"]["weight_sum"], d["R"]["weight_sum"]))

doc["label_vs_weight_mismatch"] = mismatch
doc["label_vs_geo_mismatch"] = geo_mismatch
doc["same_side_pairs"] = [{"pair": b, "side": s, "wL": wl, "wR": wr}
                          for b, s, wl, wr in same_side_pairs]

if out:
    write_json(out, doc, indent=1)

print("MID_X", round(mid, 4))
print("LABEL_VS_WEIGHT_MISMATCH", doc["label_vs_weight_mismatch"])
print("LABEL_VS_GEO_MISMATCH", doc["label_vs_geo_mismatch"])
print("SAME_SIDE_PAIRS", doc["same_side_pairs"])
for r in rows:
    if any(k in r["name"] for k in ("thigh", "shin", "foot", "toe")) and r["name"].endswith((".L", ".R")):
        print(f"   {r['name']:<16} head_x={r['head'][0]:+.4f} geo={r['geo_side']} wt={r['weight_side']} w={r['weight_sum']}")
print("WROTE", out)
