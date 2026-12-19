#!/usr/bin/env python3
"""面数梯度烘焙：最差资产 5k（复用 B0/B1）/10k/20k × default / tight / B2 混合，同口径测量。

输出 data/gradient_readings.json：逐资产 × 面数档 × 配置 的指标、面数、成本。
"""
import os, json, sys
sys.path.insert(0, os.path.dirname(__file__))
import common

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')
os.makedirs(DATA, exist_ok=True)
AIDS = ['S104', 'S096', 'S131', 'S107', 'S108', 'S109', 'S032']
LEVELS = [('5k', 5000, None), ('10k', 10000, 't10k'), ('20k', 20000, 't20k')]
CONFIGS = ['default', 'tight', 'b2']


def low_for(aid, tag):
    return common.low_uv(aid, tag) if tag else common.low_uv(aid)


def main():
    analysis = common.load_analysis()
    dec = { (x['asset'], x['target']): x['out_faces'] for x in
            json.load(open(os.path.join(DATA, 'gradient_decimate.json'))) }
    out_path = os.path.join(DATA, 'gradient_readings.json')
    out = json.load(open(out_path)) if os.path.exists(out_path) else {}

    for aid in AIDS:
        out.setdefault(aid, {})
        for label, target, tag in LEVELS:
            out[aid].setdefault(label, {})
            nfaces = 5000 if target == 5000 else dec.get((aid, target))
            low = low_for(aid, tag)
            high = common.high_mesh(aid)
            for cfg in CONFIGS:
                key = cfg
                if key in out[aid][label] and out[aid][label][key].get('rc', 0) == 0:
                    continue
                if label == '5k' and cfg == 'default':
                    rec = dict(analysis['default'][aid]); rec['cost_wall'] = None
                    out[aid][label][key] = rec; continue
                if label == '5k' and cfg == 'tight':
                    rec = dict(analysis['tight'][aid]); rec['cost_wall'] = None
                    out[aid][label][key] = rec; continue
                if cfg == 'default':
                    od = os.path.join(common.BAKE, f'r2_grad_{aid}_{label}_default')
                    r = common.bake(low, high, od, flags=[], keep=('normal', 'ao', 'curvature'))
                    rec = common.analyze_mixed(od, od, od)
                elif cfg == 'tight':
                    od = os.path.join(common.BAKE, f'r2_grad_{aid}_{label}_tight')
                    r = common.bake(low, high, od, flags=common.tight_flags(),
                                    keep=('normal', 'ao', 'curvature'))
                    rec = common.analyze_mixed(od, od, od)
                else:  # b2: tight normal/curv + default AO
                    nc = os.path.join(common.BAKE, f'r2_grad_{aid}_{label}_b2_nc')
                    aod = os.path.join(common.BAKE, f'r2_grad_{aid}_{label}_b2_ao')
                    r1 = common.bake(low, high, nc, flags=common.tight_flags(),
                                     keep=('normal', 'curvature'))
                    r2 = common.bake(low, high, aod, flags=[], keep=('ao',))
                    rec = common.analyze_mixed(nc, aod, nc)
                    r = dict(wall=round((r1['wall'] or 0) + (r2['wall'] or 0), 2), rc=0)
                rec['nfaces'] = nfaces
                rec['cost_wall'] = r['wall']
                rec['rc'] = r['rc']
                out[aid][label][key] = rec
                print('GRAD', aid, label, cfg, 'faces', nfaces,
                      'tilt', rec.get('tilt_mean'), 'ao_black', rec.get('ao_black_pct'),
                      'curv_miss', rec.get('curv_missed_pct'), flush=True)
            json.dump(out, open(out_path, 'w'), ensure_ascii=False, indent=1)
    print('gradient bake done')


if __name__ == '__main__':
    main()
