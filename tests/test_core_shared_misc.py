# -*- coding: utf-8 -*-
"""core 共享权重读法 / 姿态往返 / 既有转发直连回归。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import gate_rc, pose_roundtrip, sidecar_contract, weight_util
from pose import pose_roundtrip as pose_compat
from tools.gate import gate_rc as gate_compat
from tools.gate import sidecar_contract as sidecar_compat
from tools.weight import weight_util as weight_compat


class G:
    def __init__(self, i, w):
        self.group, self.weight = i, w


class V:
    def __init__(self, i, groups):
        self.index, self.groups = i, groups


def main():
    assert weight_util.dominant is weight_compat.dominant
    assert callable(weight_compat.mesh_dom_scan)
    assert pose_roundtrip.skin_meshes is pose_compat.skin_meshes
    assert gate_rc.resolve is gate_compat.resolve
    assert sidecar_contract.normalize_cams is sidecar_compat.normalize_cams

    verts = [V(0, [G(0, 0.25), G(1, 0.75)]), V(1, [G(0, 0.5), G(1, 0.5)])]
    names = ["A", "B"]
    assert list(weight_util.dominant(names, verts)) == [1, 0]
    assert list(weight_util.chain_weight(names, verts, lambda n: n == "B")) == [0.75, 0.5]
    assert list(weight_util.dominant_names(names, verts)) == ["B", "A"]
    assert weight_util.dominant_name(names, verts) == "A"
    print("core shared weight/pose-misc OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())