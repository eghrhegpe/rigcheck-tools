"""足区跨侧权重定点修复（R 侧优先，SIDE 可切）。

判据：关段（bbone_segments=1，纯 LBS）下，分腿 本侧+0.6D / 对侧−0.6D、抬脚 0.15D，
逐顶点对本侧足骨 pose∘rest⁻¹ 预测，残差 > THR×骨链长 的顶点为候选。

处方：
  1) 候选顶点移除对侧足/趾/胫/首/踵组的权重；
  2) 剩余权重归一化，保留影响数 ≤ 4；
  3) 踝部保护：距踝关节 < EXCL·D 或本侧胫骨权重 ≥ SHIN_MIN 的顶点不入选（过渡区不动）；
  4) 若移除后无任何权重，回填本侧足骨 1.0。

用法： blender -b --factory-startup --python foot_cross_repair.py -- <blend> [SIDE]
环境：APPLY=1 才落盘（默认 dry，只报告）；THR（默认 0.0684=4×REF）、EXCL（0.20）、SHIN_MIN（0.20）
"""
import bpy, sys, os
import numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

REGION = os.environ.get("REGION", "foot")
SD = os.environ.get("SIDE", "R")
OD = "L" if SD == "R" else "R"
THR = float(os.environ.get("THR", 0.0684))
EXCL = float(os.environ.get("EXCL", 0.20))
SHIN_MIN = float(os.environ.get("SHIN_MIN", 0.20))
CROSS_MIN = float(os.environ.get("CROSS_MIN", 0.005))
OWN_MIN = float(os.environ.get("OWN_MIN", 0.5))
APPLY = os.environ.get("APPLY") == "1"

FAM = ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと", "foot", "toe", "shin")
HAND_FAM = ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb",
            "手首", "掌", "人指", "中指", "薬指", "小指", "親指")
SUF = lambda sd: (".%s" % sd, ".%s.001" % sd, ".%s.002" % sd)


def fam_of(n):
    base = n.rsplit(".", 2)[0] if n.count(".") >= 2 and n.rsplit(".", 1)[-1].isdigit() else n.rsplit(".", 1)[0]
    return base


def side_of(n):
    parts = n.split(".")
    for p in reversed(parts[1:]):
        if p in ("L", "R"):
            return p
    return None


def basename(n):
    for pre in ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-"):
        if n.startswith(pre):
            n = n[len(pre):]; break
    p = n.split(".")
    if len(p) >= 3 and p[-1].isdigit():
        return p[0]
    if len(p) >= 3 and p[-1] in ("L", "R") and p[-2].isdigit():
        return ".".join(p[:-2])
    return p[0]


LOCAL = {"foot": ("shin", "foot", "toe", "calf", "足", "足首", "つま先", "かかと"),
         "hand": ("hand", "palm", "forearm", "手首", "手捩", "掌", "人指", "中指", "薬指", "小指", "親指",
                  "f_index", "f_middle", "f_ring", "f_pinky", "thumb", "index", "middle", "ring", "pinky")}


def is_local(n, sd, region):
    s = side_of(n)
    if s is not None and s != sd:
        return False
    b = basename(n)
    return any(b == f or b.startswith(f + ".") for f in LOCAL[region])


def pick(names, cands, sd):
    for c in cands:
        for suf in SUF(sd):
            if c + suf in names:
                return c + suf
    return None


def snap(mesh):
    dg = bpy.context.evaluated_depsgraph_get(); dg.update()
    ev = mesh.evaluated_get(dg); me = ev.to_mesh()
    pts = np.array([tuple(v.co) for v in me.vertices], dtype=float)
    ev.to_mesh_clear(); return pts


def main():
    path = sys.argv[sys.argv.index("--") + 1]
    bpy.ops.wm.open_mainfile(filepath=path)
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    mesh = max([o for o in bpy.data.objects if o.type == 'MESH'
                and any(m.type == 'ARMATURE' and m.object == rig for m in o.modifiers)],
               key=lambda o: len(o.data.vertices))
    names = {b.name for b in rig.data.bones}
    mw = np.array(mesh.matrix_world)
    rest_v = (mw[:3, :3] @ np.array([tuple(v.co) for v in mesh.data.vertices], dtype=float).T).T + mw[:3, 3]
    rest_m = {b.name: np.array(rig.matrix_world @ b.matrix_local) for b in rig.data.bones}

    if REGION == "hand":
        ik = pick(names, ("hand_ik", "手ＩＫ", "handＩＫ", "左手ＩＫ"), SD)
        ik_o = pick(names, ("hand_ik", "手ＩＫ", "handＩＫ", "右手ＩＫ"), OD)
        grp = pick(names, ("DEF-hand", "hand", "手首"), SD)
    else:
        ik = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), SD)
        ik_o = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), OD)
        grp = pick(names, ("DEF-foot", "足", "foot"), SD)
    fb = grp
    if not (ik and grp):
        print("SKIP %s 缺 IK/足组 ik=%s grp=%s" % (os.path.basename(path), ik, grp)); return 2
    shin = pick(names, ("DEF-shin", "shin", "足"), SD)
    if shin == grp:
        shin = None

    if REGION == "hand":
        pts = []
        for b in rig.data.bones:
            if side_of(b.name) == SD and basename(b.name) in HAND_FAM:
                pts.append(np.array(rig.matrix_world @ b.head_local))
                pts.append(np.array(rig.matrix_world @ b.tail_local))
        pts = np.array(pts); lo, hi = pts.min(0), pts.max(0); pad = 0.25 * (hi - lo)
        lo, hi = lo - pad, hi + pad
        region = []
        for i in range(len(mesh.data.vertices)):
            p3 = rest_v[i]
            if np.any(p3 < lo) or np.any(p3 > hi):
                continue
            s_ = sum(g.weight for g in mesh.data.vertices[i].groups
                     if is_local(mesh.vertex_groups[g.group].name, SD, "hand"))
            if s_ >= 0.5:
                region.append(i)
    else:
        region = [i for i, v in enumerate(mesh.data.vertices)
                  if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
    if len(region) < 50:
        print("SKIP %s 足区过小 n=%d" % (os.path.basename(path), len(region))); return 2
    D = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0
    fams = ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと") if REGION == "foot" else \
           ("DEF-forearm", "DEF-hand", "DEF-palm.01", "DEF-f_index.01", "DEF-f_middle.01",
            "DEF-f_ring.01", "DEF-f_pinky.01", "DEF-thumb.01", "手首", "手捩", "人指１", "中指１", "薬指１", "小指１", "親指０")
    chain = sum(float(rig.pose.bones[f + s].length) for f in fams
                for s in SUF(SD) if f + s in names) * 1000.0

    # 关段
    seg = {b.name: b.bbone_segments for b in rig.data.bones}
    nseg = sum(1 for v in seg.values() if v > 1)
    for b in rig.data.bones:
        if b.bbone_segments > 1:
            b.bbone_segments = 1
    bpy.context.view_layer.update()

    rh.force_ik(rig); rh.settle()
    b_me = rig.pose.bones[ik].location[:]
    b_op = rig.pose.bones[ik_o].location[:] if ik_o else None

    def pose_and_measure():
        sgn = 1.0 if SD == "L" else -1.0
        rig.pose.bones[ik].location = (0, sgn * 0.6 * D / 1000.0, 0)
        if ik_o:
            rig.pose.bones[ik_o].location = (0, -sgn * 0.6 * D / 1000.0, 0)
        rh.settle()
        l = list(rig.pose.bones[ik].location)
        l[2] += 0.15 * D / 1000.0
        rig.pose.bones[ik].location = l
        rh.settle()
        ev = snap(mesh)
        pm = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
        rig.pose.bones[ik].location = b_me
        if ik_o:
            rig.pose.bones[ik_o].location = b_op
        rh.settle()
        d = pm[fb] @ np.linalg.inv(rest_m[fb])
        own = (d[:3, :3] @ rest_v[region].T).T + d[:3, 3]
        res = np.linalg.norm(ev[region] - own, axis=1) * 1000.0
        return res

    res0 = pose_and_measure()
    p99_0 = float(np.percentile(res0, 99))
    print("REPAIR[%s] %s seg=%d D=%.0f chain=%.0f n=%d  p99 %.2fmm (%.4f/chain)"
          % (SD, os.path.basename(path), nseg, D, chain, len(region), p99_0, p99_0 / chain))

    # 踝部排除：距踝关节（本侧足骨 head）< EXCL·D
    ankle = np.array(rig.matrix_world @ rig.data.bones[fb].head_local) * 1000.0
    d_ankle = np.linalg.norm(rest_v[region] * 1000.0 - ankle, axis=1)

    def wmap(i):
        out = {}
        for g in mesh.data.vertices[i].groups:
            if g.weight > 0:
                out[mesh.vertex_groups[g.group].name] = g.weight
        return out

    thr_mm = THR * chain
    cand, skipped_ankle, no_cross, weak_own = [], 0, 0, 0
    for k, i in enumerate(region):
        w = wmap(i)
        tot = sum(w.values()) or 1.0
        if REGION == "hand":
            cross = {n: v for n, v in w.items() if not is_local(n, SD, "hand")}
        else:
            cross = {n: v for n, v in w.items() if side_of(n) == OD and fam_of(n) in FAM}
        cmass = sum(cross.values()) / tot
        if cmass < CROSS_MIN and res0[k] <= thr_mm:
            if not cross:
                no_cross += 1
            continue
        if EXCL > 0 and d_ankle[k] < EXCL * D and cmass < 0.05:
            skipped_ankle += 1; continue
        own = sum(v for n, v in w.items() if side_of(n) not in (None, OD)) / tot
        if own < OWN_MIN:
            weak_own += 1; continue
        if not cross:
            no_cross += 1; continue
        cand.append((i, cross, res0[k]))

    print("  thr=%.4f·chain=%.1fmm CROSS_MIN=%.3f  候选 %d 个（踝部保护区跳过 %d，本侧占比<0.5 跳过 %d，无对侧权重 %d）"
          % (THR, thr_mm, CROSS_MIN, len(cand), skipped_ankle, weak_own, no_cross))
    for i, c, r in sorted(cand, key=lambda x: -x[2])[:8]:
        print("    idx %d res %.1fmm 对侧权重 %s" % (i, r, {k: round(v, 2) for k, v in c.items()}))

    if not APPLY:
        print("  DRY：未落盘（APPLY=1 生效）")
        return 0

    # 修复
    fixed = 0
    for i, cross, _ in cand:
        for gname in cross:
            mesh.vertex_groups[gname].remove([i])
        w = wmap(i)
        if not w:
            mesh.vertex_groups[grp].add([i], 1.0, 'REPLACE')
            fixed += 1; continue
        top = sorted(w.items(), key=lambda kv: -kv[1])[:4]
        tot = sum(v for _, v in top)
        keep = {n for n, _ in top}
        for n in list(w):
            if n not in keep:
                mesh.vertex_groups[n].remove([i])
        for n, v in top:
            mesh.vertex_groups[n].add([i], v / tot, 'REPLACE')
        fixed += 1
    bpy.context.view_layer.update(); rh.settle()

    res1 = pose_and_measure()
    p99_1 = float(np.percentile(res1, 99))
    print("  修 %d 顶点  p99 %.2fmm → %.2fmm  (%.4f → %.4f /chain)"
          % (fixed, p99_0, p99_1, p99_0 / chain, p99_1 / chain))
    print("  残余 >thr 顶点 %d 个（修前 %d）" % (int((res1 > thr_mm).sum()), int((res0 > thr_mm).sum())))

    # 还原段数后落盘
    for b in rig.data.bones:
        b.bbone_segments = seg.get(b.name, b.bbone_segments)
    bpy.context.view_layer.update(); rh.settle()
    bpy.ops.wm.save_mainfile()
    print("  SAVED %s" % path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
