# -*- coding: utf-8 -*-
"""texgen_atlas（Atlas Group 规划 + 等纹素预算模拟器）单测。"""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__)); REPO = os.path.dirname(HERE); sys.path.insert(0, REPO)
from texgen import texgen_atlas as A


def test_simulate_budget_user_example():
    r = A.simulate_budget({2048: 3, 1024: 4})
    assert r["total_texels"] == 4096 * 4096 == 16777216, r
    assert r["relative_to_4k"] == 1.0 and r["texture_count"] == 7, r
    assert r["base_mib"] == 64.0, r
    assert abs(r["mipmap_mib"] - 85.3333) < 0.01, r
    one = A.simulate_budget({4096: 1})
    assert one["total_texels"] == r["total_texels"] and one["base_mib"] == 64.0, one
    no_mip = A.simulate_budget({2048: 3, 1024: 4}, mipmaps=False)
    assert no_mip["mipmap_mib"] == no_mip["base_mib"] == 64.0, no_mip
    print("OK simulate_budget_user_example", r["total_texels"], r["mipmap_mib"])


def test_plan_atlas_groups_respects_budget_and_priorities():
    parts = [
        {"name": "脸", "kind": "face", "area3": 5.0},
        {"name": "发", "kind": "hair", "area3": 20.0},
        {"name": "衣服", "kind": "clothes", "area3": 40.0},
        {"name": "身体", "kind": "body", "area3": 30.0},
        {"name": "配饰", "kind": "accessories", "area3": 10.0},
    ]
    p = A.plan_atlas_groups(parts, budget_res=4096, min_res=512)
    assert p["texture_count"] == 5 and p["material_slots"] == 5, p
    assert p["used_texels"] <= p["budget_texels"] == 4096 * 4096, p
    assert p["budget"]["mipmap_mib"] <= p["baseline_4k"]["mipmap_mib"] + 1e-6, p
    for g in p["groups"]:
        assert g["res"] in A.DEFAULT_ALLOWED_RES and g["res"] >= 512, g
    by = {g["name"]: g for g in p["groups"]}
    assert by["脸"]["res"] >= by["配饰"]["res"], by
    assert by["衣服"]["res"] >= 1024 and by["发"]["res"] >= 1024, by
    # 单部件预算=一张 4K → 应拿满 4096
    one = A.plan_atlas_groups([{"name": "face", "kind": "face", "area3": 1}], budget_res=4096)
    assert one["groups"][0]["res"] == 4096 and one["used_texels"] == 4096 * 4096, one
    print("OK plan_atlas_groups_respects_budget_and_priorities",
          {g["name"]: g["res"] for g in p["groups"]}, p["budget_used_frac"])


def test_plan_rejects_impossible_budget():
    try:
        A.plan_atlas_groups([{"name": "a"}, {"name": "b"}], budget_texels=512 * 512, min_res=512)
        raise AssertionError("should reject impossible budget")
    except ValueError as e:
        assert "预算" in str(e), e
    try:
        A.plan_atlas_groups([], budget_res=4096)
        raise AssertionError("should reject empty parts")
    except ValueError:
        pass
    print("OK plan_rejects_impossible_budget")


def test_infer_kind_chinese_english():
    assert A.infer_kind("脸") == "face"
    assert A.infer_kind("后发1") == "hair"
    assert A.infer_kind("水手服 衣") == "clothes"
    assert A.infer_kind("肌") == "body"
    assert A.infer_kind("eyeline.png") == "face_features"
    assert A.infer_kind("神之眼1") == "accessories"
    assert A.infer_kind("???") == "other"
    print("OK infer_kind_chinese_english")


def test_cli_simulate_and_parts(tmp_path=None):
    td = tempfile.mkdtemp(prefix="texgen_atlas_test_")
    jp = os.path.join(td, "plan.json")
    pj = os.path.join(td, "parts.json")
    with open(pj, "w", encoding="utf-8") as fh:
        json.dump([{"name": "face", "kind": "face", "area3": 5},
                   {"name": "clothes", "kind": "clothes", "area3": 40}], fh)
    rc = A.main(["--parts-json", pj, "--budget-res", "2048", "--json", jp])
    assert rc == 0 and os.path.isfile(jp), rc
    d = json.load(open(jp, encoding="utf-8"))
    assert d["texture_count"] == 2 and d["budget_texels"] == 2048 * 2048, d
    print("OK cli_simulate_and_parts", d["budget"]["total_texels"])


def test_plan_quality_weights_flip_choice_under_same_budget():
    parts = [
        {"name": "a", "kind": "other", "area3": 20.0},
        {"name": "b", "kind": "other", "area3": 20.0},
        {"name": "c", "kind": "other", "area3": 20.0},
        {"name": "d", "kind": "other", "area3": 20.0},
        {"name": "hair", "kind": "hair", "area3": 1.0},
    ]
    base = A.plan_atlas_groups(parts, budget_res=2048, min_res=512)
    by0 = {g["name"]: g["res"] for g in base["groups"]}
    assert base["used_texels"] == 3 * 1024 * 1024 + 2 * 512 * 512, base
    q = A.plan_atlas_groups(parts, budget_res=2048, min_res=512,
                            quality_weights={"hair": 25.0})
    by = {g["name"]: g["res"] for g in q["groups"]}
    assert by["hair"] == 1024 and by0["hair"] == 512, (by0, by)
    assert q["used_texels"] == base["used_texels"], (base["used_texels"], q["used_texels"])
    assert q["quality_weighted"] is True and base["quality_weighted"] is False, (q["quality_weighted"], base["quality_weighted"])
    assert q["quality_weights"]["hair"] == 25.0 and by["hair"] >= 512, q
    # part 内联字段也能生效，无需单独 mapping
    p2 = [dict(x) for x in parts]
    p2[4]["quality_weight"] = 25.0
    inline = A.plan_atlas_groups(p2, budget_res=2048, min_res=512)
    assert {g["name"]: g["res"] for g in inline["groups"]} == by, inline
    print("OK plan_quality_weights_flip_choice_under_same_budget", by0, "->", by)


def test_plan_quality_min_res_hard_constraint_and_validation():
    parts = [
        {"name": "body", "kind": "body", "area3": 100.0},
        {"name": "clothes", "kind": "clothes", "area3": 50.0},
        {"name": "small", "kind": "accessories", "area3": 10.0},
        {"name": "tiny", "kind": "other", "area3": 1.0},
        {"name": "face", "kind": "face", "area3": 0.5},
    ]
    p = A.plan_atlas_groups(parts, budget_res=4096, min_res=512,
                            min_res_by_name={"face": 2048})
    by = {g["name"]: g for g in p["groups"]}
    assert by["face"]["res"] == 2048 and by["face"]["min_res"] == 2048, by
    assert p["min_res_by_name"]["face"] == 2048 and p["used_texels"] <= p["budget_texels"], p
    assert sum(g["texels"] for g in p["groups"]) == p["used_texels"], p
    p_inline = [dict(x) for x in parts]
    p_inline[4]["min_res"] = 2048
    pi = A.plan_atlas_groups(p_inline, budget_res=4096, min_res=512)
    assert {g["name"]: g["res"] for g in pi["groups"]} == {g["name"]: g["res"] for g in p["groups"]}, pi
    # 所有 5 组强制 2048 → 5*16=80 units > 64，必须不可行
    try:
        A.plan_atlas_groups(parts, budget_res=4096, min_res=512,
                            min_res_by_name={x["name"]: 2048 for x in parts})
        raise AssertionError("should reject infeasible min_res constraints")
    except ValueError as e:
        assert "无可行" in str(e) or "预算" in str(e), e
    for bad in ({"quality_weight": 0.0}, {"quality_weight": -1.0}, {"quality_weight": float("nan")}):
        pp = [dict(x) for x in parts]
        pp[0].update(bad)
        try:
            A.plan_atlas_groups(pp, budget_res=2048)
            raise AssertionError("should reject bad quality_weight %r" % (bad,))
        except ValueError as e:
            assert "quality_weight" in str(e), e
    try:
        A.plan_atlas_groups(parts, budget_res=2048, quality_weights={"missing": 2.0})
        raise AssertionError("should reject unknown part name")
    except ValueError as e:
        assert "未知部件" in str(e), e
    try:
        A.plan_atlas_groups(parts, budget_res=2048, min_res_by_name={"face": 1000})
        raise AssertionError("should reject non-allowed min_res")
    except ValueError as e:
        assert "allowed_res" in str(e), e
    print("OK plan_quality_min_res_hard_constraint_and_validation", by["face"]["res"], p["used_texels"])


def test_plan_importance_visibility_optional_inputs():
    parts = [
        {"name": "a", "kind": "other", "area3": 20.0},
        {"name": "b", "kind": "other", "area3": 20.0},
        {"name": "c", "kind": "other", "area3": 20.0},
        {"name": "d", "kind": "other", "area3": 20.0},
        {"name": "closeup", "kind": "other", "area3": 1.0},
    ]
    base = A.plan_atlas_groups(parts, budget_res=2048, min_res=512)
    b0 = {g["name"]: g["res"] for g in base["groups"]}
    assert b0["closeup"] == 512 and base["importance_weighted"] is False, base
    imp = A.plan_atlas_groups(parts, budget_res=2048, min_res=512,
                              importance={"closeup": 4.0}, visibility={"closeup": 8.0})
    bi = {g["name"]: g["res"] for g in imp["groups"]}
    assert bi["closeup"] == 1024 and imp["used_texels"] == base["used_texels"], (b0, bi)
    assert imp["importance_weighted"] is True and imp["importance_by_name"]["closeup"] == 4.0, imp
    assert imp["visibility_by_name"]["closeup"] == 8.0 and "importance" in imp["objective"], imp
    # 内联字段
    p2 = [dict(x) for x in parts]
    p2[4]["importance"] = 4.0; p2[4]["visibility"] = 8.0
    inline = A.plan_atlas_groups(p2, budget_res=2048, min_res=512)
    assert {g["name"]: g["res"] for g in inline["groups"]} == bi, inline
    # 非法值/未知部件拒绝
    for kw in ({"importance": {"closeup": 0.0}}, {"visibility": {"closeup": -2.0}},
               {"importance": {"missing": 2.0}}):
        try:
            A.plan_atlas_groups(parts, budget_res=2048, **kw)
            raise AssertionError("should reject %r" % (kw,))
        except ValueError:
            pass
    print("OK plan_importance_visibility_optional_inputs", b0, "->", bi)


CASES = [test_simulate_budget_user_example, test_plan_atlas_groups_respects_budget_and_priorities,
         test_plan_rejects_impossible_budget, test_infer_kind_chinese_english,
         test_cli_simulate_and_parts, test_plan_quality_weights_flip_choice_under_same_budget,
         test_plan_quality_min_res_hard_constraint_and_validation,
         test_plan_importance_visibility_optional_inputs]

if __name__ == "__main__":
    for c in CASES:
        c()
    print("ALL PASS", len(CASES))
