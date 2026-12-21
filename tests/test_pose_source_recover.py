# -*- coding: utf-8 -*-
"""pose_source_recover：只从同一 git 对象库恢复缺失且 SHA256 精确匹配的登记 blend。"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from tools.viewer import pose_source_recover as rec  # noqa: E402


def _git(cwd, *args):
    subprocess.check_call(["git", "-C", str(cwd), *args],
                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _init_repo(root):
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.invalid")
    _git(root, "config", "user.name", "t")


def _asset(root, rel_blend, sha):
    ad = root / "角色A"
    ad.mkdir(exist_ok=True)
    (ad / "asset.json").write_text(json.dumps({
        "asset": "a", "files": {"blend": rel_blend, "blend_sha": sha}
    }), encoding="utf-8")


def test_recover_missing_exact_blob_and_refuse_conflict():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _init_repo(root)
        rel = "角色A/私服/绑定工作区/hero.blend"
        target = root / rel
        target.parent.mkdir(parents=True)
        data = b"BLENDER-EXACT-SOURCE"
        target.write_bytes(data)
        _git(root, "add", ".")
        _git(root, "commit", "-q", "-m", "add source")
        _git(root, "rm", "-q", rel)
        _git(root, "commit", "-q", "-m", "drop source")
        assert not target.exists()
        sha = hashlib.sha256(data).hexdigest()
        _asset(root, rel, sha)

        plan = rec.plan_recovery(str(root))
        row = next(r for r in plan["rows"] if r["path"] == rel)
        assert row["status"] == "recoverable", row
        assert row["source_path"] == rel
        rec.apply_recovery(plan)
        assert target.read_bytes() == data
        row = next(r for r in plan["rows"] if r["path"] == rel)
        assert row["status"] == "restored" and row["exists"] is True

        # 冲突：现存文件 SHA 不符，只能报 conflict，不得覆盖。
        other_rel = "角色A/私服/绑定工作区/other.blend"
        other = root / other_rel
        other.write_bytes(b"DIFFERENT")
        _asset(root, other_rel, "0" * 64)
        plan2 = rec.plan_recovery(str(root))
        row2 = next(r for r in plan2["rows"] if r["path"] == other_rel)
        assert row2["status"] == "conflict", row2
        rec.apply_recovery(plan2)
        assert other.read_bytes() == b"DIFFERENT"


def test_missing_without_exact_blob_stays_unrecovered():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _init_repo(root)
        rel = "角色A/私服/绑定工作区/ghost.blend"
        ghost = root / rel
        ghost.parent.mkdir(parents=True)
        ghost.write_bytes(b"WRONG-SHA")
        _git(root, "add", ".")
        _git(root, "commit", "-q", "-m", "add wrong")
        _git(root, "rm", "-q", rel)
        _git(root, "commit", "-q", "-m", "drop wrong")
        _asset(root, rel, "f" * 64)
        plan = rec.plan_recovery(str(root))
        row = next(r for r in plan["rows"] if r["path"] == rel)
        assert row["status"] == "missing_no_exact_blob", row
        rec.apply_recovery(plan)
        assert not ghost.exists()


if __name__ == "__main__":
    test_recover_missing_exact_blob_and_refuse_conflict()
    test_missing_without_exact_blob_stays_unrecovered()
    print("pose_source_recover 2 项全过")
