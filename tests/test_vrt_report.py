"""vrt_report 的单测：连续超差行数判据与自比对。"""
import json
import numpy as np
from tools.viewer.sheet import diagnostic_order
from tools.viewer.vrt_report import longest_run, measure, make_contact_sheet, make_palette_panel, make_family_sheet, make_panel
from pathlib import Path
import paths

# 这个文件七成判据要吃 reports/fixtures/shots 里的真掩膜（280MB，料不进库）。
# 没有这批件时它们会是 SystemExit / IndexError / FileNotFound 各说各话——
# 统一在这里自报跳过，免得 CI 把它们当成七条互相矛盾的红（12-12 实测）。
if not any(paths.FIXTURES_SHOTS.glob("*/*.png")):
    print(f"跳过（不算通过）：缺 {paths.FIXTURES_SHOTS} 下的掩膜（料不进库）")
    raise SystemExit(0)


def test_run_zero_when_isolated_spikes():
    dev = np.zeros(128)
    dev[[10, 40, 90]] = 50
    assert longest_run(dev, 2) == 1


def test_run_counts_contiguous_block():
    dev = np.zeros(128)
    dev[50:56] = 9
    assert longest_run(dev, 2) == 6


def test_run_ignores_below_floor():
    dev = np.ones(128)
    assert longest_run(dev, 2) == 0


def test_self_compare_is_pass_and_zero():
    base = paths.fixture_root("pose_std_base")
    m = measure(base, base, "front")
    assert m["max_edge_dev_px"] == 0
    assert m["verdict"] == "PASS"


def test_contact_order_front_first():
    assert diagnostic_order(["front", "left", "right", "back"]) == ["front", "left", "back", "right"]
    assert diagnostic_order(["front", "right", "back"]) == ["front", "right", "back"]


def test_three_view_uses_three_by_one():
    import tempfile
    shots = paths.fixture_root("bound_c1_1px")
    with tempfile.TemporaryDirectory() as td:
        p = make_contact_sheet(shots, Path(td), [])
        from PIL import Image
        assert Image.open(p).size == (2170, 686)


def test_family_sheet_one_row_per_variant():
    import tempfile
    from PIL import Image
    shots = paths.fixture_root("bound_c1_1px").parent
    members = sorted(shots.glob("bound_c1_*"))
    with tempfile.TemporaryDirectory() as td:
        pages = make_family_sheet("bound_c1", members, Path(td))
        assert len(pages) == 1
        assert Image.open(pages[0]).size == (1570, 1322)
        idx = json.loads((Path(td) / "contact_index.json").read_text())
        assert len(idx["rows"]) == 3
        assert idx["schema"] == "contact_index/v2" and idx["asset"] == "bound_c1"
        meta = json.loads((Path(td) / "family.json").read_text())
        assert [m["name"] for m in meta["members"]] == [m.name for m in members]
        assert meta["schema"] == "family/v1" and meta["view_order"] == ["front", "right", "back"]


def test_family_sheet_paginates_long_family():
    import tempfile
    from PIL import Image
    shots = paths.fixture_root("bound_c4_1024px").parent
    members = sorted(shots.glob("bound_c4_*"))
    with tempfile.TemporaryDirectory() as td:
        pages = make_family_sheet("bound_c4", members, Path(td))
        assert len(pages) == 2
        assert Image.open(pages[0]).size == (1570, 2558)
        assert Image.open(pages[1]).size == (1570, 2146)
        idx = json.loads((Path(td) / "contact_index.json").read_text())
        assert len(idx["rows"]) == 11
        assert "variants" not in idx["info"]
        page1 = json.loads((Path(td) / "contact_index_p1.json").read_text())
        assert "C4" in page1["info"]["page"]["members"][0]["checks"]


def test_vrt_index_keeps_each_view():
    import tempfile
    base = paths.fixture_root("pose_std_base")
    with tempfile.TemporaryDirectory() as td:
        for v in ("front", "left", "right", "back"):
            make_panel(base, base, Path(td), v)
        idx = json.loads((Path(td) / "vrt_index.json").read_text())
        assert idx["views"] == ["front", "left", "right", "back"]
        assert idx["asset"] == "pose_std_base"
        assert idx["view_order"] == ["front", "left", "right", "back"]
        assert all((Path(td) / f"metrics_{v}.json").exists() for v in ("front", "left", "right", "back"))


def test_contact_geometry_ref_avoids_duplicate():
    import tempfile
    shots = paths.fixture_root("bound_c1_1px")
    with tempfile.TemporaryDirectory() as td:
        out = Path(td)
        ref = out / "selfcheck.json"
        ref.write_text(json.dumps({"views": {
            v: {"bbox": [0, 0, 8, 8], "fg_frac": 0.5, "ncomp": 1, "size": [8, 8]}
            for v in ("front", "right", "back")}}), encoding="utf-8")
        assert make_contact_sheet(shots, out, [], geometry_ref=ref).exists()
        idx = json.loads((out / "contact_index.json").read_text())
        assert idx["schema"] == "contact_index/v2"
        assert "views" not in idx["info"]
        assert idx["info"]["selfcheck"] == str(ref)


def test_contact_index_v2_rejects_duplicate_geometry():
    from tools.viewer.vrt_report import index_violations
    ok = {"schema": "contact_index/v2",
          "info": {"selfcheck": "/x/selfcheck.json"}}
    bad = {"schema": "contact_index/v2",
           "info": {"selfcheck": "/x/selfcheck.json", "views": {"front": {"bbox": [0, 0, 1, 1]}}}}
    assert index_violations(ok) == []
    assert "并存" in index_violations(bad)[0]


def test_contact_and_palette_panels():
    import tempfile
    shots = paths.fixture_root("pose_std_left1024")
    with tempfile.TemporaryDirectory() as td:
        assert make_contact_sheet(shots, Path(td), []).exists()
        idx = json.loads((Path(td) / "contact_index.json").read_text())
        assert "info" in idx and len(idx["info"].get("profiles") or {}) == 4
        assert make_palette_panel(shots, Path(td), []).exists()


def test_five_view_contact_uses_three_columns_one_page():
    """四正交 + q34：必须 3 列（3+2）单页；走 2 列会切出 contact_sheet_p2，交付只认首张。"""
    import tempfile
    import shutil
    src = paths.fixture_root("pose_std_base")
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "shots"
        work.mkdir()
        for v in ("front", "left", "right", "back"):
            shutil.copy(src / f"pose_std_base_{v}.png", work / f"x_{v}.png")
        shutil.copy(src / "pose_std_base_front.png", work / "x_q34.png")
        out = Path(td) / "out"
        sheet_path = make_contact_sheet(work, out, [])
        idx = json.loads((out / "contact_index.json").read_text())
        cols = len(idx["columns"])
        assert cols == 3, cols
        assert len(idx["rows"]) == 2, len(idx["rows"])
        assert len(idx["rows"][1]["tiles"]) == 2
        assert idx["info"]["view_order"][-1] == "q34"
        assert sheet_path.exists()
        assert not list(out.glob("contact_sheet_p*.png"))
        assert "5 views" in idx["info"]["subtitle"]



def test_rig_facts_surface_into_contact_info():
    """网格图之外的骨骼信息不能缺位：sidecar 有 rig，contact_index.info 必须带着它。"""
    import tempfile
    import shutil
    src = paths.fixture_root("pose_std_base")
    with tempfile.TemporaryDirectory() as td:
        work = Path(td) / "shots"
        work.mkdir()
        for v in ("front", "left", "right", "back"):
            shutil.copy(src / f"pose_std_base_{v}.png", work / f"x_{v}.png")
        (work / "pose_sidecar.json").write_text(json.dumps({
            "pose_hash": "abc123", "pose_mode": "as-saved",
            "rig": {"armatures": 1, "bones": 168, "bones_deform": 90,
                    "bones_def_named": 87, "meshes": 58,
                    "meshes_weighted": 58, "meshes_armature_mod": 12}}), encoding="utf-8")
        out = Path(td) / "out"
        assert make_contact_sheet(work, out, []).exists()
        idx = json.loads((out / "contact_index.json").read_text())
        rig = idx["info"]["rig"]
        assert rig["bones"] == 168 and rig["bones_def_named"] == 87
        assert rig["meshes_weighted"] == 58
        assert idx["info"]["pose"]["hash"] == "abc123"


def main() -> int:
    test_contact_order_front_first()
    test_three_view_uses_three_by_one()
    test_contact_and_palette_panels()
    test_family_sheet_one_row_per_variant()
    test_family_sheet_paginates_long_family()
    test_vrt_index_keeps_each_view()
    test_run_zero_when_isolated_spikes()
    test_run_counts_contiguous_block()
    test_run_ignores_below_floor()
    test_self_compare_is_pass_and_zero()
    test_five_view_contact_uses_three_columns_one_page()
    test_rig_facts_surface_into_contact_info()
    print("test_vrt_report 12/12 ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
