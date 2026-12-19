# -*- coding: utf-8 -*-
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from pathlib import Path
from tools.viewer import shotlib
from view import view_selfcheck
from view.view_contract import normalize_view, normalize_views, order, require_pair, DEFAULT_VIEWS, parse_views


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


def test_internal_defaults_have_no_side():
    assert DEFAULT_VIEWS == ("front", "back", "right")
    assert "side" not in shotlib._VIEW
    assert "side" not in view_selfcheck._ORTHO
    root = Path(__file__).parent.parent
    assert 'default="front,back,side"' not in (root / "view" / "view_compare.py").read_text()
    assert 'default="front,back,side"' not in (root / "run.py").read_text()
    assert '"side": (-90, 0)' not in (root / "bind/bind_views.py").read_text()


def test_parse_views_rejects_unknown_without_silent_default():
    assert parse_views("front,side") == (["front", "right"], [])
    assert parse_views("front,frotn") == (["front"], ["frotn"])
    assert parse_views("") == (list(DEFAULT_VIEWS), [])


if __name__ == "__main__":
    test_aliases(); test_collision(); test_order(); test_pair_from_legacy(); test_internal_defaults_have_no_side()
    test_parse_views_rejects_unknown_without_silent_default()
    print("test_view_contract 6/6 ok")
