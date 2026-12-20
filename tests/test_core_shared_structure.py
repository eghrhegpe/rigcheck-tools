# -*- coding: utf-8 -*-
"""阶段 13：结构/UV/几何/分类共享实现下沉 core 后的契约与行为回归。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from core import body_skin_classify, reportlib, rig_bind_semantics, self_intersect, slots, uv_peek
from infrastructure.registry import slots as slots_compat
from infrastructure.reports import reportlib as report_compat
from tools.body import body_skin_classify as skin_compat
from tools.geometry import self_intersect as si_compat
from tools.rig import rig_bind_semantics as sem_compat
from tools.uv import uv_peek as peek_compat


def main():
    assert reportlib.code is report_compat.code
    assert slots.is_deliver_dir is slots_compat.is_deliver_dir
    assert self_intersect.check_mesh is si_compat.check_mesh
    assert uv_peek.uv_island_labels is peek_compat.uv_island_labels
    assert body_skin_classify.is_skin is skin_compat.is_skin
    assert rig_bind_semantics.inspect is sem_compat.inspect

    assert reportlib.code("bind", "ok") == "bind:ok"
    assert reportlib.verdict_code({"verdict": "FAIL_NO_BIND"}, "bind") == "bind:no_bind"
    assert slots.is_deliver("绑定成品") and slots.is_deliver_dir("绑定工作区（tripo-p2.0）")
    assert slots.deliver_line("绑定工作区（tripo-p2.0）") == "tripo-p2.0"
    assert slots.is_deliver_ptr("asset/绑定成品/x.blend")
    assert slots.is_gen_src("生成源（tripo3d-p2）")

    assert self_intersect.triangulate([[1, 2, 3, 4]]).tolist() == [[0, 1, 2], [0, 2, 3]]
    assert self_intersect.DEFAULT_EPS_REL == 1e-6
    faces_v = [[1, 2, 3, 4]]
    faces_vt = [[1, 2, 3, 4]]
    vt = [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]]
    assert uv_peek.uv_island_count(faces_v, faces_vt, vt, 4) == 1
    assert uv_peek.uv_topo_island_labels(faces_v, faces_vt, vt, 4)[1] == 1
    assert uv_peek.uv_island_count(faces_v, faces_vt, vt, 4) == 1

    assert body_skin_classify.is_skin((0.8, 0.5, 0.4))
    assert not body_skin_classify.is_skin((0.2, 0.2, 0.2))
    assert rig_bind_semantics.legacy_family("DEF-spine") == "spine"
    b = rig_bind_semantics.Bone("DEF-spine", None, (0.0, 0.0, 0.0))
    assert b.deform is True
    print("core shared structure/uv/geometry OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())