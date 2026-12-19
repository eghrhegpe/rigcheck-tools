#!/usr/bin/env python3
"""Pareto 前沿：成本（低模面数 / 烘焙墙钟）× 质量（倾角 / AO 黑占 / 曲率漏投 / 覆盖率）。

输入 data/pair_readings.json（29 资产 B0–B3）、data/gradient_readings.json（面数梯度）。
输出 data/pareto.csv 与 figs/ 下前沿图。
"""
import os, json, csv, sys
sys.path.insert(0, os.path.dirname(__file__))
import common
import numpy as np
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
FIGS = os.path.join(common.ROOT, 'round2', 'B', 'figs')
os.makedirs(FIGS, exist_ok=True)

QUALITY = ['tilt_mean', 'ao_black_pct', 'curv_missed_pct', 'coverage_pct']
# 覆盖率越高越好，其余越低越好
HIGHER_BETTER = {'coverage_pct'}


def load_points():
    pts = []
    pair = json.load(open(os.path.join(DATA, 'pair_readings.json')))
    runs_d = json.load(open(os.path.join(common.FULL, 'bake_full_runs.json')))
    runs_t = json.load(open(os.path.join(common.FULL, 'bake_full_tight_runs.json')))
    black = set(common.black_assets())
    for aid, cfgs in pair.items():
        if aid not in black:
            continue
        if cfgs['B0'].get('cost_wall') is None:
            cfgs['B0']['cost_wall'] = runs_d.get(aid, {}).get('wall')
        if cfgs['B1'].get('cost_wall') is None:
            cfgs['B1']['cost_wall'] = runs_t.get(aid, {}).get('wall')
        for cfg, rec in cfgs.items():
            pts.append(dict(source='pair', asset=aid, config=cfg,
                            nfaces=5000, wall=rec.get('cost_wall'),
                            **{m: rec.get(m) for m in QUALITY}))
    grad = json.load(open(os.path.join(DATA, 'gradient_readings.json')))
    for aid, levels in grad.items():
        for level, cfgs in levels.items():
            for cfg, rec in cfgs.items():
                pts.append(dict(source='gradient', asset=aid, config=f'{level}:{cfg}',
                                nfaces=rec.get('nfaces'), wall=rec.get('cost_wall'),
                                **{m: rec.get(m) for m in QUALITY}))
    return pts


def dominates(p, q, metric):
    """p 是否支配 q（成本与 metric 都不劣，至少一项严格优）。成本用 wall；metric 方向按 HIGHER_BETTER。"""
    if p['wall'] is None or q['wall'] is None or p[metric] is None or q[metric] is None:
        return False
    better_m = (p[metric] > q[metric]) if metric in HIGHER_BETTER else (p[metric] < q[metric])
    worse_m = (p[metric] < q[metric]) if metric in HIGHER_BETTER else (p[metric] > q[metric])
    return p['wall'] <= q['wall'] and not worse_m and (p['wall'] < q['wall'] or better_m)


def mark_pareto(pts, metric):
    for q in pts:
        q['dominated_' + metric] = any(dominates(p, q, metric) for p in pts if p is not q)
    return pts


def main():
    pts = load_points()
    for m in QUALITY:
        mark_pareto(pts, m)

    with open(os.path.join(DATA, 'pareto.csv'), 'w', newline='') as f:
        fields = ['source', 'asset', 'config', 'nfaces', 'wall'] + QUALITY + \
                 ['dominated_' + m for m in QUALITY]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for p in pts:
            w.writerow({k: p.get(k) for k in fields})

    # 图 1：配对实验 墙钟 vs 倾角 / AO 黑占 / 曲率漏投
    pair_pts = [p for p in pts if p['source'] == 'pair']
    colors = {'B0': '#999999', 'B1': '#1f77b4', 'B2': '#2ca02c', 'B3': '#d62728'}
    rec = {}
    summ_path = os.path.join(DATA, 'pair_summary.json')
    if os.path.exists(summ_path):
        rec = {a: v['recommend'] for a, v in
               json.load(open(summ_path))['per_asset'].items()}
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.6))
    for ax, metric, title in zip(axes, ['tilt_mean', 'ao_black_pct', 'curv_missed_pct'],
                                 ['法线倾角均值 (°)', 'AO 黑占比 (%)', '曲率漏投 (%)']):
        for cfg in ['B0', 'B1', 'B2', 'B3']:
            sub = [p for p in pair_pts if p['config'] == cfg and p['wall'] is not None]
            xs = [p['wall'] for p in sub]; ys = [p[metric] for p in sub]
            ax.scatter(xs, ys, label=cfg, color=colors[cfg], s=30, alpha=0.55)
        # 推荐点：按 pair_summary 分流结果，金色星标叠在对应配置上
        rx, ry = [], []
        for p in pair_pts:
            if p['wall'] is not None and rec.get(p['asset']) == p['config']:
                rx.append(p['wall']); ry.append(p[metric])
        ax.scatter(rx, ry, marker='*', s=150, facecolor='#ffd21f',
                   edgecolor='black', linewidth=0.8, label='推荐点', zorder=5)
        ax.set_xlabel('烘焙墙钟 (s)'); ax.set_ylabel(title); ax.legend(fontsize=8); ax.grid(alpha=0.3)
        ax.set_title(f'成本–质量：{title}')
    fig.tight_layout(); fig.savefig(os.path.join(FIGS, 'pareto_pair_wall.png'), dpi=130)
    plt.close(fig)

    # 图 2：梯度实验 面数 vs 三类指标（default / tight）
    grad_pts = [p for p in pts if p['source'] == 'gradient']
    fig, axes = plt.subplots(1, 3, figsize=(15, 4.6))
    for ax, metric, title in zip(axes, ['tilt_mean', 'ao_black_pct', 'curv_missed_pct'],
                                 ['法线倾角均值 (°)', 'AO 黑占比 (%)', '曲率漏投 (%)']):
        for cfg, mk, col in [('default', 'o', '#999999'), ('tight', 's', '#1f77b4'),
                             ('b2', '^', '#2ca02c')]:
            sub = [p for p in grad_pts if p['config'].endswith(cfg) and p['nfaces']]
            xs = [p['nfaces'] for p in sub]; ys = [p[metric] for p in sub]
            ax.scatter(xs, ys, marker=mk, color=col, label=cfg, s=38, alpha=0.75)
        ax.set_xscale('log'); ax.set_xticks([5000, 10000, 20000])
        ax.set_xticklabels(['5k', '10k', '20k'])
        ax.set_xlabel('低模面数'); ax.set_ylabel(title); ax.legend(); ax.grid(alpha=0.3)
        ax.set_title(f'面数梯度：{title}')
    fig.tight_layout(); fig.savefig(os.path.join(FIGS, 'pareto_gradient_faces.png'), dpi=130)
    plt.close(fig)

    # 前沿摘要：每个指标下未被支配的配置计数
    frontier = {}
    for m in QUALITY:
        frontier[m] = {}
        for p in pts:
            if not p['dominated_' + m]:
                key = p['config'] if p['source'] == 'pair' else p['config'].split(':')[1]
                frontier[m][key] = frontier[m].get(key, 0) + 1
    json.dump(frontier, open(os.path.join(DATA, 'pareto_frontier_summary.json'), 'w'), indent=1)
    print('pareto points', len(pts))
    print(json.dumps(frontier, indent=1))


if __name__ == '__main__':
    main()
