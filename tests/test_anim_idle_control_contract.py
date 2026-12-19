# -*- coding: utf-8 -*-
"""anim_idle_control 多网格契约：每件独立分类/求值，角色级跨网格聚合，不再选第一个 MESH。"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
SRC = (HERE / "anim/anim_idle_control.py").read_text(encoding="utf-8")


def test_idle_control_uses_all_bound_mesh_scope():
    assert "build_mesh_scope(" in SRC and "MODE_ALL_BOUND" in SRC
    assert 'type == "MESH"][0]' not in SRC
    assert '"scope": scope.summary()' in SRC
    assert '"meshes": mesh_inv' in SRC
    # 跨网格碰撞按网格对求和，不把不同网格三角形索引拼到同一个数组
    assert "def _group_trees(" in SRC and "def _pair_count(" in SRC
    assert "for info in infos:" in SRC and 'info["name"]' in SRC


def test_idle_control_has_testable_main_and_cli_guard():
    assert "def main(argv=None):" in SRC
    assert 'if __name__ == "__main__":' in SRC
    assert "\nargv = sys.argv" not in SRC
    assert "emit_rc(main())" in SRC


def test_idle_control_per_mesh_deform_and_sleeve_aggregation():
    assert "def _max_deform_mm(" in SRC
    assert "for name, base in base_by_name.items():" in SRC
    assert "def _sleeve_self_count(" in SRC
    assert "sum(self_pairs(vs_by_name[info[\"name\"]], info[\"sleeve\"])" in SRC


CASES = [("idle_control 使用 all_bound MeshScope", test_idle_control_uses_all_bound_mesh_scope),
         ("idle_control 入口可测且无顶层 CLI 副作用", test_idle_control_has_testable_main_and_cli_guard),
         ("idle_control 逐网格形变与袖自交聚合", test_idle_control_per_mesh_deform_and_sleeve_aggregation)]


def main():
    bad = 0
    for name, fn in CASES:
        try:
            fn()
            print("  OK " + name)
        except Exception as e:
            print("  FAIL %s: %s: %s" % (name, type(e).__name__, e))
            bad += 1
    print("idle_control 多网格契约 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
