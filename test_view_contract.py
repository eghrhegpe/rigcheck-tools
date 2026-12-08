# -*- coding: utf-8 -*-
from view_contract import normalize_view, normalize_views, order, require_pair


def test_aliases():
    assert normalize_view("side") == "right"
    assert normalize_view("side_left") == "left"
    assert normalize_view("side_right") == "right"
    assert normalize_view("persp") == "q34"
    assert normalize_view("left") == "left"


def test_collision():
    try:
        normalize_views({"side": 1, "right": 2})
    except ValueError as e:
        assert "撞名" in str(e)
    else:
        raise AssertionError("expected collision")


def test_order():
    assert order(["back", "side", "front", "q34"]) == ["front", "right", "back", "q34"]


def test_pair_from_legacy():
    assert require_pair(["side", "side_left"]) == []


if __name__ == "__main__":
    test_aliases(); test_collision(); test_order(); test_pair_from_legacy()
    print("test_view_contract 4/4 ok")
