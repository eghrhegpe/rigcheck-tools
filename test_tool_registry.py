# -*- coding: utf-8 -*-
"""脚本登记动作的回归测（2026-12-09，规则 17 执行端）。

钉四件事：
  1. 有入口 → 不写名单（登记不是免死金牌的另一面：不该登记的别登记）；
  2. 没入口 → 默认拒绝，且拒绝语必须给出三条合法路径（否则等于让人猜）；
  3. --freeze 缺 --why → 拒绝；给了 → 写旁路名单 + 落审计行；
  4. 重复登记幂等（不写两遍、不写重复行）。
全部在临时目录里跑：登记动作会改文件，测试不许碰真仓。
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tool_registry as tr  # noqa: E402


def _fake(root: Path, files: dict[str, str]) -> Path:
    here = root / "_rigcheck"
    here.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (here / name).write_text(text, encoding="utf-8")
    return here


def test_refuses_without_entry_and_lists_paths():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _fake(root, {"probe_x.py": "print(1)\n"})
        ok, msg = tr.register("probe_x", root=root, added=root / "added.txt")
        assert not ok, "没入口却登记成功了"
        for want in ("TOOLS", "run.py", "test_*"):
            assert want in msg, f"拒绝语没给路径 {want}：{msg}"


def test_accepts_when_referenced():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _fake(root, {"probe_y.py": "print(1)\n", "entry.py": 'import probe_y\n'})
        ok, msg = tr.register("probe_y", root=root, added=root / "added.txt")
        assert ok and "已有入口" in msg, msg
        assert not (root / "added.txt").exists(), "有入口居然写了名单"


def test_freeze_requires_why():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _fake(root, {"probe_z.py": "print(1)\n"})
        ok, msg = tr.register("probe_z", freeze=True, root=root, added=root / "added.txt")
        assert not ok and "--why" in msg, msg


def test_freeze_writes_list_and_log_idempotent():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _fake(root, {"probe_w.py": "print(1)\n"})
        added, log = root / "added.txt", root / "log.jsonl"
        ok, msg = tr.register("probe_w", freeze=True, why="一次性探针，只直跑",
                              root=root, added=added, log=log)
        assert ok, msg
        assert added.read_text(encoding="utf-8").split() == ["probe_w"]
        line = json.loads(log.read_text(encoding="utf-8").splitlines()[0])
        assert line["stem"] == "probe_w" and line["why"].startswith("一次性")
        ok2, _ = tr.register("probe_w", freeze=True, why="再来一遍",
                             root=root, added=added, log=log)
        assert ok2
        assert added.read_text(encoding="utf-8").split() == ["probe_w"], "重复登记写了两行"


def test_missing_file_is_rejected():
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        _fake(root, {})
        ok, msg = tr.register("nope", root=root, added=root / "added.txt")
        assert not ok and "没有根级脚本" in msg, msg


def test_hints_match_gate_semantics():
    """提示文案必须与 toollint.has_entry 的判据同口径（D6）。

    2026-12-09 实测事故：docs/016 覆盖 689/689 仍红，因为 has_entry 根本不认
    docs/016——提示里却写着「要么进 docs/016 索引」，等于把人往不可达路径上引。
    这里钉住：三条合法路径要在，docs/016 只能以「不消红」的口径出现。
    """
    import toollint
    hints = tr.HINTS
    for want in ("TOOLS", "run.py", "test_*", "viewer_*_check", "--freeze"):
        assert want in hints, f"提示缺合法路径 {want}"
    # has_entry 的四类真入口必须在文案里有人对应
    assert "被任一" in hints and "import" in hints, "第 2 条要写清「任一根级脚本引用」而非只认 run.py"
    if "docs/016" in hints:
        assert "不会" in hints, "docs/016 出现在提示里就必须同时写明「不消红」"
    # 反向钉：不能出现「进 docs/016 索引即可」这类旧句式
    for bad in ("要么进 docs/016", "进 docs/016 索引——"):
        assert bad not in hints, f"提示还在误导：{bad}"
    # 文案里的路径要真能过闸门（抽第 3 条验证）
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        here = _fake(root, {"test_hint_case.py": "print(1)\n"})
        tool_stems, refs = tr._stems(here)
        assert toollint.has_entry("test_hint_case", refs, tool_stems), "test_* 路径与闸门口径不一致"


def _run() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    bad = 0
    for fn in (test_refuses_without_entry_and_lists_paths, test_accepts_when_referenced,
               test_freeze_requires_why, test_freeze_writes_list_and_log_idempotent,
               test_missing_file_is_rejected, test_hints_match_gate_semantics):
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
