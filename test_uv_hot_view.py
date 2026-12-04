# AI生成
"""test_uv_hot_view — UV 热区正视图投影 + uvmap 兜底登记回归测试（2026-12-04 建）

背景：定位 tab 原先只有 2D 身高带（几个彩点落在头/肩/胸腰/腿高度）+ 数字，用户体感
「定了个寂寞——连 three 或 uv 图都不显示」。根因不是数据缺，是两处读侧漏：
① 芳乃 sym_animated 的 uvmap PNG 在盘（27KB）但 JSON 字段 uvmap=None（12-02 重跑读数
   没带 --uvmap，reports 是生成物不进库，改 JSON 会被下次重跑冲掉）；
② worst_islands_world 有 glTF 世界坐标 + 标准三视图在盘，却没人把点投影到图上。

本测试钉住三件事：投影坐标落在画布内且方向正确（x 右为正、y 上为正→屏幕翻转）、
底图/GLB/bbox 任一缺失时返回 None（不空挂）、uvmap 空但有在盘 PNG 时补登记且不改源。

用法：python _rigcheck\\test_uv_hot_view.py   # 退出码 0 = 全过
"""
from __future__ import annotations

import json
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio                 # noqa: E402

ensure_utf8_stdio()
import viewer_serve as vs                                   # noqa: E402


def _glb_bytes(mn=(-0.2, 0.0, -0.1), mx=(0.2, 1.0, 0.1)):
    """最小 GLB：JSON chunk 里一个 mesh，POSITION accessor 带 min/max。"""
    doc = {"asset": {"version": "2.0"}, "scene": 0,
           "scenes": [{"nodes": [0]}], "nodes": [{"mesh": 0}],
           "meshes": [{"primitives": [{"attributes": {"POSITION": 0}}]}],
           "accessors": [{"componentType": 5126, "count": 3, "type": "VEC3",
                          "min": list(mn), "max": list(mx)}],
           "bufferViews": [], "buffers": []}
    js = json.dumps(doc).encode("utf-8")
    js += b" " * (-len(js) % 4)
    return b"glTF" + struct.pack("<II", 2, 12 + 8 + len(js)) + struct.pack("<II", len(js), 0x4E4F534A) + js


def test_glb_bbox_reads_position_minmax():
    with tempfile.TemporaryDirectory() as d:
        fp = os.path.join(d, "x.glb")
        with open(fp, "wb") as f:
            f.write(_glb_bytes())
        assert vs._glb_bbox(fp) == ([-0.2, 0.0, -0.1], [0.2, 1.0, 0.1])


def test_glb_bbox_rejects_non_glb():
    with tempfile.TemporaryDirectory() as d:
        fp = os.path.join(d, "x.glb")
        with open(fp, "wb") as f:
            f.write(b"NOTGLB" * 10)
        assert vs._glb_bbox(fp) is None


def test_hot_view_projects_into_canvas():
    """bbox x∈[-0.2,0.2] y∈[0,1] → center y=0.5；点在 (0.1, 0.8) 应落在右上象限。"""
    old_reports, old_find = vs.REPORTS, vs._find_asset_glb
    try:
        with tempfile.TemporaryDirectory() as d:
            vs.REPORTS = d
            stem = "probe"
            sd = os.path.join(d, "shots_" + stem)
            os.makedirs(sd)
            with open(os.path.join(sd, stem + "_front.png"), "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
            glb = os.path.join(d, "deep", stem + ".glb")
            os.makedirs(os.path.dirname(glb))
            with open(glb, "wb") as f:
                f.write(_glb_bytes())
            vs._find_asset_glb = lambda adir, s: glb     # 深层路径由指针解析，函数内不该只认根直属
            hv = vs._uv_hot_view("assetX", stem, [{"center_xyz_m": [0.1, 0.8, 0], "px_per_m": 120}])
            assert hv and len(hv["points"]) == 1
            p = hv["points"][0]
            assert p["px"] > 50 and p["py"] < 50, f"右上象限：{p}"
            assert 0 <= p["px"] <= 100 and 0 <= p["py"] <= 100
            assert hv["front"].endswith("shots_probe/probe_front.png")
            assert "示意投影" in hv["scale_note"]
    finally:
        vs.REPORTS, vs._find_asset_glb = old_reports, old_find


def test_hot_view_none_without_front_or_glb():
    old_reports, old_find = vs.REPORTS, vs._find_asset_glb
    try:
        with tempfile.TemporaryDirectory() as d:
            vs.REPORTS = d
            vs._find_asset_glb = lambda adir, stem: None
            assert vs._uv_hot_view("assetX", "probe", [{"center_xyz_m": [0, 0.5, 0]}]) is None
    finally:
        vs.REPORTS, vs._find_asset_glb = old_reports, old_find


def test_uvmap_fallback_fills_path_without_touching_source():
    old_reports = vs.REPORTS
    try:
        with tempfile.TemporaryDirectory() as d:
            vs.REPORTS = d
            udir = os.path.join(d, "uv", "assetX")
            os.makedirs(udir)
            png = os.path.join(udir, "part_uvmap.png")
            with open(png, "wb") as f:
                f.write(b"\x89PNG\r\n\x1a\n")
            src = {"file": "part.glb", "uvmap": None}
            got = vs._uv_map_fallback("assetX", "part_uv.json", src)
            assert got["uvmap"] == "_rigcheck/reports/uv/assetX/part_uvmap.png"
            assert "补登记" in got["uvmap_note"]
            assert src["uvmap"] is None          # 源 dict 未改（reports 不落盘）
            assert vs._uv_map_fallback("assetX", "part_uv.json", {"uvmap": "kept"})["uvmap"] == "kept"
    finally:
        vs.REPORTS = old_reports


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for t in tests:
        try:
            t()
            print("PASS", t.__name__)
        except Exception as e:
            failed += 1
            print("FAIL", t.__name__, repr(e))
    print(f"{len(tests) - failed}/{len(tests)} tests passed")
    return 1 if failed else 0           # toollint/test-exit：selftest 要能判红


if __name__ == "__main__":
    sys.exit(main())
