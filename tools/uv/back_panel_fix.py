"""背板错主骨修复：把「整壳一个臂链骨、壳却在背后」的顶点改绑躯干骨（2026-12-10 四十轮）

用法: ... -- <in.blend> <out.blend> [--PREFIX cloth_top_] [--TO DEF-spine.002|DEF-pelvis.SIDE] [--Y0 0.10]

依据（第三十九→四十轮）：主衣 604 顶点 100% 死绑 `DEF-shoulder.L`，rest 在 (0.12,0.22,1.10)，
离肩骨 27cm。反查原件最近邻 d=0.0mm、权重 `G05_L 1.00`，而 `G05_L` 的链是
`G05_L <- G03_L <- G02 <- G01 <- 上半身` —— 原件挂的是**挂件骨链，根在躯干**，我们没建这 10 根骨，
映射按最近骨兜底压成了肩。所以这是**骨架缺口**，不是权重算错（和 Torpedo 缺 30 根专用骨同类）。

四种按权重硬填都试过、都有读数、都不动真因（`derigid_far --FROM torso/skin/diffuse`、
`--RULE g8b`、`island_skin --RMAX .30`）：torso 撕开 G6t 4.49→17.21×、skin 抬臂 p99 63.4、
diffuse 整壳全刚体没有边界条件等于没改、g8b 判据对但落点错（抬臂 p99 77.8）。
本支的口径是**窄**：只动"整岛单骨 + 主骨属臂链 + 岛心 y>Y0（背面）"的那几个岛，
命中 4 岛 × 224 顶点 = 896v，肩抬 >10mm 1189→611，抬臂 90 顶点不变（p99 0.7）。

可表示性说明：原件那 10 根挂件骨我们没有，能表达的最接近语义就是「跟躯干刚性走」。
不抄皮肤、不做扩散——那两条都试过并在上面留了读数。

`.SIDE` 后缀按岛心 x 号选 `.L`/`.R`（`lr_sign_from_rig` 那套：.L 在 +x）。

命不中任何岛时打 `EMPTY-MATCH`（三十七轮 `require_hits` 的规矩：空集不许静默放行）。
"""
import sys, os

import bpy

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from core.cli import payload as _argv  # noqa: E402
from rigcheck_util import require_hits  # noqa: E402
from tools.weight.weight_ops import (objects_by_prefix, vertex_weights, apply_weights,  # noqa: E402
                        adjacency, islands)

a = _argv()
src, out = a[0], a[1]
o = {"y0": 0.10, "sit": 0, "to": "DEF-spine.002", "prefix": "cloth_top_", "per_vert": False, "dom_min": 0.5, "limb_any": False,
     "limb": ("DEF-shoulder", "DEF-upper_arm", "DEF-forearm", "DEF-hand")}
i = 2
while i < len(a):
    k = a[i]
    if k == "--SIT":
        o["sit"] = int(a[i + 1])
    elif k == "--Y0":
        o["y0"] = float(a[i + 1])
    elif k == "--TO":
        o["to"] = a[i + 1]
    elif k == "--LIMB-ANY":
        o["limb_any"] = True
        i -= 1
    elif k == "--DOM-MIN":
        o["dom_min"] = float(a[i + 1])
    elif k == "--PER-VERT":
        o["per_vert"] = True
        i -= 1
    elif k == "--PREFIX":
        o["prefix"] = a[i + 1]
    i += 2

def _sided(tgt, x):
    """`.SIDE` 后缀按**该顶点自己的 x** 选 L/R。

    按岛心 x 选会在跨中线的小岛上选错侧——同一岛两边顶点被灌进同一根骨，
    形变直接反向。`.L` 在 +x（`lr_sign_from_rig` 的口径）。
    """
    if not tgt.endswith(".SIDE"):
        return tgt
    return "%s.%s" % (tgt[:-5], "L" if x >= 0 else "R")


bpy.ops.wm.open_mainfile(filepath=src)
parts = require_hits('back_panel_fix:目标件', [x for x in bpy.data.objects if x.name.startswith(o["prefix"])],
                    '前缀 %s' % o["prefix"])
hit_total = 0
for p in parts:
    W = vertex_weights(p)
    pts = [p.matrix_world @ v.co for v in p.data.vertices]
    nbr = adjacency(p.data)
    isl = islands(len(W), [tuple(e.vertices) for e in p.data.edges])
    fixed = []
    if o["per_vert"]:
        # 整件都是挂件的件（Torpedo 挂架）：逐顶点判，不看岛。
        # 岛级判据在这类件上会漏——挂架被拆成 4~12 顶点的小岛，`len(vs) >= 8` 一挡就漏一半；
        # 而且残留顶点常是「主骨 hand 0.83 + 尾巴 0.17」的多影响，`len(live) == 1` 又漏一次。
        # 所以这里按 `--DOM-MIN`（默认 0.5）判主骨，命中就整点改绑到目标骨。
        n_isl_small = sum(1 for vs in isl.values() if len(vs) < 8)
        for i3 in range(len(W)):
            live = {b: w for b, w in W[i3].items() if w > 0.05}
            if not live:
                continue
            b0 = max(live.items(), key=lambda kv: kv[1])
            if not o["limb_any"] and not b0[0].startswith(o["limb"]):
                continue
            if b0[1] < o["dom_min"]:
                continue
            W[i3] = {_sided(o["to"], pts[i3].x): 1.0}
            fixed.append((1, b0[0], round(pts[i3].y, 2)))
        if fixed:
            ng = apply_weights(p, W)
            hit_total += len(fixed)
            print("BPF %-20s per_vert hit=%d blocked_lt8_islands=%d dom_min=%.2f to=%s groups=%d" % (
                p.name, len(fixed), n_isl_small, o["dom_min"], o["to"], ng))
        else:
            print("BPF no-hit %s per_vert islands=%d blocked_lt8=%d" % (p.name, len(isl), n_isl_small))
        continue
    for _r, vs in isl.items():
        if len(vs) < 8:
            continue
        cy = sum(pts[i3].y for i3 in vs) / len(vs)
        if cy <= o["y0"]:
            continue
        dom = {}
        for i3 in vs:
            live = [(b, w) for b, w in W[i3].items() if w > 0.05]
            if len(live) != 1:
                break
            dom[live[0][0]] = dom.get(live[0][0], 0) + 1
        else:
            if len(dom) != 1:
                continue
            b0 = next(iter(dom))
            if not b0.startswith(o["limb"]):
                continue
            for i3 in vs:
                W[i3] = {_sided(o["to"], pts[i3].x): 1.0}
            if o["sit"]:
                from tools.weight.weight_ops import smooth as _sm
                _sm(W, nbr, o["sit"], self_w=0.85, subset=vs)
            fixed.append((len(vs), b0, round(cy, 2)))
    if not fixed:
        small = sum(1 for vs in isl.values() if len(vs) < 8)
        print("BPF no-hit %s islands=%d blocked_lt8=%d" % (p.name, len(isl), small))
        continue
    ng = apply_weights(p, W)
    hit_total += sum(n for n, _b, _y in fixed)
    print("BPF %-20s islands=%s verts=%d groups=%d" % (
        p.name, fixed[:4], sum(n for n, _b, _y in fixed), ng))
require_hits('back_panel_fix:命中岛顶点', [hit_total] if hit_total else [], 'y0=%.2f' % o["y0"])
bpy.ops.wm.save_as_mainfile(filepath=out)
print("BPF saved")
