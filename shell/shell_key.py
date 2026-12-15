# -*- coding: utf-8 -*-
"""shell_key.py — 用本地壳签名匹配 Tripo 回包，不依赖返回顺序。

签名 = 面数 + 质心(x,y,z) + bbox；质心为主键，面数做容差次级过滤。
默认：质心距 <= 全局 bbox 对角线 2%；面数容差 <=10% 或 <=5 面。
输出 pairs / merged / split / unmatched，供 W0b 拆壳前 dry-run。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import argparse, json
import numpy as np
from rigcheck_util import write_json  # noqa: E402
from core.topo import lazy_union_find  # noqa: E402

def load_obj(path):
    vs, fs = [], []
    for line in open(path, errors='ignore', encoding="utf-8"):
        if line.startswith('v '):
            vs.append([float(x) for x in line.split()[1:4]])
        elif line.startswith('f '):
            idx = [int(t.split('/')[0]) - 1 for t in line.split()[1:]]
            for k in range(1, len(idx) - 1):
                fs.append([idx[0], idx[k], idx[k + 1]])
    return np.asarray(vs, float), np.asarray(fs, np.int64)

def shells(V, F):
    """面共享「量化位置」的连通壳。键 = round(V[i],4) 三元组，节点懒建（未引用顶点不建节点）。

    编号 = **面首见序**（遍历 F，某个壳第一次出现时领下一个号）。旧实现把根塞进 set 再枚举，
    得到的是哈希序——同输入换个 Python 进程都可能变，跨版本更不可比。本次迁移不兼容旧号，
    也不重放旧顺序；需要旧号的下游必须显式重映射（见 docs/1204 R7）。`shell` 只在本次运行内有效。
    """
    find, union, _ = lazy_union_find()
    keys = [tuple(np.round(V[i], 4).tolist()) for i in range(len(V))]
    for t in F:
        union(keys[int(t[0])], keys[int(t[1])]); union(keys[int(t[1])], keys[int(t[2])])
    roots = [find(keys[int(t[0])]) for t in F]
    ids = {}
    for r in roots:                     # 面首见序：不排序、不枚举 set
        if r not in ids:
            ids[r] = len(ids)
    sid = np.asarray([ids[r] for r in roots])
    out = []
    for s in range(len(ids)):
        tris = F[sid == s]; pts = V[tris.reshape(-1)]
        out.append({'shell': s, 'faces': int(len(tris)),
                    'centroid': pts.mean(0), 'bbox_min': pts.min(0), 'bbox_max': pts.max(0)})
    return out

def cap_top(V, F, y_min=0.70):
    """只保留 bbox_min[1] >= y_min 的壳；面按质心最近壳归属（壳连通，质心判属够稳）。"""
    G = []
    for vi, _ in F:
        for k in range(1, len(vi) - 1):
            G.append([vi[0], vi[k], vi[k + 1]])
    ss = shells(V, np.asarray(G))
    keep = {s['shell'] for s in ss if s['bbox_min'][1] >= y_min}
    out = []
    for f in F:
        c = V[f[0]].mean(0)
        j = min(range(len(ss)), key=lambda i: np.linalg.norm(ss[i]['centroid'] - c))
        if ss[j]['shell'] in keep:
            out.append(f)
    return out


def _diag(shells_):
    mn = np.min([s['bbox_min'] for s in shells_], 0); mx = np.max([s['bbox_max'] for s in shells_], 0)
    return float(np.linalg.norm(mx - mn))

def match(src, dst, dist_tol=0.02, face_tol=0.10, face_abs=5):
    diag = _diag(src + dst); tol = diag * dist_tol
    pairs, used_s, used_d = [], set(), set()
    order = []
    for i, a in enumerate(src):
        for j, b in enumerate(dst):
            dist = float(np.linalg.norm(a['centroid'] - b['centroid']))
            if dist > tol: continue
            diff = abs(a['faces'] - b['faces'])
            if diff > face_abs and diff / max(a['faces'], b['faces'], 1) > face_tol: continue
            order.append((dist, -min(a['faces'], b['faces']) / max(a['faces'], b['faces'], 1), i, j, diff))
    order.sort()
    for dist, _, i, j, diff in order:
        if i in used_s or j in used_d: continue
        used_s.add(i); used_d.add(j)
        pairs.append({'src': i, 'dst': j, 'dist': round(dist, 4),
                      'src_faces': src[i]['faces'], 'dst_faces': dst[j]['faces'], 'face_delta': diff})
    # 一对多：dst 被多个 src 映射 => Tripo 合并；src 命中多个 dst => 拆分
    merged, split = [], []
    count_merged = len(dst) < len(src)
    count_split = len(dst) > len(src)
    for i in range(len(src)) if count_split else []:
        near = [j for j, b in enumerate(dst)
                if np.linalg.norm(src[i]['centroid'] - b['centroid']) <= tol]
        got = [p['dst'] for p in pairs if p['src'] == i]
        if len(got) == 1 and len(near) > 1:
            split.append({'src': i, 'near_dst': near})
    for j in range(len(dst)) if count_merged else []:
        near_src = [i for i, a in enumerate(src)
                    if np.linalg.norm(a['centroid'] - dst[j]['centroid']) <= tol]
        got = [p['src'] for p in pairs if p['dst'] == j]
        if len(near_src) > 1 or len(got) > 1:
            merged.append({'dst': j, 'src': got, 'near_src': near_src})
            continue
        # 合并兜底：dst bbox 完整包住 >=2 个 src，且面数之和接近 dst
        if len(got) <= 1:
            contained = []
            for i, a in enumerate(src):
                lo = np.maximum(a['bbox_min'], dst[j]['bbox_min'])
                hi = np.minimum(a['bbox_max'], dst[j]['bbox_max'])
                inter = float(np.prod(np.maximum(0.0, hi - lo)))
                va = float(np.prod(a['bbox_max'] - a['bbox_min']))
                if va > 0 and inter / va >= 0.50:
                    contained.append(i)
            if len(contained) >= 2:
                sf = sum(src[i]['faces'] for i in contained)
                if abs(sf - dst[j]['faces']) / max(dst[j]['faces'], 1) <= 0.15:
                    merged.append({'dst': j, 'src': got, 'contained_src': contained})
    unmatched_src = [i for i in range(len(src)) if i not in used_s]
    unmatched_dst = [j for j in range(len(dst)) if j not in used_d]
    delta = len(dst) - len(src)
    return {'pairs': pairs, 'merged': merged, 'split': split,
            'unmatched_src': unmatched_src, 'unmatched_dst': unmatched_dst,
            'shell_delta': delta, 'merged_count_estimate': max(0, -delta),
            'split_count_estimate': max(0, delta),
            'tol_m': round(tol, 5), 'bbox_diag_m': round(diag, 5)}

def summarize(r, n_src, n_dst):
    return ({'src_shells': n_src, 'dst_shells': n_dst, 'matched': len(r['pairs']),
             'merged': len(r['merged']), 'split': len(r['split']),
             'merged_count_estimate': r['merged_count_estimate'], 'split_count_estimate': r['split_count_estimate'],
             'unmatched_src': len(r['unmatched_src']), 'unmatched_dst': len(r['unmatched_dst'])},
            len(r['pairs']) == n_src == n_dst and r['shell_delta'] == 0 and not r['unmatched_src'] and not r['unmatched_dst'])

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('src'); ap.add_argument('dst')
    ap.add_argument('--dist-tol', type=float, default=0.02)
    ap.add_argument('--face-tol', type=float, default=0.10)
    ap.add_argument('--face-abs', type=int, default=5)
    ap.add_argument('--json')
    a = ap.parse_args(argv)
    V1, F1 = load_obj(a.src); V2, F2 = load_obj(a.dst)
    s1, s2 = shells(V1, F1), shells(V2, F2)
    r = match(s1, s2, a.dist_tol, a.face_tol, a.face_abs)
    sm, ok = summarize(r, len(s1), len(s2)); sm['ok'] = ok; sm.update(r)
    if a.json: write_json(a.json, sm, indent=2)
    print(json.dumps(sm, ensure_ascii=False, indent=2))
    return 0 if ok else 1

if __name__ == '__main__':
    raise SystemExit(main())
