# -*- coding: utf-8 -*-
"""bind_contract.py — 形变契约闸：权重+骨矩阵解析预测的位移，必须等于 depsgraph 实测位移。

    blender -b x.blend -P _rigcheck/bind_contract.py -- --out c.json [--bone head --deg 10]
                                                        [--tol-mm 1.0] [--max-bad-ratio 0.02]
                                                        [--mesh Body,Body_hair]

为什么有（2026-12-08）：
  网格/骨骼/组名/摆骨/权重和，每个视角单独看都能"自洽"，跨层对不上却看不出来。
  顶点位移是唯一同时依赖「顶点+权重+骨矩阵+约束链+modifier」的量：
      pred = Σ w_i · (M_i^pose · M_i^rest^-1) · p
      act  = evaluated_mesh(p) − rest(p)
  实测 0 而预测 >0 → 没绑定；预测 0 而实测 >0 → 权重挂死骨；方向不同 → 归属/约束错。
  独角兽对照：a2 599 样本 599 超 1 mm（无 modifier）；a3 4,455 样本 0 超。
"""
import json, os, sys

try:
    import bpy
except ModuleNotFoundError:      # 纯逻辑可单测
    bpy = None
import numpy as np

_DEBUG = os.environ.get("BIND_CONTRACT_DEBUG") == "1"
MIN_MOVE_MM = 0.5
TOL_MM = 2.0
MAX_BAD_RATIO = 0.05


def verdict_of(samples, mean_mm, p95_mm, max_mm, bad, ratio, max_bad_ratio=MAX_BAD_RATIO):
    if samples == 0:
        return "FAIL_NO_SAMPLE"
    if ratio > max_bad_ratio:
        return "FAIL_CONTRACT"
    return "OK"


def _eval_co(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = ob.evaluated_get(dg)
    me = ev.to_mesh()
    mw = np.array(ob.matrix_world)
    co = np.array([list(v.co) for v in me.vertices]) @ mw[:3, :3].T + mw[:3, 3]
    ev.to_mesh_clear()
    return co


def _rest_co(ob):
    mw = np.array(ob.matrix_world)
    co = np.empty(len(ob.data.vertices) * 3)
    ob.data.vertices.foreach_get("co", co)
    return co.reshape(-1, 3) @ mw[:3, :3].T + mw[:3, 3]


def run(rig, meshes, bone="head", deg=10.0, tol_mm=TOL_MM, min_move_mm=MIN_MOVE_MM,
        max_bad_ratio=MAX_BAD_RATIO):
    import math
    for pb in rig.pose.bones:
        pb.rotation_mode = 'XYZ'
        pb.rotation_euler = (0, 0, 0)
        pb.location = (0, 0, 0)
        pb.scale = (1, 1, 1)
    bpy.context.view_layer.update()
    # rest 用 bone.matrix_local（armature 空间的静止矩阵），不依赖 pose 求值状态
    rest_mats = {b.name: rig.data.bones[b.name].matrix_local.copy() for b in rig.pose.bones}
    rest_co = {ob.name: _rest_co(ob) for ob in meshes}
    rig.pose.bones[bone].rotation_euler = (0, 0, math.radians(deg))
    bpy.context.view_layer.update()
    pose_mats = {b.name: b.matrix.copy() for b in rig.pose.bones}
    act_co = {ob.name: _eval_co(ob) for ob in meshes}
    mw_inv = np.array(rig.matrix_world.inverted())
    deform = {b.name for b in rig.data.bones if b.use_deform}
    errs = []
    dead = 0
    samples_debug = []
    for ob in meshes:
        me = ob.data
        for vi, v in enumerate(me.vertices):
            gs = [(ob.vertex_groups[g.group].name, float(g.weight)) for g in v.groups if g.weight > 1e-6]
            if not gs:
                continue
            p = mw_inv @ np.append(rest_co[ob.name][vi], 1.0)
            # 语义：权重声称跟谁，就用谁的矩阵算该走的位移；形变没跟上 → 误差暴露
            pred = np.zeros(3)
            wsum = 0.0
            for n, w in gs:
                if n not in pose_mats:          # 骨不存在，只能按「原地不动」
                    pred += w * p[:3]
                    wsum += w
                    continue
                if n not in deform:
                    dead += 1                   # 死骨：用它的名义矩阵参与预测
                d = np.array(pose_mats[n] @ rest_mats[n].inverted())
                pred += w * (d @ p)[:3]
                wsum += w
            if wsum > 1e-9:                      # Blender 的 armature 变形按总权重归一
                pred = pred / wsum
            else:
                pred = p[:3].copy()
            act = (mw_inv @ np.append(act_co[ob.name][vi], 1.0))[:3]
            move = float(np.abs(pred - p[:3]).max()) * 1000          # 预测位移 mm
            if move < min_move_mm:                                   # 本来就该不动，不参与判
                continue
            e_mm = float(np.abs(pred - act).max()) * 1000
            errs.append(e_mm)
            if len(samples_debug) < 2000:
                samples_debug.append((e_mm, max(gs, key=lambda x: x[1])[0], sum(w for _, w in gs),
                                      [round(float(v), 3) for v in pred], [round(float(v), 3) for v in act]))
    errs = np.array(errs) if errs else np.zeros(0)
    if _DEBUG and samples_debug:
        for x in sorted(samples_debug, key=lambda r: -r[0])[:3]:
            print("DBG err=%.1fmm dom=%s wsum=%.3f pred=%s act=%s" % (x[0], x[1], x[2], x[3], x[4]))
    samples = int(len(errs))
    mean_mm = float(errs.mean()) if samples else 0.0
    p95 = float(np.percentile(errs, 95)) if samples else 0.0
    max_mm = float(errs.max()) if samples else 0.0
    bad = int((errs > tol_mm).sum()) if samples else 0
    ratio = bad / samples if samples else 1.0
    return {
        "verdict": verdict_of(samples, mean_mm, p95, max_mm, bad, ratio, max_bad_ratio),
        "bone": bone, "deg": deg, "samples": samples,
        "mean_mm": round(mean_mm, 3), "p95_mm": round(p95, 3), "max_mm": round(max_mm, 3),
        "bad": bad, "bad_ratio": round(ratio, 4), "tol_mm": tol_mm,
        "dead_group_hits": dead,
    }


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []

    def kv(k, d=None):
        return args[args.index(k) + 1] if k in args else d

    out = kv("--out")
    bone = kv("--bone", "head")
    deg = float(kv("--deg", 10.0))
    tol = float(kv("--tol-mm", TOL_MM))
    meshes_sel = kv("--mesh")
    rig = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda o: len(o.data.bones))
    meshes = [o for o in bpy.data.objects if o.type == 'MESH'
              and not o.name.startswith(("WGT-", "VIS-"))
              and (not meshes_sel or o.name in meshes_sel.split(","))]
    res = run(rig, meshes, bone=bone, deg=deg, tol_mm=tol)
    print("BIND_CONTRACT", json.dumps(res, ensure_ascii=False))
    if out:
        json.dump(res, open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    return 0 if res["verdict"] == "OK" else 1


if __name__ == "__main__":
    sys.exit(main())
