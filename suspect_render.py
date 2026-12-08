"""可疑件定位渲染：把 part_peek 的 suspect 件投影成图，供人目检/圈选局部重试。

用法（仓库根）：
    python _rigcheck/suspect_render.py <x.glb> [--out 输出目录] [--pad 0.004]

产出（每件一张）：
    suspect_<stem>.png   2×2：正/背全身 + 头颈肩带放大，红=可疑件
    suspects_<stem>.json 可疑件清单（bbox / y_band / 判据标签），供下游直接读

为什么另开投影图：Blender 是有的（`/home/user/bin/blender`，5.2.5 LTS，PATH 未收录），
`run.py viewcompare` 可无头真渲染（四版三视角约 45s），但那出的是「像不像」；
本脚本回答的是「可疑件在哪」——同一个件涂红、带 bbox/高度带，选局部重试圈选时直接对着看。
两者是互补关系，别互相替代。
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import trimesh
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection

import part_peek as pp


def project(ax, tri, verts, view, red_masks=(), title='', xlim=None, ylim=None):
    tri = np.asarray(tri)
    cen = verts[tri].mean(axis=1)
    depth = cen[:, 0] if view == 'front' else -cen[:, 0]
    order = np.argsort(depth)
    polys = verts[tri][order][:, :, [2, 1]]  # 屏幕 x=z, y=y（Tripo p2 线：+X 为正面）
    red = np.zeros(len(tri), bool)
    for mk in red_masks:
        red |= mk
    red_o = red[order]
    ax.add_collection(PolyCollection(polys[~red_o], facecolors='#9aa0a6', edgecolors='none'))
    if red_o.any():
        ax.add_collection(PolyCollection(polys[red_o], facecolors='#e8452c', edgecolors='none'))
    ax.set_aspect('equal')
    ax.autoscale()
    if xlim:
        ax.set_xlim(xlim)
    if ylim:
        ax.set_ylim(ylim)
    ax.set_title(title, fontsize=9)
    ax.axis('off')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('glb')
    ap.add_argument('--out', default=None, help='输出目录，默认与输入同目录下的 _体检图/')
    ap.add_argument('--pad', type=float, default=0.004, help='bbox 容差（米），默认 4mm')
    a = ap.parse_args(argv)

    pa = pp.analyze(a.glb)
    parts = pa.get('parts') or []
    sus = [p for p in parts if p.get('suspect')]

    m = trimesh.load(a.glb, force='mesh')
    V = np.asarray(m.vertices)
    F = np.asarray(m.faces)
    cen = V[F].mean(axis=1)

    masks = []
    for p in sus:
        x0, x1, y0, y1, z0, z1 = p['bbox']
        masks.append(((cen[:, 0] >= x0 - a.pad) & (cen[:, 0] <= x1 + a.pad) &
                      (cen[:, 1] >= y0 - a.pad) & (cen[:, 1] <= y1 + a.pad) &
                      (cen[:, 2] >= z0 - a.pad) & (cen[:, 2] <= z1 + a.pad)))

    stem = os.path.splitext(os.path.basename(a.glb))[0]
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.glb)), '_体检图')
    os.makedirs(out, exist_ok=True)

    fig, axes = plt.subplots(2, 2, figsize=(9, 9))
    for i, view in enumerate(('front', 'back')):
        project(axes[0][i], F, V, view, masks, f'{stem} {view} 全身（红=可疑件）')
        project(axes[1][i], F, V, view, masks,
                f'{stem} {view} 头/颈/肩带（放大）', xlim=(-0.16, 0.16), ylim=(0.74, 1.02))
    fig.tight_layout()
    png = os.path.join(out, f'suspect_{stem}.png')
    fig.savefig(png, dpi=150, facecolor='white')
    plt.close(fig)

    rows = []
    for p in sus:
        rows.append({k: p.get(k) for k in
                     ('faces', 'verts', 'topo', 'boundary_loops', 'chi', 'hole_ratio',
                      'nm_ratio', 'y_band', 'bbox', 'suspect')})
    js = os.path.join(out, f'suspects_{stem}.json')
    json.dump({'file': a.glb, 'parts': len(parts), 'suspects': rows},
              open(js, 'w'), ensure_ascii=False, indent=1)

    print(f"可疑件 {len(sus)}/{len(parts)}")
    for r in rows:
        print(f"  faces={r['faces']:>6} verts={r['verts']:>5} {r['topo']:>12} "
              f"hole={r['hole_ratio']} nm={r['nm_ratio']} yband={r['y_band']} "
              f"bbox={r['bbox']} «{r['suspect']}»")
    print(f'图 → {png}\n清单 → {js}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
