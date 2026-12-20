# -*- coding: utf-8 -*-
"""core 姿态原语与共享角色分类回归：旧 pose.pose_prims/pose_sweep 入口保持兼容。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np

from core import partclass, pose_prims
from pose import pose_prims as pp_compat
from pose import pose_sweep as ps_compat


class _Edge:
    def __init__(self, a, b):
        self.vertices = (a, b)


class _Mesh:
    def __init__(self, name, edges):
        self.name = name
        self.data = type("D", (), {"edges": [_Edge(*e) for e in edges]})()


def main():
    assert pp_compat._co is pose_prims._co
    assert pp_compat._clear is pose_prims._clear
    assert pp_compat._pose2 is pose_prims._pose2
    assert pp_compat._edges is pose_prims._edges
    assert pp_compat.klass is pose_prims.klass
    assert pp_compat.BASE is pose_prims.BASE
    assert ps_compat._pose2 is pose_prims._pose2
    assert ps_compat.klass is pose_prims.klass

    edges = pose_prims._edges([_Mesh("a", [(0, 1), (1, 2)]), _Mesh("b", [])])
    assert list(edges) == ["a"] and edges["a"].shape == (2, 2)
    assert pose_prims._flush(1) is None

    # 默认命名分类 + 几何 role 覆盖走同一份状态
    assert pose_prims.klass("hair_long_L_01") == "hair"
    assert pose_prims.klass("leg_L_01") == "skin"
    assert pose_prims.klass("head") == "skin"
    pose_prims.set_role_classes({"mystery_part": "cloth"})
    assert pose_prims.klass("mystery_part") == "cloth"
    assert ps_compat.klass("mystery_part") == "cloth"
    pose_prims.set_role_classes({})
    assert pose_prims.klass("mystery_part") == partclass.classify("mystery_part")

    print("core pose prims OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())