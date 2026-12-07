# -*- coding: utf-8 -*-
"""part_split.py — 按连通壳把整模拆成部件件，保留权重/UV/材质/骨架父子

    blender -b asset.blend --python part_split.py -- --out x_split.blend [--json r.json]
                                          [--body Body] [--hair-bone DEF-spine.006]
                                          [--hair-chain DEF-spine.006] [--segments 2]
                                          [--dry-run] [--quiet] [--merge-zones]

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

import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mesh_topo import component_labels  # noqa: E402  并查集唯一实现
from rig_profile import (GEOM_HEAD_GAP, GEOM_HEAD_GAP_BAND, GEOM_SPAN_LONG,
                         GEOM_SPAN_SECOND, GEOM_TOP_HIGH, HAIR_ROOT_ANCHOR,
                         HAIR_SEGMENTS)
from rigcheck_util import side_or_x as _side_or_x, ensure_utf8_stdio, parse_kv_argv, write_json
from weight_util import dominant as _wu_dominant  # noqa: E402

ensure_utf8_stdio()

PART_SPLIT_REV = 2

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


def zone_of(bone: str, z_lo: float, z_hi: float, height: float,
            head_gap: float | None = None) -> str:
    """主导骨 + 高度带 → 部位名（纯函数，测试直接调）。

    单看主导骨会错判长壳：丛雨两块长发（2,262 / 1,872 顶点）权重质量最大的骨是
    `DEF-thigh.L/R`（heat 把垂到膝下的头发判给了腿），按骨名会叫成 `leg`。
    所以**高度跨度优先**：跨过 45% 身高的壳，物理上不可能是腿或手臂。

    长壳再分「头发 / 衣服」两路，判据从「只看到不到顶」改成**两条任一**：
    - 发根顶到 85% 身高以上（丛雨 z_hi=0.967）；
    - 或 `head_gap`（长壳顶边到最近头壳的距离）< 3% 身高 —— **发根和头壳是连着的**。
    芦花实测（2026-12-06）：单块 4,625 顶点长发壳 z 0.299–0.808，顶部 3cm 到 head_01
    最近 0.001m，但 z_hi 只到 81%、跨度 50.8%，两条阈值全差一点点，被误判 `cloth_long`
    —— 于是既不给链骨、也不收权。阈值圈不住，就用「贴不贴着脑袋」这个几何事实。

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
    if height > 0 and span > GEOM_SPAN_LONG * height:
        near_head = head_gap is not None and head_gap < GEOM_HEAD_GAP * height
        return "hair_long" if (z_hi > GEOM_TOP_HIGH * height or near_head) else "cloth_long"
    if base.startswith(("spine.005", "spine.006")):
        return "head"
    zone = "other"
    for key, z in _ZONE:
        if base.startswith(key):
            zone = z
            break
    if height > 0 and span > GEOM_SPAN_SECOND * height and zone in ("leg", "hip", "body", "cloth_top"):
        return "cloth_long"
    return zone


def crosses_midline(co, height: float, eps_ratio: float = 0.01) -> bool:
    """壳是否横跨身体中线 x=0（允 1% 身高的抖动）。

    手和手臂在解剖上永远在一侧；跨度跨过中线的「手」只会是 A-pose 下手贴髋、被 heat 判给
    拇指的腰饰（芦花 `hand_L_02` 86 顶点、z 0.473–0.567、同时绑 `thumb.L` 与 `thumb.R`）。
    这类壳一旦当手处理，抬另一侧手臂就被拽出 2.32× 拉伸。
    """
    if len(co) == 0:
        return False
    eps = max(1e-6, eps_ratio * max(1e-6, height))
    return float(co[:, 0].min()) < -eps and float(co[:, 0].max()) > eps


def head_gap_of(co_a, co_head) -> float:
    """长壳顶边（顶 3% 高度）到最近头壳顶点的距离（米）。纯函数，喂 numpy 数组。"""
    import numpy as np

    if co_head is None or len(co_head) == 0 or len(co_a) == 0:
        return float("inf")
    zh = float(co_a[:, 2].max())
    m = co_a[:, 2] >= zh - GEOM_HEAD_GAP_BAND * max(1e-9, zh - float(co_a[:, 2].min()))
    top = co_a[m]
    d2 = ((top[:, None, :] - co_head[None, :, :]) ** 2).sum(-1)
    return float(np.sqrt(d2.min()))


def side_of(bone: str, x_mean: float) -> str:
    """左右：优先认名字（`.L`/`_L_`），没有才用重心 x 符号（唯一口径见 rigcheck_util）。"""
    return _side_or_x(bone, x_mean)


def _dominant(ob):
    """每顶点主导顶点组下标（唯一实现在 weight_util.dominant；并列取先出现的）。"""
    return _wu_dominant([g.name for g in ob.vertex_groups], ob.data.vertices)

def _sstep(a: float, b: float, x: float) -> float:
    t = 0.0 if b <= a else min(1.0, max(0.0, (x - a) / (b - a)))
    return t * t * (3.0 - 2.0 * t)


def hair_chain_weights(u: float, *, root_end: float = HAIR_ROOT_ANCHOR,
                       segments: int = HAIR_SEGMENTS) -> tuple:
    """沿发丝参数 u（0=发根，1=发梢）→ (w_root, w_chain...)，和恒为 1。

    `root_end` 以内留一段给挂点骨（发根要和头壳同速，否则转头撕开一条缝）；
    其余按段数等分，每段以「段中」为峰做**平滑帐篷核**再归一——骨节处
    50/50，不会出现「上半段刚体/下半段刚体」的折痕。
    （首版把 smoothstep 放在段内 frac 的中点，段边界两侧一边归上骨、一边归下骨，
      实测 u=0.56 跳成 (0,0,1)，正是要避免的阶跃。）
    纯函数：测试直接喂 u 检查守恒/端点/单调。
    """
    w_root = 1.0 - _sstep(0.0, root_end, u)
    if segments <= 0:
        return (1.0,)
    s = 0.0 if u <= root_end else (u - root_end) / max(1e-9, 1.0 - root_end) * segments
    s = min(float(segments), max(0.0, s))
    raw = [_sstep(0.0, 1.0, max(0.0, 1.0 - abs(s - (j + 0.5)))) for j in range(segments)]
    tot = sum(raw)
    if tot <= 1e-12:
        raw = [0.0] * segments
        raw[min(segments - 1, int(s))] = 1.0
        tot = 1.0
    return (w_root,) + tuple(w / tot * (1.0 - w_root) for w in raw)


def chain_hair_part(ob, arm, root_bone: str, *, segments: int = 2, quiet: bool = False):
    """给一件长发建自己的链骨（父挂 root_bone，默认头骨），按高度 smoothstep 配权。

    和 `long_shell_chain` 的差别（为什么没直接复用）：那个工具假定「单网格 + 直骨 +
    x=y=0 竖线」，只拿最大网格、按世界 z 切两段；拆件后每件是独立对象、且侧发不在
    中线。这里改成**沿本件重心走的多段折线**，挂点也按件传。
    返回 (bones, info)；件太小（<50 顶点）返回 ([], None)。
    """
    import numpy as np
    from mathutils import Vector

    me = ob.data
    if len(me.vertices) < 50:
        return [], None
    mw = ob.matrix_world
    co = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
    zl, zh = float(co[:, 2].min()), float(co[:, 2].max())
    span = max(zh - zl, 1e-6)
    u = (zh - co[:, 2]) / span

    # N+1 个切片重心 = 折线顶点（侧发/卷发不是竖线，所以不能用 x=y=0）
    pts, bands = [], []
    for j in range(segments + 1):
        lo, hi = j / (segments + 1), (j + 1) / (segments + 1)
        m = (u >= lo - 1e-9) & (u <= hi + 1e-9)
        if not m.any():
            m = np.zeros(len(u), dtype=bool)
            m[int(np.argmin(np.abs(u - (lo + hi) / 2.0)))] = True
        pts.append(co[m].mean(axis=0))
        bands.append(m)

    inv = arm.matrix_world.inverted()
    bpy.context.view_layer.objects.active = arm
    for o in bpy.context.selected_objects:
        o.select_set(False)
    arm.select_set(True)
    if arm.mode != "EDIT":
        bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    rootb = eb.get(root_bone)
    if rootb is None:
        bpy.ops.object.mode_set(mode="OBJECT")
        raise KeyError(root_bone)
    names, prev = [], rootb
    for j in range(segments):
        bn = f"DEF-{ob.name}_{j + 1:02d}"[:63]
        if bn in eb:
            bn = f"{bn[:56]}_{j + 1:02d}"
        b = eb.new(bn)
        b.head = inv @ Vector(pts[j].tolist())
        b.tail = inv @ Vector(pts[j + 1].tolist())
        b.parent = prev
        b.use_connect = j > 0
        b.use_deform = True
        prev = b
        names.append(bn)
    bpy.ops.object.mode_set(mode="OBJECT")

    for vg in list(ob.vertex_groups):
        ob.vertex_groups.remove(vg)
    groups = {n: ob.vertex_groups.new(name=n) for n in [root_bone] + names}
    for i in range(len(me.vertices)):
        ws = hair_chain_weights(float(u[i]), segments=segments)
        for bn, w in zip([root_bone] + names, ws):
            if w > 1e-4:
                groups[bn].add([i], w, "REPLACE")
    info = dict(part=ob.name, anchor=root_bone, bones=names, segments=segments,
                verts=int(len(me.vertices)), z=(round(zl, 4), round(zh, 4)))
    if not quiet:
        print(f"CHAIN {ob.name} → {root_bone} → {' → '.join(names)}（{len(me.vertices)} 顶点）")
    return names, info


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


def clean_degenerate(ob, dist=1e-6, thr=1e-10, quiet=True):
    """拆件入口清理：把导入自带/三角化留下的零面积面溶解掉。
    实测（丛雨 flow_t）：1e-6 即可清零且不掉面；1e-4 会掉 5 面，1e-3 掉 2,002 面。
    范围严格限定在 body 自己的 BMesh，且在 split_body 之前，不波及拆件产物。"""
    import bmesh
    me = ob.data
    before = sum(1 for p in me.polygons if p.area < thr)
    if not before:
        return 0, 0
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.dissolve_degenerate(bm, dist=dist, edges=bm.edges[:])
    # 第二道：共线薄片（零面积但边长 ~1mm）dissolve 管不到，用 collapse 把它的边并成一个点
    for _ in range(3):
        bad = [f for f in bm.faces if f.calc_area() < thr]
        if not bad:
            break
        edges = {e for f in bad for e in f.edges}
        bmesh.ops.collapse(bm, edges=list(edges), uvs=True)
    bm.to_mesh(me)
    bm.free()
    me.update()
    after = sum(1 for p in me.polygons if p.area < thr)
    if not quiet:
        print(f"CLEAN degenerate {before} → {after}（dist={dist:g}）")
    return before, after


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

    # 第一遍：逐壳读主导骨/高度带；头壳顶点先攒成点云，供长壳判「贴不贴脑袋」
    order = np.argsort(-per)
    shells, head_chunks = [], []
    for comp in order:
        comp = int(comp)
        gidx = np.where(inv == comp)[0]
        polys = faces_of.get(comp, [])
        if not polys:
            continue
        c = co[gidx]
        d = dom[gidx]
        b = np.bincount(d[d >= 0], minlength=len(gnames)) if len(gnames) else None
        bone = gnames[int(b.argmax())] if (b is not None and b.sum()) else ""
        zl, zh = float(c[:, 2].min()), float(c[:, 2].max())
        if zone_of(bone, zl, zh, height) == "head":
            head_chunks.append(c)
        shells.append((comp, gidx, polys, c, bone, zl, zh))
    head_cloud = np.vstack(head_chunks) if head_chunks else None

    made, used = [], {}
    for comp, gidx, polys, c, bone, zl, zh in shells:
        loc = {int(g): i for i, g in enumerate(gidx)}
        gap = head_gap_of(c, head_cloud)
        zone = zone_of(bone, zl, zh, height, head_gap=gap)
        if zone in ("arm", "hand") and crosses_midline(c, height):
            zone = "cloth_top"      # 跨中线的不可能是手/臂（A-pose 贴髋的腰饰），见表头注释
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
                              z_lo=round(zl, 4), z_hi=round(zh, 4),
                              head_gap_mm=round(gap * 1000.0, 1))))
        if not quiet:
            print(f"PART {name:22s} v={len(gidx):6d} f={len(polys):5d} "
                  f"z={zl:.3f}–{zh:.3f} 骨={bone or '-'}")
    return made, height


def merge_key(m) -> str:
    """合并键：同一 zone（带侧别）算一件。纯函数，测试直接调。"""
    zone = m["zone"]
    if zone in ("arm", "hand", "leg", "foot", "hair_long", "cloth_long"):
        return f"{zone}_{m['side']}"
    return zone


def merge_zones(made, quiet=False):
    """把同 zone 的壳 join 成一件：428 件 → ~9 件语义件。

    为什么（2026-12-06）：G1 只看「最大件 ≤40%」，拆到 428 件永远满足——
    过拆让闸门从「抓假绿」变成「无意义通过」。交付粒度应是语义件，不是每颗扣子。
    join 会按名合并顶点组、按槽合并材质、UV 层合并，权重/贴图不掉。
    """
    groups = {}
    for ob, m in made:
        groups.setdefault(merge_key(m), []).append((ob, m))
    out = []
    for key, items in sorted(groups.items()):
        base_ob, base_m = items[0]
        if len(items) > 1:
            bpy.ops.object.select_all(action="DESELECT")
            for ob, _ in items:
                ob.select_set(True)
            bpy.context.view_layer.objects.active = base_ob
            bpy.ops.object.join()
            base_ob = bpy.context.view_layer.objects.active
        base_ob.name = key
        base_ob.data.name = key
        out.append((base_ob, dict(name=key, zone=base_m["zone"], side=base_m["side"],
                                  verts=len(base_ob.data.vertices),
                                  faces=len(base_ob.data.polygons),
                                  shells=len(items))))
        if not quiet:
            print(f"MERGE {key:14s} shells={len(items):3d} v={len(base_ob.data.vertices)}")
    return out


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
    # 入口清理：导入自带/三角化留下的零面积面，先消化再拆（docs/1121 L0）
    deg_before, deg_after = clean_degenerate(body, quiet=quiet)
    if deg_before:
        print(f"SPLIT clean degenerate {deg_before} → {deg_after}")
    made, height = split_body(body, arm, quiet=quiet)
    hair_bone = o.get("hair-bone")
    hair_fixed = []
    hair_chain = o.get("hair-chain")
    chained = []
    if hair_chain:
        if hair_chain not in arm.data.bones:
            print(f"找不到挂点骨 {hair_chain}", file=sys.stderr)
            return 2
        segs = int(o.get("segments") or 2)
        for ob, m in made:
            if m["zone"] == "hair_long":
                _, info = chain_hair_part(ob, arm, hair_chain, segments=segs, quiet=quiet)
                if info:
                    chained.append(info)
                    m["chain"] = info["bones"]
    elif hair_bone:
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
    deg_parts = sum(1 for (ob, _m) in made for p in ob.data.polygons if p.area < 1e-10)
    if deg_parts:
        print(f"SPLIT 产物零面积面 {deg_parts} 个（入口已清 {deg_before}），需查哪一步新造")
    rows = [m for _, m in made]
    nparts = len(made)
    if "merge-zones" in o:
        merged = merge_zones(made, quiet=quiet)
        rows = [m for _, m in merged]
        nparts = len(merged)
        vsum = sum(r["verts"] for r in rows)
        if vsum != chk["verts_parts"]:
            print(f"合并后顶点不守恒 {vsum} != {chk['verts_parts']}", file=sys.stderr)
            return 1
    doc = {"tool_rev": PART_SPLIT_REV, "arm": arm.name, "src": body.name,
           "height_m": round(height, 4), "parts": nparts,
           "merged": "merge-zones" in o,
           "by_zone": {}, "hair_bone": o.get("hair-bone"), "hair_fixed": hair_fixed,
           "hair_chain": hair_chain, "chains": chained,
           "verify": chk,
           "rows": rows}
    for m in rows:
        doc["by_zone"][m["zone"]] = doc["by_zone"].get(m["zone"], 0) + 1
    big = sorted(doc["rows"], key=lambda r: -r["verts"])[:5]
    doc["largest"] = [(r["name"], r["verts"]) for r in big]

    print(f"SPLIT parts={nparts} zones={doc['by_zone']} "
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
