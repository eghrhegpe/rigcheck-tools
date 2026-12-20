# -*- coding: utf-8 -*-
"""test_uv_arch_audit.py — UV 架构治理审计器的自检与棘轮拒绝回归。"""
import io
import json
import sys
from contextlib import redirect_stderr, redirect_stdout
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
    uv_dir = root / "tools" / "uv"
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
    uv_dir = root / "tools" / "uv"
    uv_dir.mkdir(parents=True)
    (uv_dir / "uv_a.py").write_text("from tools.uv import uv_b as b\n\ndef a():\n    return 1\n", encoding="utf-8")
    (uv_dir / "uv_b.py").write_text("from tools.uv import uv_a as a\n\ndef b():\n    return 1\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "baseline": {k: 0 for k in audit.RATCHET_KEYS},
        "allowed_cycles": [],
    }), encoding="utf-8")
    rc, out = _run(["--root", str(root), "--baseline", str(baseline), "--check"])
    assert rc == 1, out
    assert "新增 import 环" in out and "uv_a" in out and "uv_b" in out


def test_incomplete_or_ambiguous_baseline_is_refused(tmp_path):
    root = tmp_path / "repo"
    uv_dir = root / "uv"
    uv_dir.mkdir(parents=True)
    (uv_dir / "uv_a.py").write_text(
        "def f(a,b,c,d,e,f):\n    return a + b + c + d + e + f\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    args = ["--root", str(root), "--baseline", str(baseline), "--check"]
    valid = {k: 0 for k in audit.RATCHET_KEYS}
    for updates, missing, suffix, why in (
        ({}, {"func_args_ge_6"}, "", "func_args_ge_6"),
        ({"typo": 0}, set(), "", "typo"),
        ({"func_args_ge_6": True}, set(), "", "func_args_ge_6"),
        ({"func_args_ge_6": "100"}, set(), "", "func_args_ge_6"),
        ({"func_args_ge_6": 99.5}, set(), "", "func_args_ge_6"),
        ({"func_args_ge_6": -1}, set(), "", "func_args_ge_6"),
        ({}, set(), ', "func_args_ge_6": 100', "func_args_ge_6"),
    ):
        caps = {k: v for k, v in (valid | updates).items() if k not in missing}
        doc = '{"baseline": ' + json.dumps(caps)[:-1] + suffix + '}, "allowed_cycles": []}'
        baseline.write_text(doc, encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            rc, out = _run(args)
        assert rc == 2, (rc, out, err.getvalue())
        assert "CHECK OK" not in out and why in err.getvalue(), err.getvalue()
        assert baseline.read_text(encoding="utf-8") == doc


def test_baseline_metadata_cannot_disagree_with_the_current_schema(tmp_path):
    baseline = tmp_path / "baseline.json"
    args = ["--root", str(tmp_path), "--baseline", str(baseline), "--check"]
    caps = {k: 0 for k in audit.RATCHET_KEYS}
    valid = {"version": 1, "ratchet_keys": list(audit.RATCHET_KEYS),
             "baseline": caps, "allowed_cycles": [["uv_a", "uv_b"]]}
    baseline.write_text(json.dumps(valid), encoding="utf-8")
    assert _run(args)[0] == 0
    for update in ({"version": 2}, {"ratchet_keys": []},
                   {"allowed_cycles": ["uv_a"]}, {"allowed_cycles": [[""]]}):
        baseline.write_text(json.dumps(valid | update), encoding="utf-8")
        err = io.StringIO()
        with redirect_stderr(err):
            rc, out = _run(args)
        assert rc == 2, (rc, out, err.getvalue())
        assert next(iter(update)) in err.getvalue()


def test_core_scope_ratchet_flags_core_bad_smell(tmp_path):
    root = tmp_path / "repo"
    core_dir = root / "core"
    core_dir.mkdir(parents=True)
    body = "\n".join("    x%d = %d" % (i, i) for i in range(605))
    (core_dir / "uv_big.py").write_text(
        "def f(a, b, c, d, e, f, g, h, i, j):\n" + body + "\n    return a\n",
        encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "baseline": {k: 0 for k in audit.RATCHET_KEYS},
        "allowed_cycles": [],
    }), encoding="utf-8")
    rc, out = _run(["--root", str(root), "--baseline", str(baseline), "--check"])
    assert rc == 1, out
    assert "core_files_gt_600" in out and "core_func_args_ge_10" in out


def test_core_scope_cycle_rejected(tmp_path):
    root = tmp_path / "repo"
    core_dir = root / "core"
    core_dir.mkdir(parents=True)
    (core_dir / "uv_a.py").write_text("from core import uv_b\n\ndef a():\n    return 1\n", encoding="utf-8")
    (core_dir / "uv_b.py").write_text("from core import uv_a\n\ndef b():\n    return 1\n", encoding="utf-8")
    baseline = tmp_path / "baseline.json"
    baseline.write_text(json.dumps({
        "baseline": {k: 0 for k in audit.RATCHET_KEYS},
        "allowed_cycles": [],
    }), encoding="utf-8")
    rc, out = _run(["--root", str(root), "--baseline", str(baseline), "--check"])
    assert rc == 1, out
    assert "新增 core import 环" in out and "uv_a" in out and "uv_b" in out
