"""architecture.json 声明的分层目录契约：registry/toollint 口径一致，且不影响无 manifest 仓库。"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import registry


def _git(repo, *args):
    env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("GIT_")}
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env)


def _repo(td, files):
    repo = Path(td) / "rc"
    repo.mkdir()
    _git(repo, "init", "-q")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "x")
    return repo


def test_layered_manifest_exposes_nested_scripts():
    with tempfile.TemporaryDirectory() as td:
        repo = _repo(td, {
            "architecture.json": json.dumps({"schema": 1, "layers": {"infrastructure": {"scripts": True}}}),
            "infrastructure/__init__.py": "",
            "infrastructure/lint/deep/a_tool.py": "x = 1\n",
            "infrastructure/lint/__init__.py": "",
            "root_tool.py": "x = 1\n",
            "tests/test_x.py": "x = 1\n",
        })
        registry.invalidate()
        rels = registry.tracked_rels(repo)
        assert rels == ["infrastructure/lint/deep/a_tool.py", "root_tool.py"], rels
        assert Path(repo / "infrastructure/lint/deep/a_tool.py") in registry.script_paths(repo)
        assert registry.script_file(repo, "a_tool.py").name == "a_tool.py"
        # 调用方常把 HERE 传成 str（e1_gate 等）：script_file 必须同口径接受，不能 TypeError
        assert registry.script_file(str(repo), "a_tool.py").name == "a_tool.py"
        assert "a_tool" in registry.tracked_stems(repo)


def test_no_manifest_keeps_legacy_scope():
    with tempfile.TemporaryDirectory() as td:
        repo = _repo(td, {
            "infrastructure/lint/a_tool.py": "x = 1\n",
            "root_tool.py": "x = 1\n",
        })
        registry.invalidate()
        assert registry.tracked_rels(repo) == ["root_tool.py"]
        assert registry.layered_roots(repo) == ()


if __name__ == "__main__":
    test_layered_manifest_exposes_nested_scripts()
    test_no_manifest_keeps_legacy_scope()
    print("OK")
