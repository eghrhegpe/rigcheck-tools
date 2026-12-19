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


def smooth_local_weights(weights, neighbors, region, iterations=1, factor=0.5):
    """只对 region 内顶点做局部拉普拉斯权重平滑，其余顶点逐字保留。"""
    n = len(weights or ())
    reg = {int(i) for i in (region or ()) if 0 <= int(i) < n}
    W = [dict(_sanitize(weights[i]) if i < n else {}) for i in range(n)]
    a = max(0.0, min(1.0, float(factor)))
    nb = [list(neighbors[i]) if i < len(neighbors or ()) else [] for i in range(n)]
    for _ in range(max(0, int(iterations))):
        nxt = [dict(w) for w in W]
        for i in reg:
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
