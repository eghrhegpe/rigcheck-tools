# -*- coding: utf-8 -*-
"""pose_source_recover：只从同一 git 对象库恢复缺失且 SHA256 精确匹配的登记 blend。"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from unittest.mock import patch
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
        data = b"BLENDER-EXACT-SOURCE" * 100000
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


def test_recover_from_archive_mirror_only_when_sha_matches():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "rigcheck-dist"
        root.mkdir()
        _init_repo(root)
        rel = "角色A/制服/.work/noWeld/final14_walk.blend"
        data = b"ARCHIVE-EXACT-SOURCE"
        sha = hashlib.sha256(data).hexdigest()
        _asset(root, rel, sha)
        archive_root = Path(td) / "work-2026-12-10"
        mirror = archive_root / "rigcheck-assets" / rel
        mirror.parent.mkdir(parents=True)
        mirror.write_bytes(data)
        plan = rec.plan_recovery(str(root), archive_roots=[str(archive_root)])
        row = next(r for r in plan["rows"] if r["path"] == rel)
        assert row["status"] == "recoverable", row
        assert row["recovery_method"] == "archive_copy", row
        assert row["source_path"] == str(mirror), row
        rec.apply_recovery(plan)
        target = root / rel
        assert target.read_bytes() == data
        row = next(r for r in plan["rows"] if r["path"] == rel)
        assert row["status"] == "restored" and row["exists"] is True

        # 同名归档文件 SHA 不符：绝不允许恢复
        rel2 = "角色A/制服/.work/noWeld/ghost.blend"
        _asset(root, rel2, "e" * 64)
        ghost_mirror = archive_root / "rigcheck-assets" / rel2
        ghost_mirror.parent.mkdir(parents=True, exist_ok=True)
        ghost_mirror.write_bytes(b"WRONG-ARCHIVE-BYTES")
        plan2 = rec.plan_recovery(str(root), archive_roots=[str(archive_root)])
        row2 = next(r for r in plan2["rows"] if r["path"] == rel2)
        assert row2["status"] == "missing_no_exact_blob", row2
        rec.apply_recovery(plan2)
        assert not (root / rel2).exists()


def test_verified_archive_publishes_without_overwrite_or_temp_leak():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        source = root / "backup.blend"
        target = root / "restored.blend"
        source.write_bytes(b"fresh exact source" * 100000)
        sha = hashlib.sha256(source.read_bytes()).hexdigest()
        publish = rec.atomic_write_path

        def inject_race(path, writer, **opts):
            def write_then_race(tmp):
                writer(tmp)
                target.write_bytes(b"concurrent writer")
            return publish(path, write_then_race, **opts)

        with patch.object(rec, "atomic_write_path", side_effect=inject_race):
            try:
                rec._write_from_archive(str(source), str(target), sha)
            except FileExistsError as exc:
                assert str(target) in str(exc)
            else:
                raise AssertionError("restoration overwrote a concurrent target")
        assert target.read_bytes() == b"concurrent writer"
        assert sorted(p.name for p in root.iterdir()) == ["backup.blend", "restored.blend"]

        target.unlink()
        try:
            rec._write_from_archive(str(source), str(target), "0" * 64)
        except ValueError as exc:
            assert 'source verify failed' in str(exc)
        else:
            raise AssertionError("changed source was published")
        assert sorted(p.name for p in root.iterdir()) == ["backup.blend"]


def test_failed_git_object_does_not_publish_or_leak():
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        _init_repo(root)
        target = root / "missing.blend"
        bad = "0" * 40
        try:
            rec._write_blob(str(root), bad, str(target), "0" * 64)
        except subprocess.CalledProcessError as exc:
            assert exc.returncode != 0
        else:
            raise AssertionError("failed cat-file published a source")
        assert sorted(x.name for x in root.iterdir()) == [".git"]


if __name__ == "__main__":
    test_recover_missing_exact_blob_and_refuse_conflict()
    test_missing_without_exact_blob_stays_unrecovered()
    test_recover_from_archive_mirror_only_when_sha_matches()
    test_verified_archive_publishes_without_overwrite_or_temp_leak()
    test_failed_git_object_does_not_publish_or_leak()
    print("pose_source_recover 5 项全过")
