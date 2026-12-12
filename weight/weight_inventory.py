"""weight_inventory.py — 任意骨架命名的「配骨盘点」：权重到底分给了谁

    blender -b x.blend -P _rigcheck/weight_inventory.py -- [--json r.json] [--top 12]

为什么有（2026-12-07）：`bind_audit`/`misbind_audit` 的肢端骨判据写死了 rigify 命名
（`DEF-hand.L` / `f_pinky`…），面对 mixamo 的 `mixamorig:LeftHand` 就一根也认不出。
本工具不依赖骨名，只算四件事：

1. 每件的顶点数 / 有权重比例 / 权重和分位 / 每顶点影响骨数（>4 的会被 GLTF 截断）；
2. 每件按「逐顶点主导骨」统计分布，以及按总权重排的 top 骨；
3. 全局：每根骨吃掉多少总权重、被几件用、哪些骨一个顶点都没分到；
4. 远挂：顶点到其主导骨段的距离（世界空间），只报分布不判 FAIL——长发离头骨远是合法。

世界空间距离很重要：mixamo 资产常带 0.01 缩放，用局部坐标会把「远挂」算成 1/100。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import sys
import os
import numpy as np

from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, write_json  # noqa: E402

o = parse_kv_argv() if "--" in sys.argv else {}
TOP = int(o.get("top", 12))
FAR = float(o.get("far", 0.20))      # 远挂口径（米，世界空间）
ensure_utf8_stdio()

arm = max((ob for ob in bpy.data.objects if ob.type == "ARMATURE"),
          key=lambda ob: len(ob.data.bones), default=None)
if arm is None:
    print("NO_ARMATURE")
    raise SystemExit(2)

MW = arm.matrix_world
segs = {}
for b in arm.data.bones:
    segs[b.name] = (np.array(MW @ b.head_local, dtype=float),
                    np.array(MW @ b.tail_local, dtype=float))


from core.geom import seg_dist  # noqa: E402  （唯一实现在 core/geom.py；原本地副本已删）


def dom_name(ob, v):
    best, bw = None, 0.0
    for g in v.groups:
        if g.weight > bw:
            nm = ob.vertex_groups[g.group].name
            if nm in segs:
                best, bw = nm, g.weight
    return best, bw


meshes = [ob for ob in bpy.data.objects if ob.type == "MESH"
          and any(m.type == "ARMATURE" and m.object == arm for m in ob.modifiers)]
parts, bone_total, bone_parts = [], {}, {}
unweighted_total = 0
for ob in meshes:
    mw = ob.matrix_world
    if len(ob.data.vertices) == 0:
        print("PART %-28s v=0（空件，跳过统计）" % ob.name)
        continue
    co = np.array([mw @ v.co for v in ob.data.vertices], dtype=float)
    sums = np.zeros(len(co))
    inf = np.zeros(len(co), int)
    dom = np.full(len(co), -1)
    domw = np.zeros(len(co))
    for v in ob.data.vertices:
        best, bw, n = -1, 0.0, 0
        for g in v.groups:
            w = g.weight
            if w <= 0:
                continue
            n += 1
            sums[v.index] += w
            if w > bw:
                best, bw = g.group, w
        inf[v.index] = n
        dom[v.index] = best
        domw[v.index] = bw
    names = [ob.vertex_groups[i].name if i >= 0 else None for i in dom]
    zero = int((sums <= 0).sum())
    unweighted_total += zero
    over4 = int((inf > 4).sum())
    domhist, far_n = {}, 0
    for i, nm in enumerate(names):
        if not nm or nm not in segs:      # 非骨组（如材质遮罩「蓝色/法线」）跳过
            continue
        domhist[nm] = domhist.get(nm, 0) + 1
        d = seg_dist(co[i], *segs[nm])
        if d > FAR and domw[i] >= 0.5:
            far_n += 1
    part_tot = {}
    for v in ob.data.vertices:
        for g in v.groups:
            nm = ob.vertex_groups[g.group].name
            if nm in segs and g.weight > 0:
                part_tot[nm] = part_tot.get(nm, 0.0) + g.weight
    for nm, w in part_tot.items():
        bone_total[nm] = bone_total.get(nm, 0.0) + w
        bone_parts.setdefault(nm, set()).add(ob.name)
    parts.append({
        "name": ob.name, "verts": int(len(co)),
        "weighted_pct": round(100 * (len(co) - zero) / max(1, len(co)), 2),
        "wsum_min": round(float(sums.min()), 3) if len(sums) else 0,
        "wsum_mean": round(float(sums.mean()), 3) if len(sums) else 0,
        "inf_mean": round(float(inf.mean()), 2) if len(inf) else 0,
        "over4": over4, "unweighted": zero, "far_verts": far_n,
        "dom_top": dict(sorted(domhist.items(), key=lambda t: -t[1])[:5]),
        "bone_top": dict(sorted(part_tot.items(), key=lambda t: -t[1])[:5]),
    })
    print("PART %-28s v=%-6d 有权 %5.1f%%  权重和 min=%.3f mean=%.3f  影响骨均 %.2f  >4: %d  远挂(>%.0fmm,w≥.5): %d"
          % (ob.name, len(co), parts[-1]["weighted_pct"], parts[-1]["wsum_min"],
             parts[-1]["wsum_mean"], parts[-1]["inf_mean"], over4, FAR * 1000, far_n))
    print("      dom:", ", ".join("%s:%d" % t for t in list(parts[-1]["dom_top"].items())[:4]))
    print("      w  :", ", ".join("%s:%.1f" % t for t in list(parts[-1]["bone_top"].items())[:4]))

print("BONES %d / 分到权重的 %d / 零权重 %d"
      % (len(segs), len(bone_total), len(set(segs) - set(bone_total))))
print("DBG after_parts"); sys.stdout.flush()
ZERO = sorted(set(segs) - set(bone_total))
print("DBG zero", len(ZERO)); sys.stdout.flush()
cons_t = set()
for pb in arm.pose.bones:
    for c in pb.constraints:
        st = getattr(c, "subtarget", "")
        if st:
            cons_t.add(st)
# 4.5 存盘的 slot-based action 在 5.2 里读 fcurves 会段错误（try 也拦不住 C 级崩溃），
# 这里不扫动画通道；叶骨判据退化为「无子骨 + 无约束引用」，动画引用由调用方另行确认。
anim_b = set()


def zero_kind(nm):
    """零权重骨分三类：真正能裁的只有"叶骨"一类。"""
    b = arm.data.bones[nm]
    if nm in cons_t:
        return "MECHANISM"      # 约束目标：删了 rig 就散
    if nm.startswith(("MCH-", "ORG-")):
        return "MECHANISM_PREFIX"
    if len(b.children) == 0 and nm not in anim_b:
        return "LEAF"           # 无子骨 / 无约束引用 / 无动画通道
    return "CONTROL"            # 有子骨：层级支柱


print("DBG cons", len(cons_t)); sys.stdout.flush()
zero_audit = {}
for nm in ZERO:
    zero_audit[nm] = zero_kind(nm)
K = {}
for v in zero_audit.values():
    K[v] = K.get(v, 0) + 1
print("ZERO_AUDIT", {k: K.get(k, 0) for k in ("LEAF", "CONTROL", "MECHANISM", "MECHANISM_PREFIX")})
LEAFS = [n for n, k in zero_audit.items() if k == "LEAF"]
if LEAFS:
    print("LEAF_BONES", ", ".join(LEAFS[:12]), "…" if len(LEAFS) > 12 else "")
print("TOP_BONES:")
for nm, w in sorted(bone_total.items(), key=lambda t: -t[1])[:TOP]:
    print("  %-28s 总权 %8.1f  用于 %2d 件" % (nm, w, len(bone_parts[nm])))
if o.get("json") or o.get("out"):
    write_json(o.get("json") or o.get("out"),
               {"rev": 2, "far_m": FAR, "parts": parts, "zero_audit": zero_audit,
                "bones": {k: round(v, 2) for k, v in bone_total.items()},
                "zero_bones": sorted(set(segs) - set(bone_total)),
                "unweighted_total": unweighted_total})
