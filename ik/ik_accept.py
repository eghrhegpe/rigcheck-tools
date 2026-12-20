"""ik_accept：按「IK 交付验收目标」四条量一次临时 2 骨 IK（不写回文件）。

用法：blender -b --factory-startup -P ik_accept.py -- <glb> <out.json> [--mm 40]
口径：
  1) 跟手度 = 目标 +Z 移 40mm 后，足部顶点（foot 权重>0.5）位移中位数 / 40mm - 1
  2) 局部拉伸 = 小腿+足区（shin+foot 权重>0.5 的边）边长比 p99
  3) 闭合 = IK 求值后 foot 骨头 与 目标 的距离（mm）
  4) 左右对称 = |ratio_L - ratio_R|
探针自检：rest 时闭合应 <0.1mm。

读数口径（2026-12-10 起）：比例读数先做短边排除——阈值 `max(4mm, 0.15×本侧中位边长)`，
随资产尺度走（这批 1.0m/1.6m 混着，写死 4mm 在 1.6m 件上偏松）。**p99 与 max 必须同集合**，
否则会出现「p99 干净但 max 爆」的永久噪声。同时输出绝对毫米（`abs_p99_mm` / `abs_max_mm`）
与被排除短边的条数、最大绝对增量（`edges_lt_thr` / `abs_max_lt_thr`）：只报「排除了几条」而不报
「它们拉了多少毫米」，分不出噪声还是真撕裂。实现唯一在 `rigcheck_util.stretch_stats`。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, math, os, sys
import bpy, numpy as np
from mathutils import Vector
from riglib import clear_pose, import_model, mesh_children, pick_armature, sample_world
from rigcheck_util import dual_worst, stretch_stats, write_json, VOLUME_BINDING
from paths import volume_root  # noqa: E402
from paths_hash import REPO_ROOT  # noqa: E402  仓库根唯一事实源
sys.path.insert(0, str(volume_root(VOLUME_BINDING, root=REPO_ROOT) / "千恋万花-常陆茉子" / "制服" / ".work"))  # name-ok: rig_names 只发源于这个 .work（未落库），换目录直接 ImportError，不存在静默改名失效
from rig.rig_names import resolver
from infrastructure.registry import limits as LIM

argv = sys.argv[sys.argv.index("--") + 1:]
GLB, OUT = argv[0], argv[1]
MODE = "basic"
if "--copyrot" in argv:
    MODE = "copyrot"
MM = 40.0
if "--mm" in argv:
    MM = float(argv[argv.index("--mm") + 1])

import_model(GLB)
arm = pick_armature()
ms = mesh_children(arm)
R = resolver(arm)
clear_pose(arm)
bpy.context.view_layer.update()
dg = bpy.context.evaluated_depsgraph_get()
snap = sample_world(ms, dg)
rest = {n: v[0] for n, v in snap.items()}
edges = {n: v[1] for n, v in snap.items()}
# 分件资产里脚不一定在第一张网格上：按「DEF-foot.L/R 权重顶点最多」挑，否则 foot_idx=0 直接崩
# （2026-12-10 congyu_sym_animated.glb 踩到 IndexError）。挑不到就报 SKIP，不猜。
def _foot_cnt(m):
    gi = {g.index for g in m.vertex_groups if g.name.startswith("DEF-foot.")}
    if not gi:
        return 0
    return sum(1 for v in m.data.vertices
               if sum(g.weight for g in v.groups if g.group in gi) > 0.5)


cands = [(m, _foot_cnt(m)) for m in ms]
mesh, n_foot_best = max(cands, key=lambda t: t[1])
if n_foot_best == 0:
    print("IK_SKIP no mesh carries DEF-foot weights >0.5")
    write_json(OUT, {'skip': 'no_foot_verts'}, indent=1)
    raise SystemExit(0)
vg = {g.name: g.index for g in mesh.vertex_groups}

def region(idx_bones, thresh=0.5):
    gi = {vg[b] for b in idx_bones if b in vg}
    out = []
    for v in mesh.data.vertices:
        w = sum(g.weight for g in v.groups if g.group in gi)
        if w > thresh:
            out.append(v.index)
    return np.array(out, dtype=np.int64)

S = {"L": "Left", "R": "Right"}
res = {}
for side in ("L", "R"):
    hip = R("thigh", side); shin = R("shin", side); foot = R("foot", side)
    pb_foot = arm.pose.bones[foot]; pb_shin = arm.pose.bones[shin]
    bd = arm.data.bones
    k_rest = math.degrees((bd[shin].head_local - bd[hip].head_local).angle(
        bd[foot].head_local - bd[shin].head_local))
    tgt = bpy.data.objects.new(f"IKT_{side}", None)
    bpy.context.scene.collection.objects.link(tgt)
    tgt.matrix_world = arm.matrix_world @ pb_foot.matrix
    c = pb_shin.constraints.new("IK")
    c.target = tgt; c.chain_count = 2; c.use_tail = True
    if MODE == "copyrot":
        cr = pb_foot.constraints.new("COPY_ROTATION")
        cr.target = tgt; cr.target_space = "WORLD"; cr.owner_space = "WORLD"
    bpy.context.view_layer.update()

    def closure():
        return (arm.matrix_world @ pb_foot.head - tgt.matrix_world.translation).length * 1000.0

    c_rest = closure()
    # 自检闸（文档开头就写了「rest 时闭合应 <0.1mm」但一直没人拦）：rest 闭合超过 0.5mm 说明
    # 目标没落在末端骨上，后面所有读数都是错的。congyu_sym 这类件 rest 闭合 5.975mm、
    # 抬 40mm 后 45.6mm，ratio 0.271 就是这种垃圾读数（2026-12-10）。命中即整侧判 INVALID。
    if LIM.over("ik_accept", "rest_closure_mm", c_rest):
        print("IK", side, json.dumps({"error": "SELFCHECK_FAIL", "closure_rest_mm": round(c_rest, 3)}, ensure_ascii=False))
        res[side] = {"error": "SELFCHECK_FAIL", "closure_rest_mm": round(c_rest, 3)}
        pb_shin.constraints.remove(c)
        if MODE == "copyrot":
            for cc in list(pb_foot.constraints):
                pb_foot.constraints.remove(cc)
        bpy.data.objects.remove(tgt, do_unlink=True)
        clear_pose(arm); bpy.context.view_layer.update()
        continue
    foot_idx = region([foot]); shin_idx = region([shin, foot])
    if len(foot_idx) == 0:
        print("IK", side, json.dumps({"error": "NO_FOOT_VERTS"}, ensure_ascii=False))
        res[side] = {"error": "NO_FOOT_VERTS"}
        continue
    knee_z = (arm.matrix_world @ pb_shin.head).z
    if "--knee" not in argv:
        shin_idx = shin_idx[rest[mesh.name][shin_idx][:, 2] < knee_z - 0.03]
    p_rest = rest[mesh.name][foot_idx]
    base_edges = {}
    for n in rest:
        e = edges[n]
        keep = np.isin(e[:, 0], shin_idx) & np.isin(e[:, 1], shin_idx)
        base_edges[n] = (e[keep], np.linalg.norm(rest[n][e[keep][:, 0]] - rest[n][e[keep][:, 1]], axis=1))

    tgt.location = tgt.location + Vector((0, 0, MM / 1000.0))
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    cur = sample_world(ms, dg, want_edges=False)
    disp = np.linalg.norm(cur[mesh.name][foot_idx] - p_rest, axis=1) * 1000.0
    med = float(np.median(disp)); ratio = med / MM
    pb_hip = arm.pose.bones[hip]
    v1 = (pb_shin.head - pb_hip.head); v2 = (pb_foot.head - pb_shin.head)
    knee_deg = math.degrees(v1.angle(v2))
    l1 = np.concatenate([np.linalg.norm(cur[n][e[:, 0]] - cur[n][e[:, 1]], axis=1)
                         for n, (e, l0) in base_edges.items()])
    l0 = np.concatenate([l0 for (e, l0) in base_edges.values()])
    st = stretch_stats(l0, l1)   # 短边排除 + p99/max 同集合 + 绝对毫米（唯一算法层，见 rigcheck_util）
    if os.environ.get("IK_WORST") == side:
        e_all = np.concatenate([e for (e, _) in base_edges.values()])
        r_all = l1 / np.maximum(l0, 1e-9)
        order = np.argsort(-r_all)[:6]
        gi = {g.index: g.name for g in mesh.vertex_groups}
        for k in order:
            a, b = e_all[k]
            pa = cur[mesh.name][a] * 1000; pbb = cur[mesh.name][b] * 1000
            wa = sorted(((gi[g.group], round(g.weight, 2)) for g in mesh.data.vertices[a].groups), key=lambda t: -t[1])[:2]
            wb = sorted(((gi[g.group], round(g.weight, 2)) for g in mesh.data.vertices[b].groups), key=lambda t: -t[1])[:2]
            print("WORST", round(float(r_all[k]), 2), "l0", round(float(l0[k]) * 1000, 1), "mm",
                  "midz", round(float((pa[2] + pbb[2]) / 2), 1), "midx", round(float((pa[0] + pbb[0]) / 2), 1),
                  "midy", round(float((pa[1] + pbb[1]) / 2), 1), "A", wa, "B", wb)
    if closure() > 5.0:
        # 第二道闸：抬完位移后末端骨离目标 >5mm，说明裸 2 骨 IK 被上层 COPY_TRANSFORMS 覆盖，
        # 脚根本没跟（koharu refit 上 closure 40.279 / ratio 0.085 就是这种）。整侧判 INVALID，
        # 不把这种读数写进台账（2026-12-10）。
        print("IK", side, json.dumps({"error": "IK_OVERRIDDEN", "closure_mm": round(closure(), 3),
                                      "ratio": round(med / MM, 3)}, ensure_ascii=False))
        res[side] = {"error": "IK_OVERRIDDEN", "closure_mm": round(closure(), 3)}
        pb_shin.constraints.remove(c)
        if MODE == "copyrot":
            for cc in list(pb_foot.constraints):
                pb_foot.constraints.remove(cc)
        bpy.data.objects.remove(tgt, do_unlink=True)
        clear_pose(arm); bpy.context.view_layer.update()
        continue
    res[side] = {"foot_verts": int(len(foot_idx)), "shin_foot_edges": int(len(l0)),
                 "closure_rest_mm": round(c_rest, 3), "closure_mm": round(closure(), 3),
                 "ratio": round(ratio, 3), "ratio_minus_1": round(abs(ratio - 1), 3),
                 "disp_med_mm": round(med, 2), "disp_p99_mm": round(float(np.quantile(disp, 0.99)), 2),
                 "stretch_p99": round(st["stretch_p99"], 3),
                 "stretch_max": round(st["stretch_max"], 3),
                 "short_edge_mm": st["short_edge_mm"],
                 "edges_ge_thr": st["edges_ge_thr"],
                 "edges_lt_thr": st["edges_lt_thr"],
                 "abs_max_lt_thr": round(st["abs_max_lt_thr"], 2),
                 "abs_p99_mm": round(st["abs_p99_mm"], 2),
                 "abs_max_mm": round(st["abs_max_mm"], 2),
                 "knee_deg": round(knee_deg - k_rest, 1), "knee_abs_deg": round(knee_deg, 1), "knee_rest_deg": round(k_rest, 1)}
    print("IK", side, json.dumps(res[side], ensure_ascii=False))
    pb_shin.constraints.remove(c)
    if MODE == "copyrot":
        for cc in list(pb_foot.constraints):
            pb_foot.constraints.remove(cc)
    bpy.data.objects.remove(tgt, do_unlink=True)
    clear_pose(arm); bpy.context.view_layer.update()

res["symmetry_ratio"] = round(abs(res["L"]["ratio"] - res["R"]["ratio"]), 3)
res["symmetry_stretch"] = round(abs(res["L"]["stretch_p99"] - res["R"]["stretch_p99"]), 3)
# 台账一律读这一节：双侧取最差、四道一起判（2026-12-10 台账曾只抄 L 侧，6 件误判合格）
res["both"] = dual_worst(res["L"], res["R"])
res["mm"] = MM
res["mode"] = MODE
write_json(OUT, res, indent=1)
print("IK_ACCEPT", json.dumps(res, ensure_ascii=False))
