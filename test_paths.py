# -*- coding: utf-8 -*-
import paths


def test_roots():
    assert paths.asset_root("a").name == "a"
    parts = paths.fixture_root("b").parts
    assert "fixtures" in parts and "shots" in parts
    assert paths.analysis_root("c").name == "c"
    assert paths.legacy_root("d").name == "d"
    assert paths.vrt_fixture_root("e").name == "e"


def test_classify():
    assert paths.classify("viewcompare_x") == "analysis"
    assert paths.classify("overlay_x") == "analysis"
    assert paths.classify("bound_c2_1px") == "fixture"
    assert paths.classify("sheetcheck2") == "vrt_fixture"
    assert paths.classify("朝武芳乃-私服") == "asset"
    assert paths.classify("shots_old") == "legacy"


if __name__ == "__main__":
    test_roots(); test_classify()
    print("test_paths 2/2 ok")
