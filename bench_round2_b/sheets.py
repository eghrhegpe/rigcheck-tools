#!/usr/bin/env python3
"""质量对照拼图：B0/B1/B2/B3 map 四联 + 面数梯度对照图。

输出 figs/sheet_mix_<asset>.png 与 figs/sheet_gradient_<asset>.png。
"""
import os, json, sys
import numpy as np, cv2
sys.path.insert(0, os.path.dirname(__file__))
import common
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
FIGS = os.path.join(common.ROOT, 'round2', 'B', 'figs')
PAIR_ASSETS = ['S104', 'S131', 'S032']
GRAD_ASSETS = ['S104', 'S096', 'S131', 'S107', 'S108', 'S109', 'S032']


def load_map(path, kind):
    if not os.path.exists(path):
        return np.full((128, 128, 3), 0.15, np.float32)
    img = cv2.imread(path, cv2.IMREAD_UNCHANGED).astype(np.float32) / 65535.0
    if kind == 'normal':
        return img[:, :, ::-1]
    if img.ndim == 3:
        img = img[:, :, 0]
    return np.stack([img, img, img], axis=-1)


def config_dirs(aid, cfg, readings):
    if cfg == 'B0':
        d = os.path.join(common.BAKE, f'tb_{aid}')
        return d, d, d
    if cfg == 'B1':
        d = os.path.join(common.BAKE, f'tb_tight_{aid}')
        return d, d, d
    if cfg == 'B2':
        nc = os.path.join(common.BAKE, f'r2_b2_{aid}')
        ao = os.path.join(common.BAKE, f'r2_b2_{aid}_ao')
        return nc, ao, nc
    b3 = readings['B3']
    nd = os.path.join(common.BAKE, f'r2_b3_{aid}_normal')
    sel = b3.get('ao_selected') or {}
    ao_scan = {str(x['dist']): x['dir'] for x in b3.get('ao_scan', [])}
    ao_d = os.path.join(common.BAKE, ao_scan.get(str(sel.get('dist')), ''))
    cs = b3.get('curv_selected') or {}
    c_d = common.b3_curv_dir(aid, cs['dist'], cs['radius']) if cs else nd
    return nd, ao_d, c_d


def mix_sheet(aid, readings):
    fig, axes = plt.subplots(4, 3, figsize=(10, 12.5))
    assets = common.load_assets()
    meta = assets.get(aid, {})
    for r, cfg in enumerate(['B0', 'B1', 'B2', 'B3']):
        nd, ad, cd = config_dirs(aid, cfg, readings)
        rec = readings[cfg]
        maps = [('normal', load_map(os.path.join(nd, 'bake_normal.png'), 'normal')),
                ('ao', load_map(os.path.join(ad, 'bake_ao.png'), 'ao')),
                ('curv', load_map(os.path.join(cd, 'bake_curvature.png'), 'curv'))]
        for c, (kind, img) in enumerate(maps):
            ax = axes[r][c]
            ax.imshow(np.clip(img, 0, 1)); ax.axis('off')
            val = {'normal': f"tilt {rec.get('tilt_mean')}°",
                   'ao': f"black {rec.get('ao_black_pct')}%",
                   'curv': f"miss {rec.get('curv_missed_pct')}%"}[kind]
            ax.set_title(f'{cfg} {kind}  {val}', fontsize=10)
    fig.suptitle(f'{aid} {meta.get("char","")}-{meta.get("outfit","")}  B0 default / B1 tight / B2 tight-def / B3 adaptive',
                 fontsize=11)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out = os.path.join(FIGS, f'sheet_mix_{aid}.png')
    fig.savefig(out, dpi=120); plt.close(fig)
    return out


def gradient_sheet(aid, grad):
    levels = ['5k', '10k', '20k']
    fig, axes = plt.subplots(3, 4, figsize=(13, 9.5))
    for r, level in enumerate(levels):
        row = grad[level]
        cells = [('default', 'normal'), ('default', 'ao'), ('tight', 'normal'), ('tight', 'ao')]
        for c, (cfg, kind) in enumerate(cells):
            rec = row.get(cfg, {})
            tag = level
            d = os.path.join(common.BAKE, f'r2_grad_{aid}_{tag}_{cfg}')
            if not os.path.exists(os.path.join(d, f'bake_{kind}.png')):
                d = os.path.join(common.BAKE, f'tb_{aid}') if level == '5k' and cfg == 'default' else \
                    os.path.join(common.BAKE, f'tb_tight_{aid}') if level == '5k' and cfg == 'tight' else d
            img = load_map(os.path.join(d, f'bake_{kind}.png'), kind)
            ax = axes[r][c]; ax.imshow(np.clip(img, 0, 1)); ax.axis('off')
            val = f"tilt {rec.get('tilt_mean')}°" if kind == 'normal' else f"black {rec.get('ao_black_pct')}%"
            ax.set_title(f'{level} {cfg} {kind} {val}', fontsize=9)
    fig.suptitle(f'{aid} 面数梯度 5k/10k/20k × default/tight', fontsize=11)
    fig.tight_layout(rect=[0, 0, 1, 0.96])
    out = os.path.join(FIGS, f'sheet_gradient_{aid}.png')
    fig.savefig(out, dpi=120); plt.close(fig)
    return out


def main():
    pair = json.load(open(os.path.join(DATA, 'pair_readings.json')))
    outs = []
    for aid in PAIR_ASSETS:
        if aid in pair:
            outs.append(mix_sheet(aid, pair[aid]))
    grad = json.load(open(os.path.join(DATA, 'gradient_readings.json')))
    for aid in GRAD_ASSETS:
        if aid in grad:
            outs.append(gradient_sheet(aid, grad[aid]))
    print('\n'.join(outs))


if __name__ == '__main__':
    main()
