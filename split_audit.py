# -*- coding: utf-8 -*-
"""split_audit.py — 这份资产到底拆没拆件：对象数 / 材质数 / 最大连通壳占比

    blender -b asset.blend --python split_audit.py -- [--out r.json] [--quiet]

为什么要有（docs/789）：现有闸门（status_schema / glb_gate / deform_probe）没有一条
管「拆件」。实测四件交付都是 **1 个 Body + 132 个 WGT 小件（2–52 顶点，Rigify 权重辅助体）**，
材质 **1 个**——对象级只有一块，谈不上分件。拆件不是审美问题：不拆就没法局部换皮、
局部改材质、局部上物理、局部重绑，只能整块返工。所以把它做成一个可量化的闸门。

判据：
  parts          真实网格对象数（排除 WGT-* 权重辅助体）
  materials      跨件去重后的材质数
  max_shell_share 最大连通壳顶点占比（一体化程度）
  named_parts    名字里带部位词的件数（body/hair/skirt/shoe…）

  SPLIT_OK   parts ≥ 4 且 materials ≥ 3 且 max_shell_share ≤ 0.40
  PARTIAL    parts ≥ 2 且（materials ≥ 2 或 max_shell_share ≤ 0.60）
  MONOLITH   其余——单对象或单材质，交付即不可拆
"""
import json
import re
import sys
from pathlib import Path

try:
    import bpy  # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rigcheck_util import parse_kv_argv  # noqa: E402

SPLIT_REV = 1
WGT_PREFIX = "WGT-"
PART_WORDS = ("body", "head", "face", "hair", "brow", "eye", "mouth", "ear",
              "skirt", "dress", "cloth", "shirt", "coat", "cape", "sleeve",
              "shoe", "boot", "sock", "stocking", "glove", "hat", "ribbon",
              "arm", "hand", "leg", "foot", "tail", "weapon", "sword")
MIN_PARTS_OK, MIN_MATS_OK, MAX_SHARE_OK = 4, 3, 0.40


def shell_sizes(mesh):
    """连通壳顶点数（并查集，不依赖 bmesh 编辑模式）。"""
    n = len(mesh.vertices)
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for e in mesh.edges:
        a, b = find(e.vertices[0]), find(e.vertices[1])
        if a != b:
            parent[a] = b
    cnt = {}
    for i in range(n):
        r = find(i)
        cnt[r] = cnt.get(r, 0) + 1
    return sorted(cnt.values(), reverse=True)


def named_part(name):
    low = name.lower()
    return any(re.search(r"(^|[_\-.])" + w, low) or low.startswith(w) for w in PART_WORDS)


def verdict(parts, materials, max_share):
    if parts >= MIN_PARTS_OK and materials >= MIN_MATS_OK and max_share <= MAX_SHARE_OK:
        return "SPLIT_OK"
    if parts >= 2 and (materials >= 2 or max_share <= 0.60):
        return "PARTIAL"
    return "MONOLITH"


def audit():
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    real = [o for o in meshes if not o.name.startswith(WGT_PREFIX)]
    wgt = [o for o in meshes if o.name.startswith(WGT_PREFIX)]
    mats = set()
    for o in real:
        for m in o.data.materials:
            if m:
                mats.add(m.name)
    rows, total = [], 0
    for o in sorted(real, key=lambda x: -len(x.data.vertices)):
        ss = shell_sizes(o.data)
        total += len(o.data.vertices)
        rows.append(dict(name=o.name, verts=len(o.data.vertices), faces=len(o.data.polygons),
                         materials=len([m for m in o.data.materials if m]),
                         shells=len(ss), max_shell=ss[0] if ss else 0,
                         share=round(ss[0] / max(1, len(o.data.vertices)), 3),
                         named=named_part(o.name)))
    max_share = max((r["share"] for r in rows), default=1.0)
    v = verdict(len(real), len(mats), max_share)
    return dict(tool_rev=SPLIT_REV, parts=len(real), wgt_helpers=len(wgt),
                materials=len(mats), material_names=sorted(mats)[:12],
                verts=total, max_shell_share=round(max_share, 3),
                named_parts=sum(1 for r in rows if r["named"]),
                verdict=v, objects=rows)


def main(argv=None):
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    if bpy is None:
        print("SPLIT need_blender")
        return 2
    d = audit()
    print(f"SPLIT parts={d['parts']} wgt={d['wgt_helpers']} materials={d['materials']} "
          f"max_share={d['max_shell_share']} named={d['named_parts']} → {d['verdict']}")
    if not ("quiet" in o):
        for r in d["objects"][:10]:
            print(f"  {r['name']:<24} v={r['verts']:>6} shells={r['shells']:>3} "
                  f"max={r['max_shell']:>5} ({r['share']:.0%}) mats={r['materials']} named={r['named']}")
    if o.get("out"):
        p = Path(o["out"])
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
