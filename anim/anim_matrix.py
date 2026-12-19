# -*- coding: utf-8 -*-
"""anim_matrix.py — 动作测试矩阵执行器：把 anim/test_matrix.json 的声明跑成可复算的表。

为什么是"矩阵"不是"姿态列表"：每一档都登记了**驱动哪根骨、哪个自由度、多少度、坏在哪一对表面之间**，
跑完能得到 DOF × 部件的覆盖表；漏测的自由度是可见的，不是靠回忆。

多网格资产：角色级 MeshScope(all_bound) 收集全部绑定网格；拉伸/塌陷按网格分别计算后再取
最坏（p99 取各网格最大值，不被大身体网格稀释），接触簇用统一世界坐标与全局索引。

口径（全部与既有 gate 一致）
  拉伸   edge 比 ≥1.5mm 的边（亚毫米边已知是噪声，单独不计），报 max / p99 / >2 的条数
  塌陷   三角形面积比 posed/rest 的 min 与 p1（1.0 不变，0 = 压成零面积）
  接触   两簇顶点之间的最近距离（mm），不是符号距离：负值不可得，所以 < 阈值记 CONTACT
  轴     每档带 expect（主轴末端世界位移方向），dot < 0.5 记 AXIS_MISMATCH 并拒绝当作有效读数

用法
  blender -b --factory-startup <rig.blend> -P anim_matrix.py -- <spec.json> <out.json> [--render DIR] [--only ID,ID]
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from rigcheck_util import write_json, read_json  # noqa: E402
from mathutils import Matrix, Vector
from mathutils.kdtree import KDTree
from core.deform_rollup import rollup_deformation  # 拆分不变 global/part 度量
from core.eval import vert_array, rest_world_array   # 唯一实现：evaluated / rest 世界坐标
from core.rig import dominants  # noqa: E402
from core.mesh_scope import build_mesh_scope, MODE_ALL_BOUND  # noqa: E402
from infrastructure.registry import limits as LIM

LEGACY_SKIRT_PARTS = {4, 7}
TORSO = {"DEF-spine", "DEF-chest", "DEF-hips", "DEF-pelvis", "DEF-neck"}
HEAD_BONES = {"Head", "DEF-head", "head"}
ARM_SETS = {
    "L": ("DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L", "DEF-clavicle.L"),
    "R": ("DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R", "DEF-clavicle.R"),
}
FOREARM_SETS = {
    "L": ("DEF-forearm.L", "DEF-hand.L"),
    "R": ("DEF-forearm.R", "DEF-hand.R"),
}
LEG_SETS = {
    "L": ("DEF-thigh.L", "DEF-shin.L", "DEF-foot.L"),
    "R": ("DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"),
}


def parse_args(argv):
    """解析 Blender `--` 之后的参数（纯函数，便于导入测试）。"""
    if len(argv) < 2:
        raise SystemExit("anim_matrix: 用法 <spec.json> <out.json> [--render DIR] [--only ID,ID]")
    render_dir = argv[argv.index("--render") + 1] if "--render" in argv else None
    only = set(argv[argv.index("--only") + 1].split(",")) if "--only" in argv else None
    return argv[0], argv[1], render_dir, only


def tri_area(P, T):
    a = P[T[:, 0]]
    b = P[T[:, 1]]
    c = P[T[:, 2]]
    return 0.5 * np.linalg.norm(np.cross(b - a, c - a), axis=1)


def clear_pose(arm):
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)


def rot_world(arm, bone, axis, deg, rtot):
    """按世界轴转，**叠加**（同骨多 op 时按调用顺序复合）。同时登记 rtot 供轴校验复算。"""
    pb = arm.pose.bones.get(bone)
    if pb is None:
        return False
    pb.rotation_mode = "QUATERNION"
    R = Matrix.Rotation(math.radians(deg), 3, axis)
    Mr = pb.bone.matrix_local.to_3x3()
    rtot[bone] = R @ rtot.get(bone, Matrix.Identity(3))
    local = (Mr.inverted() @ R @ Mr).to_quaternion()
    pb.rotation_quaternion = local @ pb.rotation_quaternion
    return True


def expected_dir(arm, bone_name, rtot):
    """沿父链把各骨的 rtot 依次作用到 rest 方向上——验证的是世界轴复合本身对不对。"""
    pb = arm.pose.bones.get(bone_name)
    if pb is None:
        return None
    chain = []
    cur = pb.bone
    while cur:
        chain.append(cur.name)
        cur = cur.parent
    R = Matrix.Identity(3)
    for nm in reversed(chain):
        R = rtot.get(nm, Matrix.Identity(3)) @ R
    d = (pb.bone.tail_local - pb.bone.head_local).normalized()
    return R @ d


def eval_positions(mesh_infos):
    """多网格当前姿态世界坐标按排序后的 MeshScope 顺序拼接（供统一世界接触/簇使用）。"""
    if not mesh_infos:
        return np.zeros((0, 3), dtype=np.float64)
    return np.vstack([vert_array(info["obj"]) for info in mesh_infos])


def kd(P, idx):
    k = KDTree(len(idx))
    for n, i in enumerate(idx):
        k.insert(P[i], n)
    k.balance()
    return k


def pair_min(P, a, b):
    if len(a) == 0 or len(b) == 0:
        return float("nan")
    kb = kd(P, b)
    best = min(kb.find(P[i])[2] for i in a)
    return best * 1000.0


def _materials_text(mesh):
    mats = getattr(getattr(mesh, "data", None), "materials", None) or ()
    return " ".join(getattr(m, "name", "") or "" for m in mats if m is not None)


def _is_skirt_mask(info):
    """裙类顶点：优先保留旧 part 编号 4/7；新资产按裙骨/件名语义识别。"""
    parts = info["parts"]
    dom = info["dom"]
    legacy = np.array([int(p) in LEGACY_SKIRT_PARTS for p in parts], dtype=bool)
    by_bone = np.array([str(d or "").startswith("SKIRT") for d in dom], dtype=bool)
    by_name = ("skirt" in (info["name"] + " " + info["materials"]).lower()
               or "裙" in (info["name"] + " " + info["materials"]))
    if by_name and info["part"] == "clothing":
        by_name_mask = np.ones(len(dom), dtype=bool)
    else:
        by_name_mask = np.zeros(len(dom), dtype=bool)
    return legacy | by_bone | by_name_mask


def build_mesh_bundle(scene_objs, min_edge):
    """构建 MeshScope + 逐网格拓扑/簇。返回 (arm, scope, infos, clusters)。"""
    scope = build_mesh_scope(scene_objs, arm=None, mode=MODE_ALL_BOUND)
    if scope.armature is None or not scope.meshes:
        raise SystemExit("anim_matrix: 找不到绑定到骨架的网格")
    infos = []
    clusters = {
        "armL": [], "armR": [], "forearmL": [], "forearmR": [],
        "legL": [], "legR": [], "torso": [], "head": [], "skirt": [],
    }
    offset = 0
    for mesh_ob in scope.meshes:
        me = mesh_ob.data
        dom = dominants(mesh_ob)
        groups = {g.index: g.name for g in mesh_ob.vertex_groups}
        part_attr = me.attributes.get("part")
        if part_attr is not None:
            parts = np.array([part_attr.data[i].value for i in range(len(me.vertices))],
                             dtype=np.int64)
        else:
            parts = np.full(len(me.vertices), -1, dtype=np.int64)
        rest = rest_world_array(mesh_ob) if len(me.vertices) else np.zeros((0, 3), dtype=np.float64)
        n = len(me.vertices)
        edges = np.array([[e.vertices[0], e.vertices[1]] for e in me.edges],
                         dtype=np.int64).reshape(-1, 2)
        if len(edges) and n:
            l0 = np.linalg.norm(rest[edges[:, 0]] - rest[edges[:, 1]], axis=1)
            keep_edge = l0 >= min_edge
            E, L0k = edges[keep_edge], l0[keep_edge]
        else:
            E = np.zeros((0, 2), dtype=np.int64)
            L0k = np.zeros((0,), dtype=np.float64)
        me.calc_loop_triangles()
        tris = np.array([[t.vertices[0], t.vertices[1], t.vertices[2]]
                         for t in me.loop_triangles], dtype=np.int64).reshape(-1, 3)
        if len(tris) and n:
            A0 = tri_area(rest, tris)
            keep_tri = A0 > 1e-9
            T, A0 = tris[keep_tri], A0[keep_tri]
        else:
            T = np.zeros((0, 3), dtype=np.int64)
            A0 = np.zeros((0,), dtype=np.float64)
        info = {
            "obj": mesh_ob, "name": mesh_ob.name, "me": me, "n": n, "off": offset,
            "gi": groups, "dom": dom, "parts": parts, "part": scope.part_of(mesh_ob),
            "materials": _materials_text(mesh_ob), "rest": rest,
            "E": E, "L0k": L0k, "T": T, "A0": A0,
        }
        skirt_mask = _is_skirt_mask(info)
        info["skirt_mask"] = skirt_mask
        local_clusters = {
            "armL": [i for i, d in enumerate(dom) if d in ARM_SETS["L"]],
            "armR": [i for i, d in enumerate(dom) if d in ARM_SETS["R"]],
            "forearmL": [i for i, d in enumerate(dom) if d in FOREARM_SETS["L"]],
            "forearmR": [i for i, d in enumerate(dom) if d in FOREARM_SETS["R"]],
            "legL": [i for i, d in enumerate(dom) if d in LEG_SETS["L"]],
            "legR": [i for i, d in enumerate(dom) if d in LEG_SETS["R"]],
            "torso": [i for i, d in enumerate(dom) if d in TORSO and not skirt_mask[i]],
            "head": [i for i, d in enumerate(dom) if d in HEAD_BONES
                     or str(d or "").lower().endswith("head")],
            "skirt": [i for i in range(n) if skirt_mask[i]],
        }
        for k, idxs in local_clusters.items():
            clusters[k].extend(offset + i for i in idxs)
        infos.append(info)
        offset += n
    clusters = {k: np.array(v, dtype=np.int64) for k, v in clusters.items()}
    return scope.armature, scope, infos, clusters


def _mesh_metrics(info, P):
    """单件网格的拉伸/塌陷读数；无有效边/面时返回中性 1.0，不污染聚合。"""
    Pm = P[info["off"]:info["off"] + info["n"]]
    E, L0k, T, A0 = info["E"], info["L0k"], info["T"], info["A0"]
    ratio = aratio = None
    if len(E):
        l1 = np.linalg.norm(Pm[E[:, 0]] - Pm[E[:, 1]], axis=1)
        ratio = l1 / L0k
        msmax, mp99, mn2 = float(ratio.max()), float(np.percentile(ratio, 99)), int((ratio > 2.0).sum())
    else:
        msmax, mp99, mn2 = 1.0, 1.0, 0
    if len(T):
        aratio = tri_area(Pm, T) / A0
        mcmin, mcp1 = float(aratio.min()), float(np.percentile(aratio, 1))
    else:
        mcmin, mcp1 = 1.0, 1.0
    return Pm, ratio, aratio, dict(stretch_max=msmax, stretch_p99=mp99, edges_gt2=mn2,
                                   collapse_min=mcmin, collapse_p1=mcp1)


def _setup_render(render_dir):
    if not render_dir:
        return None
    os.makedirs(render_dir, exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.78)
    sc.render.resolution_x, sc.render.resolution_y = 360, 700
    cd = bpy.data.cameras.new("am")
    cd.type = "ORTHO"
    cd.ortho_scale = 1.15
    cam = bpy.data.objects.new("am", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    tgt = Vector((0.0, 0.0, 0.5))
    loc = Vector((2.2, -2.2, 0.62))
    cam.location = loc
    cam.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()
    return sc


def main(argv=None):
    argv = list(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []) if argv is None else list(argv)
    spec_path, out_path, render_dir, only = parse_args(argv)
    spec = read_json(spec_path)
    META = spec.get("_meta", {})
    G = META.get("thresholds_global", {})
    MIN_EDGE = float(G.get("min_edge_mm", 1.5)) / 1000.0

    arm, scope, mesh_infos, clusters = build_mesh_bundle(bpy.context.scene.objects, MIN_EDGE)
    print("AM scope " + json.dumps(scope.summary(), ensure_ascii=False))
    print("AM clusters " + " ".join(f"{k}={len(v)}" for k, v in clusters.items()))
    print(f"AM geometry meshes={len(mesh_infos)} edges={sum(len(i['E']) for i in mesh_infos)} "
          f"tris={sum(len(i['T']) for i in mesh_infos)}")

    sc = _setup_render(render_dir)
    results = []
    for t in spec["tests"]:
        if only and t["id"] not in only:
            continue
        clear_pose(arm)
        rtot = {}
        missing = []
        for bone, ax, deg in t["ops"]:
            if not rot_world(arm, bone, ax, deg, rtot):
                missing.append(bone)
        bpy.context.view_layer.update()
        if missing:
            results.append({"id": t["id"], "verdict": "ERROR", "missing_bones": sorted(set(missing))})
            print(f"AM {t['id']:22s} ERROR missing {sorted(set(missing))}")
            continue

        # 轴校验：主轴骨末端世界位移方向
        exp = t.get("expect") or {}
        axis_dot = None
        tip_disp = None
        if exp.get("bone"):
            pb = arm.pose.bones.get(exp["bone"])
            if pb:
                tail_now = arm.matrix_world @ pb.tail
                tail_rest = arm.matrix_world @ pb.bone.tail_local
                d_now = ((arm.matrix_world @ pb.tail) - (arm.matrix_world @ pb.head)).normalized()
                d_exp = expected_dir(arm, exp["bone"], rtot)
                axis_dot = float(d_now.dot(d_exp)) if d_exp is not None else None
                tip_disp = [round(v, 3) for v in (tail_now - tail_rest)]

        P = eval_positions(mesh_infos)
        mesh_rows = {}
        edge_samples = {}
        worst_candidates = []
        dump_rows = []
        collapse_rows = []
        for info in mesh_infos:
            Pm, ratio, aratio, mm = _mesh_metrics(info, P)
            edge_samples[info["name"]] = {"stretch": ratio, "collapse": aratio}
            mesh_rows[info["name"]] = {
                "stretch_max": round(mm["stretch_max"], 2),
                "stretch_p99": round(mm["stretch_p99"], 3),
                "edges_gt2": mm["edges_gt2"],
                "collapse_min": round(mm["collapse_min"], 3),
                "collapse_p1": round(mm["collapse_p1"], 3),
            }
            if ratio is not None and len(ratio):
                for ei in np.argsort(-ratio)[:4]:
                    worst_candidates.append((float(ratio[ei]), info, int(ei), Pm))
                    if os.environ.get("AN_DUMP"):
                        dump_rows.append((float(ratio[ei]), info, int(ei), Pm, ratio, aratio))
            if aratio is not None and os.environ.get("AN_DUMP"):
                collapse_rows.append((info, aratio, Pm))
        deform = rollup_deformation(
            edge_samples, part_of={info["name"]: info["part"] for info in mesh_infos},
            stretch_threshold=2.0)
        if mesh_rows:
            smax = max(v["stretch_max"] for v in mesh_rows.values())
            sp99_worst_mesh = max(v["stretch_p99"] for v in mesh_rows.values())
            sp99 = deform["worst_part_p99"]
            n2 = deform["global"]["edges_gt_threshold"]
            cmin = min(v["collapse_min"] for v in mesh_rows.values())
            cp1 = deform["worst_part"]["collapse_p1"] if deform["worst_part"] else 1.0
        else:
            smax = sp99 = sp99_worst_mesh = cmin = cp1 = 1.0
            n2 = 0

        pairs = {}
        warn_pairs = []
        for a, b in t.get("pairs", []):
            d = pair_min(P, clusters.get(a, np.empty(0, dtype=np.int64)),
                         clusters.get(b, np.empty(0, dtype=np.int64)))
            pairs[f"{a}-{b}"] = round(d, 2)
            if d == d and d < 1.0:
                warn_pairs.append(f"{a}-{b}")

        j = t.get("judge", {})
        smax_th = float(j.get("stretch_max", G.get("stretch_max", 2.0)))
        sp99_th = float(j.get("stretch_p99", G.get("stretch_p99", 1.2)))
        cmin_th = float(j.get("collapse_min", G.get("collapse_min", 0.2)))

        worst_candidates.sort(key=lambda x: -x[0])
        worst_candidates = worst_candidates[:3]

        if os.environ.get("AN_DUMP"):
            dump_rows.sort(key=lambda x: -x[0])
            for ratio_v, info, ei, Pm, ratio, aratio in dump_rows[:4]:
                E, L0k = info["E"], info["L0k"]
                a_, b_ = int(E[ei, 0]), int(E[ei, 1])
                gi_ = info["gi"]
                me = info["me"]
                wa = sorted(((gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[a_].groups),
                            key=lambda x: -x[1])[:3]
                wb = sorted(((gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[b_].groups),
                            key=lambda x: -x[1])[:3]
                rest = info["rest"]
                print("ANEDGE mesh=%s r=%.2f L0=%.2fmm v%d%s%s v%d%s%s" % (
                    info["name"], ratio_v, L0k[ei] * 1000, a_, tuple(np.round(rest[a_], 3)), wa,
                    b_, tuple(np.round(rest[b_], 3)), wb))
            for info, aratio, Pm in collapse_rows:
                coll = aratio < 0.2
                if coll.any():
                    rest = info["rest"]
                    T = info["T"]
                    cz = np.array([0.5 * (rest[T[i, 0]][2] + rest[T[i, 2]][2])
                                   for i in np.where(coll)[0]])
                    print("ANCOLL mesh=%s tris<%0.2f = %d / %d, z=[%.3f, %.3f]" % (
                        info["name"], 0.2, int(coll.sum()), len(aratio), cz.min(), cz.max()))

        verdict = "OK"
        reasons = []
        if axis_dot is not None and axis_dot < 0.98:
            verdict = "AXIS_MISMATCH"
            reasons.append(f"axis_dot={axis_dot:.2f}")
        if smax > smax_th:
            reasons.append(f"stretch_max {smax:.2f}>{smax_th}")
            verdict = "FAIL" if verdict == "OK" else verdict
        if sp99 > sp99_th:
            reasons.append(f"stretch_p99 {sp99:.2f}>{sp99_th}")
            verdict = "WARN" if verdict == "OK" else verdict
        if cmin < cmin_th:
            reasons.append(f"collapse {cmin:.2f}<{cmin_th}")
            verdict = "FAIL" if verdict == "OK" else verdict
        # 反关节自检：膝必须落在髋-踝连线的前侧（rest 基线约 -8mm，留 17mm 余量）。
        knob = {}
        for _s in "LR":
            _h = arm.pose.bones.get(f"DEF-thigh.{_s}")
            _k = arm.pose.bones.get(f"DEF-shin.{_s}")
            _a = arm.pose.bones.get(f"DEF-foot.{_s}")
            if _h and _k and _a:
                _hh = np.array((arm.matrix_world @ _h.head)[:])
                _kk = np.array((arm.matrix_world @ _k.head)[:])
                _aa = np.array((arm.matrix_world @ _a.head)[:])
                knob[_s] = float((_kk - 0.5 * (_hh + _aa))[0])
        if knob and LIM.over("anim_matrix", "knee_behind_m", min(knob.values())):
            verdict = "FAIL" if verdict in ("OK", "WARN") else verdict
            reasons.append("KNEE_BEHIND " + ",".join(f"{k}={v*1000:+.0f}mm" for k, v in knob.items()))

        if warn_pairs and verdict == "OK":
            verdict = "WARN"
            reasons.append("contact " + ",".join(warn_pairs))

        row = {"id": t["id"], "grp": t["grp"], "why": t["why"],
               "stretch_max": round(smax, 2), "stretch_p99": round(sp99, 3),
               "stretch_p99_global": round(deform["global_p99"], 3),
               "stretch_p99_worst_mesh": round(sp99_worst_mesh, 3),
               "exceedance_ratio": round(deform["exceedance_ratio"], 5),
               "parts": deform["parts"],
               "edges_gt2": n2, "collapse_min": round(cmin, 3), "collapse_p1": round(cp1, 3),
               "pairs": pairs, "tip_disp": tip_disp,
               "axis_dot": None if axis_dot is None else round(axis_dot, 3),
               "knee_fwd_mm": {k: round(v * 1000, 1) for k, v in knob.items()},
               "meshes": mesh_rows,
               "verdict": verdict, "reasons": reasons}
        results.append(row)
        print(f"AM {t['id']:22s} {verdict:13s} smax={smax:.2f} p99={sp99:.3f} >2:{n2:3d} "
              f"clmin={cmin:.2f} " + " ".join(f"{k}={v}mm" for k, v in pairs.items())
              + (f"  [{'; '.join(reasons)}]" if reasons else ""))

        if verdict in ("FAIL", "AXIS_MISMATCH"):
            for n, (ratio_v, info, ei, Pm) in enumerate(worst_candidates):
                E, L0k = info["E"], info["L0k"]
                a, b = int(E[ei, 0]), int(E[ei, 1])
                gi_ = info["gi"]
                me = info["me"]
                ga = [(gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[a].groups if g.weight > 0.01]
                gb = [(gi_.get(g.group, "?"), round(g.weight, 2)) for g in me.vertices[b].groups if g.weight > 0.01]
                print(f"   AMW {t['id']} #{n+1} [{info['name']}] {ratio_v:.2f}x L0={L0k[ei]*1000:.2f}mm "
                      f"a=({Pm[a][0]:.3f},{Pm[a][1]:.3f},{Pm[a][2]:.3f}) {ga} b={gb}")

        if render_dir:
            sc.render.filepath = os.path.join(render_dir, f"{t['id']}.png")
            bpy.ops.render.render(write_still=True)

    clear_pose(arm)
    write_json(out_path, {'spec': os.path.basename(spec_path), 'rig': os.path.basename(bpy.data.filepath),
                          'scope': scope.summary(), 'results': results}, indent=1)
    print("AM wrote " + out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
