# -*- coding: utf-8 -*-
"""bind_contract.py — 形变契约闸：不信「权重表」，只信「骨动了，挂它上面的顶点动了没有」。

    blender -b x.blend -P _rigcheck/bind_contract.py -- --out c.json [--bones head,upper_arm_fk.L,...]
                                                        [--deg 10] [--tol-mm 2] [--max-bad-ratio 0.05]

两类判据（互补，覆盖「看一层漏一层」）：
  1. NO_BIND：摆一根骨后，由矩阵变化识别**受影响骨链**；若某件有 ≥50 个顶点（MIN_EXPECT）
     权重挂在这条链上，整件位移却 ≈0 → 该件没绑定（modifier 丢失 / 骨名对不上）。
     少于 50 顶点的小件不参与 NO_BIND（避免零碎饰件噪声）。这一条能抓 a2 那种「全 0 假通过」。
  2. CONTRACT：逐顶点解析预测 pred = Σ w_i · (M_i^pose · M_rest,i^-1) · p，与 depsgraph 实测比。
     预测≠实测（> tol）→ 权重语义与形变不一致（死骨、约束架空、归属错）。

实测对照（2026-12-08）：
  a2  head 链：Body_hair expected 1,551、实测 0 → NO_BIND；契约 18.95 mm/94% → FAIL
  a3  head 链：4,455 顶点，mean 0.0 mm → OK
  生成链路：7,453 顶点，mean 0.067 mm、bad 0% → OK
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import json, os, sys

try:
    import bpy
except ModuleNotFoundError:      # 纯逻辑可单测
    bpy = None
import numpy as np

from infrastructure.reports import reportlib
from tools.rig import assetrules
from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现
try:
    import riglib                    # 探针侧唯一几何内核（2026-08 起 17 个脚本共用）
except ModuleNotFoundError:
    riglib = None

TOL_MM = 2.0
MAX_BAD_RATIO = 0.05
MIN_MOVE_MM = 0.5
MIN_EXPECT = 50
NO_BIND_MOVE_MM = 1.0
DEFAULT_BONES = ("head", "upper_arm_fk.L", "forearm_fk.L", "thigh_fk.L", "spine_fk.002")
_MAT_EPS = 1e-5


def scene_height_mm(meshes):
    """场景高度（世界 z 范围，毫米）。相对阈值的基准：Rigify 假设 1 unit = 1 m、人约 2 units 高；
    本资产不到 1 unit，所以阈值必须按实际身高归一，不能沿用 2 mm 绝对值。"""
    zs = []
    for ob in meshes:
        mw = ob.matrix_world
        for v in ob.data.vertices:
            zs.append((mw @ v.co).z)
    if not zs:
        return 0.0
    return (max(zs) - min(zs)) * 1000.0


MAX_SCENE_MM = 3000.0          # 人形资产（1 unit = 1 m）的合理尺度上限


def mesh_scope_warn(rig, meshes, objs=None):
    """相对阈值的基准集合必须与共享作用域一致：主骨架绑定件、未绑定件、其他骨架件
    三类差异都告警，而不是静默用更小/混入别的骨架的集合算身高。"""
    import sys as _s
    if rig is None:
        return
    try:
        all_objs = list(bpy.data.objects) if objs is None else list(objs)
    except Exception:
        return
    scope = bs.scope_summary(all_objs, arm=rig)
    passed = {o.name for o in meshes}
    expected = {o.name for o in scope["meshes"]}
    parts = []
    missing = sorted(expected - passed)
    extra = sorted(passed - expected)
    if missing:
        parts.append(f"主骨架 {rig.name} 绑定件未纳入 {missing}")
    if extra:
        parts.append(f"非主骨架作用域网格被纳入 {extra}")
    if scope["unbound"]:
        parts.append(f"未绑定网格 {scope['unbound']}")
    if scope["other"]:
        parts.append("其他骨架网格 " + "; ".join(
            "%s(%s)" % (k, ",".join(v)) for k, v in scope["other"].items()))
    if parts:
        print("[warn] tol 基准网格与场景作用域不一致：" + "；".join(parts),
              file=_s.stderr)


def resolve_tol(rules, meshes, abs_override=None, rig=None, objs=None):
    """绝对值优先 → 规则里的绝对 → 规则里的相对（×身高）/ 兜底 TOL_MM。

    相对口径的两道防呆：场景高度上限 + 网格集合同源告警。
    """
    th = (rules or {}).get("thresholds") or {}
    if abs_override is not None:
        return float(abs_override), "cli"
    if th.get("tol_mm") is not None:
        return float(th["tol_mm"]), "rules_abs"
    if th.get("rel_tol"):
        mesh_scope_warn(rig, meshes, objs=objs)
        h = scene_height_mm(meshes)
        if h > MAX_SCENE_MM:
            raise ValueError(f"场景 z 范围 {h:.0f}mm > {MAX_SCENE_MM:.0f}mm，"
                             f"疑似含地板/道具，相对阈值基准失效")
        return max(float(th.get("min_tol_mm", 0.5)), h * float(th["rel_tol"])), "rules_rel"
    return TOL_MM, "default"


def verdict_of(no_bind, samples, bad_ratio, max_bad_ratio=MAX_BAD_RATIO):
    """单探针判词。零样本 = UNTESTED，不是 OK（「没发现错」≠「证明对」）。"""
    if no_bind:
        return "FAIL_NO_BIND"
    if samples == 0:
        return "UNTESTED"
    if bad_ratio > max_bad_ratio:
        return "FAIL_CONTRACT"
    return "OK"


def _mdiff(a, b):
    return riglib.mat_diff(a, b)


def _reset(rig):
    """回 rest。等效于旧版「rotation_mode=XYZ + loc/rot/scale 归零」，交由 riglib 统一。"""
    riglib.clear_pose(rig)
    bpy.context.view_layer.update()


def _mats(rig):
    return riglib.pose_snapshot(rig)


def _eval_co(ob):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    return riglib.world_co(ob, dg)


def _rest_co(ob):
    return riglib.xform(ob.matrix_world, riglib.rest_coords(ob))


def run(rig, meshes, bone="head", deg=10.0, tol_mm=TOL_MM, min_move_mm=MIN_MOVE_MM,
        max_bad_ratio=MAX_BAD_RATIO):
    import math
    ikbak = {}
    for pb in rig.pose.bones:                    # Rigify 默认 IK_FK=0 → FK 骨空转（实测 4 骨/0 形变）
        if 'IK_FK' in pb.keys():
            ikbak[pb.name] = pb['IK_FK']
            pb['IK_FK'] = 1.0
    try:
        return _run_impl(rig, meshes, bone, deg, tol_mm, min_move_mm, max_bad_ratio)
    finally:
        for n, v in ikbak.items():
            rig.pose.bones[n]['IK_FK'] = v
        _reset(rig)


def _run_impl(rig, meshes, bone, deg, tol_mm, min_move_mm, max_bad_ratio):
    import math
    _reset(rig)
    rest_mats = {n: rig.data.bones[n].matrix_local.copy() for n in rig.pose.bones.keys()}
    rest_pose = _mats(rig)
    rest_co = {ob.name: _rest_co(ob) for ob in meshes}
    rig.pose.bones[bone].rotation_euler = (0, 0, math.radians(deg))
    bpy.context.view_layer.update()
    pose_pose = _mats(rig)
    act_co = {ob.name: _eval_co(ob) for ob in meshes}
    # 受影响骨链 = 矩阵真的变了的骨
    affected = {n for n in pose_pose if _mdiff(pose_pose[n], rest_pose[n]) > _MAT_EPS}
    deform = {b.name for b in rig.data.bones if b.use_deform}
    deform_affected = len([n for n in affected if n in deform])
    mw_inv = np.array(rig.matrix_world.inverted())
    no_bind = []
    errs = []
    for ob in meshes:
        me = ob.data
        exp, moved = 0, 0
        gname = lambda gi: ob.vertex_groups[gi].name
        for vi, v in enumerate(me.vertices):
            gs = [(gname(g.group), float(g.weight)) for g in v.groups if g.weight > 1e-6]
            if not gs:
                continue
            if not any(n in affected for n, _ in gs):
                continue
            exp += 1
            d_mm = float(np.abs(act_co[ob.name][vi] - rest_co[ob.name][vi]).max()) * 1000
            if d_mm > NO_BIND_MOVE_MM:
                moved += 1
            # 契约（只对确实该动的顶点）
            p = mw_inv @ np.append(rest_co[ob.name][vi], 1.0)
            pred = np.zeros(3)
            wsum = 0.0
            for n, w in gs:
                if n not in pose_pose:
                    pred += w * p[:3]
                    wsum += w
                    continue
                d = np.array(pose_pose[n] @ rest_mats[n].inverted())
                pred += w * (d @ p)[:3]
                wsum += w
            pred = pred / wsum if wsum > 1e-9 else p[:3]
            move_mm = float(np.abs(pred - p[:3]).max()) * 1000
            if move_mm < min_move_mm:
                continue
            errs.append(float(np.abs(pred - (mw_inv @ np.append(act_co[ob.name][vi], 1.0))[:3]).max()) * 1000)
        if exp >= MIN_EXPECT and moved == 0:
            no_bind.append({"mesh": ob.name, "expected": exp, "moved": 0})
    errs = np.array(errs) if errs else np.zeros(0)
    samples = int(len(errs))
    mean_mm = float(errs.mean()) if samples else 0.0
    p95 = float(np.percentile(errs, 95)) if samples else 0.0
    max_mm = float(errs.max()) if samples else 0.0
    bad = int((errs > tol_mm).sum()) if samples else 0
    ratio = bad / samples if samples else 0.0
    v = verdict_of(no_bind, samples, ratio, max_bad_ratio)
    if deform_affected == 0:                     # 摆这根骨不动任何形变骨 → 通道无效，不算通过
        v = "SKIP_NO_DEFORM"
    return {
        "verdict": v,
        "bone": bone, "deg": deg, "affected_bones": len(affected), "deform_affected": deform_affected,
        "no_bind": no_bind, "samples": samples,
        "mean_mm": round(mean_mm, 3), "p95_mm": round(p95, 3), "max_mm": round(max_mm, 3),
        "bad": bad, "bad_ratio": round(ratio, 4), "tol_mm": tol_mm,
    }


from core.scene_boot import pick_largest_armature  # noqa: E402
_SKIP_PRE = ("DEF-", "ORG-", "MCH-", "VIS-", "WGT-", "VIS_")


def _used_deform(rig, meshes):
    used = set()
    for ob in meshes:
        for v in ob.data.vertices:
            for g in v.groups:
                if g.weight > 1e-4:
                    used.add(ob.vertex_groups[g.group].name)
    return {n for n in used if n in rig.data.bones and rig.data.bones[n].use_deform}


def coverage_candidates(names):
    """控制骨候选（纯函数）：排除 DEF-/ORG-/MCH-/VIS-/WGT- 等实现骨，其余全试。

    旧实现只认 `_fk|_ik|...` 正则名，root/torso/chest/pelvis 等自定义控制器永远不试，
    驱动这些控制骨的形变骨会被误判 uncovered（false FAIL）。
    """
    return [n for n in names if not str(n).startswith(_SKIP_PRE)]


def run_coverage(rig, meshes, deg=10.0):
    """覆盖矩阵：每根能用到的形变骨，是否至少有一根非实现骨能真正驱动它。"""
    import math
    deform = {b.name for b in rig.data.bones if b.use_deform}
    used = _used_deform(rig, meshes)
    cands = coverage_candidates([b.name for b in rig.data.bones])
    ikbak = {}
    for pb in rig.pose.bones:
        if 'IK_FK' in pb.keys():
            ikbak[pb.name] = pb['IK_FK']
    covered = set()
    channel_log = []
    try:
        for c in cands:
            for n, v in ikbak.items():
                rig.pose.bones[n]['IK_FK'] = 1.0
            _reset(rig)
            rest = _mats(rig)
            rig.pose.bones[c].rotation_euler = (0, 0, math.radians(deg))
            bpy.context.view_layer.update()
            pose = _mats(rig)
            aff = {n for n in pose if _mdiff(pose[n], rest[n]) > _MAT_EPS} & deform
            if aff:
                covered |= aff
                channel_log.append({"bone": c, "def_hit": len(aff)})
    finally:
        for n, v in ikbak.items():
            rig.pose.bones[n]['IK_FK'] = v
        _reset(rig)
    uncovered = sorted(used - covered)
    return {
        "verdict": "FAIL_UNCOVERED" if uncovered else "OK",
        "used_deform": len(used), "covered_deform": len(covered & used),
        "uncovered": uncovered, "channels": len(channel_log),
        "channels_with_def": channel_log[:12],
    }


# 这些判词表示「这条探针没产出有效读数」，不算证据。
SKIP_VERDICTS = ("SKIP_NO_BONE", "SKIP_NO_DEFORM", "UNTESTED")


def effective_results(results):
    """有有效读数的探针（OK / FAIL_*）。"""
    return [r for r in results if r.get("verdict") not in SKIP_VERDICTS]


def batch_verdict(results):
    """整批判词（纯函数）：FAIL > UNTESTED（零有效证据）> PASS_WITH_LIMITS（探针缺）> OK。"""
    if any(str(r.get("verdict", "")).startswith("FAIL") for r in results):
        return "FAIL"
    eff = effective_results(results)
    if not eff:
        return "UNTESTED"
    if len(eff) < len(results):
        return "PASS_WITH_LIMITS"
    return "OK"


def batch_coverage_counts(results):
    """批量覆盖计数（纯函数）：covered 只数有效探针（OK/FAIL_*），不把 SKIP/UNTESTED 混进去。"""
    eff = effective_results(results)
    return {"covered": len(eff), "with_bone": len(functional_all(results)),
            "skipped": len(results) - len(eff)}


def run_batch(rig, meshes, bones=DEFAULT_BONES, deg=10.0, **kw):
    results = []
    for b in bones:
        if b not in rig.pose.bones:
            results.append({"bone": b, "verdict": "SKIP_NO_BONE"})
            continue
        r = run(rig, meshes, bone=b, deg=deg, **kw)
        results.append(r)
    _reset(rig)
    fails = [r for r in results if str(r.get("verdict", "")).startswith("FAIL")]
    cnt = batch_coverage_counts(results)
    return {
        "verdict": batch_verdict(results),
        "fails": [{"bone": r["bone"], "verdict": r["verdict"]} for r in fails],
        "bones": results,
        "covered": cnt["covered"],
        "covered_with_bone": cnt["with_bone"],
        "covered_effective": cnt["covered"],
        "skipped": cnt["skipped"],
        "no_deform_channels": [r["bone"] for r in results if r.get("verdict") == "SKIP_NO_DEFORM"],
    }


def functional_all(results):
    return [r for r in results if r.get("verdict") != "SKIP_NO_BONE"]


def main(argv=None):
    argv = argv if argv is not None else sys.argv
    args = argv[argv.index("--") + 1:] if "--" in argv else []

    def kv(k, d=None):
        return args[args.index(k) + 1] if k in args else d

    out = kv("--out")
    rules = assetrules.load(kv("--rules"))
    th = (rules or {}).get("thresholds", {})
    bones = tuple(x.strip() for x in kv("--bones", ",".join(
        (rules or {}).get("chains") or DEFAULT_BONES)).split(",") if x.strip())
    deg = float(kv("--deg", 10.0))
    meshes_sel = kv("--mesh")
    do_coverage = "--coverage" in args
    objs = list(bpy.data.objects)
    rig = bs.pick_primary_armature(objs) or pick_largest_armature()
    scope = bs.scope_summary(objs, arm=rig)
    meshes = [o for o in scope["meshes"]
              if not meshes_sel or o.name in meshes_sel.split(",")]
    tol, _tol_src = resolve_tol(
        rules, meshes, float(kv("--tol-mm")) if "--tol-mm" in args else None,
        rig=rig, objs=objs)
    _errs = assetrules.validate(rules, [b.name for b in rig.data.bones])
    if _errs:
        reportlib.emit("BIND_CONTRACT", {"verdict": "FAIL_BAD_RULES", "errors": _errs}, out)
        return 2
    res = (run_coverage(rig, meshes, deg=deg) if do_coverage
           else run_batch(rig, meshes, bones=bones, deg=deg, tol_mm=tol))
    reportlib.emit("BIND_CONTRACT", res, out)
    if res["verdict"] in ("OK", "PASS_WITH_LIMITS"):
        return 0
    return 2 if res["verdict"] == "UNTESTED" else 1


if __name__ == "__main__":
    sys.exit(main())
