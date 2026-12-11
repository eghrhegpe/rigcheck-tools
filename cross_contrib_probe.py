"""跨侧贡献探针：直接量化「对侧权重把顶点挪动了多少」，不依赖「单骨刚性」前提。

对每个足区顶点 v：
  p_all  = Σ_i w_i · M_i R_i⁻¹ v            （全权重 LBS）
  p_same = Σ_{i∈本侧} (w_i/Σw_same) · M_i R_i⁻¹ v   （只留本侧权重并归一）
  D_cross = |p_all − p_same|                ← 对侧权重造成的位移，纯权重项，与骨链段数无关
  D_single = |p_all − M_foot R_foot⁻¹ v|    ← 旧口径（单骨刚性残差），含本侧多段混合

输出（每侧）：p99(D_cross)/chain、>0 顶点数、对侧权重质量、p99(D_single)/chain 作对照。
用法： blender -b --factory-startup --python cross_contrib_probe.py -- <blend>
"""

import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import side_of  # noqa: E402  （唯一口径：rigcheck_util.side_of）
import bpy, sys, os
import numpy as np
sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import rig_health as rh
from rigcheck_util import pick_by_side

FAM = ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと", "foot", "toe", "shin")
SUF = lambda sd: (".%s" % sd, ".%s.001" % sd, ".%s.002" % sd)


def fam_of(n):
    return n.rsplit(".", 2)[0] if n.count(".") >= 2 and n.rsplit(".", 1)[-1].isdigit() else n.rsplit(".", 1)[0]


def pick(names, cands, sd):
    return pick_by_side(names, cands, sd, depth=3)   # 唯一实现：rigcheck_util.pick_by_side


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
    nseg = sum(1 for b in rig.data.bones if b.bbone_segments > 1)

    bones = [b for b in rig.data.bones if b.use_deform and b.name in {b2.name for b2 in rig.data.bones}]
    bone_names = {b.name for b in bones}
    rh.force_ik(rig); rh.settle()

    print("CROSS %s seg=%d" % (os.path.basename(path), nseg))
    for sd in ("L", "R"):
        ik = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), sd)
        grp = pick(names, ("DEF-foot", "足", "foot"), sd)
        if not (ik and grp):
            print("  %s 缺 IK/组" % sd); continue
        region = [i for i, v in enumerate(mesh.data.vertices)
                  if any(mesh.vertex_groups[g.group].name == grp and g.weight >= 0.2 for g in v.groups)]
        if len(region) < 50:
            print("  %s 足区过小 n=%d" % (sd, len(region))); continue
        D = float(np.linalg.norm(rest_v[region].max(0) - rest_v[region].min(0))) * 1000.0
        chain = sum(float(rig.pose.bones[f + s].length) for f in
                    ("DEF-shin", "DEF-foot", "DEF-toe", "足", "足首", "つま先", "かかと")
                    for s in SUF(sd) if f + s in names) * 1000.0
        ik_o = pick(names, ("足ＩＫ", "foot_ik", "ik_foot"), "R" if sd == "L" else "L")
        b_me = rig.pose.bones[ik].location[:]
        b_op = rig.pose.bones[ik_o].location[:] if ik_o else None
        sgn = 1.0 if sd == "L" else -1.0
        rig.pose.bones[ik].location = (0, sgn * 0.6 * D / 1000.0, 0)
        if ik_o:
            rig.pose.bones[ik_o].location = (0, -sgn * 0.6 * D / 1000.0, 0)
        rh.settle()
        l = list(rig.pose.bones[ik].location); l[2] += 0.15 * D / 1000.0
        rig.pose.bones[ik].location = l
        rh.settle()
        pm = {n: np.array(rig.matrix_world @ rig.pose.bones[n].matrix) for n in names}
        rig.pose.bones[ik].location = b_me
        if ik_o:
            rig.pose.bones[ik_o].location = b_op
        rh.settle()

        dcross = np.zeros(len(region)); dsingle = np.zeros(len(region)); mass = np.zeros(len(region))
        for k, i in enumerate(region):
            gs = [(mesh.vertex_groups[g.group].name, g.weight) for g in mesh.data.vertices[i].groups
                  if g.weight > 0 and mesh.vertex_groups[g.group].name in pm]
            tot = sum(w for _, w in gs) or 1.0
            pall = np.zeros(3); psame = np.zeros(3); ws = 0.0
            for n, w in gs:
                d = pm[n] @ np.linalg.inv(rest_m[n])
                p = (d[:3, :3] @ rest_v[i]) + d[:3, 3]
                pall += (w / tot) * p
                s = side_of(n)
                if s is None or s == sd:
                    psame += w * p; ws += w
                else:
                    mass[k] += w / tot
            psame = psame / ws if ws > 1e-9 else pall
            dcross[k] = np.linalg.norm(pall - psame) * 1000.0
            d = pm[grp] @ np.linalg.inv(rest_m[grp])
            dsingle[k] = np.linalg.norm(pall - ((d[:3, :3] @ rest_v[i]) + d[:3, 3])) * 1000.0
        p99c = float(np.percentile(dcross, 99)); p99s = float(np.percentile(dsingle, 99))
        print("  %s n=%d chain=%.0f nseg=%d | D_cross p99 %.2fmm (%.4f/chain) max %.2f | 对侧质量>0.01 顶点 %d 质量和 %.1f | D_single p99 %.2f (%.4f)"
              % (sd, len(region), chain, nseg, p99c, p99c / chain, dcross.max(),
                 int((mass > 0.01).sum()), mass.sum(), p99s, p99s / chain))
    return 0


if __name__ == "__main__":
    sys.exit(main())
