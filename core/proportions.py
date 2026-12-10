"""比例/骨长自参照判据（P1 跨件一致性）。

对外部解剖公式一律不引：头长/肩长/头身比不进公式链（§二十.141）。
唯一判据是「同角色多件、同骨集、逐骨长相对中位数偏差」——纯比较，无外部权威。

用法（在 blender 内）:
    from core.proportions import ledger, group_deviations
    L = ledger(rig)                        # {bone: mm}
    dev = group_deviations({"a": L1, "b": L2, "c": L3}, tol=0.05)
"""
DEFAULT_TOL = 0.05
MIN_GROUP = 2


def ledger(rig, deform_only=True):
    """逐骨长台账（mm）。仅统计 use_deform 骨（Blender With-Empty-Groups 语义）。"""
    mw = rig.matrix_world
    out = {}
    for b in rig.data.bones:
        if deform_only and not b.use_deform:
            continue
        out[b.name] = ((mw @ b.tail_local) - (mw @ b.head_local)).length * 1000.0
    return out


def _median(xs):
    xs = sorted(xs)
    n = len(xs)
    if n == 0:
        return 0.0
    return xs[n // 2] if n % 2 else 0.5 * (xs[n // 2 - 1] + xs[n // 2])


def group_deviations(ledgers, tol=DEFAULT_TOL, min_group=MIN_GROUP):
    """ledgers: {piece_id: {bone: mm}} -> 逐件污染嫌疑骨。

    返回 dict:
      common_bones  : 所有件共有的骨数
      names_only    : {piece: sorted(only-here bones)}   命名不一致即骨架不同源
      per_piece     : {piece: {bone: (mm, median, dev), ...}}  只含 |dev| > tol
    """
    keys = list(ledgers)
    res = dict(common_bones=0, names_only={}, per_piece={})
    if len(keys) < min_group:
        res["why"] = "group_too_small(n=%d)" % len(keys)
        for k in keys:
            res["per_piece"][k] = {}
        return res
    sets = {k: set(ledgers[k]) for k in keys}
    common = set.intersection(*sets.values())
    res["common_bones"] = len(common)
    for k in keys:
        only = sorted(sets[k] - common)
        if only:
            res["names_only"][k] = only
    for k in keys:
        bad = {}
        for b in common:
            vals = [ledgers[j][b] for j in keys]
            med = _median(vals)
            if med <= 1e-9:
                continue
            dev = (ledgers[k][b] - med) / med
            if abs(dev) > tol:
                bad[b] = (round(ledgers[k][b], 2), round(med, 2), round(dev, 3))
        res["per_piece"][k] = bad
    return res


def severity(bad):
    """污染嫌疑骨的量级分级：>2x 为 CRIT，>0.5x 为 HIGH，其余 MED。"""
    out = {}
    for b, (v, med, dev) in bad.items():
        a = abs(dev)
        out[b] = "CRIT" if a >= 1.0 else ("HIGH" if a >= 0.5 else "MED")
    return out
