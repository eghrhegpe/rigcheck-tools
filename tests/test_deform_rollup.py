# -*- coding: utf-8 -*-
"""MeshScope 形变度量拆件不变性：同几何拆成多件后 global/semantic/判词不漂移。"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.deform_rollup import rollup_deformation, verdict_reasons  # noqa: E402


def _sample():
    rng = np.random.default_rng(20261219)
    stretch = np.concatenate([np.ones(900), rng.normal(1.05, 0.04, 95), [2.6, 1.45, 1.32, 1.21, 3.1]])
    collapse = np.concatenate([np.ones(900), rng.normal(0.85, 0.1, 95),
                               [0.17, 0.25, 0.9, 1.0, 1.0]])
    return stretch, collapse


def _semantic(d):
    return {k: v for k, v in d.items() if k != "meshes"}


def test_material_split_invariance():
    stretch, collapse = _sample()
    cut = [0, 300, 700, len(stretch)]
    single = rollup_deformation({"all": {"stretch": stretch, "collapse": collapse}},
                                part_of={"all": "body"})
    split_samples = {}
    for i in range(3):
        a, b = cut[i], cut[i + 1]
        split_samples["body_%d_material" % i] = {
            "stretch": stretch[a:b], "collapse": collapse[a:b]}
    split = rollup_deformation(split_samples,
                               part_of={k: "body" for k in split_samples})
    assert single["global"] == split["global"]
    assert _semantic(single["parts"]["body"]) == _semantic(split["parts"]["body"])
    assert single["worst_part_p99"] == split["worst_part_p99"]
    assert single["exceedance_ratio"] == split["exceedance_ratio"]
    assert verdict_reasons(single) == verdict_reasons(split)


def test_worst_mesh_differs_but_semantic_verdict_stable():
    stretch, collapse = _sample()
    # 把最坏缺陷区单独拆件：worst_mesh_p99 会被抬高，但 part 并集不变
    rest_idx = np.arange(len(stretch))
    mask = np.ones(len(stretch), dtype=bool)
    mask[-5:] = False
    a = rollup_deformation({"body": {"stretch": stretch, "collapse": collapse}},
                           part_of={"body": "body"})
    b = rollup_deformation({
        "body": {"stretch": stretch[mask], "collapse": collapse[mask]},
        "defect_island": {"stretch": stretch[~mask], "collapse": collapse[~mask]},
    }, part_of={"body": "body", "defect_island": "body"})
    assert a["worst_mesh_p99"] != b["worst_mesh_p99"]
    assert a["global"] == b["global"]
    assert _semantic(a["parts"]["body"]) == _semantic(b["parts"]["body"])
    assert a["worst_part_p99"] == b["worst_part_p99"]
    assert verdict_reasons(a) == verdict_reasons(b)


def test_empty_samples_neutral_and_no_crash():
    m = rollup_deformation({}, part_of={})
    assert m["global_p99"] == 1.0 and m["worst_part_p99"] == 1.0
    assert m["exceedance_ratio"] == 0.0 and m["worst_mesh"] is None
    assert verdict_reasons(m)[0] == "OK"


CASES = [("按材质拆件不变性（global/semantic/verdict）", test_material_split_invariance),
         ("缺陷单独拆件不改变部件判词", test_worst_mesh_differs_but_semantic_verdict_stable),
         ("空样本中性返回", test_empty_samples_neutral_and_no_crash)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn(); print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e)); bad += 1
    print("形变度量拆件不变性 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
