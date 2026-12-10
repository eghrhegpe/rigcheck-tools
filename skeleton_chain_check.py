# -*- coding: utf-8 -*-
"""skeleton_chain_check.py — 骨架摊派体检：带权重的骨必须挂在带权重的骨下。

    blender -b x.blend --python skeleton_chain_check.py -- [--out r.json] [--glb 1]

为什么要这条（ADR §二十.65）：引擎按 glb 骨架摊派动画时，只转 DEF 脊柱链；
若某根带权重骨的父级是 ORG/MCH 控制骨，这根骨就**不会**跟着脊柱走——
本件 `DEF-shoulder`/`DEF-upper_arm` 挂在 `ORG-shoulder` 下，结果躯干折下去、
手臂冻结在站姿，肩缝裂到 65–81mm。权重怎么调都补不上。

判据：
  1. 带权重骨（顶点组里有 >0 权重的骨）→ 其父级也必须带权重；
  2. 父级为空（根关节）或父级名在 `--allow-parent` 白名单（默认 `root`）→ 只记 info；
  3. `--glb 1` 时先导出重导入再查，量的是**引擎看到的层级**。

输出 `SKCHK OK|BAD`；BAD 时逐条打印 `SKCHK BAD child<-parent (verts n)`。
"""
import json
import sys
from pathlib import Path

try:
    import bpy
except ImportError:  # 纯函数测试（系统 python）
    bpy = None

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))


def parse_argv(argv=None):
    if argv is None:
        argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    o = {"out": "", "glb": False, "allow_parent": "root"}
    i = 0
    while i < len(argv):
        if argv[i] == "--out":
            o["out"] = argv[i + 1]; i += 2
        elif argv[i] == "--glb":
            o["glb"] = True; i += 1
        elif argv[i] == "--allow-parent":
            o["allow_parent"] = argv[i + 1]; i += 2
        else:
            i += 1
    return o


def audit(parent_of, weighted, counts=None, allow=("root",)):
    """parent_of: {bone: parent or None}；weighted: 带权重的骨名集合。

    返回 {"ok": bool, "bad": [[child, parent, verts], ...], "roots": [...],
          "weighted": n, "orphan_parent": [...]}
    """
    counts = counts or {}
    bad, roots = [], []
    for b in sorted(weighted):
        p = parent_of.get(b)
        if p is None or p in allow:
            roots.append([b, p])
        elif p not in weighted:
            bad.append([b, p, int(counts.get(b, 0))])
    return {"ok": not bad, "bad": bad, "roots": roots,
            "weighted": len(weighted)}


def pick_arm():
    arms = [a for a in bpy.data.objects if a.type == "ARMATURE"]
    best, score = None, -1
    for a in arms:
        n = sum(1 for m in bpy.data.objects
                if m.type == "MESH" and len(m.vertex_groups)
                and any(md.type == "ARMATURE" and md.object == a for md in m.modifiers))
        if n > score:
            best, score = a, n
    return best


def collect(arm):
    counts = {}
    for m in bpy.data.objects:
        if m.type != "MESH":
            continue
        gname = {g.index: g.name for g in m.vertex_groups}
        for v in m.data.vertices:
            for g in v.groups:
                if g.weight > 0:
                    n = gname.get(g.group)
                    counts[n] = counts.get(n, 0) + 1
    bones = {b.name for b in arm.data.bones}
    weighted = {n for n in counts if n in bones}
    parent_of = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}
    return parent_of, weighted, counts


def main(argv=None):
    o = parse_argv(argv)
    tag = Path(bpy.data.filepath).name if bpy.data.filepath else "(new)"
    if o["glb"]:
        bpy.ops.export_scene.gltf(filepath="/tmp/skchk.glb", export_format="GLB",
                                  export_skins=True, export_all_influences=False,
                                  export_materials="NONE", use_selection=False)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath="/tmp/skchk.glb")
    arm = pick_arm()
    parent_of, weighted, counts = collect(arm)
    r = audit(parent_of, weighted, counts, allow=(o["allow_parent"],))
    r["asset"] = tag
    r["scale"] = "glb" if o["glb"] else "blend"
    r["arm"] = arm.name if arm else ""
    print("SKCHK %-4s %-30s bones=%d 带权重=%d 断链=%d 根=%d"
          % ("OK" if r["ok"] else "BAD", r["asset"], len(parent_of),
             r["weighted"], len(r["bad"]), len(r["roots"])))
    for c, p, n in r["bad"]:
        print("SKCHK BAD %-22s <- %-20s verts=%d" % (c, p, n))
    if o["out"]:
        with open(o["out"], "w", encoding="utf-8") as f:
            json.dump(r, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
