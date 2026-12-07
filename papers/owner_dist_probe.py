"""归属-距离体检（只读）：每件的主导骨离它自己多远。

G1–G7 能证伪「没绑」「被拉开」「穿过去」，证不了「这块皮挂到了跟我无关的骨头上」。
早先用「质心到最近骨的比值」判成了负结果（docs/1067），原因是最近骨不等于该管的骨。
换成逐**顶点**：每个顶点取权重最大的 DEF 骨，量它到该骨线段的距离；
统计「主导骨 >150mm 远」的顶点占比——那是挂错骨最直观的形态。

输出每件：顶点数、主导骨、主导骨份额、远挂顶点数与占比、最远的那个点。

用法：blender -b <blend> -P owner_dist_probe.py -- [--far 0.15] [--top 10]
"""
import bpy, sys, json
import numpy as np
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d

FAR = float(g("--far", "0.15"))
TOPN = int(g("--top", "10"))

arm_objs = [o for o in bpy.data.objects if o.type == "ARMATURE"]
arm = max(arm_objs, key=lambda x: sum(
    len(m.data.vertices) for m in bpy.data.objects
    if m.type == "MESH" and any(mm.type == "ARMATURE" and mm.object is x for mm in m.modifiers)))
meshes = [o for o in bpy.data.objects if o.type == "MESH"
          and any(m.type == "ARMATURE" and m.object is arm for m in o.modifiers)]
deform = {b.name for b in arm.data.bones if b.use_deform}
bones = {b.name: (arm.matrix_world @ b.head_local, arm.matrix_world @ b.tail_local)
         for b in arm.data.bones if b.use_deform}



def seg(p, a, b):
    ab = b - a
    L2 = ab.length_squared
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / L2))
    return (p - (a + ab * t)).length


def glb_share(c, tot):
    return c / max(1, tot)


rows = []
for o in meshes:
    n = len(o.data.vertices)
    a = np.empty(n * 3, dtype=np.float32)
    o.data.vertices.foreach_get("co", a)
    mw = np.array(o.matrix_world, dtype=np.float32)
    P = a.reshape(n, 3) @ mw[:3, :3].T + mw[:3, 3]
    gn = [vg.name for vg in o.vertex_groups]
    dom = {}
    far_n = 0
    far_max = (0.0, -1, "-")
    tot = 0
    for v in o.data.vertices:
        d = [(gn[gr.group], gr.weight) for gr in v.groups if gn[gr.group] in deform and gr.weight > 0]
        if not d:
            continue
        tot += 1
        top = max(d, key=lambda kv: kv[1])
        dom[top[0]] = dom.get(top[0], 0) + 1
        if top[0] in bones:
            dd = seg(Vector(P[v.index].tolist()), *bones[top[0]])
            if dd > FAR:
                far_n += 1
                if dd > far_max[0]:
                    far_max = (dd, v.index, top[0])
    if not tot:
        rows.append((o.name, n, tot, 0, 0.0, None, [], None))
        continue
    top_bone = max(dom.items(), key=lambda kv: kv[1])
    rows.append((o.name, n, tot, far_n, 100.0 * far_n / tot,
                 glb_share(top_bone[1], tot), sorted(dom.items(), key=lambda kv: -kv[1])[:3], far_max))



rows.sort(key=lambda r: -r[4])
print("[own] 件数 %d｜远挂阈值 %.0fmm" % (len(rows), FAR * 1000))
for nm, n, tot, far_n, pct, share, tops, fam in rows[:TOPN]:
    print("  %-20s 顶点 %5d  有权 %5d  主导 %-16s %4.1f%%  远挂 %4d (%5.1f%%)%s"
          % (nm, n, tot, tops[0][0] if tops else "-", 100.0 * (share or 0), far_n, pct,
             "" if not fam or fam[0] == 0 else "  最远 %.0fmm @v%d→%s" % (fam[0] * 1000, fam[1], fam[2])))

allfar = sum(r[3] for r in rows)
alltot = sum(r[2] for r in rows)
print("[own] 合计：有权顶点 %d｜远挂 %d（%.1f%%）" % (alltot, allfar, 100.0 * allfar / max(1, alltot)))
