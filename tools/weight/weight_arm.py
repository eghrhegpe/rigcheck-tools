"""手臂距离场刷权重（§二十.163）。

为什么不用 heat：本件 67 个离散壳，`ARMATURE_AUTO` 直接 `Bone Heat Weighting: failed`，
bindlab 报 HEAT_EMPTY。离散布料件上 heat 不可用是常态，必须退到解析权重。

权重口径（可解释、可复算）：
  d_i  = 顶点到第 i 根骨线段的距离
  w_i  = 1 / (d_i + eps)^power，只保留同侧、top-k，再归一
  截断  d_min > radius ⇒ 不给权重（该顶点不在本链管辖内）
  `--shoulder-margin` 默认 0（不动躯干）。>0 会给躯干壳肩带权重，但必须同时有一根
  不动的锚骨（如 chest）与之混合；只有臂骨时归一化会把软掩码抬成 1.0，产生硬边界撕裂。

用法:
  blender -b --factory-startup <rig.blend> -P weight_arm.py -- \
      [--radius 0.10] [--power 4] [--top 2] [--shoulder-margin 0.0] [--render dir] [--save out.blend]
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, os, json
import numpy as np
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
radius = float(A[A.index("--radius") + 1]) if "--radius" in A else 0.10
power = float(A[A.index("--power") + 1]) if "--power" in A else 4.0
topk = int(A[A.index("--top") + 1]) if "--top" in A else 2
# 默认 0：肩带必须与一根"不动的锚骨"混合才成立，否则归一化会把软掩码抬成 1.0（实测 32× 拉伸）
margin = float(A[A.index("--shoulder-margin") + 1]) if "--shoulder-margin" in A else 0.0
anchor = A[A.index("--anchor") + 1] if "--anchor" in A else None
# 横向羽化带 d0:d1（单位 H）。中袖与躯干焊成一片时，壳法/岛法都拿不到它，
# 只能在躯干壳上按横向位置做渐变：d<=d0 完全不动，d>=d1 完全跟臂。
lb = A[A.index("--lateral-band") + 1] if "--lateral-band" in A else None
# 肘部跨骨混合半宽（单位 H）。中袖绑 upper_arm、袖管绑 forearm，不混合就必裂（实测张口 28mm）
ebl = float(A[A.index("--elbow-blend") + 1]) if "--elbow-blend" in A else 0.0
lb = tuple(float(x) for x in lb.split(":")) if lb else None

# 中袖刚体化：渐变只在内侧 d0..pr 内完成，pr 之外一律 1.0（钟形不参与剪切）
pr = float(A[A.index("--puff-rigid") + 1]) if "--puff-rigid" in A else 0.0

# 锁骨接管肩带：中袖内侧渐变与躯干肩带都改由 DEF-clavicle.<side> 承接，而不是 chest/upper_arm。
# 这样锁骨转动会把整条肩带一起带走，腋下缝不靠臂骨拉扯维持。
cb = "--clavicle-band" in A
# 肩带白名单：只允许这些 part 吃肩带权重。按距离选必抓头发（实测 19/20 两缕长发被卷进来），
# 且左右头发不是镜像件，会直接造成肩带左右不对称。
bp = A[A.index("--band-parts") + 1] if "--band-parts" in A else None
bp = set(int(x) for x in bp.split(",")) if bp else None
# 肩带增益：原 0.85 是把布料肩"半开"，实测 part_4 上均值只到 0.13/顶点，等于没跟。
# 直接给 1.0 并把窗口衰减改线性，让肩带真正吃到力；污染用 lat 分箱复测。
bg = float(A[A.index("--band-gain") + 1]) if "--band-gain" in A else 0.85
scope_mode = A[A.index("--scope") + 1] if "--scope" in A else "auto"  # auto|shell|island
rdir = A[A.index("--render") + 1] if "--render" in A else None
save = A[A.index("--save") + 1] if "--save" in A else None

from bind import bind_lab as bindlab  # noqa
from core.topo import components  # noqa
from core.eval import rest_world_array  # noqa: E402  （唯一实现：core/eval.py）

mesh = [x for x in bpy.data.objects if x.type == "MESH"][0]
rig = [x for x in bpy.data.objects if x.type == "ARMATURE"][0]
me = mesh.data
Mw = mesh.matrix_world
P = rest_world_array(mesh)
n = len(P)

spans = P.max(0) - P.min(0)
up = int(np.argmax(spans))
rest = [i for i in range(3) if i != up]
lat = rest[int(np.argmax([spans[i] for i in rest]))]
H = float(spans[up])
lo = float(P[:, up].min())
clat = (float(P[:, lat].max()) + float(P[:, lat].min())) / 2
side_of = np.where(P[:, lat] - clat > 1e-6, 1, -1)

# 锚骨：羽化的另一半。没有它，归一化会把肩带权重抬成 1.0（§二十.164）
if anchor and anchor not in rig.data.bones:
    dep_a = [i for i in range(3) if i not in (up, lat)][0]
    cmid = float(np.mean(P[:, dep_a]))
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode="EDIT")
    eb = rig.data.edit_bones.new(anchor)
    h = Vector((0, 0, 0)); h[lat] = clat; h[dep_a] = cmid; h[up] = lo + 0.46 * H
    t = Vector((0, 0, 0)); t[lat] = clat; t[dep_a] = cmid; t[up] = lo + 0.64 * H
    eb.head = h; eb.tail = t; eb.use_deform = True
    bpy.ops.object.mode_set(mode="OBJECT")
    print("WARM anchor_created %s v=0.46-0.64" % anchor)

# 骨线段（世界坐标）
segs = {}
for b in rig.data.bones:
    if not b.use_deform:
        continue
    h = rig.matrix_world @ b.head_local
    t = rig.matrix_world @ b.tail_local
    segs[b.name] = (np.array(h[:]), np.array(t[:]))


def dist_seg(pts, h, t):
    ht = t - h
    L2 = float(ht @ ht)
    if L2 < 1e-12:
        return np.linalg.norm(pts - h, axis=1)
    u = np.clip(((pts - h) @ ht) / L2, 0.0, 1.0)[:, None]
    return np.linalg.norm(pts - (h + u * ht), axis=1)


names = sorted(segs)
D = np.stack([dist_seg(P, *segs[k]) for k in names], 1)   # (n, nb)

# 只允许同侧骨参与
allow = np.ones_like(D, dtype=bool)
for j, k in enumerate(names):
    if k.endswith(".L"):
        allow[:, j] = side_of > 0
    elif k.endswith(".R"):
        allow[:, j] = side_of < 0
Dm = np.where(allow, D, np.inf)
if anchor and anchor in names:
    Dm[:, names.index(anchor)] = np.inf

# 只在臂壳内刷：100mm 半径会把胸锁骨、发丝一并吃进来（已实测溢色）
E = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges], dtype=np.int64)
Q = np.round(P / 1e-5).astype(np.int64)
_uq, _ix, invp = np.unique(Q, axis=0, return_index=True, return_inverse=True)
invp = invp.reshape(-1)
n_u = int(invp.max() + 1)
lab_u, sz = components(n_u, invp[E])
lab = lab_u[invp]
arm_shell = {}
for sg, sfx in ((1, "L"), (-1, "R")):
    best, bestd = None, 0.0
    for c, sc_ in enumerate(sz):
        m = lab == c
        if m.sum() < 100 or np.mean(side_of[m]) * sg < 0.6:
            continue
        if float(np.percentile(d_lat_ := np.abs(P[m, lat] - clat) / H, 99)) > bestd:
            best, bestd = c, float(np.percentile(d_lat_, 99))
    if best is not None:
        arm_shell[sfx] = best
in_scope = np.zeros(n, dtype=bool)
for sfx, c in arm_shell.items():
    in_scope |= (lab == c)
print("WARM arm_shell " + json.dumps({k: int((lab == c).sum()) for k, c in arm_shell.items()}))

# 臂壳卫星件：中袖、袖口环等是**独立壳**，不与臂壳相连，只取"最外侧那个壳"会把它们整块漏掉
# 实测莲臂区 6358 顶点里 4460 个零权重（中袖 3111 + 数圈环壳）
sat = 0
v_norm = (P[:, up] - lo) / H
for sfx, c in arm_shell.items():
    sg = 1 if sfx == "L" else -1
    m_arm = lab == c
    vcen = float(np.mean(v_norm[m_arm]))
    for c2, _s in enumerate(sz):
        if c2 == c:
            continue
        m2 = lab == c2
        if m2.sum() < 20 or np.mean(side_of[m2]) * sg < 0.6:
            continue
        if np.abs(P[m2, lat] - clat).min() / H < 0.13:      # 贴到躯干中线的一律不要
            continue
        if abs(float(np.mean(v_norm[m2])) - vcen) > 0.05:      # 必须是同一高度带
            continue
        in_scope |= m2
        sat += 1
print("WARM arm_satellites n=%d verts=%d" % (sat, int(in_scope.sum())))

scope_used = "shell"
if scope_mode == "part":
    # 按部件取作用域：部件缝本来就是布料接缝，边界落在缝上，不用靠带宽试凑（§二十.168）
    att = me.attributes.get("part")
    if att is None:
        print("WARM scope_part SKIP no_part_attr (需 rig_from_shell 重建)")
    else:
        pid = np.zeros(n, dtype=np.int64)
        att.data.foreach_get("value", pid)
        parts = {}
        for c in np.unique(pid):
            m = pid == c
            if m.sum() < 20:
                continue
            dd = np.abs(P[m, lat] - clat) / H
            vv = (P[m, up] - lo) / H
            parts[int(c)] = dict(n=int(m.sum()), dmin=float(dd.min()), dmax=float(dd.max()),
                                 vmin=float(vv.min()), vmax=float(vv.max()),
                                 side="L" if (P[m, lat] - clat).mean() > 0 else "R", m=m)
        v_all = (P[:, up] - lo) / H
        in_scope = np.zeros(n, dtype=bool)
        ramp = np.zeros(n, dtype=np.int64)   # 1 = 该顶点属于"伸进胸口"的部件，走横向渐变
        for c, st in parts.items():
            if st["vmax"] < 0.62 or st["vmin"] > 0.88:
                continue
            if st["dmax"] > 0.30 and st["vmax"] - st["vmin"] < 0.09:
                in_scope |= st["m"]                    # 袖管
            elif st["dmax"] > 0.15 and st["n"] <= 400 and st["vmax"] - st["vmin"] < 0.07:
                in_scope |= st["m"]                    # 袖口环
            elif st["dmax"] >= 0.16 and 0.03 <= st["dmin"] < 0.10 and st["n"] > 400:
                # 下界 0.03：躯干件 dmin=0，也满足"伸进胸口"，不加下界会把整件躯干拉进渐变
                in_scope |= st["m"]; ramp[st["m"]] = 1  # 中袖（含胸侧根部）
        scope_used = "part"
        print("WARM scope_part parts=%d in_scope=%d ramp=%d"
              % (len(parts), int(in_scope.sum()), int((ramp > 0).sum())))
if scope_mode == "island" or (scope_mode == "auto" and not arm_shell):
    # 袖与躯干焊成同一壳（WELD_ARM）时壳法拿不到臂壳，必须用 UV 岛把袖切出来（§二十.155）
    from core.uv_island import islands as uv_islands, auto_select
    if me.uv_layers:
        info, _fr = uv_islands(me, Mw)
        sleeve, hand, warn = auto_select(info)
        picked = list(sleeve) + list(hand)
        # 袖口环：夹在袖末与手套起点之间的薄环，两个选择器都不会认领，姿态一摆就留在原位（实测茉子 136 顶点）
        for side in ("L", "R"):
            sl = [r for r in sleeve if r["side"] == side]
            hd = [r for r in hand if r["side"] == side]
            if not sl or not hd:
                continue
            d_lo = max(r["dmax"] for r in sl) - 0.02
            d_hi = max(r["dmax"] for r in hd) + 0.005
            v_lo = min(r["vmin"] for r in sl) - 0.03
            v_hi = max(r["vmax"] for r in sl) + 0.03
            have = {r["id"] for r in picked}
            for r in info:
                if r["side"] != side or r["id"] in have:
                    continue
                if r["dmin"] >= d_lo and r["dmax"] <= d_hi and r["vthick"] < 0.08 \
                        and r["vmin"] >= v_lo and r["vmax"] <= v_hi and r["n"] <= 400:
                    picked.append(r)
                    print("WARM cuff_island %s n=%d d=[%.3f,%.3f]" % (r["id"], r["n"], r["dmin"], r["dmax"]))
        isl = np.zeros(n, dtype=bool)
        for r in picked:
            isl[np.array(sorted(r["verts"]), dtype=np.int64)] = True
        in_scope = isl
        scope_used = "island"
        print("WARM scope_island sleeve=%d hand=%d verts=%d warn=%s"
              % (len(sleeve), len(hand), int(isl.sum()), ",".join(warn) if warn else "-"))
    else:
        print("WARM scope_island SKIP no_uv")

d0 = Dm.min(1)
j0 = Dm.argmin(1)
in_scope &= (d0 <= radius * 1.6)

W = np.zeros_like(Dm)
W[in_scope] = 1.0 / np.power(np.where(np.isfinite(Dm[in_scope]), Dm[in_scope], 1e6) + 1e-4, power)
# top-k 裁剪
if topk < len(names):
    idx = np.argpartition(-W, topk, axis=1)[:, topk:]
    np.put_along_axis(W, idx, 0.0, axis=1)
s = W.sum(1, keepdims=True)
s[s == 0] = 1.0
W = W / s

# 部件渐变：中袖从胸侧根部到袖口，w 从 0 到 1，余量给锚骨
if scope_used == "part" and ramp.any() and anchor and anchor in names:
    v_norm3 = (P[:, up] - lo) / H
    dlat3 = np.abs(P[:, lat] - clat) / H
    for side, sfx in ((1, ".L"), (-1, ".R")):
        k = "DEF-upper_arm" + sfx
        if k not in segs:
            continue
        m = (ramp > 0) & (side_of == side)
        if m.sum() < 20:
            continue
        d_lo_, d_hi_ = float(dlat3[m].min()), float(dlat3[m].max())
        # 渐变的终点必须落在肘窗起点之前：否则肘窗把 1.0 直接盖上去，
        # 边界上胸口那份权重被瞬间抹掉（5.5mm 边跳 0.46 → 5.64×）
        if ebl > 0 and k in segs:
            e_d_ = abs(float(segs[k][1][lat]) - clat) / H
            d_hi_ = min(d_hi_, e_d_ - ebl)
        if pr > 0:
            d_hi_ = min(d_hi_, pr)
        t = np.clip((dlat3[m] - d_lo_) / max(1e-6, d_hi_ - d_lo_), 0, 1) ** (1.0 if pr > 0 else 1.2)
        j = names.index(k)
        a_k = ("DEF-clavicle" + sfx) if (cb and ("DEF-clavicle" + sfx) in names) else anchor
        W[m, :] = 0.0
        W[m, j] = t
        W[m, names.index(a_k)] = 1.0 - t
        print("WARM part_ramp %s n=%d d=%.3f-%.3f" % (sfx, int(m.sum()), d_lo_, d_hi_))

# 横向羽化带：中袖/袖根焊在躯干壳上，按 d 做连续渐变（必须配锚骨）
if lb:
    v_norm2 = (P[:, up] - lo) / H
    d0b, d1b = lb
    for side, sfx in ((1, ".L"), (-1, ".R")):
        k = "DEF-upper_arm" + sfx
        if k not in segs:
            continue
        m_arm = in_scope & (side_of == side)
        if not m_arm.any():
            continue
        vcen = float(np.mean(v_norm2[m_arm]))
        dax = dist_seg(P, *segs[k])
        dlat_v = np.abs(P[:, lat] - clat) / H
        in_v = np.abs(v_norm2 - vcen) < 0.06
        # d1 必须落在"该侧壳真正的外缘"上：内膜壳可能比给定带宽更外，
        # 权重在 0.17 就到 1.0 会把 0.17–0.202 那圈无权重顶点撕开（实测 44.7×）
        # 取该侧同高度带几何的**真实外缘**（不限骨距，否则会把中袖外段漏在带外）
        m_on = ((side_of == side) & in_v & (~in_scope))
        outer = float(np.percentile(dlat_v[m_on], 99.9)) if m_on.any() else d1b
        d1_eff = max(d1b, outer)
        d0_eff = d0b
        sel = ((side_of == side) & (~in_scope) & (dax < radius * 1.3)
               & in_v & (dlat_v >= d0_eff) & (dlat_v <= d1_eff))
        if not sel.any():
            continue
        t = np.clip((dlat_v[sel] - d0_eff) / max(1e-6, (d1_eff - d0_eff)), 0, 1) ** 1.5
        t = t * np.clip(1.0 - (np.abs(v_norm2[sel] - vcen) / 0.06) ** 2, 0, 1)
        j = names.index(k)
        W[sel, :] = 0.0
        W[sel, j] = t
        if anchor and anchor in names:
            W[sel, names.index(anchor)] = 1.0 - t
        else:
            s3 = W.sum(1, keepdims=True); s3[s3 == 0] = 1
            W = W / s3
        print("WARM lateral_band %s n=%d d=%.3f-%.3f" % (sfx, int(sel.sum()), d0_eff, d1_eff))

# 肩带：上臂几何在躯干壳里，臂壳从肘开始，不给这一段就永远是瘦骨
n_margin = 0
if margin > 0:
    vcoord = (P[:, up] - lo) / H
    for side, sfx in ((1, ".L"), (-1, ".R")):
        k = "DEF-upper_arm" + sfx
        k_b = ("DEF-clavicle" + sfx) if (cb and ("DEF-clavicle" + sfx) in segs) else k
        if k not in segs:
            continue
        h = segs[k][0]
        vsh = (h[up] - lo) / H
        dax = dist_seg(P, *segs[k])
        dlat = np.abs(P[:, lat] - clat) / H
        sel = ((side_of == side) & (~in_scope) & (dax < margin)
               & (np.abs(vcoord - vsh) < 0.07) & (dlat > 0.040) & (dlat < 0.21))
        if bp is not None:
            sel = sel & np.isin(pid, list(bp))
        if sel.any():
            j = names.index(k_b)
            # 三个窗口都用连续衰减，硬切会在窗口边界撕出 50× 拉伸（姿态测试实测）
            m_v = np.clip(1.0 - (np.abs(vcoord[sel] - vsh) / 0.07) ** 2, 0, 1)
            m_d = np.clip(np.minimum((dlat[sel] - 0.040) / 0.02, (0.21 - dlat[sel]) / 0.02), 0, 1)
            w = np.clip(1.0 - dax[sel] / margin, 0.0, 1.0) * bg * m_v * m_d
            W[sel, :] = 0.0
            W[sel, j] = w
            if anchor and anchor in names:
                # 余量给不动的锚骨，权重和仍为 1，但位移按 w 连续趋零 —— 这才是羽化
                W[sel, names.index(anchor)] = 1.0 - w
            else:
                s2 = W.sum(1, keepdims=True); s2[s2 == 0] = 1
                W = W / s2
            n_margin += int(sel.sum())
        print("WARM shoulder_band %s n=%d" % (sfx, int(sel.sum())))

# 肘部跨骨混合：以肘关节 d 为中心、半宽 eb 的窗口内，upper_arm→forearm 线性过渡
if ebl > 0:
    v_norm4 = (P[:, up] - lo) / H
    dlat4 = np.abs(P[:, lat] - clat) / H
    for side, sfx in ((1, ".L"), (-1, ".R")):
        ku, kf = "DEF-upper_arm" + sfx, "DEF-forearm" + sfx
        if ku not in segs or kf not in segs:
            continue
        elbow_pt = segs[ku][1]
        e_d = abs(float(elbow_pt[lat]) - clat) / H
        m_arm = in_scope & (side_of == side)
        if not m_arm.any():
            continue
        vcen = float(np.mean(v_norm4[m_arm]))
        sel = m_arm & (np.abs(dlat4 - e_d) <= ebl) & (np.abs(v_norm4 - vcen) < 0.06)
        if not sel.any():
            continue
        t = np.clip((dlat4[sel] - (e_d - ebl)) / max(1e-6, 2 * ebl), 0, 1)
        t = t * t * (3 - 2 * t)                 # smoothstep，避免窗口边界折角
        # 只重新分配"臂侧那份"权重；胸口那份保持原值。
        # 直接清零会把渐变覆盖成 1.0，在 5.5mm 的边上跳 0.46（实测 5.64×）
        ca = names.index(anchor) if (anchor and anchor in names) else None
        chest_w = W[sel, ca].copy() if ca is not None else np.zeros(int(sel.sum()))
        s_arm = np.clip(1.0 - chest_w, 0, 1)
        W[sel, :] = 0.0
        if ca is not None:
            W[sel, ca] = chest_w
        W[sel, names.index(ku)] = (1.0 - t) * s_arm
        W[sel, names.index(kf)] = t * s_arm
        print("WARM elbow_blend %s n=%d e_d=%.3f half=%.3f" % (sfx, int(sel.sum()), e_d, ebl))

# 写进顶点组
for g in list(mesh.vertex_groups):
    mesh.vertex_groups.remove(g)
vg = {k: mesh.vertex_groups.new(name=k) for k in names}
for j, k in enumerate(names):
    col = W[:, j]
    nz = np.nonzero(col > 1e-5)[0]
    for i in nz:
        vg[k].add([int(i)], float(col[i]), "REPLACE")

if not any(m.type == "ARMATURE" for m in mesh.modifiers):
    md = mesh.modifiers.new("Armature", "ARMATURE")
    md.object = rig
mesh.parent = rig

rep = dict(method="distance_field", params=dict(radius=radius, power=power, top=topk,
                                                shoulder_margin=margin, anchor=anchor, puff_rigid=pr,
                                                lateral_band=lb, elbow_blend=ebl,
                                                scope=scope_used, H=round(H, 4)),
           verts=n, in_scope=int(in_scope.sum()),
           unweighted=int((W.sum(1) < 1e-6).sum()),
           added_by_margin=n_margin,
           per_bone={k: dict(n=int((W[:, j] > 1e-5).sum()),
                             wsum=round(float(W[:, j].sum()), 1),
                             wmax=round(float(W[:, j].max()), 3))
                     for j, k in enumerate(names)})
print("WARM " + json.dumps(rep, ensure_ascii=False))

cov = bindlab.bone_coverage(mesh, rig, minor_bones=("toe",))
g = bindlab.gate(cov)
print("WARM COV " + json.dumps({k: cov[k] for k in ("bones", "unweighted_pct", "n_empty",
                                                   "empty_bones", "thin_bones", "weak_bones")},
                              ensure_ascii=False))
print("WARM GATE " + json.dumps(g, ensure_ascii=False))

if save:
    bpy.ops.wm.save_as_mainfile(filepath=save)
if rdir:
    os.makedirs(rdir, exist_ok=True)
    if not me.color_attributes:
        me.color_attributes.new(name="Col", type="FLOAT_COLOR", domain="POINT")
    col = me.color_attributes["Col"]
    pal = {"upper_arm.L": (0.15, 0.75, 0.30), "forearm.L": (0.95, 0.85, 0.15),
           "hand.L": (0.85, 0.30, 0.85),
           "upper_arm.R": (0.20, 0.55, 0.95), "forearm.R": (0.95, 0.55, 0.15),
           "hand.R": (0.55, 0.25, 0.80)}
    for i in range(n):
        if W[i].sum() < 1e-6:
            col.data[i].color = (0.72, 0.72, 0.75, 1)
            continue
        j = int(np.argmax(W[i]))
        base = names[j].replace("DEF-", "")
        c = pal.get(base, (0.5, 0.5, 0.5))
        col.data[i].color = (c[0], c[1], c[2], 1)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "FLAT"
    sc.display.shading.color_type = "VERTEX"
    sc.render.resolution_x = 900; sc.render.resolution_y = 620
    cd = bpy.data.cameras.new("c"); cd.type = "ORTHO"; cd.ortho_scale = float(spans[lat]) * 1.25
    cam = bpy.data.objects.new("c", cd); sc.collection.objects.link(cam); sc.camera = cam
    dep = [i for i in range(3) if i not in (up, lat)][0]
    ax = Vector((0, 0, 0)); ax[dep] = 1.0
    c0 = Vector(((float(P[:, 0].max()) + float(P[:, 0].min())) / 2,
                 (float(P[:, 1].max()) + float(P[:, 1].min())) / 2,
                 (float(P[:, 2].max()) + float(P[:, 2].min())) / 2))
    cam.location = c0 + ax * float(spans[lat]) * 2
    cam.rotation_mode = "QUATERNION"
    cam.rotation_quaternion = ax.to_track_quat("Z", "Y")
    tag = os.path.splitext(os.path.basename(bpy.data.filepath))[0]
    sc.render.filepath = os.path.join(rdir, "weights_%s.png" % tag)
    bpy.ops.render.render(write_still=True)
    print("WARM render " + sc.render.filepath)
