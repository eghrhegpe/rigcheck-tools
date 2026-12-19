"""保持单射的 UV chart 合并引擎（候选搜索 + 质量门 + 跨岛重叠门 + 回退）。

原语在 uv_chart_merge（相似变换/调和变形/缝合成对）；本模块负责资产无关的决策环：
- 在共享 3D 边的 chart 对之间生成候选（同 parent 过滤由调用方给 parents 控制）；
- 每个候选先做局部精确审计（canonical/raw 翻面、退化、正面积重叠、整岛镜像）；
- 再做质量门（p95/p99 展平比、UV 面积变化、相似变换尺度偏移、单位方形边界）；
- 默认对未参与合并的其他 chart 做精确正面积跨岛重叠检查，发现冲突即回退；
- 接受后原地更新 VT/FT/groups 进入下一轮，直到没有可接受候选或达到 max_merges。

所有输出都是确定性顺序（候选按共享边数降序、pair 下标升序），方便复现实验。
"""
import collections
import time

import numpy as np

from uv import uv_chart_merge as CM
from uv import uv_injectivity as inj
from uv import uv_semantic_core as core
from uv import uv_legalize as LG


DEFAULT_THRESHOLDS = dict(
    p95_ratio=1.25,
    p95_add=0.35,
    p99_ratio=1.35,
    p99_add=0.6,
    uvarea_tol=0.25,
    max_scale_dev=0.10,
    bounds=(0.0, 0.0, 1.0, 1.0),
    bounds_tol=1e-9,
)


def chart_parents_from_lineage(groups, face_parent):
    """把 repair_illegal_charts(return_lineage=True) 的 face_parent 映射为每个 chart 的 parent。"""
    out = []
    for gr in groups:
        if not gr:
            out.append(-1)
            continue
        vals = {int(face_parent[int(fi)]) for fi in gr}
        if len(vals) != 1:
            raise ValueError('chart mixes faces from multiple input parents: %r' % sorted(vals))
        out.append(vals.pop())
    return out


def _edges_of_faces(F, faces):
    edges = collections.defaultdict(list)
    for fi in faces:
        f = [int(x) for x in F[int(fi)]]
        m = len(f)
        for k in range(m):
            a, b = f[k], f[(k + 1) % m]
            key = (a, b) if a < b else (b, a)
            edges[key].append(int(fi))
    return edges


def same_parent_pairs(F, FT, groups, parents=None):
    """返回相邻 chart 对（共享至少一条 3D 边）及共享边数；parents 给定时只保留同 parent 对。

    返回 list of dict(pair=(a,b), shared_edges=n)，按 (-shared_edges, a, b) 排序。
    """
    f2c = {}
    for ci, gr in enumerate(groups):
        for fi in gr:
            f2c[int(fi)] = ci
    edge_faces = _edges_of_faces(F, list(f2c.keys()))
    cnt = collections.Counter()
    for fs in edge_faces.values():
        if len(fs) != 2:
            continue
        c1, c2 = f2c[fs[0]], f2c[fs[1]]
        if c1 == c2:
            continue
        if parents is not None and int(parents[c1]) != int(parents[c2]):
            continue
        cnt[(min(c1, c2), max(c1, c2))] += 1
    return [dict(pair=p, shared_edges=n) for p, n in sorted(cnt.items(), key=lambda kv: (-kv[1], kv[0]))]


def _union_uv_bbox(VT, faces):
    pts = []
    for fi in faces:
        for t in VT[fi]:
            pts.append(t)
    a = np.asarray(pts, float)
    return float(a[:, 0].min()), float(a[:, 1].min()), float(a[:, 0].max()), float(a[:, 1].max())


def _faces_uv_bbox(VT, F, FT, faces):
    xs = []; ys = []
    for fi in faces:
        f = [int(v) for v in F[int(fi)]]; ft = [int(t) for t in FT[int(fi)]]
        m = len(f)
        for k in range(1, m - 1):
            for t in (ft[0], ft[k], ft[k + 1]):
                p = VT[int(t)]; xs.append(float(p[0])); ys.append(float(p[1]))
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def _bbox_overlap(a, b, eps=1e-12):
    return not (a[2] <= b[0] + eps or b[2] <= a[0] + eps or a[3] <= b[1] + eps or b[3] <= a[1] + eps)


def _tris_boxes(tris):
    """三角列表 → (n,4) bbox 数组 [xmin,ymin,xmax,ymax]，用于候选跨岛检查的向量化粗筛。"""
    if not tris:
        return np.zeros((0, 4), float)
    pts = np.asarray([t['pts'] for t in tris], float)
    return np.stack([pts[:, :, 0].min(1), pts[:, :, 1].min(1),
                     pts[:, :, 0].max(1), pts[:, :, 1].max(1)], axis=1)


def _cross_overlap_pairs(VT, F, FT, union, other_groups, area_tol=1e-12, eps=1e-12, max_report=8,
                         other_bboxes=None, other_tris=None):
    """候选 union chart 与其他 chart 的精确正面积重叠（bbox 粗筛 + 三角 bbox 过滤 + sweep SAT+clip）。

    other_bboxes 可选：与 other_groups 对齐的已缓存整 chart bbox。
    other_tris 可选：与 other_groups 对齐的 (tris, tri_bbox_boxes) 缓存；只把三角 bbox 与候选 union
    相交的其他 chart 三角送入 sweep-line，避免把大 chart 的全量三角/已有跨 chart 重叠重复算一遍。
    """
    triU = inj.triangle_faces(VT, F, FT, union)
    ub = _bbox_of_tris(triU)
    triO = []
    face2oi = {}
    for oi, og in enumerate(other_groups):
        ob = other_bboxes[oi] if other_bboxes is not None else _faces_uv_bbox(VT, F, FT, og)
        if ob is None or not _bbox_overlap(ub, ob):
            continue
        if other_tris is not None and other_tris[oi] is not None:
            ctris, cboxes = other_tris[oi]
            if len(ctris):
                mask = ((cboxes[:, 2] > ub[0] + eps) & (cboxes[:, 0] < ub[2] - eps)
                        & (cboxes[:, 3] > ub[1] + eps) & (cboxes[:, 1] < ub[3] - eps))
                for k in np.nonzero(mask)[0]:
                    triO.append(ctris[int(k)])
        else:
            for t in inj.triangle_faces(VT, F, FT, og):
                pts = t['pts']
                tb = (float(pts[:, 0].min()), float(pts[:, 1].min()),
                      float(pts[:, 0].max()), float(pts[:, 1].max()))
                if _bbox_overlap(ub, tb, eps):
                    triO.append(t)
        for fi in og:
            face2oi[int(fi)] = oi
    if not triO:
        return []
    tris = triU + triO
    # sweep-line 只对 bbox 相交的三角对做 SAT+clip，避免大 chart 的 O(n*m) 嵌套循环。
    pairs, _ar, _byface = inj.find_overlaps(tris, area_tol=area_tol, eps=eps, max_pairs=200000)
    nU = len(triU)
    out = []
    for j, i, ar in pairs:
        if (j < nU) == (i < nU):
            continue
        a, b = (tris[j], tris[i]) if j < nU else (tris[i], tris[j])
        out.append(dict(chart=face2oi.get(int(b['face']), -1), face_a=int(a['face']),
                        face_b=int(b['face']), area=float(ar)))
        if len(out) >= max_report:
            break
    return out

def _bbox_of_tris(tris):
    xs = []; ys = []
    for t in tris:
        for p in t['pts']:
            xs.append(float(p[0])); ys.append(float(p[1]))
    return (min(xs), min(ys), max(xs), max(ys)) if xs else (0.0, 0.0, 0.0, 0.0)


def _candidate_list_diag(V, VT, F, FT, big, small, max_candidates=2):
    """stitch_pair 候选 + 每次尝试的结构化诊断；优先相似（允许缩放），再纯刚体。"""
    out = []; diags = []
    for allow_scale in (True, False):
        if len(out) >= max_candidates:
            break
        c, d = CM.stitch_pair_diag(V, VT, F, FT, big, small, allow_scale=allow_scale)
        diags.append(dict(d))
        if c is not None:
            out.append(c)
    return out, diags


def _candidate_list(V, VT, F, FT, big, small, max_candidates=2):
    """stitch_pair 候选：优先相似（允许缩放），再纯刚体；按固定顺序返回。"""
    out, _ = _candidate_list_diag(V, VT, F, FT, big, small, max_candidates=max_candidates)
    return out


def evaluate_pair(V, VT, F, FT, facesA, facesB, groups=None, pair_indices=None,
                  thresholds=None, check_cross_overlap=True, area_tol=1e-12,
                  groups_bboxes=None, groups_tris=None):
    """评估一对 chart 的可合并候选。返回 dict(ok, reason, cand, before, after, union, cross)。

    groups 为当前全部 chart 列表（用于跨岛检查）；pair_indices=(A,B) 指 facesA/facesB 在 groups 中的下标。
    不修改输入。
    """
    th = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        th.update(thresholds)
    facesA = [int(x) for x in facesA]; facesB = [int(x) for x in facesB]
    union = sorted(set(facesA) | set(facesB))
    before = core.chart_metrics_raw(V, VT, F, FT, union, None)
    big, small = (facesA, facesB) if len(facesA) >= len(facesB) else (facesB, facesA)
    cands, stitch_diags = _candidate_list_diag(V, VT, F, FT, big, small)
    if not cands:
        causes = collections.Counter(d['reason'] for d in stitch_diags)
        return dict(ok=False, reason='stitch_failed', failure_stage='candidate_generation',
                    reasons=dict(causes), candidate_reasons=dict(causes), stitch_failure=dict(
                        stage='candidate_generation', causes=dict(causes), attempts=stitch_diags),
                    attempts=[dict(stage='stitch_pair', **d) for d in stitch_diags],
                    stitch_diags=stitch_diags,
                    before=before, union=union, big=big, small=small)
    reasons = collections.Counter()
    attempts = []
    for cand in cands:
        newVT, newFT = cand['VT'], cand['FT']
        base_attempt = dict(stage='gate', scale=float(cand['sim']['scale']),
                            same_direction_edges=cand.get('same_direction_edges', 0),
                            shared_components=cand.get('shared_components', 1),
                            components_dropped=cand.get('components_dropped', 0))
        if abs(float(cand['sim']['scale']) - 1.0) > th['max_scale_dev']:
            reasons['scale_gate'] += 1
            attempts.append(dict(reason='scale_gate', **base_attempt))
            continue
        bounds = th.get('bounds')
        if bounds is not None:
            bb = _faces_uv_bbox(newVT, F, newFT, union)
            tol = float(th.get('bounds_tol', 1e-9))
            if (bb[0] < bounds[0] - tol or bb[1] < bounds[1] - tol
                    or bb[2] > bounds[2] + tol or bb[3] > bounds[3] + tol):
                reasons['canvas_bounds'] += 1
                attempts.append(dict(reason='canvas_bounds', bbox=list(bb), **base_attempt))
                continue
        try:
            ar = inj.audit_faces(V, newVT, F, newFT, union, area_tol=area_tol, include_pairs=False)
        except Exception as exc:
            reasons['audit_error'] += 1
            attempts.append(dict(reason='audit_error', error=str(exc)[:120], **base_attempt))
            continue
        if not LG.exact_legal(ar):
            reasons['local_audit'] += 1
            attempts.append(dict(reason='local_audit', flipped=int(ar.get('flipped_faces', 0)),
                                 degenerate=int(ar.get('degenerate_triangles', 0)),
                                 whole_mirrored=bool(ar.get('whole_island_mirrored', False)),
                                 overlap_pairs=int(ar.get('overlap_pairs', 0)), **base_attempt))
            continue
        after = core.chart_metrics_raw(V, newVT, F, newFT, union, None)
        if after.get('dist_p95') is None or before.get('dist_p95') is None:
            reasons['metric_none'] += 1
            attempts.append(dict(reason='metric_none', **base_attempt))
            continue
        p95_lim = max(before['dist_p95'] * th['p95_ratio'], before['dist_p95'] + th['p95_add'])
        p99_lim = max(before['dist_p99'] * th['p99_ratio'], before['dist_p99'] + th['p99_add'])
        if after['dist_p95'] > p95_lim or after['dist_p99'] > p99_lim:
            reasons['quality_dist'] += 1
            attempts.append(dict(reason='quality_dist', p95_before=before['dist_p95'],
                                 p95_after=after['dist_p95'], p99_before=before['dist_p99'],
                                 p99_after=after['dist_p99'], **base_attempt))
            continue
        uv_slack = max(1e-9, th['uvarea_tol'] * max(abs(before['uvarea']), 1e-9))
        if abs(after['uvarea'] - before['uvarea']) > uv_slack:
            reasons['uvarea'] += 1
            attempts.append(dict(reason='uvarea', uvarea_before=before['uvarea'],
                                 uvarea_after=after['uvarea'], **base_attempt))
            continue
        cross = []
        if check_cross_overlap and groups is not None and pair_indices is not None:
            other = [gr for gi, gr in enumerate(groups) if gi not in pair_indices]
            other_boxes = None
            if groups_bboxes is not None:
                other_boxes = [groups_bboxes[gi] for gi in range(len(groups)) if gi not in pair_indices]
            other_tris = None
            if groups_tris is not None:
                other_tris = [groups_tris[gi] for gi in range(len(groups)) if gi not in pair_indices]
            cross = _cross_overlap_pairs(newVT, F, newFT, union, other, area_tol=area_tol,
                                         other_bboxes=other_boxes, other_tris=other_tris)
            if cross:
                reasons['cross_overlap'] += 1
                attempts.append(dict(reason='cross_overlap', n_pairs=len(cross), **base_attempt))
                continue
        return dict(ok=True, reason='accepted', cand=cand, before=before, after=after,
                    union=union, cross=cross, big=big, small=small,
                    candidate_reasons=dict(reasons), attempts=attempts,
                    stitch_diags=stitch_diags)
    return dict(ok=False, reason='all_failed', reasons=dict(reasons), candidate_reasons=dict(reasons),
                failure_stage='gate', attempts=attempts, stitch_diags=stitch_diags,
                before=before, union=union, big=big, small=small)


def _merge_loop(V, VT, F, FT, groups, parents, thresholds, check_cross_overlap,
                max_merges, verbose, t0):
    VT = np.asarray(VT, float).copy()
    FT = [list(map(int, row)) for row in FT]
    groups = [sorted(int(x) for x in gr) for gr in groups]
    parents = [int(p) for p in parents] if parents is not None else None
    before_charts = len(groups)
    attempts = 0; rejects = collections.Counter(); by_reject = collections.Counter()
    accepted = []
    groups_bboxes = ([_faces_uv_bbox(VT, F, FT, gr) for gr in groups]
                     if check_cross_overlap else None)
    groups_tris = None
    if check_cross_overlap:
        groups_tris = []
        for gr in groups:
            tr = inj.triangle_faces(VT, F, FT, gr)
            groups_tris.append((tr, _tris_boxes(tr)))
    while True:
        if max_merges is not None and len(accepted) >= max_merges:
            break
        pairs = same_parent_pairs(F, FT, groups, parents)
        if not pairs:
            break
        did = False
        for item in pairs:
            A, B = item['pair']
            attempts += 1
            res = evaluate_pair(V, VT, F, FT, groups[A], groups[B], groups=groups,
                                pair_indices=(A, B), thresholds=thresholds,
                                check_cross_overlap=check_cross_overlap,
                                groups_bboxes=groups_bboxes, groups_tris=groups_tris)
            for k, n in res.get('candidate_reasons', {}).items():
                by_reject[k] += n
            if verbose and attempts % 100 == 0:
                print('  attempts=%d accepted=%d charts=%d elapsed=%.1fs last=%s' % (
                    attempts, len(accepted), len(groups), time.time() - t0, res.get('reason')),
                    flush=True)
            if not res['ok']:
                rejects[res['reason']] += 1
                continue
            cand = res['cand']
            union = res['union']
            VT = np.asarray(cand['VT'], float)
            FT = cand['FT']
            new_parent = parents[A] if parents is not None else None
            keep = [gi for gi in range(len(groups)) if gi not in (A, B)]
            if groups_bboxes is not None:
                new_bbox = _faces_uv_bbox(VT, F, FT, union)
                groups_bboxes = [groups_bboxes[gi] for gi in keep] + [new_bbox]
            if groups_tris is not None:
                new_tris = inj.triangle_faces(VT, F, FT, union)
                groups_tris = [groups_tris[gi] for gi in keep] + [(new_tris, _tris_boxes(new_tris))]
            groups = [groups[gi] for gi in keep] + [union]
            if parents is not None:
                parents = [parents[gi] for gi in keep] + [new_parent]
            accepted.append(dict(pair=item['pair'], shared_edges=item['shared_edges'],
                                 nfaces=len(union), scale=float(cand['sim']['scale']),
                                 distortion_before=res['before'].get('dist_p95'),
                                 distortion_after=res['after'].get('dist_p95'),
                                 distortion_p99_before=res['before'].get('dist_p99'),
                                 distortion_p99_after=res['after'].get('dist_p99')))
            did = True
            if verbose and len(accepted) % 25 == 0:
                print('  merged %d, charts=%d elapsed=%.1fs' % (len(accepted), len(groups), time.time() - t0), flush=True)
            break
        if not did:
            break
    return VT, FT, groups, dict(merges=len(accepted), attempts=attempts, rejects=dict(rejects),
                                 by_reject=dict(by_reject), accepted=accepted,
                                 before_charts=before_charts, after_charts=len(groups))


def merge_atlas_charts(V, VT, F, FT, groups=None, parents=None, thresholds=None,
                       check_cross_overlap=True, max_merges=None, verbose=False):
    """在全部合法 chart 之间执行保持单射的合并循环。

    参数：
      V,VT,F,FT：合法化网格（F/FT 行等长，支持三角/多边面；F 为 3D 顶点索引）。
      groups：chart 面列表；省略时用 inj.chart_groups_from_corners(F,FT) 求得。
      parents：每个 chart 的 parent 标识；给定时只合并同 parent 的相邻 chart；None 表示不限制。
               不同 parent 的 chart 永不互合并；当 check_cross_overlap=False 时按 parent 独立在局部子网格上求解
               （避免每次候选复制全图 VT，结果与全局循环等价，输出 groups 按 parent 首次出现顺序分组）；
               check_cross_overlap=True 时走全局求解，保证检查到其他 parent 的 chart。
      check_cross_overlap：是否对其他 chart 做精确跨岛重叠门（默认 True）。
    返回：(VT_new, FT_new, groups_new, log)。
    log 含 merges / attempts / rejects / by_reject / accepted / before_charts / after_charts / elapsed_s。
    """
    t0 = time.time()
    VT = np.asarray(VT, float)
    if groups is None:
        groups = inj.chart_groups_from_corners(F, [list(r) for r in FT], list(range(len(F))))
    groups = [sorted(int(x) for x in gr) for gr in groups]
    if parents is None or check_cross_overlap:
        # 需要跨岛检查时必须全局求解（不同 parent 的 chart 也可能在 UV 上重叠）；
        # parents=None 同样没有可独立拆分的桶。此时只做同 parent 过滤（若给 parents）。
        V2, FT2, g2, log = _merge_loop(V, VT, F, [list(r) for r in FT], groups, parents, thresholds,
                                       check_cross_overlap, max_merges, verbose, t0)
        log['elapsed_s'] = round(time.time() - t0, 3)
        return V2, FT2, g2, log

    parents = [int(p) for p in parents]
    if len(parents) != len(groups):
        raise ValueError('parents length must equal groups length')
    buckets = collections.OrderedDict()
    for ci, p in enumerate(parents):
        buckets.setdefault(p, []).append(ci)
    newVT_list = []
    newFT = [None] * len(F)
    out_groups = []
    total = dict(merges=0, attempts=0, rejects=collections.Counter(),
                 by_reject=collections.Counter(), accepted=[], by_parent={})
    for p, ch_ids in buckets.items():
        if len(ch_ids) == 1:
            # 单 chart parent 没有可合并对象，直接保留其 VT/FT 并重编号到输出 VT
            gr = groups[ch_ids[0]]
            vtids = sorted({int(t) for fi in gr for t in FT[fi]})
            vtmap = {t: len(newVT_list) + i for i, t in enumerate(vtids)}
            newVT_list.extend(np.asarray(VT[vtids], float).tolist())
            for fi in gr:
                newFT[fi] = [vtmap[int(t)] for t in FT[fi]]
            out_groups.append(gr)
            continue
        faces = sorted(fi for ci in ch_ids for fi in groups[ci])
        pvt = sorted({int(t) for fi in faces for t in FT[fi]})
        pv = sorted({int(v) for fi in faces for v in F[fi]})
        vmap = {v: i for i, v in enumerate(pv)}
        vtmap0 = {t: i for i, t in enumerate(pvt)}
        Vp = np.asarray(V, float)[pv]
        Fp = [[vmap[int(v)] for v in F[fi]] for fi in faces]
        FTp = [[vtmap0[int(t)] for t in FT[fi]] for fi in faces]
        VTp = np.asarray(VT, float)[pvt]
        Gl = inj.chart_groups_from_corners(Fp, FTp, list(range(len(Fp))))
        VTp2, FTp2, G2, mlog = _merge_loop(Vp, VTp, Fp, FTp, Gl, None, thresholds,
                                           check_cross_overlap, max_merges, verbose, t0)
        base = len(newVT_list)
        newVT_list.extend(np.asarray(VTp2, float).tolist())
        for lfi, gfi in enumerate(faces):
            newFT[gfi] = [base + int(t) for t in FTp2[lfi]]
        for gr in G2:
            out_groups.append(sorted(faces[int(lf)] for lf in gr))
        total['merges'] += mlog['merges']; total['attempts'] += mlog['attempts']
        total['rejects'].update(mlog['rejects']); total['by_reject'].update(mlog['by_reject'])
        total['accepted'].extend([dict(parent=p, **a) for a in mlog['accepted']])
        total['by_parent'][p] = dict(merges=mlog['merges'], before=mlog['before_charts'],
                                     after=mlog['after_charts'], attempts=mlog['attempts'])
        if verbose and mlog['merges']:
            print('  parent %s: charts %d -> %d, merges=%d, elapsed=%.1fs' % (
                p, mlog['before_charts'], mlog['after_charts'], mlog['merges'], time.time() - t0), flush=True)
    log = dict(merges=total['merges'], attempts=total['attempts'], rejects=dict(total['rejects']),
               by_reject=dict(total['by_reject']), accepted=total['accepted'],
               before_charts=len(groups), after_charts=len(out_groups),
               by_parent=total['by_parent'], elapsed_s=round(time.time() - t0, 3))
    return np.asarray(newVT_list, float), np.asarray(newFT, dtype=object), out_groups, log
