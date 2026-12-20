# -*- coding: utf-8 -*-
"""test_refactor_tools.py — 机械下沉与旧/新快照对比工具的回归。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.refactor import extract_core as ex  # noqa: E402
from infrastructure.refactor import snapshot_compare as sc  # noqa: E402


def _repo(tmp_path):
    root = tmp_path / "repo"
    (root / "core").mkdir(parents=True)
    (root / "tools" / "uv").mkdir(parents=True)
    (root / "core" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tools" / "__init__.py").write_text("", encoding="utf-8")
    (root / "tools" / "uv" / "__init__.py").write_text("", encoding="utf-8")
    return root


def _source(root, body):
    p = root / "tools" / "uv" / "uv_demo.py"
    p.write_text(body, encoding="utf-8")
    return p


def test_extract_dry_run_does_not_write(tmp_path):
    root = _repo(tmp_path)
    src = _source(root, '"""demo"""\nimport math\n\ndef alpha(x):\n    return math.sqrt(x)\n')
    dest = root / "core" / "uv_demo_geom.py"
    before = src.read_text(encoding="utf-8")
    rc = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                  "--dest", "core/uv_demo_geom.py", "--symbols", "alpha"])
    assert rc == 0
    assert src.read_text(encoding="utf-8") == before
    assert not dest.exists()


def test_extract_moves_functions_imports_reexports_and_preserves_behavior(tmp_path):
    root = _repo(tmp_path)
    src = _source(
        root,
        '"""demo"""\nimport math\n\nCONST = 2\n\ndef alpha(x):\n    return math.sqrt(x)\n\n'
        "def beta(x):\n    return alpha(x) + 1\n\n\ndef gamma():\n    return CONST\n",
    )
    rc = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                  "--dest", "core/uv_demo_geom.py", "--symbols", "alpha", "beta", "--write"])
    assert rc == 0
    dest_text = (root / "core" / "uv_demo_geom.py").read_text(encoding="utf-8")
    src_text = src.read_text(encoding="utf-8")
    assert "import math" in dest_text
    assert "def alpha(x):" in dest_text and "def beta(x):" in dest_text
    assert "from core.uv_demo_geom import alpha, beta" in src_text
    assert "def alpha(" not in src_text and "def beta(" not in src_text
    assert "def gamma():" in src_text and "CONST = 2" in src_text

    check = subprocess.run(
        [sys.executable, "-c",
         "import tools.uv.uv_demo as d; import core.uv_demo_geom as g; "
         "assert d.alpha(9) == 3.0 and d.beta(9) == 4.0 and g.alpha(16) == 4.0"],
        cwd=root, env={"PYTHONPATH": str(root)}, capture_output=True, text=True,
    )
    assert check.returncode == 0, check.stderr


def test_extract_refuses_unresolved_module_global_without_writes(tmp_path):
    root = _repo(tmp_path)
    src = _source(
        root,
        '"""demo"""\nSCALE = 2\n\ndef alpha(x):\n    return x * SCALE\n',
    )
    before = src.read_text(encoding="utf-8")
    dest = root / "core" / "uv_demo_geom.py"
    rc = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                  "--dest", "core/uv_demo_geom.py", "--symbols", "alpha", "--write"])
    assert rc == 1
    assert src.read_text(encoding="utf-8") == before
    assert not dest.exists()


def test_extract_refuses_global_assignment_and_dynamic_scope(tmp_path):
    root = _repo(tmp_path)
    src = _source(
        root,
        '"""demo"""\nCACHE = {}\n\ndef alpha():\n    global CACHE\n    CACHE = {}\n',
    )
    rc = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                  "--dest", "core/uv_demo_geom.py", "--symbols", "alpha", "--write"])
    assert rc == 1

    src2 = _source(root, '"""demo"""\n\ndef beta():\n    return globals()\n')
    rc2 = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                   "--dest", "core/uv_demo_geom.py", "--symbols", "beta", "--write"])
    assert rc2 == 1
    assert "def beta" in src2.read_text(encoding="utf-8")


def test_extract_refuses_non_function_missing_symbol_and_non_core_dest(tmp_path):
    root = _repo(tmp_path)
    _source(root, '"""demo"""\nVALUE = 1\n\ndef alpha():\n    return VALUE\n')
    args = ["--root", str(root), "--source", "tools/uv/uv_demo.py",
            "--symbols", "alpha"]
    assert ex.main(args + ["--dest", "core/uv_demo_geom.py"]) == 1
    assert ex.main(args + ["--dest", "tools/uv/uv_demo_geom.py"]) == 1
    assert ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                    "--dest", "core/uv_demo_geom.py", "--symbols", "VALUE"]) == 1


def test_extract_appends_existing_dest_without_duplicate_import_and_refuses_collision(tmp_path):
    root = _repo(tmp_path)
    _source(root, '"""demo"""\nimport math\n\ndef alpha(x):\n    return math.sqrt(x)\n')
    dest = root / "core" / "uv_demo_geom.py"
    dest.write_text('"""existing"""\nimport math\n\ndef existing():\n    return 1\n',
                    encoding="utf-8")
    rc = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                  "--dest", "core/uv_demo_geom.py", "--symbols", "alpha", "--write"])
    assert rc == 0
    text = dest.read_text(encoding="utf-8")
    assert text.count("import math") == 1
    assert "def existing():" in text and "def alpha(x):" in text

    src2 = _source(root, '"""demo"""\n\ndef existing():\n    return 2\n')
    rc2 = ex.main(["--root", str(root), "--source", "tools/uv/uv_demo.py",
                   "--dest", "core/uv_demo_geom.py", "--symbols", "existing", "--write"])
    assert rc2 == 1
    assert src2.read_text(encoding="utf-8").count("def existing") == 1


def test_snapshot_compare_equal_and_diff(tmp_path):
    old = tmp_path / "old"
    new = tmp_path / "new"
    old.mkdir()
    new.mkdir()
    script = tmp_path / "snap.py"
    script.write_text(
        "import pickle, sys\nfrom pathlib import Path\n"
        "root, out = sys.argv[1], sys.argv[2]\n"
        "value = int((Path(root) / 'value.txt').read_text(encoding='utf-8'))\n"
        "pickle.dump({'value': value, 'nested': {'ok': True}}, open(out, 'wb'))\n",
        encoding="utf-8",
    )
    (old / "value.txt").write_text("1", encoding="utf-8")
    (new / "value.txt").write_text("1", encoding="utf-8")
    rc = sc.main(["--old-root", str(old), "--new-root", str(new), "--script", str(script)])
    assert rc == 0
    (new / "value.txt").write_text("2", encoding="utf-8")
    rc2 = sc.main(["--old-root", str(old), "--new-root", str(new), "--script", str(script)])
    assert rc2 == 1


class TestRefactorTools(unittest.TestCase):
    """pytest tmp_path 风格函数在 testrun 下无法直接执行，补标准 unittest 入口。"""

    def _run_with_tmp(self, fn):
        with tempfile.TemporaryDirectory() as d:
            fn(Path(d))

    def test_extract_dry_run_does_not_write(self):
        self._run_with_tmp(test_extract_dry_run_does_not_write)

    def test_extract_moves_functions_imports_reexports_and_preserves_behavior(self):
        self._run_with_tmp(test_extract_moves_functions_imports_reexports_and_preserves_behavior)

    def test_extract_refuses_unresolved_module_global_without_writes(self):
        self._run_with_tmp(test_extract_refuses_unresolved_module_global_without_writes)

    def test_extract_refuses_global_assignment_and_dynamic_scope(self):
        self._run_with_tmp(test_extract_refuses_global_assignment_and_dynamic_scope)

    def test_extract_refuses_non_function_missing_symbol_and_non_core_dest(self):
        self._run_with_tmp(test_extract_refuses_non_function_missing_symbol_and_non_core_dest)

    def test_extract_appends_existing_dest_without_duplicate_import_and_refuses_collision(self):
        self._run_with_tmp(test_extract_appends_existing_dest_without_duplicate_import_and_refuses_collision)

    def test_snapshot_compare_equal_and_diff(self):
        self._run_with_tmp(test_snapshot_compare_equal_and_diff)
