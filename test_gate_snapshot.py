# -*- coding: utf-8 -*-
"""闸门快照的回归测（2026-12-09）。

钉三件事：
  1. 差集只报「真的变了」的指标，且每条都带得出域（归因不能是「不知道」）；
  2. 快照的键集合与域登记表同步——新增指标必须同时登记域，否则归因会退化成「未登记域」；
  3. 写盘—再读的往返守恒：第二次跑必须报「与上一条一致」，历史保留。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate_snapshot as gs  # noqa: E402


def test_diff_marks_change_with_domain():
    prev = {"status.red": 4, "docs.problems": 50, "entry.verdict": "ENTRY_DRIFT"}
    cur = {"status.red": 2, "docs.problems": 50, "entry.verdict": "ENTRY_DRIFT"}
    out = gs.diff(prev, cur)
    assert len(out) == 1, f"只该报 1 项变化，实际 {out}"
    assert "status.red" in out[0] and "4 → 2" in out[0], out[0]
    assert "[资产台账" in out[0], "变了却没带域：" + out[0]


def test_diff_identical_is_empty():
    m = {"guard.verdict": "GUARD_OK", "status.yellow": 68}
    assert gs.diff(m, dict(m)) == []


def test_diff_first_run_is_empty():
    assert gs.diff(None, {"status.red": 1}) == []


def test_collect_keys_are_registered():
    """真实仓库上 collect（跳过 table 现算）→ 每个键都必须有域。"""
    m = gs.collect(run_table=False)
    assert m, "collect 什么都没读到（guard.json/status.json 至少该有一份）"
    missing = sorted(set(m) - set(gs.DOMAIN))
    assert not missing, f"指标没登记域：{missing}（改 DOMAIN，同时补 docs）"


def test_roundtrip_and_history():
    with tempfile.TemporaryDirectory() as t:
        out = str(Path(t) / "snap.json")
        assert gs.main(["--json", out, "--dry-run"]) == 0
        assert not (Path(t) / "snap.json").exists(), "--dry-run 居然写了盘"
        assert gs.main(["--json", out]) == 0
        first = json.loads(Path(out).read_text(encoding="utf-8"))
        assert first["latest"]["metrics"], "第一次应落一条 latest"
        assert gs.main(["--json", out]) == 0
        second = json.loads(Path(out).read_text(encoding="utf-8"))
        assert second["latest"]["metrics"] == first["latest"]["metrics"], "同一棵树两次读数不一致"
        assert second["history"], "第二次应把上一条进 history"


def _run() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    bad = 0
    for fn in (test_diff_marks_change_with_domain, test_diff_identical_is_empty,
               test_diff_first_run_is_empty, test_collect_keys_are_registered,
               test_roundtrip_and_history):
        try:
            fn()
            print(f"✓ {fn.__name__}")
        except AssertionError as e:
            bad += 1
            print(f"× {fn.__name__}: {e}")
    print(f"结果：{'全绿' if not bad else f'{bad} 项红'}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(_run())
