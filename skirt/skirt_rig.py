"""skirt_rig.py — 给长裙加「裙骨环」并重写裙权重（ADR-009 L0，无碰撞/无解算）

为什么：现在裙件的顶点被分给 pelvis/thigh（距离^-4），抬腿 70° 时裙面左半被大腿
拖走、右半不动 → 就是用户看到的撕裂。上游做法是裙**独立成件 + 独立裙骨环**：
CLO 模板「rib×joint」、SwayRig「8 链 × 3 骨 + 腰口锁 Hips」、古风游戏「四片开叉各给骨」。

这里按 SwayRig 口径实现：8 条链 × 3 节，根骨挂 `DEF-pelvis`，腰口 12% 高度锁根骨，
其余顶点按**角度扇区**取最近 2 链、按**竖向参数**取相邻 2 节，最多 4 个影响。
裙仍然不碰腿（腿动裙 0mm）——极端抬腿时腿会从裙里穿出，这是静态长裙的已知边界，
要跟腿走只能靠 L2 的裙骨动画/物理，不进 L0。

用法：blender -b x_geo_parts.blend --python skirt_rig.py -- --out y.blend
      [--chains 8] [--segs 3] [--part cloth_long] [--lock 0.12]
"""
from __future__ import annotations

import math
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:                       # 纯函数要给 selftest 用
    import bpy              # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import numpy as np
try:
    from mathutils import Vector
except ModuleNotFoundError:  # pragma: no cover
    Vector = None
from rigcheck_util import parse_kv_argv
from core.scene_boot import pick_largest_armature  # noqa: E402

def sector_weights(angle_deg: float, chains: int = 8, k: int = 1) -> dict:
    """角度扇区权重。

    k=1（默认）：最近 2 条链线性插值 —— 原点行为。
    k>1：高斯核取最近 2k 条链（σ = k·step），把"横向耦合"搬进权重里。
         VRM/VRChat 的 spring 链互相独立、没有 BoneCloth 的 Near 连接，
         唯一的等价物就是让顶点同时吃相邻几条链（2026-12-11，ADR 二十.195）。
    """
    step = 360.0 / chains
    a = angle_deg % 360.0
    if k <= 1:
        kk = int(math.floor(a / step))
        t = (a - kk * step) / step
        return {kk % chains: 1.0 - t, (kk + 1) % chains: t}
    sigma = k * step
    w = {}
    for j in range(-k, k + 1):
        idx = int(round(a / step)) + j
        d = a - idx * step
        d = (d + 180.0) % 360.0 - 180.0
        w[idx % chains] = w.get(idx % chains, 0.0) + math.exp(-(d / sigma) ** 2)
    tot = sum(w.values())
    return {i: v / tot for i, v in w.items() if v / tot > 1e-3}


def vertical_weights(t: float, segs: int = 3) -> dict:
    """竖向参数 t∈[0,1]（0=腰，1=下摆）→ 相邻两节骨权重。"""
    t = min(1.0, max(0.0, t)) * segs
    if t >= segs - 1e-9:
        return {segs - 1: 1.0}
    k = min(segs - 1, int(math.floor(t)))
    u = min(1.0, t - k)
    if k == segs - 1:            # 已在最后一节：全部给它，别给 1-u 的残渣
        return {k: 1.0}
    w = {k: 1.0 - u}
    if u > 1e-9:
        w[k + 1] = u
    return {i: v for i, v in w.items() if v > 1e-9}


def top_lock(z_rel_from_top: float, lock: float = 0.12) -> float:
    """腰口锁定系数：距腰顶 lock 比例以内锁根骨，1=全锁。"""
    if z_rel_from_top <= 0:
        return 1.0
    if z_rel_from_top >= lock:
        return 0.0
    return 1.0 - z_rel_from_top / lock


def white_vertices(ob, thresh: float = 0.72, sat_max: float = 0.18):
    """按贴图采样找「白料」顶点（内衬/白腰带垂带），返回 bool 数组。

    为什么按颜色：这件只有一个材质，白内衬和白垂带与红裙同 mesh、同 UV 图集；
    几何上它们和裙面贴在一起，只有贴图能区分。白料不参与大腿跟随，否则抬腿时
    白条会从裙面里钻出来（实测 10%/18% 都出现）。
    """
    import numpy as np
    mesh = ob.data
    img = None
    for slot in ob.material_slots:
        m = slot.material
        if not (m and m.use_nodes):
            continue
        for n in m.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image:
                img = n.image
                break
        if img:
            break
    if img is None or not mesh.uv_layers:
        return np.zeros(len(mesh.vertices), dtype=bool)
    w, h = img.size
    if w < 1 or h < 1:
        # 无贴图/空图（白模、纯色材质）：判不出白色顶点，退化为「全部跟随」而不是崩。
        return np.zeros(len(mesh.vertices), dtype=bool)
    px = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
    uv = mesh.uv_layers.active.data
    white = np.zeros(len(mesh.vertices), dtype=np.float32)
    seen = np.zeros(len(mesh.vertices), dtype=bool)
    for poly in mesh.polygons:
        u, v = uv[poly.loop_start].uv
        x = min(w - 1, max(0, int((u % 1.0) * w)))
        y = min(h - 1, max(0, int((v % 1.0) * h)))
        r, g, b = px[y, x, :3]
        mx, mn = max(r, g, b), min(r, g, b)
        sat = 0.0 if mx <= 1e-5 else (mx - mn) / mx
        is_white = mx >= thresh and sat <= sat_max
        for vi in poly.vertices:
            if not seen[vi]:
                white[vi] = 1.0 if is_white else 0.0
                seen[vi] = True

    # 按「连通壳」整体判定：白壳整壳不跟随（避免红白边界撕裂——同一条边两端权重不同必撕）
    import bmesh
    bm = bmesh.new()
    bm.from_mesh(mesh)
    comp = [-1] * len(mesh.vertices)
    cid = 0
    for v in bm.verts:
        if comp[v.index] >= 0:
            continue
        stack = [v]
        comp[v.index] = cid
        while stack:
            x = stack.pop()
            for e in x.link_edges:
                o = e.other_vert(x)
                if comp[o.index] < 0:
                    comp[o.index] = cid
                    stack.append(o)
        cid += 1
    bm.free()
    comp = np.array(comp)
    mask = np.zeros(len(mesh.vertices), dtype=bool)
    for c in range(cid):
        idx = comp == c
        if idx.any() and white[idx].mean() >= 0.5:
            mask[idx] = True
    return mask


def smooth_thigh_spatial(ob, names, radius: float, iters: int = 2) -> None:
    """按**空间半径**平滑大腿权重（不是按拓扑）——红裙与白内衬是两层，拓扑不相连，
    按边平滑会让两层权重错开、抬腿时白层从红面里钻出来（实测白条）。
    """
    from mathutils import kdtree
    n = len(ob.data.vertices)
    co = [ob.matrix_world @ v.co for v in ob.data.vertices]
    kd = kdtree.KDTree(n)
    for i, c in enumerate(co):
        kd.insert(c, i)
    kd.balance()
    idx = {g.name: g.index for g in ob.vertex_groups}
    w = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in w.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    nb = [[i for (_, i, _) in kd.find_range(co[i], radius)] for i in range(n)]
    for _ in range(iters):
        for nm, arr in w.items():
            w[nm] = np.array([arr[nb[i]].mean() if nb[i] else arr[i] for i in range(n)])
    for nm, arr in w.items():
        g = ob.vertex_groups[nm]
        for i in range(n):
            if arr[i] > 1e-5:
                g.add([i], float(arr[i]), "REPLACE")
            else:
                g.remove([i])
    for v in ob.data.vertices:
        ts = sum(arr[v.index] for arr in w.values())
        other = 1.0 - min(1.0, ts)
        rest = [gr for gr in v.groups if ob.vertex_groups[gr.group].name not in w]
        so = sum(gr.weight for gr in rest)
        if so > 1e-6:
            k = other / so
            for gr in rest:
                ob.vertex_groups[gr.group].add([v.index], gr.weight * k, "REPLACE")


def smooth_thigh(ob, names, iters: int = 2) -> None:
    """把大腿跟随权重在网格上做 2 次邻域平滑——硬台阶会在摆姿势时把短边拉成尖刺。

    做法：读两组权重 → 按边邻域拉普拉斯平滑 → 其余组按 (1-新大腿和) 等比缩放，
    保证每个顶点权重和仍为 1。
    """
    n = len(ob.data.vertices)
    adj = [[] for _ in range(n)]
    for e in ob.data.edges:
        a, b = e.vertices
        adj[a].append(b)
        adj[b].append(a)
    idx = {g.name: g.index for g in ob.vertex_groups}
    w = {nm: np.zeros(n) for nm in names if nm in idx}
    for v in ob.data.vertices:
        for gr in v.groups:
            for nm, arr in w.items():
                if gr.group == idx[nm]:
                    arr[v.index] = gr.weight
    for _ in range(iters):
        for nm, arr in w.items():
            avg = np.array([arr[nb].mean() if nb else arr[i] for i, nb in enumerate(adj)])
            w[nm] = 0.5 * arr + 0.5 * avg
    for nm, arr in w.items():                     # 平滑后回写给组
        g = ob.vertex_groups[nm]
        for i in range(n):
            if arr[i] > 1e-5:
                g.add([i], float(arr[i]), "REPLACE")
            else:
                g.remove([i])
    for v in ob.data.vertices:                    # 其余组等比缩到 1-大腿和
        ts = sum(arr[v.index] for arr in w.values())
        other = 1.0 - min(1.0, ts)
        rest = [gr for gr in v.groups if ob.vertex_groups[gr.group].name not in w]
        so = sum(gr.weight for gr in rest)
        if so > 1e-6:
            k = other / so
            for gr in rest:
                ob.vertex_groups[gr.group].add([v.index], gr.weight * k, "REPLACE")


def main() -> int:
    o = parse_kv_argv()
    out = Path(o.get("out") or (bpy.data.filepath or "skirt.blend").replace(".blend", "_skirt.blend")).resolve()
    chains_n = int(o.get("chains", 8))
    segs_n = int(o.get("segs", 3))
    lock = float(o.get("lock", 0.12))
    follow = float(o.get("follow", 0.18))   # 18% 轻跟随：必须配空间平滑，否则两层错开
    # 方位化 follow（2026-12-11）：业界按方位给不同跟随量（正前大、正后小），
    # 单一全局值必然"前摆漏、后摆白跟"。不给 --follow-front 时保持旧的全局行为。
    follow_front = o.get("follow-front")
    follow_back = o.get("follow-back")
    if follow_front is not None or follow_back is not None:
        follow_front = float(follow_front if follow_front is not None else follow)
        follow_back = float(follow_back if follow_back is not None else follow)
    else:
        follow_front = follow_back = follow
    sector_k = int(o.get("sector-k", 1))
    part_name = o.get("part", "cloth_long")
    arm = pick_largest_armature()
    # 件名既有 `cloth_long.001`（点分）也有 `cloth_long_L_01`（本仓 part_split 的 zone_侧_序号），
    # 两种都要认，否则本仓 428 件产物的裙件一个都匹配不上（2026-12-10 实测芭芭拉 SKIP）。
    # 件规格：`tripo_part_7,tripo_part_4@0.535`（@ 后面是 z 上界，只改这一带）
    # 为什么要带：莲的外裙其实长在**上衣件**里（tripo_part_4，z 0.464–0.535 那圈），
    # 裙件 tripo_part_7 只是内衬荷叶边；整件清权重会把上衣毁掉（2026-12-11 实测）。
    specs = []
    for tok in str(part_name).split(","):
        tok = tok.strip()
        if not tok:
            continue
        if "@" in tok:
            nm, zs = tok.split("@", 1)
            specs.append((nm, float(zs)))
        else:
            specs.append((tok, None))
    parts, bands = [], []
    for nm, zc in specs:
        hit = [x for x in bpy.data.objects if x.type == "MESH"
               and (x.name.split(".")[0] == nm or x.name.startswith(nm + "_"))]
        for h in hit:
            parts.append(h)
            bands.append(zc)
    if not parts:
        # 缺件不是错误：没有裙件的资产（unicorn）不该整条链 FAIL。
        # 行为变更：FAIL → SKIP（权重原样透传），需在 ADR 记账。
        print(f"SKIRT SKIP 找不到件 {part_name}（本资产无裙件：不建裙骨，权重原样透传）")
        bpy.ops.wm.save_as_mainfile(filepath=str(out))
        return 0
    allv = np.concatenate([np.array([(x.matrix_world @ v.co)[:] for x in bpy.data.objects
                                     if x.type == "MESH" for v in x.data.vertices])])
    z0, z1 = allv[:, 2].min(), allv[:, 2].max()
    H = z1 - z0
    # 多件：半径/高度用所有裙件顶点合并算（两片裙共享同一套裙骨环）
    # band 件只取 z ≤ 上界那一带（外裙 = 上衣件下摆）
    SEL = []
    for ob, zc in zip(parts, bands):
        if zc is None:
            SEL.append(None)
            continue
        idx = [v.index for v in ob.data.vertices if (ob.matrix_world @ v.co).z <= zc]
        SEL.append(set(idx))
        print("SKIRT band %s z<=%.3f -> %d verts" % (ob.name, zc, len(idx)))
    V = np.concatenate([
        np.array([(x.matrix_world @ x.data.vertices[i].co)[:]
                  for i in (sorted(sel) if sel is not None else range(len(x.data.vertices)))])
        for x, sel in zip(parts, SEL)])
    z_hi, z_lo = V[:, 2].max(), V[:, 2].min()
    span = max(1e-6, z_hi - z_lo)
    # 骨名解析（2026-12-11）：本仓既跑 Rigify 口径（DEF-pelvis/DEF-thigh.L），也跑 Tripo 口径
    # （Hip/Pelvis + L_Thigh/R_Thigh）。写死名字会让 Tripo 资产直接 SKIRT FAIL。
    _pel = [b.name for b in arm.data.bones
            if b.name.startswith("DEF-pelvis") or b.name in ("Hip", "Pelvis", "DEF-hips")]
    PELVIS_NAME = _pel[0] if _pel else None

    def _thigh_name(side):
        for cand in (f"DEF-thigh.{side}", f"{side}_Thigh", f"Thigh.{side}", f"thigh.{side}"):
            if cand in arm.data.bones:
                return cand
        return f"DEF-thigh.{side}"
    THIGH = {"L": _thigh_name("L"), "R": _thigh_name("R")}
    thigh_names = set(THIGH.values())
    pelvis = arm.data.bones.get(PELVIS_NAME) if PELVIS_NAME else None
    if pelvis is None:
        print("SKIRT FAIL 骨架里没有 pelvis（试过 DEF-pelvis/Hip/Pelvis）")
        return 2

    # 每层（chains_n 个角度）每节（segs_n）三节点高度；半径取该高度上裙顶点 r 的 p90
    # --ring-part：环半径改由指定件算（内衬比外层往里 30-50mm；共用一个环时外层半径会让
    # collider 够不到内衬皮，ADR 二十.199）。只影响骨环落点，静止姿态不变。
    PCT = float(o.get("ring-pct") or 90)
    RP = (o.get("ring-part") or "").strip()
    Vring = V
    if RP:
        rp = bpy.data.objects.get(RP)
        if rp is None:
            print("SKIRT FAIL --ring-part %s 不在场景里" % RP)
            return 2
        Vring = np.array([(rp.matrix_world @ v.co)[:] for v in rp.data.vertices])
        print("SKIRT ring-part=%s verts=%d pct=%.0f" % (RP, len(Vring), PCT))
    nodes_z = [z_hi - span * (k / segs_n) for k in range(segs_n + 1)]
    radii = []
    for k, z in enumerate(nodes_z):
        band = Vring[np.abs(Vring[:, 2] - z) < span / (segs_n * 2) + 1e-6]
        r = np.sqrt(band[:, 0] ** 2 + band[:, 1] ** 2) if len(band) else np.array([0.15])
        radii.append(float(np.percentile(r, PCT)))

    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    if "SKIRT-ROOT" in eb:
        eb.remove(eb["SKIRT-ROOT"])
    root = eb.new("SKIRT-ROOT")
    root.head = (0.0, 0.0, z_hi)
    root.tail = (0.0, 0.0, z_hi + 0.05 * H)
    root.parent = eb[pelvis.name]
    root.use_deform = True     # 腰口锁的是它，必须算 deform，否则 G2 视作零权重
    for i in range(chains_n):
        a = 2 * math.pi * i / chains_n
        for s in range(segs_n):
            name = f"SKIRT-{i}-{s}"
            if name in eb:
                eb.remove(eb[name])
            b = eb.new(name)
            b.head = (radii[s] * math.cos(a), radii[s] * math.sin(a), nodes_z[s])
            b.tail = (radii[s + 1] * math.cos(a), radii[s + 1] * math.sin(a), nodes_z[s + 1])
            b.use_deform = True
            b.parent = eb["SKIRT-ROOT"] if s == 0 else eb[f"SKIRT-{i}-{s - 1}"]
            b.use_connect = s > 0
    bpy.ops.object.mode_set(mode="OBJECT")

    for ob, sel, zc in zip(parts, SEL, bands):
        if zc is None:
            ob.vertex_groups.clear()
        else:
            # band 件：只把这个带里的顶点从旧组里摘掉，带上方的上衣权重一根不动
            for vg in list(ob.vertex_groups):
                vg.remove(sorted(sel))
        groups = {f"SKIRT-{i}-{s}": ob.vertex_groups.new(name=f"SKIRT-{i}-{s}")
                  for i in range(chains_n) for s in range(segs_n)}
        WHITE = white_vertices(ob) if follow_front > 0.0 else None
        g_root = ob.vertex_groups.new(name="SKIRT-ROOT")
        g_thigh = {}
        for side, sg in (("L", 1.0), ("R", -1.0)):
            g_thigh[side] = ob.vertex_groups.new(name=THIGH[side])
        inv = ob.matrix_world.inverted()
        for v in ob.data.vertices:
            if sel is not None and v.index not in sel:
                continue
            w = ob.matrix_world @ v.co
            ang = math.degrees(math.atan2(w.y, w.x))
            t = (z_hi - w.z) / span
            lk = top_lock((z_hi - w.z) / span, lock)
            acc = {}
            for ci, cw in sector_weights(ang, chains_n, sector_k).items():
                for si, sw in vertical_weights(t, segs_n).items():
                    acc[f"SKIRT-{ci}-{si}"] = cw * sw * (1.0 - lk)
            if lk > 1e-6:
                acc["SKIRT-ROOT"] = lk
            # 轻跟随：裙前摆按侧向高斯 × 竖向门限取大腿旋转的一小部分（默认 18%）
            if follow_front > 0.0 and not WHITE[v.index]:
                gate = min(1.0, max(0.0, t / 0.60)) ** 1.5   # 从腰 0 连续长到下摆，避免硬台阶
                # 角色朝 −Y：正前 = −90°。前 1.0 → 后 0.0 的余弦插值
                _cth = math.cos(math.radians(ang) - math.radians(-90.0))
                famp = follow_back + (follow_front - follow_back) * (1.0 + _cth) * 0.5
                for side, sx in (("L", 0.031), ("R", -0.031)):
                    dl = (w.x - sx) / (0.16 * H)
                    fw = famp * gate * math.exp(-(dl * dl))
                    if fw > 1e-4:
                        acc[THIGH[side]] = acc.get(THIGH[side], 0.0) + fw
                fsum = sum(v for k, v in acc.items() if k in thigh_names)
                if fsum > 0:
                    scale = max(0.40, 1.0 - min(0.5, fsum))   # 裙骨最多让出 50%
                    for k in list(acc):
                        if k not in thigh_names:
                            acc[k] *= scale
            tot = sum(acc.values())
            if tot <= 0:
                continue
            kept = sorted(acc.items(), key=lambda kv: -kv[1])[:4]
            # 硬上限：大腿总权重 ≤ follow（跟随不能反客为主，否则等于回到「裙跟腿」）
            tsum = sum(wt for n, wt in kept if n in thigh_names)
            if tsum > follow_front and tsum > 0:
                cap = follow_front / tsum
                kept = [(n, wt * cap if n in thigh_names else wt) for n, wt in kept]
            norm = sum(wt for _, wt in kept)          # 截断后重新归一，别把 12% 权重丢掉
            for name, wt in kept:
                g = (g_root if name == "SKIRT-ROOT"
                     else g_thigh["L" if name == THIGH["L"] else "R"] if name in thigh_names
                     else groups[name])
                g.add([v.index], wt / norm, "REPLACE")

        smooth_n = int(o.get("smooth", 2))
        spatial = float(o.get("spatial", 0.035))   # 3.5% 身高半径跨层平滑（红裙/白内衬同值）
        if follow_front > 0.0 and smooth_n > 0:
            if spatial > 0:
                smooth_thigh_spatial(ob, (THIGH["L"], THIGH["R"]),
                                     spatial * H, iters=smooth_n)
            else:
                smooth_thigh(ob, (THIGH["L"], THIGH["R"]), iters=smooth_n)
    # ── 腰带以上"摘大腿"（2026-12-11）────────────────────────────────────
    # 实测：tripo_part_4 在 z 0.535–0.60 有 296 个顶点仍挂 R/L_ThighTwist01，
    # 抬腿时腹部/裙腰这段被腿拖着走（切带下沿 0.515 时读数 75.5mm → 0.535 时 26.1mm，
    # 差值几乎全来自这圈）。上装下摆不该跟大腿，按 z 把这部分权重收回 Waist/Spine01。
    detach = o.get("detach")
    if detach:
        d0, d1 = [float(x) for x in str(detach).split(",")]
        wname = next((n for n in ("Waist", "DEF-spine.002", "Spine01") if n in arm.data.bones), None)
        if wname:
            for ob, sel, zc in zip(parts, SEL, bands):
                if zc is None:
                    continue
                gi = {g.name: g for g in ob.vertex_groups}
                moved = 0
                for v in ob.data.vertices:
                    z = (ob.matrix_world @ v.co).z
                    if not (d0 <= z <= d1):
                        continue
                    # 不能只认 L_Thigh/R_Thigh：Tripo 的上装下摆挂的是**扭骨**
                    # （R_ThighTwist01 / L_ThighTwist01），漏掉就是 0 顶点（实测）
                    _fam = tuple(thigh_names) + tuple(
                        b.name for b in arm.data.bones
                        if re.search(r"ThighTwist\d*$", b.name))
                    th = [(g.group, g.weight) for g in v.groups
                          if ob.vertex_groups[g.group].name in _fam and g.weight > 1e-4]
                    if not th:
                        continue
                    tot = sum(w for _g, w in th)
                    for gidx, w in th:
                        ob.vertex_groups[gidx].remove([v.index])
                    gi[wname].add([v.index], tot, "ADD")
                    moved += 1
                print("SKIRT detach %s z=[%.3f,%.3f] 摘大腿 %d 顶点 -> %s"
                      % (ob.name, d0, d1, moved, wname))
    if o.get("strict-weight-budget"):
        from tools.weight.weight_bind_contract import constrain
        from core.rig_profile import WEIGHT_MAX_INFLUENCES
        deform = {b.name for b in arm.data.bones if b.use_deform}
        for ob, sel in zip(parts, SEL):
            groups = {g.index: g for g in ob.vertex_groups if g.name in deform}
            by_name = {g.name: g for g in groups.values()}
            for v in ob.data.vertices:
                if sel is not None and v.index not in sel:
                    continue
                groups_here = [groups[g.group] for g in v.groups if g.group in groups]
                weights = [(groups[g.group].name, g.weight) for g in v.groups
                           if g.group in groups and g.weight > 0]
                thigh_mass = sum(w for n, w in weights if n in thigh_names)
                if len(weights) <= WEIGHT_MAX_INFLUENCES and thigh_mass <= follow_front + 1e-6:
                    continue
                fixed = constrain([weights], deform, mass_cap=(thigh_names, follow_front))[0]
                if weights and not fixed:
                    print(f"SKIRT WEIGHT_BUDGET_INFEASIBLE {ob.name} v{v.index}", file=sys.stderr)
                    return 2
                for g in groups_here:
                    g.remove([v.index])
                for name, value in fixed:
                    by_name[name].add([v.index], value, "REPLACE")
    bpy.ops.wm.save_as_mainfile(filepath=str(out))
    print(f"SKIRT chains={chains_n} segs={segs_n} bones={chains_n * segs_n + 1} "
          f"parts={len(parts)} verts={sum(len(x.data.vertices) for x in parts)} "
          f"z=[{z_lo:.3f},{z_hi:.3f}] radii={[round(r, 3) for r in radii]} "
          f"follow={follow_front if follow_front == follow_back else '%.2f->%.2f' % (follow_front, follow_back)} k={sector_k}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
