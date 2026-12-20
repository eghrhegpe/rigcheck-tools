# AI生成
"""A-01…A-03：旧 z 轴读数必须机械可判为 INVALIDATED_AXIS_ERROR"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "tools" / "part"))

import part_axis as PA  # noqa: E402


def rec(status="VERIFIED", up="y"):
    aud = {"declared_up_axis": None, "inferred_up_axis": up,
           "inferred_method": "min_plane_asymmetry"}
    if status is not None:
        aud["status"] = status
    return {"params": {"axis_audit": aud}}


def test_a01_verified_ok():
    """A-01 VERIFIED + 有轴名 → 可被下游消费。"""
    st, why = PA.classify(rec())
    assert st == PA.OK, why


def test_a02_missing_audit_invalidated():
    """A-02 没有 axis_audit（z 轴时代产物）→ INVALIDATED_AXIS_ERROR。"""
    st, why = PA.classify({"params": {}})
    assert st == PA.BAD and "axis_audit" in why


def test_a03_status_not_verified_invalidated():
    """A-03 status 缺失或非 VERIFIED → 失效；轴名缺失同样失效（不许空口通过）。"""
    assert PA.classify(rec(status=None))[0] == PA.BAD
    assert PA.classify(rec(status="heuristic"))[0] == PA.BAD
    assert PA.classify(rec(up=None))[0] == PA.BAD


def test_a04_scan_reads_json(tmp_path=None):
    """A-04 目录扫描：一条新格式 + 一条旧格式 → 只有旧格式进失效名单。"""
    import tempfile
    d = Path(tempfile.mkdtemp())
    (d / "new.json").write_text(json.dumps(rec()), encoding="utf-8")
    (d / "old.json").write_text(json.dumps({"params": {"focus": {}}}), encoding="utf-8")
    rows = PA.scan(list(d.glob("*.json")))
    bad = [r["path"] for r in rows if r["status"] == PA.BAD]
    assert len(rows) == 2 and len(bad) == 1 and bad[0].endswith("old.json")