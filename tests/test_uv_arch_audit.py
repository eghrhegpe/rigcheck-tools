# -*- coding: utf-8 -*-
"""test_uv_arch_audit.py — UV 架构治理审计器的自检与棘轮拒绝回归。"""
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint import uv_arch_audit as audit  # noqa: E402


def _run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = audit.main(argv)
    return rc, buf.getvalue()


def test_repo_baseline_check_passes():
    rc, out = _run(["--root", str(HERE), "--check"])
    assert rc == 0, out
    assert "CHECK OK" in out


def test_ratchet_flags_new_bad_smell(tmp_path):
    root = tmp_path / "repo"
    uv_dir = root / "uv"
    uv_dir.mkdir(parents=True)
    body = "def f(a, b, c, d, e, f, g, h, i, j, k):\n    return a + b + c + d + e\n"
    (uv_dir / "uv_a.py").write_text(body, encoding="utf-8")
    (uv_dir / "uv_b.py").write_text(body.replace("def f(", "def g("), encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "baseline": {k: 0 for k in audit.RATCHET_KEYS},
        "allowed_cycles": [],
    }), encoding="utf-8")
    rc, out = _run(["--root", str(root), "--baseline", str(baseline), "--check"])
    assert rc == 1, out
    assert "func_args_ge_6" in out and "func_args_ge_10" in out and "dup_groups" in out


def test_new_import_cycle_rejected(tmp_path):
    root = tmp_path / "repo"
    uv_dir = root / "uv"
    uv_dir.mkdir(parents=True)
    (uv_dir / "uv_a.py").write_text("from uv import uv_b as b\n\ndef a():\n    return 1\n", encoding="utf-8")
    (uv_dir / "uv_b.py").write_text("from uv import uv_a as a\n\ndef b():\n    return 1\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "baseline": {k: 0 for k in audit.RATCHET_KEYS},
        "allowed_cycles": [],
    }), encoding="utf-8")
    rc, out = _run(["--root", str(root), "--baseline", str(baseline), "--check"])
    assert rc == 1, out
    assert "新增 import 环" in out and "uv_a" in out and "uv_b" in out
