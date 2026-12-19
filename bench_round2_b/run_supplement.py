#!/usr/bin/env python3
"""补充烘焙：最差倾角/曲率资产（不在 29 个 AO 黑洞名单内）的 B2/B3，供对照拼图。

用法：python3 run_supplement.py S104 S096
"""
import os, json, sys
sys.path.insert(0, os.path.dirname(__file__))
import common, run_pair_bake as R

DATA = os.path.join(common.ROOT, 'round2', 'B', 'data')


def main():
    aids = sys.argv[1:]
    analysis = common.load_analysis()
    out_path = os.path.join(DATA, 'pair_readings.json')
    out = json.load(open(out_path))
    for aid in aids:
        out.setdefault(aid, {})
        out[aid]['B0'] = dict(analysis['default'][aid])
        out[aid]['B1'] = dict(analysis['tight'][aid])
        if 'B2' not in out[aid]:
            print('B2', aid, flush=True)
            out[aid]['B2'] = R.bake_b2(aid)
        if 'B3' not in out[aid]:
            print('B3', aid, flush=True)
            out[aid]['B3'] = R.bake_b3(aid, analysis)
        json.dump(out, open(out_path, 'w'), ensure_ascii=False, indent=1)
    print('supplement done', aids)


if __name__ == '__main__':
    main()
