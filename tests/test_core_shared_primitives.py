# -*- coding: utf-8 -*-
"""core 共享原语回归：mesh_topo / units_contract / limb_geom 下沉后保持兼容。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import limb_geom, mesh_topo, units_contract
from mesh import mesh_topo as topo_compat
from tools.gate import units_contract as units_compat
from tools.geometry import limb_geom as limb_compat


def main():
    # 1) 旧路径只做转发，函数对象保持一致
    assert topo_compat.component_labels is mesh_topo.component_labels
    assert topo_compat.lazy_union_find is mesh_topo.lazy_union_find
    assert units_compat.waist_z is units_contract.waist_z
    assert units_compat.Landmarks is units_contract.Landmarks
    assert limb_compat.seg_dist is limb_geom.seg_dist
    assert limb_compat.heat is limb_geom.heat

    # 2) 并查集核心契约
    roots = mesh_topo.component_labels(6, [(0, 1), (1, 2), (3, 4)])
    assert roots.tolist()[:5] == [0, 0, 0, 3, 3], roots.tolist()
    assert roots[5] == 5
    find, union = mesh_topo.union_find(3)
    assert union(0, 1) and not union(0, 1) and find(1) == find(0)

    # 3) 单位/身高契约
    L = units_contract.Landmarks(-0.001, 0.8177)
    assert abs(L.z(0.66772) - 0.545) < 1e-3
    assert abs(units_contract.abs_to_frac(L.z(0.25), -0.001, 0.8177) - 0.25) < 1e-9
    assert units_contract.check_height(0.8177)[1] == "OK"
    assert units_contract.check_height(82.0)[1] == "UNIT_OUT_OF_RANGE"
    assert units_contract._rc_ROOT == str(Path(__file__).resolve().parent.parent)

    # 4) 几何纯函数
    assert limb_geom.bare("DEF-f_index.01.L") == "f_index"
    assert limb_geom.split_bone("DEF-upper_arm.L") == ("DEF-upper_arm", "L")
    assert len(limb_geom.bary_grid(2)) == 6

    print("core shared primitives OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())