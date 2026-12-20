# -*- coding: utf-8 -*-
"""uv_weld_orch.py — 增量缝焊主流程状态、预对齐闭环、接受/拒绝与公共入口。"""
import collections
import numpy as np
from dataclasses import replace
from tools.uv.uv_weld_topology import _pairs_vt, facade_attr, region_geodesic_rings, simulate_weld_topology
from tools.uv.uv_weld_metrics import (
    _distortion,
    _distortion_within_limit,
    _legal_on_faces,
    _rounded_distortion,
    _triangles,
)
from tools.uv.uv_weld_rigid import rigid_prealign_uv
from tools.uv.uv_weld_local import solve_local_uv
from tools.uv.uv_weld_closure import (
    _ClosureContext,
    _try_exact_closure_modes,
    _try_repair_exact_merge,
    normalize_seam_weld_options,
)


_NoAcceptState = collections.namedtuple(
    "_NoAcceptState",
    "rejected cur_rings max_rings last_code pre_gap0_max pre_gap_max rest_dist distortion_tol")


_FinalClosureInputs = collections.namedtuple(
    "_FinalClosureInputs",
    "cur_best work_uv cur_dist rest_dist accepted distortion_tol")


def _record_closure_choice(report, result, base=None):
    """把最终采用的精确闭合结果写回 report，统一 mode/relaxed/base 口径。"""
    report["final_closure_mode"] = result["mode"]
    if base is not None:
        report["final_closure_base"] = base
    if result.get("relaxed"):
        report["final_closure_relaxed"] = True
        report["final_closure_relax_alpha"] = result.get("relax_alpha")


def _prepare_weld_state(mesh, pairs, report):
    """记录原始合法性基线并校验焊接拓扑；返回 (all_faces, 失败响应或 None)。"""
    V, orig, F, FT = mesh
    all_faces = list(range(len(F)))
    orig_ok, orig_info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, orig, F, FT, all_faces)
    report["original_legal"] = bool(orig_ok)
    report["original_audit"] = orig_info
    if not orig_ok:
        # 原始非法则不做任何“修复式”冒险；由调用方对 A0/A1/A2 暴露
        report["status"] = "REJECT_ORIGINAL_INVALID"
        report["reason"] = "original_uv_not_legal"
        return None, {"status": report["status"], "VT": orig.copy(),
                      "FT": [list(x) for x in FT], "report": report}
    if pairs:
        topo = simulate_weld_topology(F, FT, pairs)
        report["topology"] = topo
        if not topo["ok"]:
            report["status"] = "REJECT_TOPOLOGY"
            report["reason"] = topo["reason"]
            return None, {"status": report["status"], "VT": orig.copy(),
                          "FT": [list(x) for x in FT], "report": report}
    else:
        report["topology"] = {"ok": True, "reason": "no_seam_pairs"}
    return all_faces, None


def _run_zero_cut_control(mesh, report, opts):
    """零切缝修改对照：不闭合任何切口，但真实走一次求解器并保持逐值不动点。"""
    V, orig, F, FT = mesh
    all_faces = list(range(len(F)))
    n_vt = len(orig)
    cand = solve_local_uv(orig, orig, F, FT, list(range(n_vt)), seam_pairs=[], seam_strength=0.0,
                          preserve=opts.preserve, arap_weight=opts.arap_weight,
                          iterations=opts.iterations)
    ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(V, cand, F, FT, all_faces)
    delta = float(np.max(np.abs(cand - orig))) if n_vt else 0.0
    report["control_audit"] = info
    report["control_delta_max"] = delta
    if not ok:
        report["status"] = "REJECT_FLIP" if info.get("flipped") or info.get("degenerate") else "REJECT_OVERLAP"
        report["reason"] = "zero_cut_control_destroyed_original_uv"
        return {"status": report["status"], "VT": orig.copy(),
                "FT": [list(x) for x in FT], "report": report}
    report["status"] = "LEGAL_UNCHANGED" if delta < 1e-8 else "LEGAL_OPTIMIZED"
    report["reason"] = "no_seam_pairs_solver_control"
    # 不动点数值噪声归零：对照必须逐值保持原合法初值
    return {"status": report["status"], "VT": (orig.copy() if delta < 1e-8 else cand),
            "FT": [list(x) for x in FT], "report": report}


def _try_prealign_exact_closure(ctx, work_uv, report, pre, distortion_tol):
    """预对齐基态直接尝试精确闭合；成功即返回完整 WELDED 响应。"""
    pre_info, pre_gap0_max, pre_gap_max, rings, rest_dist = pre
    if pre_info.get("accepted_alpha", 0.0) <= 0.0:
        return None
    closure_res, _closure_options, snap_modes, first_snap = _try_exact_closure_modes(
        ctx, work_uv, rest_dist, distortion_tol, record_distortion=True)
    if closure_res is None:
        # 记录 mean 口径供已有报告/测试读取
        report["prealign_snap"] = {
            "legal": bool(first_snap["ok"]),
            "distortion_ok": bool(first_snap["distortion_ok"]),
            "gap_before_merge": round(pre_gap_max, 8),
            "distortion": _rounded_distortion(first_snap["dist"]),
            "closed_modes_tried": snap_modes,
        }
        return None
    mode = closure_res["mode"]
    report["prealign_snap"] = {
        "legal": True, "distortion_ok": True,
        "gap_before_merge": round(pre_gap_max, 8),
        "closure_mode": mode,
        "closed_modes_tried": snap_modes,
        "distortion": _rounded_distortion(closure_res["dist"]),
    }
    if closure_res.get("relaxed"):
        report["prealign_snap"]["relaxed"] = True
        report["prealign_snap"]["relax_alpha"] = closure_res["relax_alpha"]
        report["final_closure_relaxed"] = True
        report["final_closure_relax_alpha"] = closure_res["relax_alpha"]
    report["status"] = "WELDED"
    report["reason"] = ("rigid_prealign_closed_relaxed_and_legal"
                        if closure_res.get("relaxed")
                        else "rigid_prealign_snap_closed_and_legal")
    _record_closure_choice(report, closure_res)
    report["rings_used"] = (None if rings is None else max(1, int(rings)))
    report["seam_uv_gap_initial"] = round(pre_gap0_max, 8)
    report["seam_uv_gap_before_merge"] = round(pre_gap_max, 8)
    report["accepted_steps"] = 0
    report["accepted_increments"] = []
    report["rejected"] = []
    report["distortion_before"] = _rounded_distortion(rest_dist)
    report["distortion_after"] = dict(report["prealign_snap"]["distortion"])
    report["final_audit"] = closure_res["info"]
    report["final_distortion"] = dict(report["prealign_snap"]["distortion"])
    report["final_legal"] = True
    return {"status": "WELDED", "VT": closure_res["uv"],
            "FT": closure_res["ft"], "report": report}


def _check_increment_candidate(ctx, cand_uv, prev_uv, prev_dist, distortion_tol):
    ok, info = facade_attr("tools.uv.uv_incremental_weld", "_legal_on_faces", _legal_on_faces)(ctx.V, cand_uv, ctx.F, ctx.FT, ctx.all_faces)
    if not ok:
        if info.get("overlaps", 0):
            return False, "REJECT_OVERLAP", info
        if info.get("flipped", 0) or info.get("degenerate", 0) or info.get("mixed", 0):
            return False, "REJECT_FLIP", info
        return False, "REJECT_LEGAL", info
    d = _distortion(cand_uv, ctx.orig, ctx.tris)
    # 畸变不退化：允许切口闭合带来有限的局部畸变，但 p99/最大边拉伸不得超出
    # 「上一合法状态 + 容差」且带有绝对上限；超过则拒绝这一步。
    if not _distortion_within_limit(d, prev_dist, distortion_tol):
        return False, "REJECT_DISTORTION", {"distortion": d, "prev": prev_dist}
    return True, "OK", {"distortion": d}


def _try_increment_step(ctx, cur_best, cur_dist, cand, limits):
    """可行线搜索：只接受相对当前 best 合法且不退化的一步，重叠/翻转时减半重试。"""
    distortion_tol, max_alpha_steps = limits
    alpha = 1.0
    step_info = None
    step_code = None
    for _ in range(max(1, int(max_alpha_steps))):
        trial = cur_best + alpha * (cand - cur_best)
        ok, code, info = _check_increment_candidate(
            ctx, trial, cur_best, cur_dist, distortion_tol)
        if ok:
            return True, trial, info, "OK", alpha
        step_info = info
        step_code = code
        if code in ("REJECT_OVERLAP", "REJECT_FLIP"):
            # 不把线搜索的中间失败当成最终失败；缩小步长再试
            alpha *= 0.5
            continue
        break
    return False, cur_best, step_info, step_code, alpha


def _handle_no_accepted(ctx, bases, report, state):
    """全程无接受步：先尝试扩大 rings，再独立尝试逐接缝组精确闭合。"""
    cur_best, work_uv, cur_dist = bases
    rejected = state.rejected
    if (state.last_code in ("REJECT_OVERLAP", "REJECT_FLIP", "REJECT_DISTORTION")
            and state.cur_rings is not None
            and (state.max_rings is None or state.cur_rings < state.max_rings)):
        cur_rings = min((state.max_rings if state.max_rings is not None else state.cur_rings * 2),
                        state.cur_rings * 2)
        report["expanded"] += 1
        report["expand_reason"] = state.last_code
        report["rejected"] = rejected
        return "expand", cur_rings
    # 解耦：局部 ARAP 没有任何可接受步，不代表精确闭合不可行。work_uv 仍是
    # 通过合法性审计的刚体预对齐基态；直接对基态尝试逐接缝组精确闭合，
    # 避免“ARAP 不接受步”把后续本可合法的拓扑合并一并否决。
    repair_res, repair_options = _try_repair_exact_merge(
        ctx, cur_best, work_uv, cur_dist, state.distortion_tol)
    if repair_res is not None:
        report["status"] = "WELDED"
        report["reason"] = "seam_closed_and_legal"
        report["rings_used"] = state.cur_rings
        report["accepted_steps"] = 0
        report["accepted_increments"] = []
        report["rejected"] = rejected
        report["seam_uv_gap_initial"] = round(state.pre_gap0_max, 8)
        report["seam_uv_gap_before_merge"] = round(state.pre_gap_max, 8)
        report["distortion_before"] = _rounded_distortion(state.rest_dist)
        report["distortion_after"] = _rounded_distortion(repair_res["dist"])
        _record_closure_choice(report, repair_res)
        report["final_closure_options"] = repair_options
        report["final_audit"] = repair_res["info"]
        report["final_distortion"] = _rounded_distortion(repair_res["dist"])
        report["final_legal"] = True
        return "result", {"status": "WELDED", "VT": repair_res["uv"],
                          "FT": repair_res["ft"], "report": report}
    report["final_closure_options"] = repair_options
    report["status"] = state.last_code or "REJECT_DISTORTION"
    report["reason"] = "all_increments_rejected"
    report["final_legal"] = False
    report["final_audit"] = rejected[-1].get("info") if rejected else None
    report["rejected"] = rejected
    return "result", {"status": report["status"], "VT": ctx.orig.copy(),
                      "FT": [list(x) for x in ctx.FT], "report": report}


def _select_final_closure(ctx, inp):
    """最终精确闭合：snap 模式 → 逐组修复 → 预对齐基态独立修复。"""
    closure_res, final_options, _closure_modes, first_snap = _try_exact_closure_modes(
        ctx, inp.cur_best, inp.cur_dist, inp.distortion_tol, record_distortion=False)
    selected = closure_res
    base = None
    if closure_res is not None:
        merged_uv, new_FT = closure_res["uv"], closure_res["ft"]
        final_ok, final_info = True, closure_res["info"]
        final_dist, final_dist_ok = closure_res["dist"], True
    else:
        merged_uv, new_FT = first_snap["uv"], first_snap["ft"]
        final_ok, final_info = first_snap["ok"], first_snap["info"]
        final_dist, final_dist_ok = first_snap["dist"], first_snap["distortion_ok"]
    if not (final_ok and final_dist_ok):
        # 逐接缝组独立选目标坐标：全局 first/last/mean 仍失败时，不同接缝组可能需要
        # 不同侧的代表点；修复后仍走同一完整合法性 + 畸变上限检查。
        repair_res, repair_options = _try_repair_exact_merge(
            ctx, inp.cur_best, inp.work_uv, inp.cur_dist, inp.distortion_tol)
        final_options.extend(repair_options)
        if repair_res is not None:
            selected = repair_res
            merged_uv, new_FT = repair_res["uv"], repair_res["ft"]
            final_ok, final_info = True, repair_res["info"]
            final_dist, final_dist_ok = repair_res["dist"], True
        elif inp.accepted:
            # 再解耦一层：局部 ARAP 可能把形状带到一个“当前最好解无法精确闭合”
            # 的状态，而刚体预对齐基态 work_uv 本身合法且可能直接精确闭合；
            # 两个基态独立评估，畸变预算分别以各自合法基态参考。
            alt_res, alt_options = _try_repair_exact_merge(
                ctx, inp.work_uv, inp.work_uv, inp.rest_dist, inp.distortion_tol)
            final_options.extend(alt_options)
            if alt_res is not None:
                selected = alt_res
                base = "prealign_work_uv"
                merged_uv, new_FT = alt_res["uv"], alt_res["ft"]
                final_ok, final_info = True, alt_res["info"]
                final_dist, final_dist_ok = alt_res["dist"], True
    return {
        "result": selected, "base": base, "uv": merged_uv, "ft": new_FT,
        "ok": final_ok, "info": final_info, "dist": final_dist,
        "dist_ok": final_dist_ok, "options": final_options,
    }


def _handle_final_rejection(ctx, report, choice, ring_state):
    """最终精确闭合仍失败：先扩环重试，不能再扩时按重叠/翻转/畸变收口。"""
    cur_rings, max_rings = ring_state
    if cur_rings is not None and (max_rings is None or cur_rings < max_rings):
        next_rings = min((max_rings if max_rings is not None else cur_rings * 2), cur_rings * 2)
        report["expanded"] += 1
        report["expand_reason"] = ("final_overlap_or_flip"
                                   if not choice["ok"] else "final_distortion")
        return "expand", next_rings
    if not choice["ok"]:
        report["status"] = ("REJECT_FLIP"
                             if choice["info"].get("flipped") or choice["info"].get("degenerate")
                             else "REJECT_OVERLAP")
        report["reason"] = "final_weld_not_legal"
        return "result", {"status": report["status"], "VT": ctx.orig.copy(),
                          "FT": [list(x) for x in ctx.FT], "report": report}
    report["status"] = "REJECT_DISTORTION"
    report["reason"] = "final_weld_distortion_exceeds_limit"
    return "result", {"status": report["status"], "VT": ctx.orig.copy(),
                      "FT": [list(x) for x in ctx.FT], "report": report}


def _incremental_seam_weld_impl(V, VT, F, FT, seam_pairs, opts):
    V = np.asarray(V, float) if V is not None else None
    orig = np.asarray(VT, float).copy()
    F = [[int(x) for x in f] for f in F]
    FT = [[int(x) for x in f] for f in FT]
    pairs = _pairs_vt(seam_pairs)
    report = {
        "rings_initial": (None if opts.rings is None else int(opts.rings)),
        "rings_used": None, "expanded": 0,
        "pairs": len(pairs), "accepted_steps": 0, "rejected": [],
        "status": "UNCHANGED", "reason": "",
        "restoration": None,
    }

    # 原始合法性基线 / 焊接拓扑校验
    all_faces, error_response = _prepare_weld_state((V, orig, F, FT), pairs, report)
    if error_response is not None:
        return error_response
    if not pairs:
        return _run_zero_cut_control((V, orig, F, FT), report, opts)

    # 接缝种子与拓扑参考量
    seeds = sorted({t for p in pairs for t in p})
    tris = _triangles(F, FT)
    rest_dist = _distortion(orig, orig, tris)
    closure_ctx = _ClosureContext(V, F, FT, orig, tris, all_faces, pairs)
    # 若切口两侧是被布局拉开的不同 UV 岛，先做刚体平移预对齐（不改局部形状、仍走合法性检查）
    work_uv, pre_info = rigid_prealign_uv(
        V, orig, F, FT, pairs, all_faces=all_faces, alpha_refine=opts.prealign_refine)
    if pre_info.get("accepted_alpha", 0.0) <= 0.0:
        work_uv = orig.copy()
    pre_gap_max = max(float(np.linalg.norm(work_uv[a] - work_uv[b])) for a, b in pairs)
    pre_gap0_max = max(float(np.linalg.norm(orig[a] - orig[b])) for a, b in pairs)
    # 刚体预对齐已把切缝压到数值零：直接进入精确合并复核，避免零间隙附近的数值抖动误判重叠
    pre_closed = bool(pre_info.get("accepted_alpha", 0.0) > 0.0
                      and pre_gap_max <= max(1e-9, 1e-5 * pre_gap0_max))
    pre_info["preclosed"] = pre_closed
    report["rigid_prealign"] = pre_info

    # 刚体预对齐候选本身已通过全局合法性审计：先直接尝试精确合并（两侧取平均并合并 VT）。
    # 许多真实岛对只差很小的边界离散误差，局部 ARAP 的 preserve 项反而会把边界拉回旧位置；
    # 直接 snap 若仍合法且畸变在预算内，就是零额外变形的严格闭合解。
    pre_result = _try_prealign_exact_closure(
        closure_ctx, work_uv, report,
        (pre_info, pre_gap0_max, pre_gap_max, opts.rings, rest_dist), opts.distortion_tol)
    if pre_result is not None:
        return pre_result

    cur_rings = None if opts.rings is None else max(1, int(opts.rings))
    max_rings = opts.max_rings if opts.max_rings is not None else (8 if cur_rings is not None else None)

    while True:
        rm = region_geodesic_rings(F, FT, seeds, cur_rings)
        movable = [v for v in rm]
        report["rings_used"] = cur_rings
        # 若区域包含连通片全部节点，frozen 为空：preserve 项充当平移锚
        cur_best = work_uv.copy()
        cur_dist = rest_dist
        accepted = []
        rejected = []
        for strength in (() if pre_closed else opts.increments):
            cand = solve_local_uv(cur_best, work_uv, F, FT, movable, seam_pairs=pairs,
                                  seam_strength=float(strength),
                                  preserve=opts.preserve, arap_weight=opts.arap_weight,
                                  iterations=opts.iterations)
            step_ok, step_uv, step_info, step_code, alpha = _try_increment_step(
                closure_ctx, cur_best, cur_dist, cand,
                (opts.distortion_tol, opts.max_alpha_steps))
            if step_ok:
                cur_best = step_uv
                cur_dist = step_info["distortion"]
                accepted.append({"strength": float(strength), "alpha": alpha})
            else:
                rejected.append({"strength": float(strength), "code": step_code, "info": step_info})
        # accepted 内是否已把 seam 距离收够；如果全程无接受：
        if not accepted and not pre_closed:
            last_code = rejected[-1].get("code") if rejected else None
            action, payload = _handle_no_accepted(
                closure_ctx, (cur_best, work_uv, cur_dist), report,
                _NoAcceptState(rejected, cur_rings, max_rings, last_code,
                               pre_gap0_max, pre_gap_max, rest_dist, opts.distortion_tol))
            if action == "expand":
                cur_rings = payload
                continue
            return payload

        # 记录本环数下的求解状态
        seam_before = max(float(np.linalg.norm(orig[a] - orig[b])) for a, b in pairs)
        seam_gap = max(float(np.linalg.norm(cur_best[a] - cur_best[b])) for a, b in pairs)
        report["seam_uv_gap_initial"] = round(seam_before, 8)
        report["seam_uv_gap_before_merge"] = round(seam_gap, 8)
        report["accepted_steps"] = len(accepted)
        report["accepted_increments"] = accepted
        report["rejected"] = rejected
        report["distortion_before"] = _rounded_distortion(rest_dist)
        report["distortion_after"] = _rounded_distortion(cur_dist)

        # 最终真正消除切缝：精确合并 vt ID，并令两侧 UV 完全相等。
        # 四种代表坐标 + 合法但超预算时的闭缝松弛，统一走同一合法性/畸变门槛。
        choice = _select_final_closure(
            closure_ctx, _FinalClosureInputs(cur_best, work_uv, cur_dist, rest_dist,
                                             accepted, opts.distortion_tol))
        if choice["result"] is not None:
            _record_closure_choice(report, choice["result"], choice["base"])
        report["final_closure_options"] = choice["options"]
        report["final_audit"] = choice["info"]
        report["final_distortion"] = _rounded_distortion(choice["dist"])
        report["final_legal"] = bool(choice["ok"])
        if not choice["ok"] or not choice["dist_ok"]:
            # 最终精确合并才暴露重叠/翻转/畸变 → 先扩大可动区重试，而不是直接判切缝不可收
            action, payload = _handle_final_rejection(closure_ctx, report, choice, (cur_rings, max_rings))
            if action == "expand":
                cur_rings = payload
                continue
            return payload
        report["status"], report["reason"] = "WELDED", "seam_closed_and_legal"
        report.setdefault("final_closure_mode", "mean")
        return {"status": "WELDED", "VT": choice["uv"], "FT": choice["ft"], "report": report}


def incremental_seam_weld(V, VT, F, FT, seam_pairs, **params):
    """保留原 UV 初值的增量式切口缝合。

    rings: 初始可动区环数；None=全岛。overlap/flip 时自动扩大 rings 重试。
    先跑“最大合法预对齐步长”的二分精修；若整体失败，再独立跑一次旧的
    1/2^k 粗步长预对齐作为备选合法基态。两条路都使用同一最终合法性/畸变审计，
    谁成功就返回谁；两者都失败返回精修版结果。这样保留粗步长在密集布局中
    错峰落位的优势，而不是用精修结果单向覆盖它。
    """
    cfg = params.pop('options', None)
    if 'params' in params:
        if cfg is not None:
            raise TypeError('pass either options= or params=, not both')
        cfg = params.pop('params')
    opts = normalize_seam_weld_options(cfg, **params)
    primary = _incremental_seam_weld_impl(V, VT, F, FT, seam_pairs, opts)
    if (primary.get("status") == "WELDED"
            or not str(primary.get("status", "")).startswith("REJECT_")
            or primary.get("status") in ("REJECT_ORIGINAL_INVALID", "REJECT_TOPOLOGY")):
        return primary
    coarse = _incremental_seam_weld_impl(
        V, VT, F, FT, seam_pairs, replace(opts, prealign_refine=False))
    if coarse.get("status") == "WELDED":
        coarse.setdefault("report", {})["prealign_fallback"] = "coarse_halving"
        return coarse
    return primary
