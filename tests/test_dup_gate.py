"""同名模块双份账（dup_gate）的测试。"""
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from infrastructure.lint import dup_gate as DG


def _repo(tmp: Path) -> Path:
    r = tmp
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@t"],
                ["git", "config", "user.name", "t"]):
        subprocess.run(cmd, cwd=r, check=True)
    return r


def _commit(root: Path, files: dict, msg="c"):
    for name, body in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "commit", "-qm", msg], cwd=root, check=True)


class SurveyTest(unittest.TestCase):
    def test_identical_copy_counts_as_same(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=1\n"})
            cur = DG.survey(r)
            self.assertEqual(cur["count"], 1)
            self.assertEqual(cur["same"], 1)
            self.assertEqual(cur["diff"], {})

    def test_diverged_copy_is_diff(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=2\n"})
            cur = DG.survey(r)
            self.assertEqual(list(cur["diff"]), ["a.py"])

    def test_init_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"anim/__init__.py": "", "uv/__init__.py": ""})
            self.assertEqual(DG.survey(r)["count"], 0)

    def test_archive_copy_is_not_a_pair(self):
        """坟场里的同名件不算：archive/ 是死工具快照，永远不编辑，不构成「两份都在改」。"""
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"hip_shift.py": "x=1\n",
                        "archive/dead_tools/2026-12-11/hip_shift.py": "x=2\n"})
            self.assertEqual(DG.survey(r)["count"], 0)

    def test_staged_copy_does_not_count(self):
        """只暂存不算：账本只认提交树（与 CI 同源）。"""
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n"})
            (r / "fam").mkdir()
            (r / "fam" / "a.py").write_text("x=1\n", encoding="utf-8")
            subprocess.run(["git", "add", "-A"], cwd=r, check=True)
            self.assertEqual(DG.survey(r)["count"], 0)


class RatchetTest(unittest.TestCase):
    def test_growth_is_red(self):
        base = {"count": 1, "diff": 0}
        cur = {"count": 2, "diff": 0, "diff": {}}
        self.assertTrue(DG.compare(base, cur))

    def test_shrink_is_green(self):
        base = {"count": 3, "diff": 1}
        cur = {"count": 2, "diff": 0, "diff": {}}
        self.assertEqual(DG.compare(base, cur), [])

    def test_new_divergence_alone_is_red(self):
        base = {"count": 2, "diff": 0}
        cur = {"count": 2, "diff": 1, "diff": {"a.py": ["a.py", "fam/a.py"]}}
        worse = DG.compare(base, cur)
        self.assertTrue(worse)
        self.assertTrue(any("分叉" in w for w in worse))


class FixTest(unittest.TestCase):
    """--fix 只删「族带引导 + 无人裸名 import」的根件；被裸名 import 的必须留下。"""

    def test_fix_deletes_unreferenced_root_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=1\n# 族目录引导\n"})
            self.assertEqual([x[0] for x in DG.fixable(r)], ["a.py"])

    def test_fix_keeps_referenced_root_copy(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=1\n# 族目录引导\n",
                        "user.py": "import a\n"})
            self.assertEqual(DG.fixable(r), [])

    def test_fix_ignores_same_family_import(self):
        """族内互引不算阻塞：族文件自带引导，`import a` 会解析到族里那份。"""
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=1\n# 族目录引导\n",
                        "fam/user.py": "import a\n"})
            self.assertEqual([x[0] for x in DG.fixable(r)], ["a.py"])

    def test_fix_skips_family_without_bootstrap(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=2\n"})
            self.assertEqual(DG.fixable(r), [])


class PayloadTest(unittest.TestCase):
    def test_write_then_check_green(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "x=1\n", "fam/a.py": "x=2\n"})
            base = Path(tmp) / "base.json"
            DG.BASE = base
            DG.main(["--root", str(r), "--write"])
            self.assertEqual(DG.main(["--root", str(r), "--check"]), 0)
            d = json.loads(base.read_text(encoding="utf-8"))
            self.assertEqual((d["count"], d["diff"]), (1, 1))


class ThinReexportTest(unittest.TestCase):
    """薄兼容转发件不是第二份实现；真两份实现仍要计入（2026-12-20 核心下沉产生 139 对垫片）。"""

    def test_marker_forwarder_is_not_a_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {
                "core/a.py": "def f():\n    return 1\n",
                "fam/a.py": '"""fam/a.py — 兼容转发：唯一实现在 core/a.py。"""\n'
                            "import os, sys\n"
                            "sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))\n"
                            "from core.a import f  # noqa: F401\n",
            })
            cur = DG.survey(r)
            self.assertEqual(cur["count"], 0)
            self.assertEqual(cur["diff"], {})

    def test_importlib_alias_is_not_a_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {
                "core/parts/arm.py": "class Arm:\n    pass\n",
                "parts/arm.py": '"""parts/arm.py — 兼容别名：唯一实现在 core/parts/arm.py。"""\n'
                                "import importlib, sys\n"
                                "target = importlib.import_module('core.parts.arm')\n"
                                "sys.modules[__name__] = target\n",
            })
            self.assertEqual(DG.survey(r)["count"], 0)

    def test_second_real_implementation_still_pairs(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "def f():\n    return 1\n",
                        "fam/a.py": "def f():\n    return 2\n"})
            cur = DG.survey(r)
            self.assertEqual(cur["count"], 1)
            self.assertEqual(list(cur["diff"]), ["a.py"])

    def test_short_constant_copy_without_forwarding_is_not_exempt(self):
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "X = 1\n", "fam/a.py": "X = 2\n"})
            self.assertEqual(DG.survey(r)["count"], 1)

    def test_unlabeled_import_is_not_exempt(self):
        """只是 import 了别的模块、没自述兼容且未改 sys.modules —— 不算转发垫片。"""
        with tempfile.TemporaryDirectory() as tmp:
            r = _repo(Path(tmp))
            _commit(r, {"a.py": "from os import path\nY = 1\n", "fam/a.py": "from os import path\nY = 2\n"})
            self.assertEqual(DG.survey(r)["count"], 1)


if __name__ == "__main__":
    unittest.main()
