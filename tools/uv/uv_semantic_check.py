# -*- coding: utf-8 -*-
"""uv_semantic_check.py — UV 语义质量检测器：把「合法」拆成可执行的语义档位与原因。

为什么存在（汇总踩过的坑）：
  · `audit_legal=True` 只是「面积 > area_tol 的硬重叠为 0」的精确判据，不是「可直接放行」：
      - 内存合法但写 12 位小数落盘后个别刀锋三角退化成非法（roundtrip_audit）；
      - (0, area_tol] 的正重叠被容差放行（休眠/灰区重叠），一放大或重摊就翻（subthreshold_overlap_audit）；
      - 针状退化三角（aspect = 最长边²/面积 极大，常见 1e6+，宽 ~1e-4 px）是上游 xatlas repack 输入债，
        它把 dormant 重叠和视觉采样垃圾一起带进来（蛋糕 48/49 对休眠重叠涉及 aspect>100 的面）；
      - UV 超出 [0,1] 画布不是合法性问题，但贴图/采样直接不成立。
  本模块把这些检查收成一条命令，给出 PASS / WARN / FAIL 档位与中文原因，不再让人自己拼五个审计。

档位规则：
  FAIL  硬非法（whole_atlas_audit.audit_legal=False）｜落盘回读不稳定（legal_stable=False）｜UV 越界
  WARN  合法但带风险：休眠重叠 >0（不可再变换，rescalable_max_scale 给翻线倍率）｜休眠枚举截断｜aspect>1000 针状面 >0
  PASS  以上都不触

用法：
  python3 _rigcheck/tools/uv/uv_semantic_check.py <asset.obj> [--res 2048] [--json out.json]
退出码：0 PASS / 1 FAIL / 2 WARN。函数接口见 semantic_audit / needle_stats；返回键由 uv_terms 登记。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

import argparse
import json
import math
import numpy as np

from tools.uv import uv_legalize as LG
from tools.uv import uv_params as _uv_params
from core import uv_semantic_core as core


def _aspect_key(level):
    """100.0 → 'needle_faces_aspect_gt_100'（整数值不带小数点）。"""
    lv = float(level)
    return "needle_faces_aspect_gt_%s" % (str(int(round(lv))) if abs(lv - round(lv)) < 1e-9 else ("%g" % lv))


def _needle_arrays(VT, F, FT, res=2048):
    """逐面面积/最长边/aspect 数组（三角全等长时 numpy 向量化，多边形回退逐面循环）。
    返回 dict：valid（len>=3）、collapsed（valid 且 area2<=0）、area2、max_edge_px、aspect（非正面积为 0）。"""
    VT = np.asarray(VT, float)
    n = len(F)
    lengths = [len(FT[i]) for i in range(n)]
    if n == 0:
        z = np.zeros(0, float)
        return dict(valid=np.zeros(0, bool), collapsed=np.zeros(0, bool), area2=z, max_edge_px=z, aspect=z)
    if all(l == 3 for l in lengths):
        idx = np.asarray(FT.tolist(), dtype=np.int64)
        P = VT[idx]                                  # (n,3,2)
        x = P[:, :, 0]; y = P[:, :, 1]
        area2 = np.abs((x[:, 1] - x[:, 0]) * (y[:, 2] - y[:, 0])
                       - (y[:, 1] - y[:, 0]) * (x[:, 2] - x[:, 0]))
        dx = P[:, [1, 2, 0], :] - P
        L = np.max(np.hypot(dx[:, :, 0], dx[:, :, 1]), axis=1)
        pos = area2 > 0.0
        asp = np.zeros(n, float)
        asp[pos] = (L[pos] * L[pos]) / area2[pos]
        return dict(valid=np.ones(n, bool), collapsed=~pos, area2=area2,
                    max_edge_px=L * float(res), aspect=asp)
    area2 = np.zeros(n, float); Lpx = np.zeros(n, float); asp = np.zeros(n, float)
    valid = np.zeros(n, bool)
    for fi in range(n):
        ft = [int(x) for x in FT[fi]]
        if len(ft) < 3:
            continue
        valid[fi] = True
        pts = VT[ft]
        x = pts[:, 0]; y = pts[:, 1]
        a2 = abs(float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y)))
        area2[fi] = a2
        d = np.diff(np.vstack([pts, pts[0]]), axis=0)
        L = float(np.max(np.hypot(d[:, 0], d[:, 1])))
        Lpx[fi] = L * float(res)
        if a2 > 0.0:
            asp[fi] = (L * L) / a2
    return dict(valid=valid, collapsed=valid & (area2 <= 0.0), area2=area2,
                max_edge_px=Lpx, aspect=asp)


_NEEDLE_STATS_DEFAULTS = {
    "res": 2048, "aspect_levels": (100.0, 1000.0, 10000.0), "_arrays": None,
}
_NEEDLE_STATS_LEGACY_KEYS = ("res", "aspect_levels", "_arrays")
normalize_needle_stats_params = _uv_params.make_param_normalizer(
    _NEEDLE_STATS_DEFAULTS, "needle_stats")


def needle_stats(VT, F, FT, *legacy, **options):
    """针状/退化三角统计（逐面，UV 单位下算 aspect 再换算 px）。

    aspect = 最长 UV 边² / |UV 面积²|（对三角即 最长边/最小高；对多边形是统一代理），
    面积² = 3 与多边形面积的 2 倍（鞋带公式绝对值）。退化（面积²<=0）面记 collapsed_faces，
    不计入 aspect 分级。needle_uv_area_frac = aspect > 最小阈值 的面的 UV 面积 / 总 UV 面积。
    返回键：faces / collapsed_faces / needle_max_aspect / needle_max_edge_px / needle_faces_aspect_gt_<L>... /
    needle_uv_area_frac（默认阈值 100/1000/10000）。
    """
    bad = [key for key in options if key != "params" and key not in _NEEDLE_STATS_LEGACY_KEYS]
    if bad:
        raise TypeError("needle_stats() got an unexpected keyword argument '%s'" % bad[0])
    cfg = _uv_params.bind_legacy_options(
        normalize_needle_stats_params, _NEEDLE_STATS_LEGACY_KEYS,
        legacy, options, "needle_stats")
    res, aspect_levels, _arrays = cfg["res"], cfg["aspect_levels"], cfg["_arrays"]
    arr = _arrays if _arrays is not None else _needle_arrays(VT, F, FT, res=res)
    levels = [float(x) for x in aspect_levels]
    a2 = arr['area2']; asp = arr['aspect']; Lpx = arr['max_edge_px']
    pos = arr['valid'] & (arr['area2'] > 0.0)
    pos_asp = asp[pos]
    pos_a2 = a2[pos]
    counts = {lv: int(np.count_nonzero(pos_asp > lv)) for lv in levels}
    max_aspect = float(pos_asp.max()) if pos_asp.size else None
    max_edge_px = float(Lpx[pos].max()) if pos_asp.size else 0.0
    uv_area_total = float(pos_a2.sum())
    amin_lv = min(levels) if levels else None
    uv_area_needle = (float(pos_a2[pos_asp > amin_lv].sum()) if amin_lv is not None else 0.0)
    out = dict(faces=len(F), collapsed_faces=int(np.count_nonzero(arr['collapsed'])),
               needle_max_aspect=max_aspect,
               needle_max_edge_px=max_edge_px,
               needle_uv_area_frac=float(uv_area_needle / uv_area_total if uv_area_total > 0 else 0.0))
    for lv in levels:
        out[_aspect_key(lv)] = counts[lv]
    return out

def _out_of_canvas_faces(VT, F, FT, eps=1e-12):
    VT = np.asarray(VT, float)
    lengths = [len(FT[i]) for i in range(len(F))]
    total = sum(lengths)
    if total == 0:
        return 0
    owner = np.repeat(np.arange(len(F), dtype=np.int64), lengths)
    idx = np.fromiter((int(t) for row in FT for t in row), dtype=np.int64, count=total)
    p = VT[idx]
    bad = np.any((p < -eps) | (p > 1.0 + eps), axis=1)
    return int(len(np.unique(owner[bad])))

_SEMANTIC_AUDIT_DEFAULTS = {
    "res": 2048, "area_tol": 1e-12, "zero_tol": 1e-12, "eps": 1e-12,
    "flag_frac": 0.25, "aspect_levels": (100.0, 1000.0, 10000.0),
    "roundtrip": True, "canvas": True, "max_pairs": 200000,
    "risky_charts_limit": 20,
}
_SEMANTIC_AUDIT_LEGACY_KEYS = (
    "res", "area_tol", "zero_tol", "eps", "flag_frac", "aspect_levels",
    "roundtrip", "canvas", "max_pairs", "risky_charts_limit",
)
normalize_semantic_audit_params = _uv_params.make_param_normalizer(
    _SEMANTIC_AUDIT_DEFAULTS, "semantic_audit")


class _SemanticAuditState:
    def __init__(self, mesh, cfg):
        V, VT, F, FT = mesh
        self.cfg = cfg
        self.V = np.asarray(V, float)
        self.VT = np.asarray(VT, float)
        self.F = np.asarray(F, dtype=object)
        self.FT = np.asarray(FT, dtype=object)
        from core import uv_injectivity as _inj
        self.groups = _inj.chart_groups_from_corners(
            self.F, self.FT, list(range(len(self.F))))

    def _run_checks(self):
        cfg = self.cfg
        V, VT, F, FT, groups = self.V, self.VT, self.F, self.FT, self.groups
        area_tol = cfg["area_tol"]; eps = cfg["eps"]
        # 一次 scan_tol=area_tol*1e-6 全图扫描同时供 whole（>area_tol 子集）与 dormant（<=area_tol）使用；
        # 若扫描被 max_pairs 截断，whole 回退自己的 area_tol 扫描 + 逐 chart 精确回退（口径不变）。
        _scan, _area_scan = LG._scan_pairs_dual(
            VT, F, FT, groups, scan_tol=max(1e-30, float(area_tol) * 1e-6),
            area_tol=area_tol, eps=eps, max_pairs=cfg["max_pairs"])
        wa = LG.whole_atlas_audit(
            V, VT, F, FT, zero_tol=cfg["zero_tol"], area_tol=area_tol, eps=eps,
            include_pairs=True, max_pairs=cfg["max_pairs"], groups=groups,
            scan=(_area_scan if _scan['truncated'] else _scan))
        legal_stable = None
        rt = None
        if cfg["roundtrip"]:
            rt = LG.roundtrip_audit(
                V, VT, F, FT, zero_tol=cfg["zero_tol"], area_tol=area_tol, eps=eps,
                max_pairs=cfg["max_pairs"], mem=wa, groups=groups)
            legal_stable = bool(rt['legal_stable'])
        dor = LG.subthreshold_overlap_audit(
            VT, F, FT, groups=groups, area_tol=area_tol, eps=eps,
            flag_frac=cfg["flag_frac"], max_pairs=cfg["max_pairs"], scan=_scan)
        # 输出契约固定给 100/1000/10000 三档；自定义 aspect_levels 不能把这几个键抹掉
        # （否则 n1k 恒 0、WARN 永不触发，risky_charts 也跟着空）。
        _levels = tuple(sorted(set(float(x) for x in cfg["aspect_levels"]) | {100.0, 1000.0, 10000.0}))
        _narr = _needle_arrays(VT, F, FT, res=cfg["res"])
        nd = needle_stats(VT, F, FT, res=cfg["res"], aspect_levels=_levels, _arrays=_narr)
        out_faces = _out_of_canvas_faces(VT, F, FT, eps=eps) if cfg["canvas"] else 0
        max_frac = float(dor['dormant_max_frac'])
        # 枚举被截断时样本 max_frac 只是下界，给出的倍率会系统性偏大（误导为可放大），宁可不给。
        rescale = (math.sqrt(1.0 / max_frac) if (max_frac > 0 and not dor['truncated']) else None)
        self.wa, self.rt, self.legal_stable = wa, rt, legal_stable
        self.dor, self.narr, self.nd = dor, _narr, nd
        self.out_faces, self.max_frac, self.rescale = out_faces, max_frac, rescale

    def _build_risky(self):
        dor, nd, narr = self.dor, self.nd, self.narr
        F, groups = self.F, self.groups
        risky = []
        if dor['dormant_flagged'] or nd.get('needle_faces_aspect_gt_1000', 0) > 0:
            f2c = np.full(len(F), -1, np.int64)
            for gi, fs in enumerate(groups):
                f2c[np.asarray(fs, dtype=np.int64)] = gi
            per = {}
            for d in dor['dormant_flagged_detail']:
                gi = int(d['chart_a'])
                e = per.setdefault(gi, dict(dormant_flagged=0, max_frac=0.0))
                e['dormant_flagged'] += 1
                if d['frac_of_tol'] > e['max_frac']:
                    e['max_frac'] = float(d['frac_of_tol'])
            thr = 1000.0   # 与 canonical needle_faces_aspect_gt_1000 / WARN 阈值同口径
            nmask = (narr['aspect'] > thr) & (narr['area2'] > 0.0) & (f2c >= 0)
            cids = f2c[nmask]
            needle_by_chart = {}
            if cids.size:
                u, cnt = np.unique(cids, return_counts=True)
                needle_by_chart = {int(k): int(v) for k, v in zip(u, cnt)}
            nkey = 'needle_faces_aspect_gt_1000'
            for gi in set(per) | set(needle_by_chart):
                e = per.get(gi, dict(dormant_flagged=0, max_frac=0.0))
                nf = needle_by_chart.get(gi, 0)
                if e['dormant_flagged'] or nf:
                    risky.append(dict(chart=int(gi), dormant_flagged=int(e['dormant_flagged']),
                                      max_frac=round(e['max_frac'], 6),
                                      flip_scale=(round(math.sqrt(1.0 / e['max_frac']), 4) if e['max_frac'] > 0 else None),
                                      **{nkey: int(nf)}))
            risky.sort(key=lambda z: (-z['max_frac'], z['flip_scale'] or 0.0, -z.get(nkey, 0), z['chart']))
            risky = risky[:int(self.cfg["risky_charts_limit"])]
        return risky

    def _build_reasons(self, risky):
        cfg = self.cfg
        wa, dor, nd = self.wa, self.dor, self.nd
        legal_stable = self.legal_stable
        out_faces, max_frac, rescale = self.out_faces, self.max_frac, self.rescale
        reasons = []
        if not wa['audit_legal']:
            reasons.append('硬非法：bad_charts=%d whole_pairs=%d cross_chart_pairs=%d（精确审计 audit_legal=False）'
                           % (wa['bad_charts'], wa['whole_pairs'], wa['cross_chart_pairs']))
        if cfg["roundtrip"] and not legal_stable:
            reasons.append('落盘回读不稳定：内存合法=%s 回读合法=%s（12 位小数舍入后翻成非法）'
                           % (wa['audit_legal'], self.rt['reload_legal']))
        if out_faces > 0:
            reasons.append('UV 越界：%d 个面角点超出 [0,1]（eps=%g）' % (out_faces, cfg["eps"]))
        if dor['truncated']:
            reasons.append('休眠重叠枚举截断（truncated）：休眠对只是下界（>=%d）' % dor['dormant_pairs'])
        if dor['dormant_pairs'] > 0:
            risk = (('不可再变换：均匀放大 %.3f× 就越过 area_tol' % rescale) if rescale else
                    ('枚举截断：样本仅下界，无法给出安全倍率' if dor['truncated'] else ''))
            reasons.append('灰区/休眠重叠：%d 对（高危 %d 对 >%g×tol，跨 chart %d；最大 %.3f×tol）；%s'
                           % (dor['dormant_pairs'], dor['dormant_flagged'], cfg["flag_frac"],
                              dor['dormant_cross_chart'], max_frac, risk))
        n100 = nd.get('needle_faces_aspect_gt_100', 0)
        n1k = nd.get('needle_faces_aspect_gt_1000', 0)
        n10k = nd.get('needle_faces_aspect_gt_10000', 0)
        if n1k > 0:
            reasons.append('针状面：aspect>1000 共 %d 个（>100 共 %d，>10000 共 %d；最长边 %.1f px；'
                           'aspect>100 的 UV 面积占比 %.3g）——上游退化三角'
                           % (n1k, n100, n10k, nd['needle_max_edge_px'], nd['needle_uv_area_frac']))
        return reasons

    def _build_result(self, reasons, risky):
        cfg = self.cfg
        wa, dor, nd = self.wa, self.dor, self.nd
        legal_stable = self.legal_stable
        out_faces, max_frac, rescale = self.out_faces, self.max_frac, self.rescale
        within = wa.get('within', {})
        n100 = nd.get('needle_faces_aspect_gt_100', 0)
        n1k = nd.get('needle_faces_aspect_gt_1000', 0)
        n10k = nd.get('needle_faces_aspect_gt_10000', 0)
        fail = (not wa['audit_legal']) or (cfg["roundtrip"] and not legal_stable) or (out_faces > 0)
        warn = (dor['dormant_pairs'] > 0) or dor['truncated'] or (n1k > 0)
        verdict = 'FAIL' if fail else ('WARN' if warn else 'PASS')
        return dict(
            semantic_verdict=verdict, reasons=reasons,
            audit_legal=bool(wa['audit_legal']), legal_stable=legal_stable,
            charts=int(wa['charts']), faces=int(wa['faces']),
            bad_charts=int(wa['bad_charts']), whole_pairs=int(wa['whole_pairs']),
            cross_chart_pairs=int(wa['cross_chart_pairs']),
            degenerate_triangles=int(within.get('degenerate_triangles', 0)),
            flipped_faces=int(within.get('flipped_faces', 0)),
            canonical_flipped_faces=int(within.get('canonical_flipped_faces', 0)),
            dormant_pairs=int(dor['dormant_pairs']),
            dormant_cross_chart=int(dor['dormant_cross_chart']),
            dormant_flagged=int(dor['dormant_flagged']),
            dormant_max_frac=max_frac, dormant_truncated=bool(dor['truncated']),
            rescalable_max_scale=(float(rescale) if rescale is not None else None),
            needle_faces_aspect_gt_100=int(n100),
            needle_faces_aspect_gt_1000=int(n1k),
            needle_faces_aspect_gt_10000=int(n10k),
            needle_uv_area_frac=float(nd['needle_uv_area_frac']),
            needle_max_edge_px=float(nd['needle_max_edge_px']),
            collapsed_faces=int(nd['collapsed_faces']),
            out_of_canvas_faces=int(out_faces),
            risky_charts=risky, res=cfg["res"], area_tol=float(cfg["area_tol"]),
            flag_frac=float(cfg["flag_frac"]),
        )

    def run(self):
        self._run_checks()
        risky = self._build_risky()
        reasons = self._build_reasons(risky)
        return self._build_result(reasons, risky)


def semantic_audit(V, VT, F, FT, *legacy, **options):
    """一条命令给 UV 图集的语义档位（PASS/WARN/FAIL）与中文原因。

    汇总五道检查（全部复用既有共享实现，不另立判据）：
      whole_atlas_audit（硬非法）/ roundtrip_audit（落盘回读稳定）/ subthreshold_overlap_audit（休眠重叠）/
      needle_stats（针状面）/ [0,1] 越界。roundtrip=False 或 canvas=False 可关闭对应检查（legal_stable=None）。
    返回键由 uv_terms.API_KEYS['semantic_audit'] 登记：
      semantic_verdict, reasons, audit_legal, legal_stable, charts, faces, bad_charts,
      whole_pairs, cross_chart_pairs, degenerate_triangles, flipped_faces, canonical_flipped_faces,
      dormant_pairs, dormant_cross_chart, dormant_flagged, dormant_max_frac, dormant_truncated,
      rescalable_max_scale, needle_faces_aspect_gt_100/1000/10000, needle_uv_area_frac,
      needle_max_edge_px, collapsed_faces, out_of_canvas_faces, risky_charts, res, area_tol, flag_frac。
    可选配置也可通过 params 映射或关键字覆盖传入；旧位置参数按原顺序兼容。
    """
    params = options.pop("params", None)
    cfg = normalize_semantic_audit_params(params, **options)
    if len(legacy) > len(_SEMANTIC_AUDIT_LEGACY_KEYS):
        raise TypeError('semantic_audit() takes at most %d positional config arguments' % len(_SEMANTIC_AUDIT_LEGACY_KEYS))
    for key in _SEMANTIC_AUDIT_LEGACY_KEYS[:len(legacy)]:
        if key in options or (params is not None and hasattr(params, "keys") and key in params):
            raise TypeError("semantic_audit() got multiple values for argument '%s'" % key)
    for key, value in zip(_SEMANTIC_AUDIT_LEGACY_KEYS, legacy):
        cfg[key] = value
    state = _SemanticAuditState((V, VT, F, FT), cfg)
    return state.run()

def main(argv=None):
    ap = argparse.ArgumentParser(description='UV 语义质量检测（PASS/WARN/FAIL + 原因）')
    ap.add_argument('obj')
    ap.add_argument('--res', type=int, default=2048, help='图集边长（只影响 px 读数，不影响合法性）')
    ap.add_argument('--json', default=None, help='写完整结果 JSON')
    ap.add_argument('--flag-frac', type=float, default=0.25)
    ap.add_argument('--area-tol', type=float, default=1e-12)
    ap.add_argument('--no-roundtrip', action='store_true', help='跳过落盘回读（快，但 legal_stable=None）')
    ap.add_argument('--no-canvas', action='store_true', help='跳过 [0,1] 越界检查')
    a = ap.parse_args(argv)
    from core.cli import require_input_file
    if not require_input_file(a.obj, '输入 OBJ'):
        return 2
    V, VT, F, FT = core.load_obj(a.obj)
    r = semantic_audit(V, VT, F, FT, res=a.res, flag_frac=a.flag_frac, area_tol=a.area_tol,
                       roundtrip=not a.no_roundtrip, canvas=not a.no_canvas)
    print('UVSEM %-34s %-4s charts=%-4d faces=%-5d bad=%-2d whole=%-3d dormant=%-4d flagged=%-3d '
          'needles>1k=%-3d out=%-3d'
          % (_os.path.basename(a.obj), r['semantic_verdict'], r['charts'], r['faces'],
             r['bad_charts'], r['whole_pairs'], r['dormant_pairs'], r['dormant_flagged'],
             r['needle_faces_aspect_gt_1000'], r['out_of_canvas_faces']))
    for s in r['reasons']:
        print('  - ' + s)
    if a.json:
        write_json(a.json, r, ensure_ascii=False, indent=1)
        print('UVSEM json=%s' % a.json)
    return {'PASS': 0, 'FAIL': 1, 'WARN': 2}[r['semantic_verdict']]


if __name__ == '__main__':
    raise SystemExit(main())