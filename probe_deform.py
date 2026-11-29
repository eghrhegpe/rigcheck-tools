"""probe_deform.py — 绑定形变探针（P0，需 Blender 无头运行）

    blender -b "asset.blend" --python probe_deform.py -- --out report.json [--quick] [--deg 45]

做三件不依赖具体骨架约定的事：
  1) 逐骨 × 逐轴单转扫描：每根形变骨绕本地 X/Y/Z 各转一次，量「边长绝对增量(mm)」。
     主指标用毫米而不是拉伸比 —— 短边会把比值放大几十倍（独角兽报告已实测过这个坑）。
  2) 骨轴偏心：沿每根骨轴取样，量到网格表面的距离、以及有多少个取样点落在体外。
  3) roll 翻转：相邻骨 z 轴夹角 >150° 记为可疑（纯 LBS 无影响，加 IK/corrective 前必须归一）。

判据：gate 线 = max(绝对毫米, 身高 × 0.9%)。只报事实，不自动改权重。
"""
from __future__ import annotations

import argparse
import fnmatch
import os
import json
import math
import sys
from datetime import datetime

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

# 原来这里多剥了一层目录，插进来的是仓库根而不是 _rigcheck，只有 cwd 恰好对时
# 才能 import riglib（glb_probe 从别处调用时直接 ModuleNotFoundError）。
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from riglib import neutralize_double_deform  # noqa: E402

CORE = ("upperarm", "forearm", "hand", "thigh", "shin", "foot", "toe",
        "spine", "chest", "neck", "head", "hips")

# 命名复合姿态（P2，对接 cxp-character-forge 的绑定验收口径）。
# forge 要求验收抬臂/屈肘/握拳/抬腿/屈膝/扭腰/转头/步行这些**多骨同时动**的复合姿态，
# 而单骨单轴扫描覆盖不到。每个姿态给一组**骨名关键词**：所有匹配的形变骨（含左右成对）
# 同时绕同一轴摆，模拟"动作把这一串骨一起拉走"。
# 不预设"哪根骨绕哪个轴是抬臂"——各骨架 rest/roll 不同，改用"对 X/Y/Z 各扫一遍"，
# 让数据说话（哪个轴拉爆），符合本探针"只报事实、不假设轴向"的哲学。
# 对称同摆（左右同向）比真实交替动作更保守，更容易暴露问题，符合解读注意 #3。
NAMED_POSES = {
    "arm_raise":  ["upper_arm", "upperarm"],  # 抬臂（Rigify=upper_arm，Mixamo=upperarm）
    "elbow_bend": ["forearm", "lowerarm"],    # 屈肘（VRM/Unity=LowerArm）
    "fist":       ["hand"],                   # 握拳（hand.L/R，手指子骨若存在一并握）
    "leg_raise":  ["thigh", "upperleg"],      # 抬腿（VRM/Unity=UpperLeg）
    "knee_bend":  ["shin", "calf", "lowerleg"],  # 屈膝（Tripo=Calf，VRM/Unity=LowerLeg）
    "torso_twist": ["spine", "chest"],        # 扭腰
    "head_turn":  ["neck", "head"],           # 转头/低头
    "walk":       ["upper_arm", "upperarm", "thigh", "upperleg"],  # 步行（摆臂+抬腿一起）
}

# MMD 骨名走精确匹配：这几个名字短到没法做子串（"足"会吃到 足首/足IK，"腕"会吃到 腕捩），
# 用关键词表只会误伤。2026-11-27 实测：MMD 模型在旧口径下 8 个复合姿态全匹配不到，
# 各跑 6 次空姿态报「0/48 通过」——假通过比失败更难发现。
MMD_POSES = {
    "arm_raise":   ("腕", "左腕", "右腕"),
    "elbow_bend":  ("ひじ", "左ひじ", "右ひじ", "肘", "左肘", "右肘"),
    "fist":        ("手首", "左手首", "右手首"),
    "leg_raise":   ("足", "左足", "右足"),
    "knee_bend":   ("ひざ", "左ひざ", "右ひざ", "膝", "左膝", "右膝"),
    "torso_twist": ("上半身", "上半身2", "腰"),
    "head_turn":   ("首", "頭"),
    "walk":        ("腕", "左腕", "右腕", "足", "左足", "右足"),
}


# Auto-Rig Pro 的语义骨（3.78.32 实测命名）。注意两点：
#   1. 它真正的形变骨是 twist/stretch 辅助骨，arm.l/thigh.l 这些驱动骨 use_deform=False；
#   2. "arm" 是 "forearm" 的子串，关键词匹配会串味，所以走精确名。
ARP_POSES = {
    "arm_raise":   ("arm.l", "arm.r"),
    "elbow_bend":  ("forearm.l", "forearm.r"),
    "fist":        ("hand.l", "hand.r"),
    "leg_raise":   ("thigh.l", "thigh.r"),
    "knee_bend":   ("leg.l", "leg.r"),
    "torso_twist": ("spine_01.x", "spine_02.x"),
    "head_turn":   ("neck.x", "head.x"),
    "walk":        ("arm.l", "arm.r", "thigh.l", "thigh.r"),
}


def argv_after_ddash():
    if "--" in sys.argv:
        return sys.argv[sys.argv.index("--") + 1:]
    return []


def get_deform_bones(arm):
    return [b for b in arm.data.bones if b.use_deform]


def mesh_children(arm):
    out = []
    for ob in bpy.data.objects:
        if ob.type != "MESH":
            continue
        for m in ob.modifiers:
            if m.type == "ARMATURE" and m.object == arm:
                out.append(ob)
                break
    return out


def clear_pose(arm):
    for pb in arm.pose.bones:
        pb.matrix_basis = Matrix.Identity(4)
        pb.rotation_mode = "XYZ"


def pose_moved(arm, rest_mats, names, eps=1e-5):
    """施加旋转后这些骨的世界矩阵真的变了吗？

    Rigify / 任何「控制骨 → DEF 骨」结构的骨架，DEF 骨上带 COPY_TRANSFORMS，
    往 pose_bone.rotation_euler 里写值会被约束当场覆盖：骨不动、网格不动、
    读数恒等于 rest。这种「摆不动」跟「摆动了但没超线」在报告里长得一样，
    会伪装成通过——和 MMD 骨名匹配不上那次的假通过同一类。
    """
    moved = []
    for n in names:
        pb = arm.pose.bones.get(n)
        if pb is None or n not in rest_mats:
            continue
        if np.abs(np.array(pb.matrix) - rest_mats[n]).max() > eps:
            moved.append(n)
    return moved


def match_pose_bones(arm, keywords):
    """返回 (匹配的形变骨名列表, 未匹配的关键词)。
    关键词做子串匹配（不区分大小写），命中即收集所有对应形变骨。"""
    deform = [b.name for b in get_deform_bones(arm)]
    hit, miss = [], []
    for kw in keywords:
        matched = [n for n in deform if kw.lower() in n.lower()]
        if matched:
            hit.extend(matched)
        else:
            miss.append(kw)
    return sorted(set(hit)), miss


def match_exact_bones(arm, names, deform_only=True):
    """MMD 短骨名的精确匹配（含 Blender 的 .001 后缀），与子串匹配互补。

    deform_only=False 时从全部骨里找：ARP 的 arm.l / thigh.l 是驱动骨（非 deform），
    但摆它才等于「抬上臂」，摆它的 twist 辅助骨不是。
    """
    pool = [b.name for b in (get_deform_bones(arm) if deform_only else arm.data.bones)]
    want = {n.lower() for n in names}
    out = set()
    for n in pool:
        if n.lower() in want:
            out.add(n)
        # 只有名字带 .L/.R 或 xxx.001 这种后缀时才回退到去后缀比较，避免 "arm.l" 误配
        elif n.lower().rsplit(".", 1)[0] in want:
            out.add(n)
    return sorted(out)


def evaluate_positions(objs, dg):
    """返回 {obj_name: (world_verts Nx3 float64, edges Mx2 int64, me)}"""
    snap = {}
    for ob in objs:
        eo = ob.evaluated_get(dg)
        me = eo.to_mesh()
        n = len(me.vertices)
        co = np.empty(n * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = np.array(ob.matrix_world, dtype=np.float64)
        world = co @ mw[:3, :3].T + mw[:3, 3]
        e = len(me.edges)
        ev = np.empty(e * 2, dtype=np.int64)
        me.edges.foreach_get("vertices", ev)
        snap[ob.name] = (world, ev.reshape(e, 2), me)
        eo.to_mesh_clear()
    return snap


def edge_lengths(verts, edges):
    d = verts[edges[:, 0]] - verts[edges[:, 1]]
    return np.linalg.norm(d, axis=1)


def measure_pose(meshes, dg, rest, rest_len, gate_mm):
    """量当前姿态相对 rest 的边长增量。返回 dict(max_mm/p99_mm/gt_edge/gt_2x)。
    单骨扫描和复合姿态扫描共用，保证口径一致。"""
    posed = evaluate_positions(meshes, dg)
    max_mm = 0.0
    gt = 0
    gt2 = 0
    p99 = 0.0
    for name, (w, ev, _m) in posed.items():
        if ev.shape != rest[name][1].shape:
            continue
        L = edge_lengths(w, ev)
        d = np.abs(L - rest_len[name]) * 1000.0
        if d.size:
            max_mm = max(max_mm, float(d.max()))
            p99 = max(p99, float(np.quantile(d, 0.99)))
            gt += int((d > gate_mm).sum())
            gt2 += int((d > gate_mm * 2).sum())
    return {
        "max_mm": round(max_mm, 2), "p99_mm": round(p99, 2),
        "gt_edge": gt, "gt_2x": gt2,
    }


def rest_bbox(worlds):
    lo = np.array([1e9, 1e9, 1e9])
    hi = np.array([-1e9, -1e9, -1e9])
    for ob, (w, _e, _m) in worlds.items():
        lo = np.minimum(lo, w.min(axis=0))
        hi = np.maximum(hi, w.max(axis=0))
    return lo, hi


def bone_axis_report(arm, meshes):
    """沿骨轴取样 → 到表面距离 / 是否落在体外"""
    out = []
    for b in get_deform_bones(arm):
        head = arm.matrix_world @ b.head_local
        tail = arm.matrix_world @ b.tail_local
        stations = []
        for t in (0.15, 0.35, 0.5, 0.65, 0.85):
            p = head.lerp(tail, t)
            best = None
            for ob in meshes:
                eo = ob.evaluated_get(bpy.context.evaluated_depsgraph_get())
                p_local = ob.matrix_world.inverted() @ p
                ok, loc, nor, _idx = eo.closest_point_on_mesh(p_local)
                if not ok:
                    continue
                dist = (p - (ob.matrix_world @ loc)).length
                if best is None or dist < best[0]:
                    outside = (p_local - loc).dot(nor) > 0
                    best = (dist, outside)
            if best:
                stations.append(best)
        if not stations:
            continue
        out.append({
            "bone": b.name,
            "mean_dist_mm": round(1000 * sum(s[0] for s in stations) / len(stations), 2),
            "max_dist_mm": round(1000 * max(s[0] for s in stations), 2),
            "outside": sum(1 for s in stations if s[1]),
            "stations": len(stations),
        })
    return out


def roll_report(arm):
    flags = []
    for b in get_deform_bones(arm):
        if not b.parent:
            continue
        try:
            ang = math.degrees(b.z_axis.angle(b.parent.z_axis))
        except ValueError:
            continue
        if ang > 150:
            flags.append({"bone": b.name, "parent": b.parent.name, "z_angle_deg": round(ang, 1)})
    return flags


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--deg", type=float, default=45.0)
    ap.add_argument("--quick", action="store_true", help="只跑核心骨（上肢/下肢/脊柱/头）")
    ap.add_argument("--height-pct", type=float, default=0.9, help="gate 线 = 身高 × 该百分比")
    ap.add_argument("--bones", default="",
                    help="只量这些骨（逗号分隔，支持 fnmatch 通配如 'DEF-upper_arm.*'）。"
                         "默认量全部形变骨；给名字时可指定非形变骨（ARP 的 arm.l/thigh.l 这类"
                         "驱动骨不是 deform，但旋转它才是动画师会做的动作）")
    ap.add_argument("--poses", action="store_true",
                    help="追加跑命名复合姿态（抬臂/屈肘/握拳/抬腿/屈膝/扭腰/转头/步行），"
                         "多骨同时摆，对接 forge 的绑定验收口径")
    args = ap.parse_args(argv_after_ddash())

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE" and mesh_children(o)]
    if not arms:
        print("NO_ARMATURE_WITH_MESH")
        return 2
    arms.sort(key=lambda a: len([b for b in a.data.bones if b.use_deform]), reverse=True)
    arm = arms[0]
    meshes = mesh_children(arm)
    # parent_type='ARMATURE' 会和修改器叠加成双重形变（引擎只有一份），先中和再量。
    double_fixed = neutralize_double_deform(meshes)
    if double_fixed:
        print(f"DOUBLE_DEFORM 已中和（parent_type ARMATURE + 修改器叠加）: {', '.join(double_fixed)}")
    # 非骨架修改器 glTF 不导出（CORRECTIVE_SMOOTH / SUBSURF…），.blend 读数会偏乐观。
    non_export = [{"mesh": ob.name, "type": m.type, "name": m.name}
                  for ob in meshes for m in ob.modifiers if m.type != "ARMATURE"]
    if non_export:
        print(f"NON_EXPORTED_MODIFIERS {len(non_export)} 个（引擎里没有，读数偏乐观，交付看 glb_probe）: "
              + ", ".join(f"{x['mesh']}:{x['type']}" for x in non_export[:4]))

    clear_pose(arm)
    bpy.context.view_layer.update()
    rest_mats = {pb.name: np.array(pb.matrix) for pb in arm.pose.bones}
    dg = bpy.context.evaluated_depsgraph_get()
    rest = evaluate_positions(meshes, dg)
    rest_len = {k: edge_lengths(v[0], v[1]) for k, v in rest.items()}
    lo, hi = rest_bbox(rest)
    # Blender 场景里 Z 向上（glTF 导出时才转 Y-up），所以量 Z 跨度
    height = float(hi[2] - lo[2])
    gate_mm = max(1.0, height * 1000 * args.height_pct / 100)

    if args.bones:
        # 跨骨架对比必须锁住"语义关节"：ARP 的形变骨是 twist/stretch 辅助骨，
        # 摆它不等于摆上臂；Rigify 的 DEF-* 带约束，在 .blend 里摆会被覆盖。
        # 所以允许显式点名，且允许非形变骨。
        want = [x.strip() for x in args.bones.split(",") if x.strip()]
        bones = [pb.bone for pb in arm.pose.bones
                 if any(fnmatch.fnmatch(pb.name, w) for w in want)]
        print(f"BONES_FILTER {len(bones)}/{len(arm.pose.bones)}: " + ", ".join(b.name for b in bones))
    else:
        bones = [b for b in get_deform_bones(arm)]
    if args.quick and not args.bones:
        bones = [b for b in bones if any(k in b.name.lower() for k in CORE)] or bones

    results = []
    blocked = []
    for b in bones:
        for axis, aname in ((0, "X"), (1, "Y"), (2, "Z")):
            for sign in (1, -1):
                clear_pose(arm)
                pb = arm.pose.bones.get(b.name)
                if pb is None:
                    continue
                e = [0.0, 0.0, 0.0]
                e[axis] = math.radians(args.deg * sign)
                pb.rotation_euler = Euler(e, "XYZ")
                bpy.context.view_layer.update()
                if not pose_moved(arm, rest_mats, [b.name]):
                    blocked.append({"bone": b.name, "axis": aname, "deg": args.deg * sign})
                    continue
                dg = bpy.context.evaluated_depsgraph_get()
                m = measure_pose(meshes, dg, rest, rest_len, gate_mm)
                results.append({
                    "bone": b.name, "axis": aname, "deg": args.deg * sign,
                    **m,
                })

    # 命名复合姿态（P2）：多骨同时摆，对接 forge 的绑定验收口径。
    # 与单骨扫描分开计数，不混进 failed_poses。
    pose_results = []
    named_blocked = 0
    if args.poses:
        for pname, keywords in NAMED_POSES.items():
            pose_bones, miss = match_pose_bones(arm, keywords)
            mmd_hit = match_exact_bones(arm, MMD_POSES.get(pname, ()))
            arp_hit = match_exact_bones(arm, ARP_POSES.get(pname, ()), deform_only=False)
            pose_bones = sorted(set(pose_bones) | set(mmd_hit) | set(arp_hit))
            if mmd_hit:
                miss = [k for k in miss if k not in MMD_POSES.get(pname, ())]
            if arp_hit:
                miss = []
            if not pose_bones:
                # 一根骨都摆不动就别跑：空姿态量出来恒等于 rest，会伪装成「通过」。
                pose_results.append({"pose": pname, "skipped": "no_bone_matched",
                                     "unmatched_keywords": miss})
                continue
            stuck = False
            for axis, aname in ((0, "X"), (1, "Y"), (2, "Z")):
                for sign in (1, -1):
                    clear_pose(arm)
                    for bn in pose_bones:
                        pb = arm.pose.bones.get(bn)
                        if pb is None:
                            continue
                        e = [0.0, 0.0, 0.0]
                        e[axis] = math.radians(args.deg * sign)
                        pb.rotation_euler = Euler(e, "XYZ")
                    bpy.context.view_layer.update()
                    if not pose_moved(arm, rest_mats, pose_bones):
                        # 整组骨都被约束接管（Rigify 的 DEF 骨即此类）→ 记跳过，不记通过。
                        pose_results.append({"pose": pname, "skipped": "blocked_by_constraints",
                                             "bones": pose_bones})
                        named_blocked += 1
                        stuck = True
                        break
                    dg = bpy.context.evaluated_depsgraph_get()
                    m = measure_pose(meshes, dg, rest, rest_len, gate_mm)
                    pose_results.append({
                        "pose": pname, "bones": pose_bones, "axis": aname,
                        "deg": args.deg * sign, **m,
                    })
                if stuck:
                    break
            clear_pose(arm)
            if miss:
                pose_results.append({"pose": pname, "unmatched_keywords": miss})

    clear_pose(arm)
    bpy.context.view_layer.update()

    worst = sorted(results, key=lambda r: (r["gt_edge"], r["max_mm"]), reverse=True)[:15]
    ecc = bone_axis_report(arm, meshes)
    rolls = roll_report(arm)

    report = {
        "generated": datetime.now().astimezone().isoformat(timespec="seconds"),
        "blend": bpy.data.filepath,
        "blender": bpy.app.version_string,
        "armature": arm.name,
        "meshes": [m.name for m in meshes],
        "double_deform_fixed": double_fixed,
        "non_exported_modifiers": non_export,
        "bones_deform": len([b for b in arm.data.bones if b.use_deform]),
        "bones_filter": [b.name for b in bones],
        "height_m": round(height, 4),
        "gate_mm": round(gate_mm, 2),
        "poses_run": len(results),
        "failed_poses": sum(1 for r in results if r["gt_edge"] > 0),
        "poses_blocked": len(blocked),
        "blocked_bones": sorted({x["bone"] for x in blocked})[:20],
        "worst": worst,
        "bone_axis": sorted(ecc, key=lambda x: (x["outside"], x["max_dist_mm"]), reverse=True),
        "roll_flags": rolls,
        "all_poses": results,
        "named_poses": pose_results,
        "named_pose_runs": len([r for r in pose_results if "gt_edge" in r]),
        "named_pose_failed": sum(1 for r in pose_results if r.get("gt_edge", 0) > 0),
        "named_pose_skipped": len([r for r in pose_results if r.get("skipped")]),
        "named_pose_blocked": named_blocked,
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)

    print(f"ASSET {arm.name} height={height:.3f}m gate={gate_mm:.1f}mm poses={len(results)}")
    print(f"FAILED_POSES {report['failed_poses']} / {len(results)}")
    if blocked:
        names = sorted({x["bone"] for x in blocked})
        print(f"BLOCKED_POSES {len(blocked)} 次旋转无效（骨上约束接管，未计入通过）: "
              f"{len(names)} 根骨，例 {', '.join(names[:5])}")
        print("  这份骨架的控制骨→形变骨是约束驱动：要量交付物，先把 GLB 导回来再跑（导出时已烘焙成 FK）")
    for r in worst[:8]:
        print(f"  {r['bone']:>18} {r['axis']}{r['deg']:+.0f}°  max={r['max_mm']:8.2f}mm  "
              f">gate={r['gt_edge']:5d}  >2x={r['gt_2x']:4d}")
    stray = [e for e in ecc if e["outside"] > 0]
    if stray:
        print("BONE_AXIS_OUTSIDE:")
        for e in stray[:8]:
            print(f"  {e['bone']:>18}  outside {e['outside']}/{e['stations']}  max={e['max_dist_mm']}mm")
    if args.poses:
        np_failed = [r for r in pose_results if r.get("gt_edge", 0) > 0]
        np_runs = [r for r in pose_results if "gt_edge" in r]
        print(f"NAMED_POSES {len(np_runs)} runs, {len(np_failed)} over gate")
        for r in sorted(np_failed, key=lambda x: (x["gt_edge"], x["max_mm"]), reverse=True)[:8]:
            print(f"  {r['pose']:>12} {r['axis']}{r['deg']:+.0f}°  max={r['max_mm']:8.2f}mm  "
                  f">gate={r['gt_edge']:5d}  >2x={r['gt_2x']:4d}  bones={len(r['bones'])}")
        unmatched = [r for r in pose_results if "unmatched_keywords" in r]
        if unmatched:
            print("NAMED_POSE_UNMATCHED (骨架无此关键词的骨，姿态被跳过):")
            for r in unmatched:
                print(f"  {r['pose']:>12}  no bone for {r['unmatched_keywords']}")
    print(f"report → {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
