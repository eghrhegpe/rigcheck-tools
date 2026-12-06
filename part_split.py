# -*- coding: utf-8 -*-
"""part_split.py — 按连通壳把整模拆成部件件，保留权重/UV/材质/骨架父子

    blender -b asset.blend --python part_split.py -- --out x_split.blend [--json r.json]
                                                        [--body Body] [--dry-run] [--quiet]

为什么要有（docs/1003 §一 + docs/1018）：
  整模交付（`1 Body + 1 材质`）在拆分门禁上是 `SPLIT_FAIL`，更实际的问题是**长壳绑不了自己的骨**：
  丛雨私服实测两块长发壳（2,262 / 1,872 顶点，z 跨 0.30–0.98）权重质量最大的是
  `DEF-thigh.L/R` —— 头发跟着腿走，抬腿头发被拖、转头头发不动。heat 的空间最近判据给的
  就是这个结果，改几个点救不回来（`docs/200` 结论：98.9% 已是「主导骨==最近骨」）。
  出路只有一条：**先把它拆成独立件，再给这件一条自己的骨链**（`add_island_bones` 那套）。

做法：
  1. 连通壳 = `mesh_topo.component_labels`（仓里并查集唯一实现）；
  2. 每壳建独立对象：顶点逐点复制（顺序 = 原顺序）、面按原顶点序复制、
     UV 逐 loop 复制、材质槽与 `material_index` 照搬、顶点组权重按顶点搬；
  3. 父子与 modifier 照原件：`parent=骨架`、复制 `ARMATURE` modifier 并指回骨架；
  4. 命名 = 高度带/部位（由**主导骨**判，不用几何猜）+ 左右 + 序号：
     `head / hair_long_L / hair_cap / neck_body / cloth_top / skirt / arm_L / hand_R / leg_L / foot_R …`
  5. 原整模在拆完后删除（`--keep-orig` 可留一份 `body_orig`）。

判据边界：
  - **只对已绑件做**（保留 heat 权重）；未绑件请先绑后拆，或拆完再逐件绑；
  - 拆分**不动坐标**（`--json` 里报 `max_delta_mm`，应恒为 0）；
  - 自定义循环法线（split normals）与顶点色**不复制**——观感以重算法线为准，需精确还原时回原件导；
  - 拆件不解决 `split_gate` 的 G3（材质数）/ G4（眼部件）：材质分区与眼卡片是**交付形态决策**，
    不是拆件副作用（`docs/1003 §三` 的双刃剑账）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mesh_topo import component_labels  # noqa: E402  并查集唯一实现
from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

ensure_utf8_stdio()

PART_SPLIT_REV = 1

# 主导骨 → 部位。只认 Rigify/Tripo 两套常见命名，认不出归 other（宁可留 other，也不猜）。
_ZONE = (
    ("hair", "hair"),
    ("head", "head"),
    ("neck", "head"),
    ("shoulder", "cloth_top"),
    ("breast", "cloth_top"),
    ("chest", "cloth_top"),
    ("spine", "body"),
    ("pelvis", "hip"),
    ("hips", "hip"),
    ("upper_arm", "arm"),
    ("forearm", "arm"),
    ("hand", "hand"),
    ("palm", "hand"),
    ("thumb", "hand"),
    ("f_index", "hand"),
    ("f_middle", "hand"),
    ("f_ring", "hand"),
    ("f_pinky", "hand"),
    ("thigh", "leg"),
    ("shin", "leg"),
    ("foot", "foot"),
    ("toe", "foot"),
)


def zone_of(bone: str, z_lo: float, z_hi: float, height: float) -> str:
    """主导骨 + 高度带 → 部位名（纯函数，测试直接调）。

    单看主导骨会错判长壳：丛雨两块长发（2,262 / 1,872 顶点）权重质量最大的骨是
    `DEF-thigh.L/R`（heat 把垂到膝下的头发判给了腿），按骨名会叫成 `leg`。
    所以**高度跨度优先**：跨过 55% 身高的壳，物理上不可能是腿或手臂——
    - 顶到 85% 身高以上 ⇒ 长发（`hair_long`）；
    - 否则 ⇒ 长摆/长裙/长裤（`cloth_long`）。
    `spine.005/.006` 是 Rigify 的颈/头骨，单独认，别并进 `body`。
    头骨主导的小壳一律叫 `head`（头发与脸在 Tripo 线上常是同一壳，靠壳分不出「发卡」，
    不猜——序号已经把它们分开，语义留给人工改名）。
    """
    base = bone or ""
    for pre in ("DEF-", "ORG-", "MCH-"):
        if base.startswith(pre):
            base = base[len(pre):]
            break
    span = z_hi - z_lo
    if height > 0 and span > 0.55 * height:
        return "hair_long" if z_hi > 0.85 * height else "cloth_long"
    if base.startswith(("spine.005", "spine.006")):
        return "head"
    zone = "other"
    for key, z in _ZONE:
        if base.startswith(key):
            zone = z
            break
    if height > 0 and span > 0.35 * height and zone in ("leg", "hip", "body", "cloth_top"):
        return "cloth_long"
    return zone


def side_of(bone: str, x_mean: float) -> str:
    """左右：优先认骨名尾（.L/.R），没有才用重心 x 符号。"""
    if bone.endswith(".L") or ".L." in bone:
        return "L"
    if bone.endswith(".R") or ".R." in bone:
        return "R"
    return "L" if x_mean < 0 else "R"


def _dominant(ob):
    """每顶点主导顶点组下标（weight 最大者），与 bone_inside/weight_audit 同口径。"""
    import numpy as np
    me = ob.data
    dom = np.full(len(me.vertices), -1, dtype=np.int32)
    for v in me.vertices:
        best, bw = -1, 0.0
        for g in v.groups:
            if g.weight > bw:
                best, bw = g.group, g.weight
        dom[v.index] = best
    return dom


def rebind_part(ob, bone: str) -> int:
    """把一件的权重整体收到一根骨上（100% 刚性），返回清掉的组数。

    用途：拆出来的长发先「刚性跟头」——`heat` 给它的主导骨是 `DEF-thigh`，
    不先收回来，抬腿头发照旧被拖（丛雨实测 75.9mm）。要摆动就该另建骨链
    （`add_island_bones` 那套），这一步只解决「跟错骨」。
    """
    n = 0
    for vg in list(ob.vertex_groups):
        ob.vertex_groups.remove(vg)
        n += 1
    ob.vertex_groups.new(name=bone).add(list(range(len(ob.data.vertices))), 1.0, "REPLACE")
    return n


def split_body(body, arm, *, quiet=False):
    """把 body 按连通壳拆成若干对象，返回 [(obj, meta)]。原 body 由调用方删。"""
    import numpy as np

    me = body.data
    n = len(me.vertices)
    lab = component_labels(n, [(e.vertices[0], e.vertices[1]) for e in me.edges])
    _, inv = np.unique(lab, return_inverse=True)
    per = np.bincount(inv)
    co = np.array([v.co[:] for v in me.vertices], dtype=np.float64)
    dom = _dominant(body)
    gnames = [g.name for g in body.vertex_groups]
    height = float(co[:, 2].max() - co[:, 2].min())

    # 面按壳归组（一个面的顶点必在同一壳：壳是边连通块）
    faces_of = {}
    for p in me.polygons:
        faces_of.setdefault(int(inv[p.vertices[0]]), []).append(p)
    uv_layers = [l.name for l in me.uv_layers]

    made, used = [], {}
    order = np.argsort(-per)
    for rank, comp in enumerate(order):
        comp = int(comp)
        gidx = np.where(inv == comp)[0]
        polys = faces_of.get(comp, [])
        if not polys:
            continue
        loc = {int(g): i for i, g in enumerate(gidx)}
        c = co[gidx]
        d = dom[gidx]
        b = np.bincount(d[d >= 0], minlength=len(gnames)) if len(gnames) else None
        bone = gnames[int(b.argmax())] if (b is not None and b.sum()) else ""
        zl, zh = float(c[:, 2].min()), float(c[:, 2].max())
        zone = zone_of(bone, zl, zh, height)
        side = side_of(bone, float(c[:, 0].mean()))
        stem = f"{zone}_{side}" if zone in ("arm", "hand", "leg", "foot", "hair_long", "cloth_long") else zone
        used[stem] = used.get(stem, 0) + 1
        name = f"{stem}_{used[stem]:02d}"

        nm = bpy.data.meshes.new(name)
        nm.from_pydata([tuple(v) for v in c], [], [
            [loc[int(vi)] for vi in p.vertices] for p in polys])
        for m in me.materials:
            nm.materials.append(m)
        for i, p in enumerate(polys):
            nm.polygons[i].material_index = p.material_index
            nm.polygons[i].use_smooth = p.use_smooth
        for lname in uv_layers:
            src = me.uv_layers[lname].data
            dst = nm.uv_layers.new(name=lname).data
            li = 0
            for p in polys:
                for idx in p.loop_indices:
                    dst[li].uv = src[idx].uv
                    li += 1
        nm.update()

        ob = bpy.data.objects.new(name, nm)
        bpy.context.scene.collection.objects.link(ob)
        ob.matrix_world = body.matrix_world.copy()
        ob.parent = arm
        ob.parent_type = body.parent_type
        for mod in body.modifiers:
            if mod.type != "ARMATURE":
                continue
            m2 = ob.modifiers.new(mod.name, "ARMATURE")
            m2.object = arm
            m2.use_vertex_groups = mod.use_vertex_groups
            m2.use_bone_envelopes = mod.use_bone_envelopes
        # 权重：只建这件真的用到的组，名字与顺序照原件
        where = {}
        for gi, gname in enumerate(gnames):
            where[gi] = ob.vertex_groups.new(name=gname)
        for i, gv in enumerate(gidx):
            for g in me.vertices[int(gv)].groups:
                if g.weight:
                    where[g.group].add([i], g.weight, "REPLACE")
        ob["source_shell"] = comp
        ob["source_bone"] = bone
        ob["source_verts"] = [int(x) for x in gidx]   # 复验用：逐点对回原件
        made.append((ob, dict(name=name, zone=zone, side=side, bone=bone,
                              verts=int(len(gidx)), faces=len(polys),
                              z_lo=round(zl, 4), z_hi=round(zh, 4))))
        if not quiet:
            print(f"PART {name:22s} v={len(gidx):6d} f={len(polys):5d} "
                  f"z={zl:.3f}–{zh:.3f} 骨={bone or '-'}")
    return made, height


def verify(body, made):
    """拆分无损：顶点数守恒 + 每件逐点对回原坐标。返回 json 片段。"""
    me = body.data
    total = sum(m["verts"] for _, m in made)
    maxd = 0.0
    for ob, m in made:
        src = list(ob["source_verts"])
        for i, gi in enumerate(src):
            a = ob.data.vertices[i].co
            b = me.vertices[gi].co
            maxd = max(maxd, max(abs(a[k] - b[k]) for k in range(3)))
    return {"verts_src": len(me.vertices), "verts_parts": total,
            "verts_match": total == len(me.vertices),
            "max_delta_mm": round(maxd * 1000.0, 6)}


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    if not o.get("out"):
        print("用法：-- --out x_split.blend [--json r.json] [--body NAME] [--dry-run]", file=sys.stderr)
        return 2
    import numpy as np
    from riglib import mesh_children, pick_armature

    arm = pick_armature()
    meshes = mesh_children(arm)
    want = o.get("body")
    body = next((m for m in meshes if m.name == want), None) if want else None
    if body is None:
        body = max(meshes, key=lambda m: len(m.data.vertices))
    if len(body.data.vertices) < 100:
        print(f"BODY 太小或不对：{body.name} v={len(body.data.vertices)}", file=sys.stderr)
        return 2

    quiet = "quiet" in o
    made, height = split_body(body, arm, quiet=quiet)
    hair_bone = o.get("hair-bone")
    hair_fixed = []
    if hair_bone:
        if hair_bone not in arm.data.bones:
            print(f"找不到骨 {hair_bone}", file=sys.stderr)
            return 2
        for ob, m in made:
            if m["zone"] == "hair_long":
                cleared = rebind_part(ob, hair_bone)
                hair_fixed.append((m["name"], cleared))
                if not quiet:
                    print(f"REBIND {m['name']} → {hair_bone}（清 {cleared} 组）")
    chk = verify(body, made)
    doc = {"tool_rev": PART_SPLIT_REV, "arm": arm.name, "src": body.name,
           "height_m": round(height, 4), "parts": len(made),
           "by_zone": {}, "hair_bone": o.get("hair-bone"), "hair_fixed": hair_fixed,
           "verify": chk,
           "rows": [m for _, m in made]}
    for _, m in made:
        doc["by_zone"][m["zone"]] = doc["by_zone"].get(m["zone"], 0) + 1
    big = sorted(doc["rows"], key=lambda r: -r["verts"])[:5]
    doc["largest"] = [(r["name"], r["verts"]) for r in big]

    print(f"SPLIT parts={len(made)} zones={doc['by_zone']} "
          f"verts {chk['verts_src']}→{chk['verts_parts']} maxdelta={chk['max_delta_mm']}mm")
    if "dry-run" in o:
        return 0 if chk["verts_match"] else 1
    if not chk["verts_match"]:
        print("顶点不守恒，拒绝落盘", file=sys.stderr)
        return 1
    if "keep-orig" in o:
        body.name = "body_orig"
        body.hide_set(True)
    else:
        bpy.data.objects.remove(body, do_unlink=True)
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(o["out"]).resolve()))
    print(f"→ {o['out']}")
    if o.get("json"):
        print(f"json → {write_json(o['json'], doc, indent=1)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
