"""可疑件定位渲染：把拓扑缺陷投影成图，供人目检/圈选局部重试。

用法（仓库根）：
    python _rigcheck/suspect_render.py <x.obj|glb> [--out 输出目录] [--purpose character|print]
                                      [--zoom 0.72,1.02] [--legacy]

产出（每个网格一张）：
    suspect_<stem>.png   2×2：正/背灰模+缺陷边，外加缺陷最密集高度带的放大（正/背）
                         红 = 非流形边（≥3 面共用）、品红 = 翻转边（2 面绕向相反）、
                         橙 = 边界边（只在 --purpose print 时画，角色资产不画）
    suspects_<stem>.json 逐件清单（severity / severity_reason / bbox / y_band / 判据）

为什么改成边级（2026-12-09 实测）：旧法按「件 bbox±4mm」判面归属，过涂 1.1×~10×
（v1 原件真可疑面 49.2% → 涂 71.2%；v1-R1 45.3% → 67.3%），宽袖/发束一穿插就全图红，
根本指不到缝隙。边级图把红/品红线锚在真缝隙上，不加新指标、只换粒度。
旧法留 `--legacy` 对照历史图，默认走边级。

口径：0.1mm 焊（`rigcheck_util.load_obj_faces` 的 remap）后重建边分类，与 part_peek 同源；
边界边默认不画（开放薄面在角色资产里合法），print 用途才画橙线并参与分级。
"""
# path bootstrap: repo root + script dir (moved into tools/viewer)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import trimesh
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection, LineCollection

from tools.part import part_peek as pp
import rigcheck_util as ru
from diagnostics.probes import edge_diag
from rigcheck_util import write_json  # noqa: E402

ru.ensure_utf8_stdio()

C_BODY = '#9aa0a6'
C_NM, C_FLIP, C_BND, C_LEGACY = '#e5484d', '#ff4fd8', '#ef9f27', '#e8452c'
MIN_EDGE_M = edge_diag.MIN_EDGE_M   # 0.5mm：更短的边投影后就是噪点，不画


def _tri_from_faces(faces, remap):
    tri = []
    for f in faces:
        wf = [remap.get(v, v) for v in f]
        for k in range(1, len(wf) - 1):
            tri.append((wf[0], wf[k], wf[k + 1]))
    return np.array(tri, int) - 1


def load_welded(path):
    """返回 (V, T)：V 按 0.1mm 焊后的代表顶点坐标，T 为 0-based 三角面。"""
    nv, (xs, ys, zs), faces, remap, weld_nv = ru.load_obj_faces(path)
    remap = remap or {}
    V = np.zeros((nv + 1, 3))
    for i in range(1, nv + 1):
        V[remap.get(i, i)] = (xs[i - 1], ys[i - 1], zs[i - 1])
    return V[1:], _tri_from_faces(faces, remap)


def edge_classes(T, V):
    """焊后边分类：bnd(1 面) / nm(≥3 面) / flip(2 面且绕向相反)。短边（<0.5mm）丢弃防噪点。

    R44：分类实现单源到 edge_diag.classify_tris；本函数只把 numpy 的 T/V 原样传入，
    保持老调用方拿到的 dict 契约不变。
    """
    return edge_diag.classify_tris(T, V, MIN_EDGE_M)


def draw_body(ax, T, V, view):
    cen = V[T].mean(axis=1)
    depth = cen[:, 0] if view == 'front' else -cen[:, 0]
    order = np.argsort(depth)
    ax.add_collection(PolyCollection(V[T][order][:, :, [2, 1]], facecolors=C_BODY, edgecolors='none'))


def draw_edges(ax, V, ec, draw_bnd=False):
    if draw_bnd and ec['bnd']:
        ax.add_collection(LineCollection(np.array([V[list(e)][:, [2, 1]] for e in ec['bnd']]),
                                         colors=C_BND, linewidths=.45, alpha=.9))
    for key, col, lw in (('flip', C_FLIP, .9), ('nm', C_NM, 1.7)):
        if ec[key]:
            ax.add_collection(LineCollection(np.array([V[list(e)][:, [2, 1]] for e in ec[key]]),
                                             colors=col, linewidths=lw, alpha=.95))


def draw(ax, T, V, ec, view, title, zoom=None, draw_bnd=False):
    draw_body(ax, T, V, view)
    draw_edges(ax, V, ec, draw_bnd)
    ax.set_aspect('equal')
    ax.autoscale()
    if zoom:
        ax.set_ylim(*zoom)
    ax.set_title(title, fontsize=9)
    ax.axis('off')


def worst_band(parts):
    """缺陷边最密的 y_band（放大带跟着红/品红线走，不跟件数走）。

    v4-R1 实测：按件数选，2 个 48 顶点的负体积小件就把放大带拽到脚部 0.00~0.19，
    而 417 条非流形边的大头在腰/袖。改按 nm+flip 边数加权；无边数时退回件数。
    """
    edges = defaultdict(int)
    counts = defaultdict(int)
    for p in parts:
        if p.get('severity') not in ('ERR', 'WARN'):
            continue
        b = p.get('y_band')
        counts[b] += 1
        edges[b] += (p.get('nonmanifold_edges') or 0) + (p.get('flip_edges') or 0)
    if not counts:
        return None
    if sum(edges.values()) > 0:
        return max(edges.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    return max(counts.items(), key=lambda kv: (kv[1], -kv[0]))[0]


def legacy_panel(axes, V, F, parts, stem):
    cen = V[F].mean(axis=1)
    red = np.zeros(len(F), bool)
    for p in parts:
        if not p.get('suspect'):
            continue
        x0, x1, y0, y1, z0, z1 = p['bbox']
        red |= ((cen[:, 0] >= x0 - .004) & (cen[:, 0] <= x1 + .004) &
                (cen[:, 1] >= y0 - .004) & (cen[:, 1] <= y1 + .004) &
                (cen[:, 2] >= z0 - .004) & (cen[:, 2] <= z1 + .004))
    for i, view in enumerate(('front', 'back')):
        ax = axes[0][i]
        draw_body(ax, F, V, view)
        depth = cen[:, 0] if view == 'front' else -cen[:, 0]
        order = np.argsort(depth)
        ax.add_collection(PolyCollection(V[F][order][:, :, [2, 1]],
                                         facecolors=np.where(red[order], C_LEGACY, C_BODY),
                                         edgecolors='none'))
        ax.set_aspect('equal'); ax.autoscale(); ax.axis('off')
        ax.set_title(f'{stem} {view} 旧法 bbox（{red.sum()}/{len(F)} 面）', fontsize=9)
    for ax in axes[1]:
        ax.axis('off')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('mesh')
    ap.add_argument('--out', default=None)
    ap.add_argument('--purpose', default='character', choices=('character', 'prop', 'print'))
    ap.add_argument('--zoom', default=None, help='放大带 y 区间，默认按 WARN/ERR 最多的 y_band')
    ap.add_argument('--legacy', action='store_true', help='旧 bbox 单色遮罩（对照历史图）')
    a = ap.parse_args(argv)

    pa = pp.analyze(a.mesh, purpose=a.purpose)
    parts = pa.get('parts') or []

    mesh = trimesh.load(a.mesh, force='mesh')
    V = np.asarray(mesh.vertices, float)
    F = np.asarray(mesh.faces, int)

    stem = os.path.splitext(os.path.basename(a.mesh))[0]
    out = a.out or os.path.join(os.path.dirname(os.path.abspath(a.mesh)), '_体检图')
    os.makedirs(out, exist_ok=True)
    fig, axes = plt.subplots(2, 2, figsize=(9, 10))

    if a.legacy:
        legacy_panel(axes, V, F, parts, stem)
        note = '旧法 bbox（对照）'
    else:
        Vw, Tw = load_welded(a.mesh)
        ec = edge_classes(Tw, Vw)
        band = worst_band(parts)
        if a.zoom:
            lo, hi = [float(x) for x in a.zoom.split(',')]
        elif band is None:
            lo, hi = 0.0, 1.05
        else:
            lo, hi = max(0.0, band - .12), min(1.05, band + .12)
        db = (a.purpose == 'print')
        draw(axes[0][0], Tw, Vw, ec, 'front',
             f'{stem} front  红=非流形{len(ec["nm"])} 品红=翻转{len(ec["flip"])}', draw_bnd=db)
        draw(axes[0][1], Tw, Vw, ec, 'back', 'back', draw_bnd=db)
        draw(axes[1][0], Tw, Vw, ec, 'front', f'放大 y {lo:.2f}~{hi:.2f}（WARN/ERR 最密带）',
             zoom=(lo, hi), draw_bnd=db)
        draw(axes[1][1], Tw, Vw, ec, 'back', 'back（放大）', zoom=(lo, hi), draw_bnd=db)
        note = f'边级：非流形 {len(ec["nm"])} / 翻转 {len(ec["flip"])} / 放大带 {lo:.2f}~{hi:.2f}'

    fig.tight_layout()
    png = os.path.join(out, f'suspect_{stem}.png')
    fig.savefig(png, dpi=150, facecolor='white')
    plt.close(fig)

    keys = ('faces', 'verts', 'topo', 'boundary_loops', 'chi', 'hole_ratio', 'nm_ratio',
            'nonmanifold_edges', 'flip_edges', 'nm_verts', 'y_band', 'bbox',
            'suspect', 'severity', 'severity_tag', 'severity_reason')
    sev = {k: sum(1 for p in parts if p.get('severity') == k) for k in ('ERR', 'WARN', 'INFO', 'OK')}
    sev['STRUCTURAL'] = sum(1 for p in parts if p.get('severity_tag') == 'STRUCTURAL')
    js = os.path.join(out, f'suspects_{stem}.json')
    write_json(js, {'file': a.mesh, 'purpose': a.purpose, 'parts': len(parts), 'summary': sev, 'suspects': [{k: p.get(k) for k in keys} for p in parts]}, indent=1)

    print(f'分级 ERR {sev["ERR"]} / WARN {sev["WARN"]} / INFO {sev["INFO"]} / OK {sev["OK"]}'
          f'（历史 suspect 读数 {sum(1 for p in parts if p.get("suspect"))}）')
    for p in parts:
        if p.get('severity') in ('ERR', 'WARN'):
            tag = p.get('severity_tag') or '—'
            print(f"  [{p['severity']}/{tag}] yband={p['y_band']} verts={p['verts']} "
                  f"nm={p['nonmanifold_edges']} flip={p['flip_edges']} «{p.get('severity_reason')}»")
    print(f'图 → {png}\n清单 → {js}  ({note})')
    return 0


if __name__ == '__main__':
    from rigcheck_util import exit_cli
    raise SystemExit(exit_cli(main))
