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

import math
import sys
from pathlib import Path

try:                      # 纯函数要给 selftest 用
    import bpy           # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core.mesh_topo import component_labels  # noqa: E402  并查集唯一实现
from tools.rig.rig_profile import (GEOM_HEAD_GAP, GEOM_HEAD_GAP_BAND, GEOM_SPAN_LONG,
                         GEOM_SPAN_SECOND, GEOM_TOP_HIGH, HAIR_ROOT_ANCHOR,
                         HAIR_SEGMENTS)
from rigcheck_util import (side_or_x as _side_or_x, lr_sign_from_rig,
                           ensure_utf8_stdio, parse_kv_argv, write_json)
from tools.weight.weight_util import dominant as _wu_dominant  # noqa: E402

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


def geo_zone(z_lo_rel: float, z_hi_rel: float, cx_rel: float,
             wrist_rel: float = 0.45, r90_rel: float = 0.0) -> str:
    """无骨架件的部位判据：只看**归一化高度带 + 离中线距离**，不看骨名。

    三个入参都按身高归一（0 = 脚底，1 = 头顶）：
      - `z_lo_rel/z_hi_rel`：壳的 z 底/顶；
      - `cx_rel`：壳重心到中线 x=0 的距离（带符号不用，只取绝对值）。

    判序（先长壳再短壳，和 `zone_of` 同一条理）：
      1. 跨度 > `GEOM_SPAN_LONG`：顶到 `GEOM_TOP_HIGH` 以上 → `hair_long`，否则 `cloth_long`；
      2. 底边已在 0.84 以上 → `head`；
      3. 偏中线 > 0.24、跨度 < 0.2、且中高不高于腕高 +0.15 → `hand`（手在臂段下端，
         `wrist_rel` 由 `geo_rig.hand_level` 按「宽度带」量出来，默认 0.45）；
      3b. 偏中线 > 0.10 且中高 > 0.56 → `arm`；
      4. 中高 > 0.56 → `cloth_top`；> 0.40 → `cloth_long`；> 0.06 → `leg`；其余 `foot`。

    输出一定是 `weight_rebind.zone_bones` 认识的键（`head` / `cloth_top` / `cloth_long` /
    `arm` / `hand` / `leg` / `foot` / `hair_long`），**不会返回 `other`**——没有骨名可依时
    `other` 只会让整件拿不到权重白名单。纯函数，测试直接喂三个数。
    """
    span = z_hi_rel - z_lo_rel
    mid = 0.5 * (z_lo_rel + z_hi_rel)
    if span > GEOM_SPAN_LONG:
        return "hair_long" if z_hi_rel > GEOM_TOP_HIGH else "cloth_long"
    if z_lo_rel >= 0.84:
        return "head"
    cx = abs(cx_rel)
    if cx > 0.24 and span < 0.20 and mid <= wrist_rel + 0.15:
        return "hand"
    if cx > 0.10 and mid > 0.56:
        return "arm"
    if mid > 0.56:
        return "cloth_top"
    # 裙面 vs 腿：下身的壳按「离身体轴的最远半径」分家。裙是围一圈的筒（r90 能到
    # 0.15–0.3H），腿是贴着轴的两根柱（r90 多在 0.09 以内）。只看高度带会把裙摆
    # 判成 leg（card1 实测 40 个壳、10,830 顶点），抬腿时裙片跟着一条腿走。
    if mid > 0.40 or (r90_rel > 0.11 and 0.08 <= mid < 0.58):
        return "cloth_long"
    if mid > 0.06:
        return "leg"
    return "foot"


def is_whole_body_shell(z_lo_rel: float, z_hi_rel: float, vert_share: float) -> bool:
    """整模本体判据：一个壳既占到脚底又顶到头顶、且占全模顶点大头。

    为什么单列（2026-12-17 蕾娜混元整模实测）：全模是**一个连通壳**时，走 `geo_zone`
    的「跨度 > 45% 且顶 > 85% → hair_long」，整个人被判成一件长发；带骨架时 `zone_of`
    同样落 hair_long。壳拆分拆不开连通体，这里只负责认出「这不是部件，是整模」，
    由 main 拒跑（宁可拒跑，不产假拆件）。
    负控：丛雨长发 z 0.30–0.98（底 0.30 > 0.15）、芦花长发 z 0.30–0.81（顶 0.81 < 0.85），
    都不命中。"""
    return (z_lo_rel <= 0.15 and z_hi_rel >= 0.85
            and (z_hi_rel - z_lo_rel) >= 0.75 and vert_share >= 0.60)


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


def _head_gap_readout_mm(gap: float) -> float | None:
    """没找到头壳时保留未测，不输出 JSON 无法编码的 inf。"""
    return round(gap * 1000.0, 1) if math.isfinite(gap) else None


_LR_SIGN = -1   # 由 main() 按骨架覆盖（.L 在 +x 还是 −x）


def side_of(bone: str, x_mean: float) -> str:
    """左右：优先认名字（`.L`/`_L_`），没有才用重心 x 符号（唯一口径见 rigcheck_util）。"""
    return _side_or_x(bone, x_mean, l_sign=_LR_SIGN)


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



def weld_material_aware(ob, dist, quiet=False, thin_dot=-0.5):
    """只焊「材质集相同」且「法线不相反」的顶点。

    PMX/MMD 的材质边界就是作者的件边界（发/肌/脸/服/袖/裙…）。跨材质焊会把独立件
    熔成一个混合块：凌波焊 1e-4 后最大岛 6,254v = 发21%/肌18%/脸17%/服15%，
    而作者原始件是 肌1229×2（两条手臂）/ 裙1032 / 发1002,884 / 袖682。

    2026-12-10 补（三十四轮）：**薄壳保护**。金属环/袜子这类双面薄片正反面顶点的位置
    几乎重合（<1e-4），不判法线就会被焊成一层：法线信息合并后整片往外膨胀，实测
    Metal 静止偏离原件 p95 25.6mm / max 45.2mm，抬臂时变成 472 顶点的飞片（432mm）。
    判据：两顶点法线点积 < thin_dot（默认 -0.5，即夹角 >120°）→ 不焊，保留双层几何。
    """
    import bmesh
    from mathutils import kdtree as _kd
    from collections import defaultdict

    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.normal_update()
    tmp = [set() for _ in range(len(bm.verts))]
    for f in bm.faces:
        mi = f.material_index
        for v in f.verts:
            tmp[v.index].add(mi)
    groups = defaultdict(list)
    for v in bm.verts:
        groups[tuple(sorted(tmp[v.index]))].append(v)
    v0 = len(bm.verts)

    nverts = len(bm.verts)
    parent = list(range(nverts))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    cos = [v.co.copy() for v in bm.verts]
    nor = [v.normal.copy() for v in bm.verts]
    gkey = [None] * nverts
    for k, vs in groups.items():
        for v in vs:
            gkey[v.index] = k

    kd = _kd.KDTree(nverts)
    for i, c in enumerate(cos):
        kd.insert(c, i)
    kd.balance()

    pair_total = 0
    blocked = 0
    for i, c in enumerate(cos):
        for _co, j, d in kd.find_range(c, dist):
            if j <= i or d > dist:
                continue
            if gkey[i] != gkey[j]:
                continue
            pair_total += 1
            if nor[i].dot(nor[j]) < thin_dot:
                blocked += 1
                continue
            ri, rj = find(i), find(j)
            if ri != rj:
                parent[ri] = rj

    targetmap = {}
    for v in bm.verts:
        r = find(v.index)
        if r != v.index:
            targetmap[v] = bm.verts[r]
    if targetmap:
        bmesh.ops.weld_verts(bm, targetmap=targetmap)
    bm.to_mesh(me)
    bm.free()
    me.update()
    if not quiet:
        print(f"WELD-MAT thin-protect pairs={pair_total} blocked={blocked} "
              f"merges={len(targetmap)} {v0}→{len(me.vertices)}")
    return v0, len(me.vertices)


def drop_loose_verts(ob):
    """拆件前删孤立顶点（不连任何面）。

    第二样本（空「夏卉」）实测：`dissolve_degenerate` 收掉 274 个零面积面后留下 **4 个
    孤儿顶点**，这些点不属于任何壳，拆件自然带不走 → 顶点守恒检查差 4、整条链拒绝落盘。
    孤儿点本来就不该参与蒙皮，先删比放宽守恒判定正确。
    """
    import bmesh
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    loose = [v for v in bm.verts if not v.link_faces]
    n = len(loose)
    if n:
        bmesh.ops.delete(bm, geom=loose, context="VERTS")
        bm.to_mesh(me)
        me.update()
    bm.free()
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


class WholeBodyShell(Exception):
    """整模是单一连通壳：按壳拆分拆不开（判据见 is_whole_body_shell）。

    2026-12-17 蕾娜混元整模实测（29,813 顶点 / 59,854 三角 / 连通块 1）：第一遍分类就能
    认出整身壳，直接抛出中止——旧路径会把它当 hair_long 建出假拆件再覆盖落盘，白做一遍
    29,813 顶点的 pydata/UV/权重拷贝（实测 ~1.4 s）。由 main 捕获后拒跑 rc=2。"""

    def __init__(self, verts, zl, zh, total):
        self.verts, self.z_lo, self.z_hi, self.total = verts, zl, zh, total
        super().__init__(f"whole-body shell v={verts} z={zl:.4f}–{zh:.4f} "
                         f"share={verts / max(1, total):.0%}")


def split_body(body, arm, *, quiet=False, geometric=False):
    """把 body 按连通壳拆成若干对象，返回 [(obj, meta)]。原 body 由调用方删。

    `geometric=True`（或 `arm is None`）：按 `geo_zone` 只看高度带/中线判部位，
    不碰顶点组、不挂修改器——这是 ADR-009 的「无骨架干拉建模」主线入口。
    """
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
    geo = geometric or arm is None or not gnames
    z0 = float(co[:, 2].min())
    wrist_rel = 0.45
    if geo and height > 0:
        from tools.rig.rig_geo import hand_level
        mw = body.matrix_world
        wco = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
        wrist_rel = (hand_level(wco) - z0) / height

    # 面按壳归组（一个面的顶点必在同一壳：壳是边连通块）
    faces_of = {}
    for p in me.polygons:
        faces_of.setdefault(int(inv[p.vertices[0]]), []).append(p)
    uv_layers = [l.name for l in me.uv_layers]

    # 第一遍：逐壳读主导骨/高度带；头壳顶点先攒成点云，供长壳判「贴不贴脑袋」
    order = np.argsort(-per)
    shells, head_chunks, whole_comps = [], [], set()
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
        r90 = float(np.percentile(np.sqrt(c[:, 0] ** 2 + c[:, 1] ** 2), 90)) if geo else 0.0
        zl_rel, zh_rel = (zl - z0) / max(1e-9, height), (zh - z0) / max(1e-9, height)
        if is_whole_body_shell(zl_rel, zh_rel, len(gidx) / max(1, n)):
            whole_comps.add(comp)
            whole_info = (len(gidx), zl, zh)
        zone_g = geo_zone(zl_rel, zh_rel,
                          float(c[:, 0].mean()) / max(1e-9, height), wrist_rel,
                          r90 / max(1e-9, height)) if geo else None
        if not geo and zone_of(bone, zl, zh, height) == "head":
            head_chunks.append(c)
        shells.append((comp, gidx, polys, c, bone, zl, zh, zone_g))
    if whole_comps:
        # 在整身壳上再建假拆件没有意义，直接中止（省掉后面的 pydata/UV/权重拷贝）
        raise WholeBodyShell(*whole_info, total=n)
    head_cloud = np.vstack(head_chunks) if head_chunks else None

    if geo:
        # 垂饰归属：先用裙壳量 bbox，再把落在盒里的臂/手细长壳改判给裙（单层壳补救）
        cloth = [sh[3] for sh in shells if sh[7] == "cloth_long"]
        if cloth:
            lo = np.min(np.array([c.min(0) for c in cloth]), axis=0)
            hi = np.max(np.array([c.max(0) for c in cloth]), axis=0)
            box = tuple(float(v) for v in lo) + tuple(float(v) for v in hi)
            box = (box[0], box[3], box[1], box[4], box[2], box[5])
            fixed = 0
            for i, sh in enumerate(shells):
                zone = sh[7]
                if zone in ("arm", "hand"):
                    pts = sh[3]
                    cz = float(pts[:, 2].mean())
                    span = (sh[6] - sh[5]) / max(1e-9, height)
                    top = pts[pts[:, 2] >= pts[:, 2].max() - 0.05 * max(1e-9, sh[6] - sh[5])]
                    rz = float(top[:, 2].mean() - z0) / max(1e-9, height)
                    rx = float(top[:, 0].mean()) / max(1e-9, height)
                    nz = ornament_target(zone, (float(pts[:, 0].mean()),
                                                float(pts[:, 1].mean()), cz), span, box)
                    if waist_attachment(rz, rx, span):
                        nz = "cloth_long"
                    if nz != zone:
                        shells[i] = sh[:7] + (nz,)
                        fixed += 1
            if fixed and not quiet:
                print(f"ORNAMENT 臂/手 → 裙：{fixed} 壳（重心进裙 bbox 或悬挂根在腰线）")

    made, used = [], {}
    for comp, gidx, polys, c, bone, zl, zh, zone_g in shells:
        loc = {int(g): i for i, g in enumerate(gidx)}
        gap = head_gap_of(c, head_cloud)
        zone = zone_g or zone_of(bone, zl, zh, height, head_gap=gap)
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
        if arm is not None:
            ob.parent = arm
            ob.parent_type = body.parent_type
        for mod in body.modifiers:
            if mod.type != "ARMATURE" or arm is None:
                continue
            m2 = ob.modifiers.new(mod.name, "ARMATURE")
            m2.object = arm
            m2.use_vertex_groups = mod.use_vertex_groups
            m2.use_bone_envelopes = mod.use_bone_envelopes
        # 权重：只建这件真的用到的组，名字与顺序照原件（无骨架件没有组可搬）
        if gnames:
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
                              head_gap_mm=_head_gap_readout_mm(gap))))
        if not quiet:
            print(f"PART {name:22s} v={len(gidx):6d} f={len(polys):5d} "
                  f"z={zl:.3f}–{zh:.3f} 骨={bone or '-'}")
    return made, height


def merge_key(m) -> str:
    """合并键：同一 zone（带侧别）算一件。纯函数，测试直接调。

    `cloth_long` 不按侧别拆（2026-12-08）：裙子是一条筒，中线切成 L/R 后每件只认
    自己那侧大腿，抬一条腿中线就裂开。合成一件后中线顶点到两条大腿等距，距离权重
    自然给出 50/50 过渡。头发仍按侧（左右各一条链骨，不能并）。
    """
    zone = m["zone"]
    if zone in ("arm", "hand", "leg", "foot", "hair_long"):
        return f"{zone}_{m['side']}"
    return zone


def is_long_skirt(span_rel: float, bottom_rel: float, r90_rel: float,
                  cover_deg: float = 360.0) -> bool:
    """长裙判定（纯函数）：竖向够长 + 过膝 + 环身。

    上游口径（CLO EveryWear / SwayRig / 古风游戏布料）都把「裙」当成独立件单独给
    裙骨环：沿周长 4–8 根 rib × 2–3 节，腰口锁 Hips，下摆随动。要自动走到那条分支，
    先得把裙认出来——不能靠件名，靠几何：
      · 竖向跨度 ≥ 0.30 身高（上衣/短裙不满足）
      · 底边 ≤ 0.30 身高（过膝才算长裙；及膝以下才需要环骨）
      · 环身半径 r90 ≥ 0.10 身高 且角度覆盖 ≥ 240°（筒状，不是一片飘带/前襟）
    """
    return span_rel >= 0.30 and bottom_rel <= 0.30 and r90_rel >= 0.10 and cover_deg >= 240.0


def waist_attachment(root_z_rel: float, root_x_rel: float, span_rel: float,
                     band=(0.42, 0.62), max_x: float = 0.22) -> bool:
    """悬挂点在腰带的细长壳 → 归布件。

    比「重心落进裙包围盒」更贴语义：看**最高处（悬挂点）**挂在哪，而不是重心在哪。
    腰侧垂带/前襟绦子的最高点都在腰线带（0.42–0.62 身高）且离中线不远；
    真正的手在髋高但 |x|≈0.29（card1 实测）→ 被 max_x 挡掉；袖子根在肩 0.8 → 挡掉。
    只处理有竖向跨度的壳（垂饰才长），碎块不动。
    """
    return (band[0] <= root_z_rel <= band[1] and abs(root_x_rel) <= max_x
            and span_rel >= 0.10)


def ornament_target(zone: str, center, span_rel: float, box, margin_rel: float = 0.03) -> str:
    """细长垂饰的归属修正（纯函数）：臂/手件若重心落在裙件包围盒里，改判给裙。

    为什么（card1 H3.5 实测）：巫女服是**单层壳**，腰侧垂带/穗子悬在裙面外侧、
    位置更靠近手，按 r90/高度带会被判成 hand 或 arm；权重一旦跟着手走，抬臂 35°
    穗子就横着飞过裙面（染色图里那几条粉/白条）。它们物理上属于腰带/裙装，
    抬腿转身都该跟裙走。判据只用「重心落进裙 bbox + 有一定竖向跨度」，不做碰撞。
    """
    if zone not in ("arm", "hand"):
        return zone
    if span_rel < 0.10:          # 太短的不算垂饰（袖口碎块、袖箍）
        return zone
    if not box:
        return zone
    x0, x1, y0, y1, z0, z1 = box
    m = margin_rel
    cx, cy, cz = center
    if (x0 - m) <= cx <= (x1 + m) and (y0 - m) <= cy <= (y1 + m) and (z0 - m) <= cz <= (z1 + m):
        return "cloth_long"
    return zone




def merge_zones(made, quiet=False, cap_verts=0):
    """把同 zone 的壳 join 成一件：428 件 → ~9 件语义件。

    为什么（2026-12-06）：G1 只看「最大件 ≤40%」，拆到 428 件永远满足——
    过拆让闸门从「抓假绿」变成「无意义通过」。交付粒度应是语义件，不是每颗扣子。
    join 会按名合并顶点组、按槽合并材质、UV 层合并，权重/贴图不掉。

    `cap_verts`（>0 时生效）：某个 zone 合起来会超过这个顶点数（G2 的 45% 上限），
    就不整块合，而是按壳重心 z **从下往上贪心对半**拆成两件（`zone_01` / `zone_02`）。
    两个副本在切缝处的顶点坐标相同 → 距离权重相同 → 不会撕开；换来的是 G2 过关。
    """
    groups = {}
    for ob, m in made:
        groups.setdefault(merge_key(m), []).append((ob, m))
    out = []
    for key, items in sorted(groups.items()):
        total = sum(m["verts"] for _, m in items)
        chunks = [(key, items)]
        if cap_verts and total > cap_verts and len(items) > 1:
            chunks = []
            for i, sub in enumerate(_z_split(items)):
                chunks.append((f"{key}_{i + 1:02d}", sub))
            if not quiet:
                print(f"MERGE {key:14s} v={total} > cap {cap_verts} → 按 z 对半 {len(chunks)} 件")
        for name, sub in chunks:
            # 先把成员改成临时名再落最终名：原壳名就叫 `cloth_top_01`…，直接改成
            # `cloth_top_01` 会被 Blender 判重名 → 变 `cloth_top_01.001`（名字就不再是语义名）
            for i, (ob, _m) in enumerate(sub):
                ob.name = f"tmp{i:03d}_{ob.name}"[:63]
            base_ob, base_m = sub[0]
            if len(sub) > 1:
                bpy.ops.object.select_all(action="DESELECT")
                for ob, _ in sub:
                    ob.select_set(True)
                bpy.context.view_layer.objects.active = base_ob
                bpy.ops.object.join()
                base_ob = bpy.context.view_layer.objects.active
            base_ob.name = name
            base_ob.data.name = name
            out.append((base_ob, dict(name=name, zone=base_m["zone"], side=base_m["side"],
                                      verts=len(base_ob.data.vertices),
                                      faces=len(base_ob.data.polygons),
                                      shells=len(sub))))
            if not quiet:
                print(f"MERGE {name:14s} shells={len(sub):3d} v={len(base_ob.data.vertices)}")
    return out


def fold_small(made, *, min_verts=8, cap_verts=0, dist_rel=0.03, height=1.0, quiet=False):
    """把小件（< `min_verts` 顶点）并入空间上最近的「宿主件」（ADR-009 实验开关，默认关）。

    为什么不并进最大件：凌波 22,538 件里 93.8% 是 2-3 顶点件、占 69.79% 顶点，
    全并一处 G1 直接 0.746（红线 0.40）。也不按 zone 整体 merge：那会跨关节、
    并成 3 件后 G3 死骨（2026-12-10 实测）。折中是**逐件就近**，三条约束：

    1. 同 zone 才允许（不许把头发碎片并进躯干）；
    2. 宿主合并后顶点数 ≤ `cap_verts`（去掉 G1 贴线风险）；
    3. 质心距离 ≤ `dist_rel × height`（跨半身远的件不许并）。

    找不到合格宿主就**原样保留**，不硬塞——宁可留碎片，不能造跨关节件。
    返回 (新 made, 统计 dict)；顶点守恒由调用方 verify。
    """
    from mathutils import kdtree
    small = [(o, m) for o, m in made if m["verts"] < min_verts]
    hosts = [(o, m) for o, m in made if m["verts"] >= min_verts]
    stat = {"small": len(small), "folded": 0, "kept": 0, "hosts": len(hosts)}
    if not small or not hosts:
        stat["kept"] = len(small)
        return made, stat

    def centroid(o):
        vs = o.data.vertices
        n = len(vs)
        acc = [0.0, 0.0, 0.0]
        for v in vs:
            w = o.matrix_world @ v.co
            acc[0] += w.x; acc[1] += w.y; acc[2] += w.z
        return (acc[0] / n, acc[1] / n, acc[2] / n)

    kd = kdtree.KDTree(len(hosts))
    for i, (o, _m) in enumerate(hosts):
        kd.insert(centroid(o), i)
    kd.balance()
    cap = {i: (cap_verts - m["verts"]) if cap_verts else 10 ** 9
           for i, (_o, m) in enumerate(hosts)}
    bucket = {}
    limit = dist_rel * height
    for o, m in small:
        c = centroid(o)
        placed = False
        for co, idx, dist in kd.find_n(c, 8):
            if dist > limit:
                break
            if hosts[idx][1]["zone"] != m["zone"]:
                continue
            if cap[idx] < m["verts"]:
                continue
            bucket.setdefault(idx, []).append(o)
            cap[idx] -= m["verts"]
            placed = True
            break
        if not placed:
            stat["kept"] += 1
    stat["folded"] = len(small) - stat["kept"]

    out = []
    for i, (host, hm) in enumerate(hosts):
        sub = bucket.get(i, [])
        if sub:
            for k, ob in enumerate(sub):
                ob.name = f"tmp{k:03d}_{ob.name}"[:63]
            bpy.ops.object.select_all(action="DESELECT")
            for ob in sub:
                ob.select_set(True)
            host.select_set(True)
            bpy.context.view_layer.objects.active = host
            bpy.ops.object.join()
            host = bpy.context.view_layer.objects.active
            if not quiet:
                print(f"FOLD {hm['name']:14s} +{len(sub):4d} 小件 → v={len(host.data.vertices)}")
        out.append((host, dict(hm, verts=len(host.data.vertices),
                               faces=len(host.data.polygons),
                               shells=hm.get("shells", 1) + len(sub))))
    # 没并进去的小件原样保留
    kept = [(o, m) for o, m in made if m["verts"] < min_verts and
            not any(o in b for b in bucket.values())]
    out.extend(kept)
    if not quiet:
        print(f"FOLD 小件 {len(small)}：并入 {stat['folded']}，保留 {stat['kept']}")
    return out, stat


def split_tall(made, arm, ratio, height, *, min_verts=200, max_blocks=24, quiet=False, o_pen=None):
    """件内分块（区域生长）：只切「bbox 跨度 > ratio*身高」的长件（整身件），其余件不动。

    根因（docs/1071 廿三轮）：焊后凌波有 1 件 6,340 顶点 z=[0.002,1.560]=93%H，覆盖 23/27 骨，
    「一件一候选骨集」不成立 → G1 21.4%、腿顶点被上身骨抢。件内按骨段做连通区域生长，
    块界沿表面走（不切几何，避免 bisect 新边界 = 已知硬台阶）。
    参考 Kavan 2010 多源区域生长（0.13s/件）。
    """
    import numpy as np, heapq, bmesh
    mw = arm.matrix_world
    bones = [b for b in arm.data.bones if b.use_deform]
    names = [b.name for b in bones]
    seg = [(np.array((mw @ b.head_local)[:]), np.array((mw @ b.tail_local)[:])) for b in bones]

    def segd(P, a, b):
        ab = b - a; L = ab @ ab
        t = np.clip(((P - a) @ ab) / (L + 1e-12), 0, 1)
        return np.linalg.norm(P - (a + np.outer(t, ab)), axis=1)

    out, info = [], []
    for ob, m in made:
        me = ob.data
        n = len(me.vertices)
        if n == 0:
            out.append((ob, m)); continue
        P = np.array([(ob.matrix_world @ v.co)[:] for v in me.vertices])
        span = float(P[:, 2].max() - P[:, 2].min())
        if n < 2 * min_verts or span <= ratio * height:
            out.append((ob, m)); continue
        D = np.stack([segd(P, a, b) for a, b in seg], axis=1)
        near = np.argmin(D, axis=1)
        cnt = np.bincount(near, minlength=len(names))
        k = int(min(max_blocks, max(4, (cnt >= max(15, n * 0.01)).sum())))
        order = [i for i in np.argsort(-cnt) if cnt[i] >= max(15, n * 0.01)][:k]
        if len(order) < 2:
            out.append((ob, m)); continue
        adj = [[] for _ in range(n)]
        for e in me.edges:
            a, b = e.vertices
            adj[a].append(b); adj[b].append(a)
        label = np.full(n, -1, dtype=np.int32)
        h = []
        for bi, bone in enumerate(order):
            idx = np.where(near == bone)[0]
            if len(idx) == 0:
                continue
            idx = idx[np.argsort(D[idx, bone])]
            s = int(idx[0]); label[s] = bi
            heapq.heappush(h, (float(D[s, bone]), s, bi))
        # 代价 = 到该骨段距离 + PEN×（该顶点最近骨是否与本块一致）。
        # 只用距离定价会让块界落在骨集差异最大的关节处（实测肩部 1.2mm 紧贴对，抬臂 60° 撕 38mm）；
        # 加惩罚把界推去「两侧最近骨相同/相近」的位置（Kavan 2010 的 prediction error 的廉价近似）。
        PEN = float(o_pen) if o_pen else 0.03
        while h:
            cost, v, bi = heapq.heappop(h)
            if label[v] != -1 and label[v] != bi:
                continue
            for w in adj[v]:
                if label[w] != -1:
                    continue
                label[w] = bi
                pen = 0.0 if int(near[w]) == int(order[bi]) else PEN
                heapq.heappush(h, (float(D[w, order[bi]]) + pen, w, bi))
        for v in np.where(label == -1)[0]:
            label[v] = order.index(int(near[v])) if int(near[v]) in order else 0
        for _ in range(3):   # 小块并入邻块
            sz = np.bincount(label)
            small = [b for b in range(len(sz)) if 0 < sz[b] < min_verts]
            if not small:
                break
            for b in small:
                vs = np.where(label == b)[0]
                nb = {}
                for v in vs:
                    for w in adj[v]:
                        if label[w] != b:
                            nb[int(label[w])] = nb.get(int(label[w]), 0) + 1
                if nb:
                    label[vs] = max(nb, key=nb.get)
                else:
                    label[vs] = -1
        for v in np.where(label == -1)[0]:
            label[v] = 0
        keep = [b for b in range(int(label.max()) + 1) if (label == b).sum() >= min_verts]
        for b in keep:
            vs = np.where(label == b)[0]
            nm = ob.copy(); nm.data = ob.data.copy()
            nm.name = "body__b%02d" % len(out)   # 长件都是身体：不继承 hair_long 等误判前缀，否则 G6 类别判错
            # 面归属众数（块界顶点在两侧各留一份 → 不丢面、无洞）；顶点因此允许重复，
            # verify 按 source 去重守恒（2026-12-10：按顶点删会让 985 面消失成缝）
            faces_b = [f.index for f in me.polygons
                       if max(set(label[v] for v in f.vertices),
                               key=[label[v] for v in f.vertices].count) == b]
            src_of = ob.get("source_verts")
            bm = bmesh.new(); bm.from_mesh(nm.data)
            bm.verts.ensure_lookup_table(); bm.faces.ensure_lookup_table()
            orig_idx = {v: v.index for v in bm.verts}
            drop_f = [f for f in bm.faces if f.index not in set(faces_b)]
            bmesh.ops.delete(bm, geom=drop_f, context="FACES")
            new_src = [src_of[orig_idx[v]] for v in bm.verts if v.link_faces] if src_of else []
            bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context="VERTS")
            bm.to_mesh(nm.data); bm.free()
            if new_src:
                nm["source_verts"] = new_src
            nm.parent = arm
            nm.matrix_parent_inverse = ob.matrix_parent_inverse
            bpy.context.collection.objects.link(nm)
            out.append((nm, dict(name=nm.name, zone="body", side=m.get("side", "-"),
                                 verts=len(nm.data.vertices), faces=len(nm.data.polygons),
                                 shells=1)))
        info.append((m["name"], n, len(keep)))
        bpy.data.objects.remove(ob, do_unlink=True)
    if not quiet:
        for nm, nv, nb in info:
            print("SPLIT-tall %s v=%d → %d 块（件内区域生长）" % (nm, nv, nb))
    return out


def _z_split(items):
    """按壳重心 z 从低到高切两段（下半段先攒到总量一半）。确定性，不随排序抖动。"""
    def cz(it):
        vs = it[0].data.vertices
        return sum(v.co.z for v in vs) / max(1, len(vs))

    order = sorted(items, key=cz)
    half = 0.5 * sum(m["verts"] for _, m in order)
    lo, hi, acc = [], [], 0
    for it in order:
        if acc < half or not lo:
            lo.append(it)
            acc += it[1]["verts"]
        else:
            hi.append(it)
    return [g for g in (lo, hi) if g]


def verify(body, made):
    """拆分无损：顶点数守恒 + 每件逐点对回原坐标。返回 json 片段。

    2026-12-10 三十六轮补：原来只比 `source_verts` 的前 N 个点，件里**多出来的顶点**
    （重算法线/加修改器/二次拆分留下的）根本不在检查范围，`verts_match` 仍会是 True。
    现在逐件记 `extra`，任何一件多顶点即 `verts_match=False`。
    """
    me = body.data
    total = sum(m["verts"] for _, m in made)
    maxd = 0.0
    covered = set()
    extra = []
    for ob, m in made:
        src = list(ob["source_verts"])
        covered.update(src)
        n_ob = len(ob.data.vertices)
        if n_ob != len(src):
            extra.append((ob.name, n_ob, len(src)))
        for i, gi in enumerate(src):
            if i >= n_ob:
                break
            a = ob.data.vertices[i].co
            b = me.vertices[gi].co
            maxd = max(maxd, max(abs(a[k] - b[k]) for k in range(3)))
    all_src = set(range(len(me.vertices)))
    match = (covered == all_src) and not extra   # 去重守恒：允许块界顶点两侧各留一份
    return {"verts_src": len(me.vertices), "verts_parts": total,
            "dup_verts": total - len(covered),
            "verts_match": match,
            "part_vert_mismatch": extra[:8],
            "max_delta_mm": round(maxd * 1000.0, 6)}


def main(argv=None) -> int:
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    if not o.get("out"):
        print("用法：-- --out x_split.blend [--json r.json] [--body NAME] [--dry-run]\n"
              "      [--no-rig 无骨架件：按高度带/中线做几何 zone]", file=sys.stderr)
        return 2
    from riglib import mesh_children, pick_armature

    no_rig = "no-rig" in o
    arm = pick_armature()
    if arm is None and not no_rig:
        print("ARMATURE|MISSING|scene has no armature; 无骨架件请加 --no-rig（ADR-009 L0）",
              file=sys.stderr)
        return 2
    global _LR_SIGN
    if arm is not None:
        _LR_SIGN = lr_sign_from_rig(arm)
        print(f"SPLIT side-convention .L在{'+x' if _LR_SIGN > 0 else '-x'}")
    if arm is None:
        meshes = [ob for ob in bpy.context.scene.objects if ob.type == "MESH" and ob.data]
    else:
        meshes = mesh_children(arm)
    if not meshes:
        print("ARMATURE|MISSING|no mesh to split", file=sys.stderr)
        return 2
    if "fold-only" in o:
        # 输入已经是拆件产物：只做「小件就近折叠」，不重新拆 body（拆件阶段会丢原 meta）。
        made = []
        for m in meshes:
            vm = len(m.data.vertices)
            if vm < 1:
                continue
            made.append((m, dict(name=m.name, zone=m.name.split("_")[0], side="-",
                                 verts=vm, faces=len(m.data.polygons), shells=1)))
        zs = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
        height = (max(zs) - min(zs)) if zs else 1.0
        tot = sum(mm["verts"] for _, mm in made)
        mv = int(float(o.get("min-verts", 8) or 8))
        made, fstat = fold_small(made, min_verts=mv, cap_verts=int(0.35 * tot),
                                 height=height, quiet="quiet" in o)
        vsum = sum(mm["verts"] for _, mm in made)
        if vsum != tot:
            print(f"折小件后顶点不守恒 {vsum} != {tot}", file=sys.stderr)
            return 1
        print(f"FOLDONLY parts={len(made)} verts={tot} folded={fstat['folded']} kept={fstat['kept']}")
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(o["out"]).resolve()))
        return 0

    want = o.get("body")
    body = next((m for m in meshes if m.name == want), None) if want else None
    if body is None:
        body = max(meshes, key=lambda m: len(m.data.vertices))
    if len(body.data.vertices) < 100:
        print(f"BODY 太小或不对：{body.name} v={len(body.data.vertices)}", file=sys.stderr)
        return 2

    quiet = "quiet" in o
    # 焊接（默认关）：MMD/转换器来的网格常「每面一套顶点」，不焊就会把整模拆成每面一岛。
    # 凌波实测 90,886 顶点里 61,232 是重复的，未焊 → 22,552 岛/中位 3 顶点 → 拆出 22,538 件，
    # 25 格 G6 跑不完；焊 1e-4 后 29,654 顶点 / 237 岛，与芭芭拉同量级。
    weld = float(o.get("weld", 0) or 0)
    wmat = float(o.get("weld-mat", 0) or 0)
    if wmat > 0:
        v0, v1 = weld_material_aware(body, wmat, quiet=quiet)
        print(f"SPLIT weld-mat {wmat} verts {v0}→{v1}")
    elif weld > 0:
        v0 = len(body.data.vertices)
        bpy.ops.object.select_all(action="DESELECT")
        bpy.context.view_layer.objects.active = body
        body.select_set(True)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.remove_doubles(threshold=weld)
        bpy.ops.object.mode_set(mode="OBJECT")
        print(f"SPLIT weld {weld} verts {v0}→{len(body.data.vertices)}")
    # 入口清理：导入自带/三角化留下的零面积面，先消化再拆（docs/1121 L0）
    deg_before, deg_after = clean_degenerate(body, quiet=quiet)
    if deg_before:
        print(f"SPLIT clean degenerate {deg_before} → {deg_after}")
    loose = drop_loose_verts(body)
    if loose:
        print(f"SPLIT drop loose verts {loose}")
    try:
        made, height = split_body(body, arm, quiet=quiet, geometric=no_rig)
    except WholeBodyShell as e:
        # 整模是连通体：按壳拆只能拆出一件「整身」，再被长壳规则叫成 hair_long（蕾娜 2026-12-17）。
        # 不落盘：产出一件假拆件比拒跑更坏——下游会当它是 48 件那一步的结果继续赋权。
        print(f"WHOLE|REFUSE|整模是单一连通壳（v={e.verts} z={e.z_lo:.4f}–{e.z_hi:.4f}，"
              f"占 {e.verts / max(1, e.total):.0%} 顶点）：按壳拆分拆不开连通体，"
              f"需要先做几何分件/拓扑分割，或换原生分件输入；拒绝落盘",
              file=sys.stderr)
        return 2
    hair_bone = o.get("hair-bone")
    hair_fixed = []
    hair_chain = o.get("hair-chain")
    chained = []
    if hair_chain:
        if arm is None or hair_chain not in arm.data.bones:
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
        if arm is None or hair_bone not in arm.data.bones:
            print(f"找不到骨 {hair_bone}", file=sys.stderr)
            return 2
        for ob, m in made:
            if m["zone"] == "hair_long":
                cleared = rebind_part(ob, hair_bone)
                hair_fixed.append((m["name"], cleared))
                if not quiet:
                    print(f"REBIND {m['name']} → {hair_bone}（清 {cleared} 组）")
    tall = float(o.get("split-tall", 0) or 0)
    if tall > 0 and arm is not None:
        made = split_tall(made, arm, tall, height,
                          min_verts=int(float(o.get("tall-min-verts", 200) or 200)),
                          quiet=quiet, o_pen=o.get("tall-pen"))
    chk = verify(body, made)
    deg_parts = sum(1 for (ob, _m) in made for p in ob.data.polygons if p.area < 1e-10)
    if deg_parts:
        print(f"SPLIT 产物零面积面 {deg_parts} 个（入口已清 {deg_before}），需查哪一步新造")
    rows = [m for _, m in made]
    nparts = len(made)
    if "merge-zones" in o:
        try:
            from split.split_gate import MAX_VERT_SHARE
            cap = int(MAX_VERT_SHARE * len(body.data.vertices))
        except Exception:   # 闸门模块不在时退回 45%（同一口径，仅防漂）
            cap = int(0.45 * len(body.data.vertices))
        merged = merge_zones(made, quiet=quiet, cap_verts=cap)
        made = merged
        rows = [m for _, m in merged]
        nparts = len(merged)
        vsum = sum(r["verts"] for r in rows)
        if vsum != chk["verts_parts"]:
            print(f"合并后顶点不守恒 {vsum} != {chk['verts_parts']}", file=sys.stderr)
            return 1
    mv = int(float(o.get("min-verts", 0) or 0))
    if mv > 0:
        folded, fstat = fold_small(made, min_verts=mv,
                                   cap_verts=int(0.35 * len(body.data.vertices)),
                                   height=height, quiet=quiet)
        made = folded
        rows = [m for _, m in made]
        nparts = len(made)
        vsum = sum(r["verts"] for r in rows)
        if vsum != chk["verts_parts"]:
            print(f"折小件后顶点不守恒 {vsum} != {chk['verts_parts']}", file=sys.stderr)
            return 1
    doc = {"tool_rev": PART_SPLIT_REV, "arm": arm.name if arm else "-", "no_rig": no_rig,
           "src": body.name,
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
