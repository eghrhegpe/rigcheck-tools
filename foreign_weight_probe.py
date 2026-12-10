"""肢体区「异链权重」探针：把 D_cross 从足推广到任意肢体段。

REGION=foot|hand，SIDE=L|R：

  local  = 该肢体段的解剖链（足：胫+足+趾；手：前臂+掌+五指），按骨名族匹配并限本侧
  p_all  = 全权重 LBS 预测
  p_loc  = 只留 local 权重并归一后的预测
  D_foreign = |p_all − p_loc|        ← 任何非本链权重（含对侧、躯干、腿…）造成的位移

干净的件恒为 0；D_cross 是它在「只把对侧算作外来」时的特例。

摆姿：有该侧 IK 控制骨则平移（1.2·S + 0.3·S 抬），无则转上肢 FK 根 45°。
用法： REGION=hand blender -b --factory-startup --python foreign_weight_probe.py -- <blend>
"""
import bpy, sys, os, math
import numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh

REGION = os.environ.get("REGION", "hand")

# 骨名族（去掉 .L/.R 与 .001 尾巴后的基名）
FAMILIES = {
    "foot": {
        "local": ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと", "shin", "foot", "toe", "calf", "leg"),
        "ik": ("足ＩＫ", "foot_ik", "ik_foot"),
        "root_ctrl": ("thigh_fk", "thigh", "もも", "upper_leg", "leg"),
        "anchor": ("DEF-foot", "足", "foot"),
    },
    "hand": {
        "local": ("DEF-hand", "DEF-palm", "DEF-forearm", "hand", "palm", "forearm",
                  "手首", "手捩", "手", "掌", "人指", "中指", "薬指", "小指", "親指",
                  "f_index", "f_middle", "f_ring", "f_pinky", "thumb", "index", "middle", "ring", "pinky"),
        "ik": ("hand_ik", "手ＩＫ", "handＩＫ", "左手ＩＫ", "hand.ik"),
        "root_ctrl": ("upper_arm_fk", "upper_arm", "腕", "shoulder", "肩"),
        "anchor": ("DEF-hand", "hand", "手首"),
    },
}[REGION]


PREFIX = ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-", "RIG-")


def basename(n):
    for pre in PREFIX:
        if n.startswith(pre):
            n = n[len(pre):]
            break
    p = n.split(".")
    if len(p) >= 3 and p[-1].isdigit():
        return p[0]
    if len(p) >= 3 and p[-1] in ("L", "R"):
        return ".".join(p[:-2]) if p[-2].isdigit() else p[0]
    return p[0]


def side_of(n):
    for p in reversed(n.split(".")[1:]):
        if p in ("L", "R"):
            return p
    return None


def is_local(n, sd):
    s = side_of(n)
    if s is not None and s != sd:
        return False
    base = basename(n)
    return any(base == f or base.startswith(f + ".") or base.startswith(f) for f in FAMILIES["local"])


def pick(names, cands, sd):
    for c in cands:
        for suf in (".%s" % sd, ".%s.001" % sd):
            if c + suf in names:
                return c + suf
    for c in cands:
        for n in names:
            if n.startswith(c) and (side_of(n) == sd):
                return n
    return None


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
    rh.force_ik(rig); rh.settle()
    print("FOREIGN[%s] %s bones=%d" % (REGION, os.path.basename(path), len(names)))

    for sd in ("L", "R"):
        anchor = pick(names, FAMILIES["anchor"], sd)
        if not anchor:
            print("  %s 缺锚骨" % sd); continue
        if REGION == "hand":
            HAND_FAMS = ("hand", "palm", "f_index", "f_middle", "f_ring", "f_pinky", "thumb",
                         "手首", "掌", "人指", "中指", "薬指", "小指", "親指")

            # 空间门：手骨族 head/tail 包围盒外扩 25%
            pts = []
            for b in rig.data.bones:
                if side_of(b.name) == sd and any(basename(b.name) == f for f in HAND_FAMS):
                    pts.append(np.array(rig.matrix_world @ b.head_local))
                    pts.append(np.array(rig.matrix_world @ b.tail_local))
            pts = np.array(pts)
            lo, hi = pts.min(0), pts.max(0)
            pad = 0.25 * (hi - lo)
            lo, hi = lo - pad, hi + pad

            def in_region(i):
                p3 = rest_v[i]
                if np.any(p3 < lo) or np.any(p3 > hi):
                    return False
                s = sum(g.weight for g in mesh.data.vertices[i].groups
                        if is_local(mesh.vertex_groups[g.group].name, sd))
                return s >= 0.5
            region = [i for i in range(len(mesh.data.vertices)) if in_region(i)]
            hand_dom = [sum(g.weight for g in mesh.data.vertices[i].groups
                            if any(basename(mesh.vertex_groups[g.group].name) == f for f in HAND_FAMS))
                        for i in region]
        else:
            region = [i for i, v in enumerate(mesh.data.vertices)
                      if any(mesh.vertex_groups[g.group].name == anchor and g.weight >= 0.2 for g in v.groups)]
        if len(region) < 30:
            print("  %s 区过小 n=%d (anchor=%s)" % (sd, len(region), anchor)); continue
        S = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0

        # 摆姿
        ik = pick(names, FAMILIES["ik"], sd)
        moved = []
        if ik:
            b = rig.pose.bones[ik].location[:]
            rig.pose.bones[ik].location = (0, 1.2 * S / 1000.0, 0)
            rh.settle()
            l = list(rig.pose.bones[ik].location); l[2] += 0.3 * S / 1000.0
            rig.pose.bones[ik].location = l
            rh.settle()
            moved = [(ik, b)]
            how = "IK平移 %.1f+%.1fmm" % (1.2 * S, 0.3 * S)
        else:
            rc = pick(names, FAMILIES["root_ctrl"], sd)
            if not rc:
                print("  %s 缺 IK 与 FK 根（%s），跳过" % (sd, anchor)); continue
            pb = rig.pose.bones[rc]
            rot0 = pb.rotation_quaternion[:] if pb.rotation_mode == 'QUATERNION' else None
            e0 = pb.rotation_euler[:]
            if pb.rotation_mode == 'QUATERNION':
                from mathutils import Quaternion
                pb.rotation_quaternion = Quaternion((0, 0, 1), math.radians(45))
            else:
                e = list(pb.rotation_euler); e[2] += math.radians(45); pb.rotation_euler = e
            rh.settle()
            moved = [(rc, rot0, e0)]
            how = "FK %s 转 45°" % rc

        pm = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
        for t in moved:
            if len(t) == 2:
                rig.pose.bones[t[0]].location = t[1]
            else:
                if t[1] is not None:
                    rig.pose.bones[t[0]].rotation_quaternion = t[1]
                rig.pose.bones[t[0]].rotation_euler = t[2]
        rh.settle()

        dfor = np.zeros(len(region)); mass = np.zeros(len(region))
        foreign_groups = {}
        for k, i in enumerate(region):
            gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in mesh.data.vertices[i].groups
                  if g.weight > 0 and mesh.vertex_groups[g.group].name in pm]
            tot = sum(w for _, w in gs) or 1.0
            pall = np.zeros(3); ploc = np.zeros(3); wl = 0.0
            for n, w in gs:
                d = pm[n] @ np.linalg.inv(rest_m[n])
                p = (d[:3, :3] @ rest_v[i]) + d[:3, 3]
                pall += (w / tot) * p
                if is_local(n, sd):
                    ploc += w * p; wl += w
                else:
                    foreign_groups[n] = foreign_groups.get(n, 0.0) + w / tot
                    mass[k] += w / tot
            ploc = ploc / wl if wl > 1e-9 else pall
            dfor[k] = np.linalg.norm(pall - ploc) * 1000.0
        p99 = float(np.percentile(dfor, 99))
        top = sorted(foreign_groups.items(), key=lambda kv: -kv[1])[:4]
        print("  %s n=%d S=%.0fmm (%s) | D_foreign p99 %.2fmm max %.2f | 外来质量>0.01 顶点 %d 总质量 %.1f | 手骨质量中位 %.2f | top %s"
              % (sd, len(region), S, how, p99, dfor.max(), int((mass > 0.01).sum()), mass.sum(),
                 float(np.median(hand_dom)) if hand_dom else -1,
                 ", ".join("%s:%.2f" % (n, v) for n, v in top) or "-"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
