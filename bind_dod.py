"""
绑定完成度门禁（Definition of Done）。

存在的理由：`rig_build_lian.py` 只产出骨段坐标元组，没有 Armature 对象、没有层级、
没有 roll、没有权重、没有蒙皮，也没有任何独立于自身量测的证据。这种产物在口头汇报里
很容易被说成"绑定完成"。本脚本把"完成"拆成可判定的七条，缺一条就 BIND_INCOMPLETE。

用法:
  blender -b -P bind_dod.py -- <candidate.blend> [--json out.json]

退出码: 0 = 七条全过；1 = 未完成；2 = 文件打不开
"""
import bpy, sys, os, json

# 判定阈值（与 core/pose.py 同源，不另立一套）
TOL_T = 15.0          # 姿态漂移容忍（度）
MIN_HAND_VERTS = 50   # 手骨至少要主导的顶点数：0 顶点 = 没绑，不是"轻权重"
MIN_COVER = 0.98      # 有权重顶点的占比下限


def _drift_deg(arm):
    import math
    worst = 0.0
    for pb in arm.pose.bones:
        q = pb.matrix_basis.to_quaternion()
        worst = max(worst, math.degrees(q.angle))
    return worst


def check(path):
    bpy.ops.wm.open_mainfile(filepath=path)
    r = []

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    r.append(dict(id="D1_armature", ok=len(arms) == 1,
                  detail="找到 %d 个 Armature（应为 1）" % len(arms)))

    if arms:
        arm = arms[0]
        bs = list(arm.data.bones)
        orphan = [b.name for b in bs if b.parent is None]
        r.append(dict(id="D2_hierarchy", ok=len(bs) >= 2 and len(orphan) == 1,
                      detail="骨 %d 根，根骨 %s" % (len(bs), orphan)))
        l = {b.name for b in bs if b.name.endswith(".L")}
        rr = {b.name for b in bs if b.name.endswith(".R")}
        pairs = {n[:-2] for n in l} & {n[:-2] for n in rr}
        r.append(dict(id="D3_handedness", ok=len(pairs) >= 3,
                      detail="L/R 成对 %d 组：%s" % (len(pairs), sorted(pairs)[:6])))
        drift = _drift_deg(arm)
        r.append(dict(id="D4_rest_is_rest", ok=drift <= TOL_T,
                      detail="matrix_basis 最大漂移 %.2f°（≤%.0f° 才算 rest）" % (drift, TOL_T)))
        act = len(bpy.data.actions) + sum(len(t.strips) for t in
                                         (arm.animation_data.nla_tracks if arm.animation_data else []))
        r.append(dict(id="D5_no_anim", ok=act == 0, detail="action+NLA 条带 = %d" % act))
    else:
        for i in ("D2_hierarchy", "D3_handedness", "D4_rest_is_rest", "D5_no_anim"):
            r.append(dict(id=i, ok=False, detail="无 Armature，跳过即判失败"))

    # 权重覆盖：只看被 Armature 修改器接管的渲染网格
    meshes = [o for o in bpy.data.objects if o.type == "MESH"
              and any(m.type == "ARMATURE" for m in o.modifiers)]
    covered = total = 0
    hand_v = 0
    for o in meshes:
        hand_idx = {g.index for g in o.vertex_groups
                    if g.name.lower().startswith(("hand", "hand_"))}
        for v in o.data.vertices:
            total += 1
            gs = [g for g in v.groups if g.weight > 0.25]
            if gs:
                covered += 1
                if hand_idx and any(g.group in hand_idx for g in gs):
                    hand_v += 1
    cover = covered / total if total else 0.0
    r.append(dict(id="D6_skin_weights", ok=total > 0 and cover >= MIN_COVER and hand_v >= MIN_HAND_VERTS,
                  detail="接管网格 %d 个 / 顶点 %d，主导权重覆盖 %.1f%%，手骨主导顶点 %d（需 ≥%d）"
                         % (len(meshes), total, cover * 100, hand_v, MIN_HAND_VERTS)))

    # 独立证据：参考图 + 地标对照表。自证式的渲染图不计数
    side = os.path.splitext(path)[0] + ".evidence.json"
    ok_ev = os.path.exists(side)
    r.append(dict(id="D7_independent_evidence", ok=ok_ev,
                  detail=side if ok_ev else "缺 %s（参考图哈希 + 地标对照 + 极限姿态测试记录）"
                                            % os.path.basename(side)))
    return r


if __name__ == "__main__":
    A = sys.argv[sys.argv.index("--") + 1:]
    src = A[0]
    out = A[A.index("--json") + 1] if "--json" in A else None
    if not os.path.exists(src):
        print("DOD 文件不存在", src); sys.exit(2)
    res = check(src)
    bad = [x for x in res if not x["ok"]]
    print("DOD %s" % ("PASS" if not bad else "BIND_INCOMPLETE"))
    for x in res:
        print("DOD  %-24s %s  %s" % (x["id"], "PASS" if x["ok"] else "FAIL", x["detail"]))
    if out:
        json.dump(dict(file=src, verdict="PASS" if not bad else "BIND_INCOMPLETE",
                       checks=res, failed=[x["id"] for x in bad]),
                  open(out, "w"), ensure_ascii=False, indent=1)
    sys.exit(0 if not bad else 1)
