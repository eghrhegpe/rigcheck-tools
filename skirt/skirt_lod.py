"""skirt_lod.py — 裙骨降级重建：把 8 列 × 3 层压成 8 列 × N 层，按几何重分配权重

    blender -b --factory-startup <in.blend> -P skirt_lod.py -- <out.blend> [LAYERS=2] [REPORT=<json>]

为什么不用「删骨 + 转移权重」
  25 根裙骨全部 follow=0、姿态一致，权重在它们之间怎么分都不可观测（ADR §二十.242 实测零差异）。
  但只要让各层有相对转角（spring 级联），3 层混合就是层间平滑的来源；硬删一层再按比例转移，
  删除处必然突变。所以这里**按顶点在裙面上的位置重算**：高度决定层、方位决定列，
  层间线性插值、列间线性插值——天然最多 2 层 × 2 列 = 4 个影响。

权重（保证 ≤4 影响）
  t = (z_top - z) / (z_top - z_bot)，0 = 裙腰，1 = 裙摆
  所有裙顶点 100% 归裙骨：2 层 × 2 列 = 4 个。**不给 hips**——
  裙腰该跟 SKIRT-ROOT（它是 DEF-hips 的子骨、几何正好覆盖裙腰上沿），
  把裙腰留给 hips 会让"裙腰不动、裙摆转"，SKIRT-ROOT X+45° 直接撕到 95mm（实测）。

骨位置
  每列方位角沿用旧骨（8 列 = 45° 间隔，+X 起）；半径 r(z) 由旧三节点线性插值；
  N 层沿 [z_top, z_bot] 等分。SKIRT-ROOT 保留（DEF-hips 子骨）。

历史读数
  LAYERS=2 → 17 根裙骨；LAYERS=3 → 25 根（等价原版，用来验证重建本身不改变形变）
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
from mathutils import Vector
import bpy
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
if not argv:
    sys.stderr.write("usage: skirt_lod.py -- <out.blend> [LAYERS=2] [REPORT=..]\n")
    raise SystemExit(2)
OUT = argv[0]
opts = {}
for a in argv[1:]:
    if "=" in a:
        k, v = a.split("=", 1)
        opts[k.upper()] = v
LAYERS = int(opts.get("LAYERS", "2"))
WAIST_T = float(opts.get("WAIST_T", "0.25"))
HIPS_TOP = float(opts.get("HIPS_TOP", "0.35"))
COL_MODE = opts.get("COL_MODE", "soft").lower()      # soft=列间线性；hard=最近列硬归属
LAYER_KERNEL = float(opts.get("LAYER_KERNEL", "1.0"))  # 1.0=两层三角核；1.5=三层宽核
REPORT = opts.get("REPORT", "")
if LAYERS < 2:
    sys.stderr.write("LAYERS must be >= 2\n")
    raise SystemExit(2)

obj = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
MW, AW = obj.matrix_world, arm.matrix_world
me = obj.data

# ── 旧骨几何 ────────────────────────────────────────
old = {}
for b in arm.data.bones:
    if b.name.startswith("SKIRT-"):
        old[b.name] = (AW @ b.head_local, AW @ b.tail_local)
skirt_names = sorted(n for n in old if n != "SKIRT-ROOT")
cols = {}
for n in skirt_names:
    p = n.split("-")
    i, j = int(p[1]), int(p[2])
    cols.setdefault(i, {})[j] = n
NCOL = len(cols)
z_top = max(old[n][0].z for n in skirt_names)
z_bot = min(old[n][1].z for n in skirt_names)

# 每列的方位角与 (z, r) 节点表
col_meta = {}
for i, levels in cols.items():
    js = sorted(levels)
    n0 = levels[js[0]]
    h = old[n0][0]
    ang = math.atan2(h.y, h.x)
    nodes = []
    for j in js:
        hh, tt = old[levels[j]]
        nodes.append((hh.z, math.hypot(hh.x, hh.y)))
    hh, tt = old[levels[js[-1]]]
    nodes.append((tt.z, math.hypot(tt.x, tt.y)))
    nodes.sort(key=lambda kv: -kv[0])   # 从高到低
    col_meta[i] = {"ang": ang, "nodes": nodes}


def radius_at(i, z):
    ns = col_meta[i]["nodes"]
    if z >= ns[0][0]:
        return ns[0][1]
    if z <= ns[-1][0]:
        return ns[-1][1]
    for (z1, r1), (z2, r2) in zip(ns, ns[1:]):
        if z2 <= z <= z1:
            f = (z1 - z) / max(1e-9, z1 - z2)
            return r1 + (r2 - r1) * f
    return ns[-1][1]


# ── 建新骨 ─────────────────────────────────────────
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="EDIT")
eb = arm.data.edit_bones
for n in skirt_names:
    if n in eb:
        eb.remove(eb[n])
root_eb = eb.get("SKIRT-ROOT")
zs = [z_top - (z_top - z_bot) * k / LAYERS for k in range(LAYERS + 1)]
new_names = []
for i in sorted(col_meta):
    ang = col_meta[i]["ang"]
    prev = root_eb
    for k in range(LAYERS):
        name = f"SKIRT-{i}-{k}"
        b = eb.new(name)
        z1, z2 = zs[k], zs[k + 1]
        r1, r2 = radius_at(i, z1), radius_at(i, z2)
        b.head = Vector((r1 * math.cos(ang), r1 * math.sin(ang), z1))
        b.tail = Vector((r2 * math.cos(ang), r2 * math.sin(ang), z2))
        b.parent = prev
        b.use_connect = False
        prev = b
        new_names.append(name)
bpy.ops.object.mode_set(mode="OBJECT")

# ── 重分配权重 ─────────────────────────────────────
gidx = {vg.name: vg.index for vg in obj.vertex_groups}
skirt_groups = {vg.index for vg in obj.vertex_groups if vg.name.startswith("SKIRT-")}  # 含 ROOT：裙顶点全归叶骨
for n in new_names:
    if n not in gidx:
        vg = obj.vertex_groups.new(name=n)
        gidx[n] = vg.index
# 注意：**先不删组**。remove(vg) 会让其余组 index 重排，用旧 index 集合去清权重会删错组
# （实测：711 顶点变无权重、4854 顶点权重和异常）。旧组留到最后统一清空再删。


def skirt_mix(z, a, total):
    t = (z_top - z) / max(1e-9, z_top - z_bot)
    t = min(1.0, max(0.0, t))
    an = ((a % (2 * math.pi)) / (2 * math.pi)) * NCOL
    if COL_MODE == "hard":
        # 列硬归属：每顶点只跟一列。列间不插值 → 每顶点最多 LAYERS 个裙骨。
        # 真实 spring 里相邻列相位接近（惯性），硬归属的列边界差可接受；
        # 但相邻列反向摆（wave_alt）会放大——这是刻意的极端测试。
        cols = [(int(round(an)) % NCOL, 1.0)]
    else:
        c0 = int(math.floor(an)) % NCOL
        c1 = (c0 + 1) % NCOL
        fc = an - math.floor(an)
        cols = [(c0, 1 - fc), (c1, fc)]
    if t < WAIST_T:
        lv = [(0, 1.0)]
    else:
        fl = t * (LAYERS - 1)
        lv = []
        for k in range(LAYERS):
            w = max(0.0, LAYER_KERNEL - abs(fl - k))
            if w > 1e-9:
                lv.append((k, w))
        ssum = sum(w for _, w in lv) or 1.0
        lv = [(k, w / ssum) for k, w in lv]
    out = {}
    for c, wc in cols:
        if wc <= 1e-9:
            continue
        for l, wl in lv:
            out[f"SKIRT-{c}-{l}"] = out.get(f"SKIRT-{c}-{l}", 0.0) + total * wc * wl
    return out


skirt_groups = {vg.index for vg in obj.vertex_groups if vg.name.startswith("SKIRT-")}  # 含 ROOT
n_touched = 0
n_over = 0
n_fringe = 0
for v in me.vertices:
    groups = [(g.group, g.weight) for g in v.groups if g.weight > 1e-6]
    sk_total = sum(w for gi, w in groups if gi in skirt_groups)
    if sk_total <= 1e-6:
        continue
    p = MW @ v.co
    if sk_total > 0.05:
        # 真裙顶点：清掉全部组后重写。**裙腰保留 hips 软过渡**——
        # 全清会让裙腰 100% 跟 SKIRT-ROOT，与躯干接缝硬断（实测 root60 撕 111mm；
        # v23 原本给裙顶点 hips 0.33 正是为了这个软过渡）。
        for gi, w in groups:
            obj.vertex_groups[gi].remove([v.index])
        t = min(1.0, max(0.0, (z_top - p.z) / max(1e-9, z_top - z_bot)))
        hips_w = HIPS_TOP * max(0.0, 1.0 - t / WAIST_T) if t < WAIST_T else 0.0
        mix = skirt_mix(p.z, math.atan2(p.y, p.x), 1.0 - hips_w)
        tot = sum(mix.values())
        if tot <= 1e-9:
            continue
        if hips_w > 1e-6 and "DEF-hips" in gidx:
            obj.vertex_groups[gidx["DEF-hips"]].add([v.index], hips_w, "REPLACE")
        for name, w in mix.items():
            obj.vertex_groups[gidx[name]].add([v.index], w / tot * (1.0 - hips_w), "REPLACE")
        n_touched += 1
        if len(mix) + (1 if hips_w > 1e-6 else 0) > 4:
            n_over += 1
    else:
        # 边缘串扰（腿/腰上的微量裙权重）：清裙组，非裙按原比例归一，保证 ≤4
        others = [(gi, w) for gi, w in groups if gi not in skirt_groups]
        for gi, w in groups:
            if gi in skirt_groups:
                obj.vertex_groups[gi].remove([v.index])
        tot = sum(w for _, w in others)
        if tot <= 1e-9:
            continue
        for gi, w in others:
            obj.vertex_groups[gi].add([v.index], w / tot, "REPLACE")
        n_fringe += 1

# 末尾：清空并删除多余层组（索引已不再被引用）
stale = [vg for vg in obj.vertex_groups
         if vg.name.startswith("SKIRT-") and vg.name not in new_names and vg.name != "SKIRT-ROOT"]
all_idx = list(range(len(me.vertices)))
for vg in stale:
    vg.remove(all_idx)
    obj.vertex_groups.remove(vg)

# 最终归一：REPLACE 多次写入会累积浮点误差（实测 662 顶点和 1.05–1.07）
for v in me.vertices:
    gs = [(g.group, g.weight) for g in v.groups if g.weight > 1e-6]
    if not gs:
        continue
    s = sum(w for _, w in gs)
    if abs(s - 1.0) > 1e-4:
        for gi, w in gs:
            obj.vertex_groups[gi].add([v.index], w / s, "REPLACE")

# 统计影响数
hist = [0] * 9
for v in me.vertices:
    k = sum(1 for g in v.groups if g.weight > 1e-6)
    hist[min(k, 8)] += 1

rep = {"layers": LAYERS, "cols": NCOL, "new_bones": len(new_names) + 1,
       "z_top": round(z_top, 4), "z_bot": round(z_bot, 4), "waist_t": WAIST_T,
       "touched": n_touched, "fringe": n_fringe, "over4_after": sum(hist[5:]), "over4_verts": n_over,
       "hist_after": hist}
print("SKIRT_LOD", json.dumps(rep, ensure_ascii=False))
if REPORT:
    os.makedirs(os.path.dirname(REPORT) or ".", exist_ok=True)
    write_json(REPORT, rep, indent=1)
bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(OUT))
print("SAVED", os.path.abspath(OUT))
