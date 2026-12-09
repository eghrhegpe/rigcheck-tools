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


def _run() -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    bad = 0
    for fn in (test_refuses_without_entry_and_lists_paths, test_accepts_when_referenced,
               test_freeze_requires_why, test_freeze_writes_list_and_log_idempotent,
               test_missing_file_is_rejected):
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
