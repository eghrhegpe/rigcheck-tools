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

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from tools.gate import gate_snapshot as gs  # noqa: E402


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
    """写盘—再读的结构守恒（数值不钉死：活仓上别的线随时在变，钉数值就是造 flaky）。

    2026-12-09 首跑实测红过一次「同一棵树两次读数不一致」——不是写入坏了，是采集
    期间别的会话提交了。数值全等这条判据在活仓上本来就不可测，改由 `_fence` 自证；
    这里钉的是「文件写对了、历史留着、键集合稳定」。
    """
    # 冻结栅栏测写入；再把两个最重的采集源钉成常量——
    # _table_expired 起 run.py 子进程（3.4s/次）、_freeze_counts 逐份读 json（7.9s/次），
    # 本用例断言的是「文件写对了、历史留着、键集合稳定」，与这两项的数值无关。
    # 不钉它们：单跑 64s，与别的用例并发时被挤到 500s+，整条门禁的耗时地基就塌了。
    orig = gs._fence, gs.collect
    gs._fence = lambda: ("H", 0, "R", 0)
    gs.collect = lambda **_: {"a.b": 1, "worktree.stable": True, "worktree.fence": ""}
    try:
        with tempfile.TemporaryDirectory() as t:
            out = str(Path(t) / "snap.json")
            assert gs.main(["--json", out, "--dry-run"]) == 0
            assert not (Path(t) / "snap.json").exists(), "--dry-run 居然写了盘"
            assert gs.main(["--json", out]) == 0
            first = json.loads(Path(out).read_text(encoding="utf-8"))
            assert first["latest"]["metrics"], "第一次应落一条 latest"
            assert first["latest"]["ts"], "latest 必须带 ts"
            assert gs.main(["--json", out]) == 0
            second = json.loads(Path(out).read_text(encoding="utf-8"))
            assert set(second["latest"]["metrics"]) == set(first["latest"]["metrics"]), "两次采集键集合漂移"
            assert second["history"], "第二次应把上一条进 history"
            assert second["history"][-1]["ts"] == first["latest"]["ts"], "历史应保留上一条 ts"
    finally:
        gs._fence, gs.collect = orig


def test_fence_verdict_is_pure():
    """栅栏判定是纯函数：同值静止、异值给出逐字段差异（D10）。"""
    assert gs._fence_verdict(("A", 0, "B", 0), ("A", 0, "B", 0)) == (True, "")
    ok, why = gs._fence_verdict(("A", 0, "B", 0), ("A", 3, "B", 0))
    assert not ok and "main_dirty: 0 → 3" in why, why
    ok, why = gs._fence_verdict(("A", 0, "B", 0), ("C", 0, "B", 0))
    assert not ok and "main_head: A → C" in why, why


def test_stale_fence_refuses_write():
    """采集跨树 ⇒ rc=2 且一个字节都不写（宁可没有快照，也不要拼接读数）。"""
    orig = gs.collect
    gs.collect = lambda **_: {"worktree.stable": False, "worktree.fence": "main_dirty: 0 → 1"}
    try:
        with tempfile.TemporaryDirectory() as t:
            out = str(Path(t) / "snap.json")
            rc = gs.main(["--json", out])
            assert rc == 2, f"跨树采集应 rc=2，实际 {rc}"
            assert not (Path(t) / "snap.json").exists(), "跨树了还把快照写进了盘"
    finally:
        gs.collect = orig
from infrastructure.ci import testkit  # noqa: E402


def _run() -> int:
    return testkit.sweep_fixed((
        test_diff_marks_change_with_domain,
        test_diff_identical_is_empty,
        test_diff_first_run_is_empty,
        test_collect_keys_are_registered,
        test_roundtrip_and_history,
        test_fence_verdict_is_pure,
        test_stale_fence_refuses_write,
    ))


if __name__ == "__main__":
    sys.exit(_run())
