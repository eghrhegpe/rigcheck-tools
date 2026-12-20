# -*- coding: utf-8 -*-
"""texgen_atlas_pipeline（Atlas Group 多图集生产→单图集回烘闭环）回归。"""
import json, os, sys, tempfile
import numpy as np
from PIL import Image
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from texgen import texgen_atlas_pipeline as P
from tools.uv import uv_semantic_core as core


def _write_quad_obj(path, with_two_mats=False):
    lines = ["# tiny test"]
    if with_two_mats:
        lines += ["mtllib tiny.mtl"]
    # 两个分离的四边形：左低右高
    V = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0),
         (3, 0.2, 0.3), (4, 0.2, 0.3), (3.8, 1.1, 0.6), (3, 0.9, 0.5)]
    VT = [(0.0, 0.0), (0.45, 0.0), (0.45, 0.45), (0.0, 0.45),
          (0.6, 0.1), (0.95, 0.1), (0.95, 0.7), (0.6, 0.7)]
    for v in V:
        lines.append("v %.4f %.4f %.4f" % v)
    for t in VT:
        lines.append("vt %.4f %.4f" % t)
    if with_two_mats:
        lines.append("usemtl face_skin"); lines.append("f 1/1 2/2 3/3 4/4")
        lines.append("usemtl clothes_dress"); lines.append("f 5/5 6/6 7/7 8/8")
    else:
        lines.append("usemtl single"); lines.append("f 1/1 2/2 3/3 4/4"); lines.append("f 5/5 6/6 7/7 8/8")
    open(path, "w", encoding="utf-8").write("\n".join(lines) + "\n")


def test_build_groups_by_material():
    td = tempfile.mkdtemp(prefix="atlas_pipe_")
    obj = os.path.join(td, "a.obj"); _write_quad_obj(obj, with_two_mats=True)
    V, VT, F, FT = core.load_obj(obj)
    mats, fm = P.obj_material_of_faces(obj)
    gs = P.build_atlas_groups(V, VT, F, FT, fm, max_groups=5)
    assert len(gs) == 2, gs
    by = {g["kind"]: g for g in gs}
    assert "face" in by and "clothes" in by, [g["kind"] for g in gs]
    assert sorted(sum((g["faces"] for g in gs), [])) == list(range(len(F)))
    print("OK build_groups_by_material", [(g["name"], g["kind"], len(g["faces"])) for g in gs])


def test_build_groups_single_material_shells():
    td = tempfile.mkdtemp(prefix="atlas_pipe_")
    obj = os.path.join(td, "b.obj"); _write_quad_obj(obj, with_two_mats=False)
    V, VT, F, FT = core.load_obj(obj)
    mats, fm = P.obj_material_of_faces(obj)
    gs = P.build_atlas_groups(V, VT, F, FT, fm, max_groups=5)
    assert len(gs) == 2, gs
    assert sorted(sum((g["faces"] for g in gs), [])) == [0, 1], gs
    assert all(g["area3"] > 0 for g in gs)
    print("OK build_groups_single_material_shells", [(g["name"], g["kind"]) for g in gs])


def test_pipeline_multiatlas_roundtrip_smoke():
    td = tempfile.mkdtemp(prefix="atlas_pipe_")
    obj = os.path.join(td, "a.obj"); _write_quad_obj(obj, with_two_mats=True)
    # 小渐变底图（行 0 = v≈0 存储翻转由 pipeline 统一处理）
    rng = np.random.RandomState(0)
    img = np.zeros((32, 32, 3), np.uint8)
    for y in range(32):
        img[y, :, 0] = int(20 + 180 * y / 31); img[y, :, 1] = int(40 + 150 * y / 31); img[y, :, 2] = 80
    tex = os.path.join(td, "src.png"); Image.fromarray(img).save(tex)
    out = os.path.join(td, "out")
    m = P.run_pipeline(obj, out, basecolor=tex, route="preserve", budget_res=1024,
                       final_res=64, max_groups=2, pad_px=0, verbose=False)
    assert m["material_slots"] == 2 and len(m["group_metrics"]) == 2, m
    assert m["budget"]["total_texels"] <= m["baseline"]["total_texels"], m["budget"]
    for f in ("multi_atlas.obj", "multi_atlas.mtl", "manifest.json"):
        assert os.path.isfile(os.path.join(out, f)), f
    assert os.path.isfile(m["files"]["single_baked"]), m["files"]
    assert m["bake"]["mae_255"] is not None and m["bake"]["common_coverage"] > 0.3, m["bake"]
    assert os.path.isfile(m["bake"]["preview"]), m["bake"]
    # 多图集 OBJ 必须能被自己项目的 loader 读回
    V, VT, F, FT = core.load_obj(os.path.join(out, "multi_atlas.obj"))
    assert len(F) == 4 and len(VT) > 0, (len(F), len(VT))
    print("OK pipeline_multiatlas_roundtrip_smoke", "mae", m["bake"]["mae_255"], "cov", m["bake"]["common_coverage"])


CASES = [test_build_groups_by_material, test_build_groups_single_material_shells,
         test_pipeline_multiatlas_roundtrip_smoke]

if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
