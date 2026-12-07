"""侧别混权体检（只读）：件名带 _L_/_R_ 的件，权重是否挂到了对侧骨；并标出件是否跨中线。

G1–G7 都不查这个：件可以绑上、可以不拉开、可以不穿透，但"左手挂右大腿"照样全过。
实测（2026-12-07 芦花拆件版）：`hand_L_02` 对侧权重占 49.6%，最重一条 `DEF-thigh.R` 0.49、
该顶点权重和只有 0.58 —— 而它离 `DEF-thigh.R` 72mm、离 `DEF-hand.L` 108mm（大腿比手骨近）。

**跨中线件（裙、左右腿合一件、左右发合一件）的对侧权重是合理的**（ver3h 裙 40%）。
所以输出必须带"跨中线"标记；判据要等"件名↔几何"一致性先成立才能立（见 part_name_truth.py）。

用法：blender -b <blend> -P side_mix_probe.py -- [--share 0.01] [--top 12]
"""
import bpy, sys
import numpy as np

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


SHARE = float(g("--share", "0.01"))
TOPN = int(g("--top", "12"))

arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x
                                                        for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]
deform = {b.name for b in arm.data.bones if b.use_deform}


def side_of(name):
    for pat, s in ((".L", "L"), ("_L_", "L"), (".R", "R"), ("_R_", "R")):
        if pat in name:
            return s
    return None


rows = []
for o in meshes:
    ps = side_of(o.name)
    if ps is None or len(o.data.vertices) == 0:
        continue
    n = len(o.data.vertices)
    a = np.empty(n * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", a)
    mw = np.array(o.matrix_world, dtype=np.float32)
    W = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
    cross = W[:, 0].min() < -0.01 and W[:, 0].max() > 0.01
    gn = [vg.name for vg in o.vertex_groups]
    opp = tot = 0.0
    nv = 0
    worst = (0.0, -1, "-")
    for v in o.data.vertices:
        s = oi = 0.0
        for gr in v.groups:
            nm = gn[gr.group]
            if nm not in deform or gr.weight <= 0:
                continue
            s += gr.weight
            if side_of(nm) not in (None, ps):
                oi += gr.weight
                if gr.weight > worst[0]:
                    worst = (gr.weight, v.index, nm)
        tot += s
        opp += oi
        if oi > 0:
            nv += 1
    if tot <= 0:
        continue
    rows.append((o.name, ps, n, nv, 100.0 * opp / tot, cross, worst))

rows.sort(key=lambda r: -r[4])
print("[side] 带侧名蒙皮件 %d｜对侧权重阈值 %.0f%%｜跨中线件在判定里要排掉" % (len(rows), SHARE * 100))
shown = 0
for nm, ps, n, nv, pct, cross, worst in rows:
    if pct < SHARE * 100 or shown >= TOPN:
        continue
    shown += 1
    print("  %-18s %s 顶点 %5d｜对侧 %5.1f%%（%d 顶点）｜%s｜最重 %s %.2f @v%d"
          % (nm, ps, n, pct, nv, "跨中线" if cross else "单侧", worst[2], worst[0], worst[1]))
bad_single = [r for r in rows if r[4] >= SHARE * 100 and not r[5]]
print("[side] ≥%.0f%% 且**单侧**的件：%d / %d（跨中线件不计）"
      % (SHARE * 100, len(bad_single), len(rows)))
