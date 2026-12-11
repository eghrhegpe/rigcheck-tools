# -*- coding: utf-8 -*-
"""shell_key dry-run：精确 / 面数-5 / 合并 / 拆分 四例。只写临时 OBJ，不动资产。"""
import os, sys, tempfile, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
import shell_key

BASE = os.path.join(os.path.dirname(os.path.dirname(__file__)), '.work/trials/t3_features/b1_v2_features.obj')

def write_obj(path, V, F):
    with open(path, 'w') as f:
        for v in V: f.write('v %.6f %.6f %.6f\n' % tuple(v))
        for t in F: f.write('f %d %d %d\n' % tuple(int(i) + 1 for i in t))

def labels(V, F):
    # 用 shell_key 的焊接口径给面子打壳号
    ss = shell_key.shells(V, F)
    # 重新算：每个面质心找最近壳质心
    out = []
    for t in F:
        c = V[t].mean(0)
        out.append(min(range(len(ss)), key=lambda i: np.linalg.norm(ss[i]['centroid'] - c)))
    return np.asarray(out), ss

def face_drop(V, F, n=5):
    lab, ss = labels(V, F)
    big = int(np.argmax([s['faces'] for s in ss]))
    keep = ~((lab == big) & (np.cumsum(lab == big) > (lab == big).sum() - n))
    # cumsum 选最后 n 个该壳面
    idx = np.where(lab == big)[0][-n:]
    keep = np.ones(len(F), bool); keep[idx] = False
    return V, F[keep]

def merge_two(V, F):
    lab, ss = labels(V, F)
    # 取两个最小壳，找最近顶点对，加一个桥接三角
    small = sorted(range(len(ss)), key=lambda i: ss[i]['faces'])[:2]
    a_faces = np.where(lab == small[0])[0]; b_faces = np.where(lab == small[1])[0]
    a_idx = np.unique(F[a_faces].reshape(-1)); b_idx = np.unique(F[b_faces].reshape(-1))
    best = None
    for ai in a_idx:
        for bi in b_idx:
            d = np.linalg.norm(V[ai] - V[bi])
            if best is None or d < best[0]: best = (d, ai, bi)
    # a1,a2,b1：a1/a2 同壳，b1 另一壳
    a1, bi = best[1], best[2]
    a2 = next(x for x in a_idx if x != a1)
    return V, np.vstack([F, [[a1, a2, bi]]])

def split_one(V, F):
    lab, ss = labels(V, F)
    s = int(np.argmax([s['faces'] for s in ss]))  # 嘴壳，最大
    fidx = np.where(lab == s)[0]
    used = np.unique(F[fidx].reshape(-1))
    newV = V[used] + np.array([0.003, 0.0, 0.0])
    mp = {int(old): len(V) + k for k, old in enumerate(used)}
    newF = np.array([[mp[int(i)] for i in face] for face in F[fidx]])
    return np.vstack([V, newV]), np.vstack([F, newF])

def run(name, V, F, tmp):
    p = os.path.join(tmp, name + '.obj'); write_obj(p, V, F)
    srcV, srcF = shell_key.load_obj(BASE)
    dstV, dstF = shell_key.load_obj(p)
    r = shell_key.match(shell_key.shells(srcV, srcF), shell_key.shells(dstV, dstF))
    s, ok = shell_key.summarize(r, len(shell_key.shells(srcV, srcF)), len(shell_key.shells(dstV, dstF)))
    s['ok'] = ok
    print(name, json.dumps({**s, 'merged': r['merged'], 'split': r['split']}, ensure_ascii=False))
    return r, s

def main():
    V, F = shell_key.load_obj(BASE)
    with tempfile.TemporaryDirectory() as tmp:
        r, s = run('exact', V, F, tmp)
        assert s['matched'] == 12 and s['ok'], 'exact 应 12/12'
        r, s = run('drop5', *face_drop(V, F, 5), tmp)
        assert s['matched'] == 12 and s['ok'], '面数 -5 应容差通过'
        r, s = run('drop27_pct10', *face_drop(V, F, 27), tmp)
        assert s['matched'] == 12 and s['ok'], '面数 -27（约10%）应容差通过'
        r, s = run('merge', *merge_two(V, F), tmp)
        assert s['merged'] >= 1 or s['merged_count_estimate'] >= 1, '合并应被 merged/计数捕获'
        assert not s['ok'], '合并必须 ok=false'
        r, s = run('split', *split_one(V, F), tmp)
        assert s['split'] >= 1 or s['split_count_estimate'] >= 1, '拆分应被 split/计数捕获'
        assert not s['ok'], '拆分必须 ok=false'
    print('test_shell_key: 5/5 PASS')

if __name__ == '__main__': main()
