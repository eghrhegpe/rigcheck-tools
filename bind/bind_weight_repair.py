# -*- coding: utf-8 -*-
"""局部权重修复纯逻辑（Experiment B/C）：高置信度迁移 + 拓扑权重补全 + 未见姿态回归选择。

不依赖 bpy；输入为逐顶点权重字典 {bone: weight} 与拓扑邻接表。
Weight Inpainting 不能凭空提供缺失的驱动骨骼；这里只补全/平滑已有骨头的权重场。
"""
from __future__ import annotations


def _sanitize(w):
    out = {}
    for k, v in (w or {}).items():
        fv = float(v)
        if fv > 0.0:
            out[str(k)] = fv
    return out


def _normalize(w):
    w = _sanitize(w)
    s = sum(w.values())
    if s <= 1e-12:
        return {}
    return {k: v / s for k, v in sorted(w.items())}


def select_trusted_matches(matches, confidences=None, threshold=0.5):
    """matches[i] 为源顶点号或 None；confidence 不足或缺失匹配的区域视为待补全。"""
    out = []
    for i, m in enumerate(matches or ()):
        if m is None:
            out.append(False)
            continue
        if confidences is None:
            out.append(True)
        else:
            try:
                c = float(confidences[i])
            except Exception:
                c = 0.0
            out.append(c >= float(threshold))
    return out


def inpaint_weights(weights, trusted, neighbors, iterations=200, tol=1e-6):
    """调和权重补全：trusted 固定，未知顶点按拓扑邻接迭代取邻居平均，最后归一化。

    - trusted 顶点的权重逐字保留（不因归一化/数值误差改写）；
    - 未知顶点非负且 sum=1；没有可信源的孤立连通分量保留空权重（诚实未加权）。
    """
    n = len(weights or ())
    W = [_sanitize(weights[i] if i < len(weights or ()) else {}) for i in range(n)]
    tr = [bool(trusted[i]) if i < len(trusted or ()) else False for i in range(n)]
    nb = [list(neighbors[i]) if i < len(neighbors or ()) else [] for i in range(n)]
    # 初始：未知顶点取所有可信邻居的平均（若没有则留空）；有可信邻居的可先获得起点
    for i in range(n):
        if tr[i]:
            continue
        if any(tr[j] for j in nb[i]):
            acc = {}
            cnt = 0
            for j in nb[i]:
                if tr[j]:
                    cnt += 1
                    for k, v in W[j].items():
                        acc[k] = acc.get(k, 0.0) + v
            if cnt and acc:
                W[i] = _normalize({k: v / cnt for k, v in acc.items()})
    # 迭代：未知顶点 = 邻居平均；使用 Floyd/in-place 对非负权重收敛（Jacobi 同步更新更稳定）
    for _ in range(max(1, int(iterations))):
        diff = 0.0
        nxt = [dict(w) if tr[i] else w for i, w in enumerate(W)]
        for i in range(n):
            if tr[i] or not nb[i]:
                continue
            acc = {}
            cnt = 0
            for j in nb[i]:
                wj = W[j]
                if not wj:
                    continue
                cnt += 1
                for k, v in wj.items():
                    acc[k] = acc.get(k, 0.0) + v
            if not cnt:
                continue
            new = _normalize({k: v / cnt for k, v in acc.items()})
            old = W[i]
            keys = set(old) | set(new)
            diff = max(diff, max((abs(old.get(k, 0.0) - new.get(k, 0.0)) for k in keys), default=0.0))
            nxt[i] = new
        W = nxt
        if diff <= float(tol):
            break
    # 最终：trusted 原样，未知确保非负并归一化
    out = []
    for i in range(n):
        if tr[i]:
            out.append({str(k): float(v) for k, v in sorted(W[i].items())})
        else:
            out.append(_normalize(W[i]))
    return out


def smooth_local_weights(weights, neighbors, region, iterations=1, factor=0.5,
                         protect_boundary=False):
    """只对 region 内顶点做局部拉普拉斯权重平滑，其余顶点逐字保留。

    protect_boundary=True 时，region 边界层（存在 region 外邻居的顶点）保持冻结，
    只平滑完全被 region 包围的内部顶点，避免边界处产生新的权重不连续。
    """
    n = len(weights or ())
    reg = {int(i) for i in (region or ()) if 0 <= int(i) < n}
    W = [dict(_sanitize(weights[i]) if i < n else {}) for i in range(n)]
    a = max(0.0, min(1.0, float(factor)))
    nb = [list(neighbors[i]) if i < len(neighbors or ()) else [] for i in range(n)]
    if protect_boundary:
        movable = {i for i in reg if nb[i] and all(j in reg for j in nb[i])}
    else:
        movable = set(reg)
    for _ in range(max(0, int(iterations))):
        nxt = [dict(w) for w in W]
        for i in movable:
            if not nb[i]:
                continue
            acc = {}
            cnt = 0
            for j in nb[i]:
                if not W[j]:
                    continue
                cnt += 1
                for k, v in W[j].items():
                    acc[k] = acc.get(k, 0.0) + v
            if not cnt:
                continue
            avg = _normalize({k: v / cnt for k, v in acc.items()})
            merged = {}
            for k in set(W[i]) | set(avg):
                merged[k] = (1.0 - a) * W[i].get(k, 0.0) + a * avg.get(k, 0.0)
            nxt[i] = _normalize(merged)
        W = nxt
    return W


def apply_local_weights(original_weights, region, replacement_weights):
    """只替换 region 内权重，region 外（其他部件/区域）逐字保留。"""
    out = [dict(w or {}) for w in (original_weights or ())]
    n = len(out)
    for i in region or ():
        idx = int(i)
        if 0 <= idx < n:
            out[idx] = dict((replacement_weights or [])[idx] or {})
    return out


def transfer_with_inpaint(source_weights, matches, target_neighbors,
                          confidences=None, threshold=0.5, iterations=200, tol=1e-6):
    """高置信度匹配直接迁移源权重，低置信度/未匹配处用拓扑 inpainting 补全。"""
    n = len(matches or ())
    trusted = select_trusted_matches(matches, confidences, threshold=threshold)
    init = []
    for i in range(n):
        m = matches[i]
        if trusted[i] and m is not None and int(m) < len(source_weights or ()):
            init.append(dict(_normalize(source_weights[int(m)])))
        else:
            init.append({})
    weights = inpaint_weights(init, trusted, target_neighbors, iterations=iterations, tol=tol)
    return weights, trusted


def select_non_regressing_candidate(candidates, baselines, tol=0.02):
    """按多姿态回归选择候选：任一姿态指标变差超过 tol 即淘汰；其余取平均改善最大。

    candidates: iterable {"name", "metrics": {pose: value}}；baselines: {pose: value}
    指标约定越小越好。返回 (best_candidate or None, report_list)。
    """
    report = []
    ok = []
    for c in candidates or ():
        metrics = c.get("metrics", {}) or {}
        reasons = []
        deltas = []
        for pose, base in (baselines or {}).items():
            if pose not in metrics:
                reasons.append("missing_pose:" + str(pose))
                continue
            b = float(base); v = float(metrics[pose])
            limit = b * (1.0 + float(tol)) if b >= 0 else b * (1.0 - float(tol))
            if v > limit:
                reasons.append("regressed:%s %.4g>%.4g" % (pose, v, limit))
            deltas.append((v - b) / max(abs(b), 1e-9))
        mean_delta = sum(deltas) / len(deltas) if deltas else 0.0
        row = {"name": c.get("name"), "ok": not reasons, "reasons": reasons,
               "mean_delta": mean_delta, "metrics": dict(metrics)}
        report.append(row)
        if not reasons:
            ok.append((mean_delta, c))
    if not ok:
        return None, report
    # 优先最大改善（mean_delta 最小）；并列按名字确定性排序
    ok.sort(key=lambda kv: (kv[0], str(kv[1].get("name", ""))))
    return ok[0][1], report

def filter_bones(weights, allowed_bones=None):
    """只保留允许骨族的权重并归一化；空则返回空（不凭空造权重）。"""
    w = _sanitize(weights)
    if allowed_bones is not None:
        allow = {str(b) for b in allowed_bones}
        w = {k: v for k, v in w.items() if k in allow}
    return _normalize(w)


def anchor_and_inpaint(original_weights, neighbors, region, anchors,
                       iterations=200, tol=1e-6):
    """边界外固定原权重，region 内 anchors 固定为迁移权重，其余做调和补全。

    非 region 顶点逐字保留原字典；返回 (new_weights, trusted_mask)。
    """
    n = len(original_weights or ())
    reg = {int(i) for i in (region or ()) if 0 <= int(i) < n}
    anc = {int(i): _normalize(w) for i, w in (anchors or {}).items()
           if int(i) in reg and w}
    init = [dict(w or {}) for w in original_weights]
    for i in reg:
        init[i] = dict(anc[i]) if i in anc else {}
    trusted = [(i not in reg) or (i in anc) for i in range(n)]
    solved = inpaint_weights(init, trusted, neighbors, iterations=iterations, tol=tol)
    out = apply_local_weights(original_weights, sorted(reg), solved)
    return out, trusted

def _clip_metrics(clip, mesh):
    meshes = clip.get("meshes") or {}
    tgt = meshes.get(mesh) or {}
    # gate_p99 与 p99_worst_mesh 同源；turn 等非步态 clip 只有 p99_worst_mesh
    gate = clip.get("gate_p99")
    if gate is None:
        gate = clip.get("p99_worst_mesh", clip.get("p99", 1.0))
    return {"mesh_gate": float(gate),
            "exceedance_ratio": float(clip.get("exceedance_ratio", 0.0)),
            "target_p99": float(tgt.get("p99", 1.0)),
            "target_smax": float(tgt.get("smax", 1.0))}


def select_weight_candidate_real(baseline_clips, candidate_clips, reports,
                                 target_clip="walk", mesh="", tol=0.02,
                                 min_improve_frac=0.02):
    """消费真实 clip_suite 基线/候选 JSON + 候选报告，执行非回归选择。

    - 训练 clip（默认 walk）必须显著改善目标网格/部件 mesh_gate，且不恶化超线占比；
    - holdout clips（其余已评估动作）任一指标变差超过 tol 即淘汰；
    - 非目标网格的 p99/smax 必须与基线一致（权重修复只允许动目标件）；
    - outside_region_changed 必须为 0；没有合格候选时返回 selected=None（保留原始资产）。
    """
    base_clips = baseline_clips.get("clips", baseline_clips) if isinstance(baseline_clips, dict) else {}
    holdouts = [c for c in sorted(base_clips) if c != target_clip]
    rows, accepted = [], []
    for rep in reports or ():
        name = rep.get("candidate") or rep.get("name") or "?"
        reasons = []
        if int(rep.get("outside_region_changed", 0)) != 0:
            reasons.append("changed_outside_region")
        if int(rep.get("changed_vertices", 0)) <= 0:
            reasons.append("no_weights_changed")
        c_raw = candidate_clips.get(name, {})
        c_clips = c_raw.get("clips", c_raw) if isinstance(c_raw, dict) else {}
        if target_clip not in base_clips or target_clip not in c_clips:
            reasons.append("missing_target_clip")
        if not reasons:
            bm = _clip_metrics(base_clips[target_clip], mesh)
            cm = _clip_metrics(c_clips[target_clip], mesh)
            if cm["mesh_gate"] > bm["mesh_gate"] * (1.0 - float(min_improve_frac)) + 1e-12:
                reasons.append("target_not_improved:%.4g>=%.4g" % (
                    cm["mesh_gate"], bm["mesh_gate"] * (1.0 - float(min_improve_frac))))
            if cm["exceedance_ratio"] > bm["exceedance_ratio"] * (1.0 + float(tol)) + 1e-12:
                reasons.append("exceedance_worse")
            if cm["target_p99"] > bm["target_p99"] * (1.0 + float(tol)) + 1e-12:
                reasons.append("target_p99_worse")
            # 非目标网格不应因局部权重修复变化
            b_meshes = base_clips[target_clip].get("meshes") or {}
            c_meshes = c_clips[target_clip].get("meshes") or {}
            for mn, mm in b_meshes.items():
                if mesh and mn == mesh:
                    continue
                cmm = c_meshes.get(mn)
                if cmm is None:
                    reasons.append("missing_mesh:" + mn); continue
                if abs(float(cmm.get("p99", 0)) - float(mm.get("p99", 0))) > 1e-5 or \
                   abs(float(cmm.get("smax", 0)) - float(mm.get("smax", 0))) > 1e-5:
                    reasons.append("non_target_mesh_changed:" + mn)
                    break
            for hc in holdouts:
                if hc not in c_clips:
                    reasons.append("missing_holdout:" + hc)
                    continue
                hb = _clip_metrics(base_clips[hc], mesh)
                hcm = _clip_metrics(c_clips[hc], mesh)
                for key in ("mesh_gate", "exceedance_ratio", "target_p99"):
                    if hcm[key] > hb[key] * (1.0 + float(tol)) + 1e-12:
                        reasons.append("holdout_regressed:%s.%s %.4g>%.4g" % (
                            hc, key, hcm[key], hb[key] * (1.0 + float(tol))))
        row = {"name": name, "accepted": not reasons, "reasons": reasons,
               "meshes": {c: _clip_metrics(c_clips[c], mesh) for c in c_clips if isinstance(c_clips[c], dict)}}
        rows.append(row)
        if not reasons:
            accepted.append((_clip_metrics(c_clips[target_clip], mesh)["mesh_gate"], rep))
    selected = None
    if accepted:
        accepted.sort(key=lambda kv: (kv[0], str(kv[1].get("candidate", ""))))
        selected = accepted[0][1]
    return {"target_clip": target_clip, "mesh": mesh, "tol": float(tol),
            "min_improve_frac": float(min_improve_frac),
            "selected": (selected.get("candidate") if selected else None),
            "preserve_original": selected is None,
            "candidates": rows}

