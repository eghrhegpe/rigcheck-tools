"""`docgen._index_pairs` / `registry.tracked_rels`：表里一行一个词干，名字带族路径。

验收过的两个真 bug（2026-12-12，docs/016）：
  ① `tracked_stems` 把族件折成裸词干 → 根件与族件同名 → 同一行印两遍（glb 每个件两行）；
  ② 行标签是裸名 → `docs_pointer_fix` 认不出它指向 `glb/x.py`，每轮「修完又被
     `table --write` 打回裸名」，被误判成生成器的锅。

用法: python3 tests/test_docgen_index_names.py
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from infrastructure.docs import docgen
import registry

fails = []


def git(repo, *args):
    subprocess.run(["git", "-C", str(repo), *args], check=True,
                   capture_output=True, text=True)


def make_repo(td, files):
    repo = Path(td) / "rc"
    (repo / "glb").mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    for rel, body in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "x")
    return repo


class Fails(list):
    def check(self, cond, msg):
        if not cond:
            self.append(msg)


def case_root_and_family_both_exist(f):
    """搬家未删根件：只出一行，且用**还在的那份**（根件在 → 根路径）。"""
    with tempfile.TemporaryDirectory() as td:
        repo = make_repo(td, {"glb_probe.py": "def a():pass\n",
                              "glb/glb_probe.py": '"""族目录引导"""\n'})
        pairs = docgen._index_pairs(repo)
        names = [rel for _, rel in pairs]
        f.check(names.count("glb_probe.py") == 1, "根+族并存时出现重复行：%s" % names)
        f.check("glb/glb_probe.py" not in names, "根件还在却选了族路径：%s" % names)


def case_root_deleted_family_wins(f):
    """根件删了只剩族件：名字必须带 `glb/`（否则指针闸无法判真伪）。"""
    with tempfile.TemporaryDirectory() as td:
        repo = make_repo(td, {"glb_probe.py": "def a():pass\n",
                              "glb/glb_probe.py": '"""族目录引导"""\n'})
        (repo / "glb_probe.py").unlink()
        pairs = docgen._index_pairs(repo)
        names = [rel for _, rel in pairs]
        f.check(names == ["glb/glb_probe.py"], "族件应以族路径出表：%s" % names)


def case_tracked_rels_dedupes_stems(f):
    """`tracked_rels` 给路径、`tracked_stems` 给词干且不重复。"""
    with tempfile.TemporaryDirectory() as td:
        repo = make_repo(td, {"glb_probe.py": "x=1\n", "glb/__init__.py": "", "glb/glb_probe.py": "x=1\n"})
        rels = registry.tracked_rels(repo)
        f.check(sorted(rels) == ["glb/glb_probe.py", "glb_probe.py"], "tracked_rels 丢路径：%s" % rels)
        stems = registry.tracked_stems(repo)
        f.check(stems == ["glb_probe"], "tracked_stems 未去重：%s" % stems)


def main():
    f = Fails()
    case_root_and_family_both_exist(f)
    case_root_deleted_family_wins(f)
    case_tracked_rels_dedupes_stems(f)
    if f:
        print("FAIL %d" % len(f))
        for m in f:
            print(" -", m)
        return 1
    print("PASS 3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
