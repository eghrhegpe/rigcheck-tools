import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from skirt.skirt_guard import measure_guard  # noqa: E402


def test_no_chain_is_no_measure():
    # 莲-常服那件：3 个 armature 里带 SKIRT 的骨 0 个 → CHAIN 空
    assert measure_guard([], [1866, 3577]) == (False, "no_skirt_chain")


def test_chain_but_no_candidate_verts():
    # GRP 有元素，但 z/权重筛出 0 个 → 量不到
    assert measure_guard(["SKIRT-1", "SKIRT-2"], [0, 0]) == (False, "no_candidate_verts")


def test_empty_cand_list_counts_as_no_measure():
    # 裙对象一个都没加载（SKIRT_OBJS 为空）时 CAND 也是空
    assert measure_guard(["SKIRT-1"], []) == (False, "no_candidate_verts")


def test_ok_only_when_something_measurable():
    assert measure_guard(["SKIRT-1"], [3, 0]) == (True, "")
    assert measure_guard(["SKIRT-1"], [0, 5]) == (True, "")
