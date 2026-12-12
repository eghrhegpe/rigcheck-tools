#!/usr/bin/env python3
"""head_ratio 的桩：颈点判据的可判/不可判边界，及分件口径读法。

三个桩对应真件里实际出现的三类剪影，输入是手搓的逐带剖面，不含任何网格依赖。
"""
from head import head_ratio as HR


def prof(pairs, band=0.01):
    return [{"z0": i * band, "z1": (i + 1) * band, "w": w, "d": w * 0.8, "n": 100}
            for i, w in enumerate(pairs)]


def case_clean():
    """上：发顶收口；中：头最宽；下：颈缩 + 肩展。颈点应在 0.82，头身比 ≈ 5.56。"""
    w = [0.30] * 60          # 躯干 0–0.60
    w += [0.34] * 18         # 胸/肩
    w += [0.15] * 6          # 颈 0.78–0.84
    w += [0.22] * 8          # 头 0.84–0.92
    w += [0.18, 0.15, 0.11, 0.07, 0.03, 0.01]
    m = HR.head_metrics(prof(w))
    assert m["neck_verdict"] == "ok", m
    assert 0.78 <= m["neck_z"] <= 0.86, m
    assert 4.0 <= m["head_ratio"] <= 8.0, m
    return m


def case_taper_only():
    """没有颈缩、从头往下慢慢收——发顶 taper 不能当颈。"""
    w = [0.20] * 80 + [0.19, 0.18, 0.16, 0.13, 0.09, 0.04]
    m = HR.head_metrics(prof(w))
    assert m["head_ratio"] is None, m
    assert m["neck_verdict"] != "ok"
    return m


def case_flat():
    """本件交付那种平剖面：0.86→0.98 还在变宽，任何"颈"都是发梢。"""
    w = [0.20] * 85 + [0.172, 0.174, 0.187, 0.202, 0.193]
    m = HR.head_metrics(prof(w))
    assert m["head_ratio"] is None, m
    return m


def case_parts():
    """分件口径：head bbox 含颈圈重叠 → 头身比偏小；薄片会把 bbox 撑大。"""
    parts = [{"name": "body", "bbox": {"z": [0.48, 1.03], "w": 0.30}},
             {"name": "head", "bbox": {"z": [0.905, 1.167], "w": 0.237}}]
    r = HR.parts_head(parts, 1167.3)
    assert abs(r["part_head_h"] - 0.2245) < 1e-3, r
    assert abs(r["part_head_ratio"] - 4.46) < 0.02, r
    parts[1]["bbox"]["z"] = [0.787, 1.167]        # 薄片混进来
    r2 = HR.parts_head(parts, 1167.3)
    assert r2["part_head_ratio"] < r["part_head_ratio"] - 1.0, (r, r2)
    return r, r2


def main():
    n = 0
    for fn in (case_clean, case_taper_only, case_flat, case_parts):
        out = fn()
        print("PASS", fn.__name__, out if isinstance(out, dict) else "")
        n += 1
    print("PASS 共 %d 桩" % n)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
