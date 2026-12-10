"""wprofile：把小腿带权重换成「纯 z 的设计剖面」再测接缝——单进程扫描，不反复载入 blend。

剖面 f(z)=0.5*(1-tanh(k*(z-z_end)/bw))，f=脚骨份额（踝下 1.0，向上收到 0），
其余留给 shin；toe 的现状权重先扣出来，避免脚掌变形被牵连。
z_end 是 f=0.5 的位置（mm，从地面量），bw 是过渡半宽，k 是 tanh 陡度。
用法：blender -b --factory-startup -P wprofile.py -- <blend> --side R|L|both
       --zends 90,107,125,145 --bws 40,60,80 --ks 1.0 [--save <out.blend> --best]
输出：PROFSWEEP 一行（每参数一组 R/L 的 abs max、p99、短边单列）
"""
import itertools
import json
import sys

import bpy
import numpy as np
from mathutils import Matrix, Vector

argv = sys.argv[sys.argv.index("--") + 1:]
SRC = argv[0]


def opt(n, d):
    return type(d)(argv[argv.index(n) + 1]) if n in argv else d


def optl(n, d):
    return [float(x) for x in argv[argv.index(n) + 1].split(",")] if n in argv else d


SIDES = ["R", "L"] if opt("--side", "both") == "both" else [opt("--side", "both")]
ZENDS = optl("--zends", [107.0])
BWS = optl("--bws", [60.0])
KS = optl("--ks", [1.0])
MM = opt("--mm", 40.0)
BAND0 = opt("--band0", 40.0)
SAVE = opt("--save", "")
BEST = "--best" in argv
ONLY_SHELL = "--only-shell" in argv     # 只对「纵向跨度够长的腿壳」注入剖面，跳过鞋/配饰
CLAMP = opt("--clamp", 0.0)             # |Δw| 限幅，0 表示不限
MIN_SPAN = opt("--min-span", 120.0)
print("DBG", ONLY_SHELL, CLAMP)
NO_APPLY = "--no-apply" in argv          # 不改权重，只量现状（撕裂基线）
DUMP = "--dump-shell" in argv

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
ms = [o for o in bpy.data.objects if o.type == 'MESH'
      and (o.parent == arm or any(m.type == 'ARMATURE' and m.object == arm for m in o.modifiers))]
for o in bpy.data.objects:
    o.hide_set(False); o.hide_viewport = False
for n in ("thigh_parent.L", "thigh_parent.R"):
    if arm.pose.bones.get(n):
        arm.pose.bones[n]["IK_FK"] = 0.0
for pb in arm.pose.bones:
    pb.matrix_basis = Matrix.Identity(4)
bpy.context.view_layer.update()


def snap():
    out = {}
    for m in ms:
        e = m.evaluated_get(bpy.context.evaluated_depsgraph_get())
        me = e.to_mesh()
        out[m.name] = np.array([(e.matrix_world @ v.co)[:] for v in me.vertices], dtype=np.float64)
        e.to_mesh_clear()
    return out


rest = snap()
knee_z = (arm.matrix_world @ arm.pose.bones["DEF-shin.L"].head).z * 1000.0 - 30.0

ctx = {}
for side in SIDES:
    best, n_best = None, -1
    for m in ms:
        gi = {g.name: g.index for g in m.vertex_groups}
        if not {f"DEF-foot.{side}", f"DEF-shin.{side}"} & set(gi):
            continue
        idx = {gi[n] for n in (f"DEF-foot.{side}", f"DEF-shin.{side}") if n in gi}
        cnt = sum(1 for v in m.data.vertices if sum(g.weight for g in v.groups if g.group in idx) > 0.5)
        if cnt > n_best:
            best, n_best = m, cnt
    me = best.data
    vg = {g.name: g.index for g in best.vertex_groups}
    xf = np.zeros(len(me.vertices))
    gi_f = vg.get(f"DEF-foot.{side}", -1)
    if gi_f >= 0:
        for v in me.vertices:
            for g in v.groups:
                if g.group == gi_f:
                    xf[v.index] = g.weight
    fv = np.where(xf > 0.5)[0]
    xsign = float(np.sign(sum(np.sign(rest[best.name][i, 0]) for i in fv)) or 1.0)
    zmm = rest[best.name][:, 2] * 1000.0
    inside = ((rest[best.name][:, 0] * xsign) > 0) & (zmm >= BAND0) & (zmm < knee_z)

    def wget(gname):
        gi = vg.get(gname, -1)
        w = np.zeros(len(me.vertices))
        if gi >= 0:
            for v in me.vertices:
                for g in v.groups:
                    if g.group == gi:
                        w[v.index] = g.weight
        return w

    ctx[side] = dict(mesh=best, me=me, vg=vg, inside=inside, z=zmm, mw=best.matrix_world, xsign=xsign, z0=float(opt("--z0", 60.0)),
                     Wf=wget(f"DEF-foot.{side}"), Ws=wget(f"DEF-shin.{side}"),
                     Wt=wget(f"DEF-toe.{side}"), Wf0=wget(f"DEF-foot.{side}").copy(),
                     E=np.array([e.vertices[:] for e in me.edges], dtype=np.int64))
    E = ctx[side]["E"]
    be = E[inside[E[:, 0]] & inside[E[:, 1]]]
    # 连通壳：把「纵向跨度 >= MIN_SPAN 且含脚/踝权重的壳」当作腿壳，鞋/鞋带/扣另成壳
    adjv = [[] for _ in range(len(me.vertices))]
    for e in me.edges:
        a, b = int(e.vertices[0]), int(e.vertices[1])
        adjv[a].append(b); adjv[b].append(a)
    seen = np.zeros(len(me.vertices), dtype=bool)
    shell_ok = np.zeros(len(me.vertices), dtype=bool)
    shells = []
    for v0 in range(len(me.vertices)):
        if seen[v0]:
            continue
        stack = [v0]; seen[v0] = True; comp = []
        while stack:
            v = stack.pop(); comp.append(v)
            for w2 in adjv[v]:
                if not seen[w2]:
                    seen[w2] = True; stack.append(w2)
        zs_ = [rest[best.name][i, 2] * 1000.0 for i in comp]
        span = max(zs_) - min(zs_)
        fsum = float(np.sum(ctx[side]["Wf"][comp] + ctx[side]["Wt"][comp]))
        ok = (span >= MIN_SPAN) and (fsum > 0.5) and (sum(inside[i] for i in comp) > 20)
        if ok:
            shell_ok[comp] = True
        shells.append({"n": len(comp), "span": round(span, 1), "foot_sum": round(fsum, 1), "used": bool(ok)})
    ctx[side]["shell_ok"] = shell_ok
    ctx[side]["be"] = be
    ctx[side]["shells"] = shells
    ctx[side]["bl0"] = np.linalg.norm(rest[best.name][be[:, 0]] - rest[best.name][be[:, 1]], axis=1)


def apply_profile(side, zend, bw, k):
    """逐顶点读现值再写回：不依赖缓存数组，避开组索引/类型的坑。"""
    c = ctx[side]
    me = c["me"]
    names = {f"DEF-foot.{side}": 0, f"DEF-shin.{side}": 1, f"DEF-toe.{side}": 2}
    gi = {n: c["vg"][n] for n in names if n in c["vg"]}
    idx = np.where(c["inside"] & (c["shell_ok"] if ONLY_SHELL else True))[0].tolist()
    vals = []
    for i in idx:
        w = [0.0, 0.0, 0.0]
        for g in me.vertices[i].groups:
            for n, j in names.items():
                if g.group == gi.get(n, -1):
                    w[j] = g.weight
        # shifted-tanh：把过渡起点钉在 z0(=60mm)，脚掌恒 1，z0 处零台阶
        wz = float((c["mw"] @ me.vertices[i].co).z) * 1000.0
        z0 = float(c.get("z0", 60.0))
        sg = 0.5 * (1.0 + np.tanh(float(k) * (wz - float(zend)) / float(bw)))
        s0 = 0.5 * (1.0 + np.tanh(float(k) * (z0 - float(zend)) / float(bw)))
        f = 1.0 - float(np.clip((sg - s0) / max(1.0 - s0, 1e-6), 0.0, 1.0))
        if wz < z0:
            f = 1.0
        free = max(0.0, 1.0 - w[2])
        nf, ns = free * f, free * (1.0 - f)
        if CLAMP > 0:                      # 与现状逐骨比较，超限就按限幅贴边
            nf = float(np.clip(nf, w[0] - CLAMP, w[0] + CLAMP))
            ns = float(np.clip(ns, w[1] - CLAMP, w[1] + CLAMP))
        vals.append((i, nf, ns))
    for n, col in ((f"DEF-foot.{side}", 1), (f"DEF-shin.{side}", 2)):
        if n not in gi:
            continue
        vg = c["mesh"].vertex_groups[gi[n]]
        vg.remove(idx)
        for row in vals:
            wv = row[col]
            if wv > 1e-4:
                vg.add([int(row[0])], float(wv), 'REPLACE')


def measure(side):
    c = ctx[side]
    ik = arm.pose.bones[f"foot_ik.{side}"]
    ik.matrix = Matrix.Translation((0, 0, MM / 1000.0)) @ Matrix.Identity(4) @ ik.matrix
    bpy.context.view_layer.update()
    cur = snap()[c["mesh"].name]
    be = c["be"]
    l1 = np.linalg.norm(cur[be[:, 0]] - cur[be[:, 1]], axis=1)
    inc = (l1 - c["bl0"]) * 1000.0
    l0mm = c["bl0"] * 1000.0
    ik.matrix = Matrix.Translation((0, 0, -MM / 1000.0)) @ ik.matrix
    bpy.context.view_layer.update()
    # 撕裂：所有边（不限 band）的伸长率越界计数
    Em = c["E"]
    l1m = np.linalg.norm(cur[Em[:, 0]] - cur[Em[:, 1]], axis=1)
    l0m = np.linalg.norm(rest[c["mesh"].name][Em[:, 0]] - rest[c["mesh"].name][Em[:, 1]], axis=1)
    ok_e = l0m > 1.5e-3                      # 退化边（<1.5mm）不参与撕裂判据
    ratio = l1m / np.maximum(l0m, 1e-9)
    tear = int((ratio[ok_e] > 1.2).sum())    # 只计拉伸；压缩 <0.8 在关节内侧属常态
    wr = float(ratio[ok_e].max()) if ok_e.any() else 0.0
    zmid = ((c["mw"] @ Vector((0, 0, 0)))  # 占位
            if False else (rest[c["mesh"].name][be[:, 0], 2] + rest[c["mesh"].name][be[:, 1], 2]) / 2.0 * 1000.0)
    return dict(max=round(float(inc.max()), 3),
                p99=round(float(np.percentile(inc, 99)), 3),
                short=round(float(inc[l0mm < 4].max()) if (l0mm < 4).any() else 0.0, 3),
                l0_at_max=round(float(l0mm[np.argmax(inc)]), 2),
                z_at_max=round(float(zmid[np.argmax(inc)]), 1),
                tear=tear, worst_ratio=round(wr, 2))


rows = []
for zend, bw, k in itertools.product(ZENDS, BWS, KS):
    row = {"zend": zend, "bw": bw, "k": k}
    for side in SIDES:
        apply_profile(side, zend, bw, k)
        bpy.context.view_layer.update()
        row[side] = measure(side)
        # 脚掌护栏：z<=30 的 (foot+toe) 合计权重均值，衡量抬脚时脚掌会不会被小腿拉软
        c = ctx[side]
        lo_idx = [i for i in range(len(c["me"].vertices))
                  if (c["mw"] @ c["me"].vertices[i].co).z * 1000.0 <= 30.0
                  and (c["mw"] @ c["me"].vertices[i].co).x * c["xsign"] > 0]
        lo = 0.0
        for i in lo_idx:
            g = 0.0
            for gr in c["me"].vertices[i].groups:
                for n in (f"DEF-foot.{side}", f"DEF-toe.{side}"):
                    if gr.group == c["vg"].get(n, -1):
                        g += gr.weight
            lo += g
        row[side]["lo"] = round(lo / max(len(lo_idx), 1), 3)
    rows.append(row)
    print("PROFROW", json.dumps(row, ensure_ascii=False))
print("PROFSWEEP", json.dumps({"src": SRC.split("/")[-1], "sides": SIDES, "rows": rows}, ensure_ascii=False))

if SAVE:
    # --best：取两侧绝对值之和最小的参数重放到目标文件
    if BEST and rows:
        def score(r):
            return sum(r[s]["max"] for s in SIDES)
        b = min(rows, key=score)
        for side in SIDES:
            apply_profile(side, b["zend"], b["bw"], b["k"])
        print("PROFBEST", json.dumps(b, ensure_ascii=False))
    bpy.ops.wm.save_as_mainfile(filepath=SAVE)
