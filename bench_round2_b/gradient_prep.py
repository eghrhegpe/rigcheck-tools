"""面数梯度低模 UV：uvunwrap 展平 10k/20k 低模（参数同 full/scripts/bake_full_prep.py，
max_chart_angle=60 回退）。5k 已有 UV 复用。
用法：/tmp/uvenv/bin/python gradient_prep.py
"""
import sys, json, time, os, importlib
import numpy as np
# uvunwrap 只装在 /tmp/uvenv 外部环境（不进仓库依赖），按需加载
uvunwrap = importlib.import_module('uvunwrap')
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common  # noqa: E402
from proc_io import write_json  # noqa: E402

REMESH = '/tmp/bench_full/remesh'
BAKE = '/tmp/bench_full/bake'
AIDS = ['S104', 'S096', 'S131', 'S107', 'S108', 'S109', 'S032']
TARGETS = [10000, 20000]
OUT_JSON = os.path.join(common.ROOT, 'round2', 'B', 'data', 'gradient_uv.json')
os.makedirs(BAKE, exist_ok=True)

rec = json.load(open(OUT_JSON)) if os.path.exists(OUT_JSON) else []
done = {(x['asset'], x['target']) for x in rec}

for aid in AIDS:
    for target in TARGETS:
        if (aid, target) in done:
            continue
        tag = f't{target//1000}k'
        src = os.path.join(REMESH, f'{aid}__dec_welded_t{target}.obj')
        path = os.path.join(BAKE, f'{aid}_{tag}_low_uv.obj')
        V, F = [], []
        for line in open(src, errors='ignore'):
            if line.startswith('v '):
                p = line.split(); V.append((float(p[1]), float(p[2]), float(p[3])))
            elif line.startswith('f '):
                ids = [int(t.split('/')[0]) - 1 for t in line.split()[1:]]
                for k in range(1, len(ids) - 1):
                    F.append((ids[0], ids[k], ids[k + 1]))
        P = np.asarray(V, np.float32); F = np.asarray(F, np.uint32)
        t0 = time.time()
        try:
            atlas = uvunwrap.generate([uvunwrap.Mesh(P, F.ravel(), polygons=list(range(len(F))))],
                                      page_size=2048, padding=2, packing='shape')
        except BaseException:
            atlas = uvunwrap.generate([uvunwrap.Mesh(P, F.ravel(), polygons=list(range(len(F))))],
                                      page_size=2048, padding=2, packing='shape', max_chart_angle=60.0)
        dt = time.time() - t0
        m = atlas.meshes[0]
        uv = np.asarray(m.uv, float).reshape(-1, 2)
        idx = np.asarray(m.indices, np.int64).reshape(-1, 3)
        xref = np.asarray(m.xref, np.int64)
        Vout = P[xref]
        t = uv[idx]
        a = (t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - \
            (t[:, 2, 0] - t[:, 0, 0]) * (t[:, 1, 1] - t[:, 0, 1])
        with open(path, 'w') as f:
            for p in Vout:
                f.write('v %.6f %.6f %.6f\n' % tuple(p))
            for p in uv:
                f.write('vt %.8f %.8f\n' % (p[0], p[1]))
            for tr in idx:
                f.write('f %d/%d %d/%d %d/%d\n' % (tr[0]+1, tr[0]+1, tr[1]+1, tr[1]+1, tr[2]+1, tr[2]+1))
        rec.append(dict(asset=aid, target=target, tag=tag, time=round(dt, 2), tris=len(idx),
                        area=round(float(np.abs(a).sum() / 2), 4), neg=int((a < -1e-12).sum()),
                        zero=int((np.abs(a) <= 1e-12).sum()), obj=path))
        write_json(OUT_JSON, rec, indent=1)
        print('UV', aid, target, len(idx), flush=True)
print('gradient uv done', len(rec))
