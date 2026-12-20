"""test_atlas_class.py — classification thresholds and summary JSON contract."""
import json

from tools.uv import atlas_class as ac


def test_classify_thresholds_and_series_fallback():
    assert ac._classify({"welded_shells": 0, "max_shell_share": 0.99}) == "CLEAN"
    assert ac._classify({"welded_shells": 2, "max_shell_share": 0.80}) == "MONO"
    assert ac._classify({"welded_shells": 2, "max_shell_share": 0.79}) == "WELD_ARM"
    assert ac._series_of({"file": "series/body.obj"}) == "body.obj"
    assert ac._series_of({"file": "single.obj"}) == "?"


def test_main_writes_summary_and_skips_error_rows(tmp_path, monkeypatch, capsys):
    src = tmp_path / "scan.jsonl"
    rows = [
        {"file": "charA/body.obj", "welded_shells": 0, "max_shell_share": 0.0, "uv": True, "verts": 10},
        {"file": "charA/head.obj", "welded_shells": 2, "max_shell_share": 0.9, "uv": False, "verts": 20},
        {"file": "charB/arm.obj", "welded_shells": 1, "max_shell_share": 0.4, "uv": True, "verts": 30},
        {"file": "bad.obj", "error": "missing"},
        {"file": "single.obj", "welded_shells": 3, "max_shell_share": 0.7, "uv": False, "verts": 40},
    ]
    src.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(ac, "_save_chart", lambda pre, rows, ser: print("CLASS chart skipped"))
    pre = tmp_path / "out"
    assert ac.main([str(src), "--out", str(pre)]) is None
    out = json.loads((tmp_path / "out_class.json").read_text(encoding="utf-8"))
    assert out == {
        "total": 4, "uv": 2,
        "count": {"CLEAN": 1, "MONO": 1, "WELD_ARM": 2},
        "series": {
            "body.obj": {"n": 1, "welded": 0, "uv": 1},
            "head.obj": {"n": 1, "welded": 1, "uv": 0},
            "arm.obj": {"n": 1, "welded": 1, "uv": 1},
            "?": {"n": 1, "welded": 1, "uv": 0},
        },
    }
    text = capsys.readouterr().out
    assert "CLASS total=4 uv=2/4" in text
    assert "CLASS no_chart" not in text
