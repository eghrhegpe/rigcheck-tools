"""`docs_lint._lint_refs`：`_rigcheck/foo.py` 在族目录里也算活（2026-12-12 分层）。

搬族当天实测：`docs_lint` 对 8 篇文档报「引用 _rigcheck/bind_audit.py 不存在」，
而文件只是从根移到了 `bind/`。文字一个字没改，判据却在读「根上有没有」。
修法与 `docs_pointer_fix`/`registry.script_file` 同一口径：根 → 显式相对 → 族 → tests。

用法: python3 tests/test_docs_lint_family_ptr.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from infrastructure.docs import docs_lint as L

fails = []


def hdr():
    return ("# 1000-x\n\n> 一句话：族路径引用\n> 服役：现行口径\n"
            "> 来源：测试\n> 状态：现行\n\n")


def run_case(name, doc_body, files, want_problems):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "docs").mkdir()
        # 让 effective_tool_root 认这棵临时树（否则它回落到真仓库，判据读到别人的文件）
        (root / "_rigcheck" / "reports").mkdir(parents=True)
        for rel, body in files.items():
            p = root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(body, encoding="utf-8")
        md = root / "docs" / "1000-x.md"
        md.write_text(hdr() + doc_body, encoding="utf-8")
        got = L._lint_refs(md, root, {}, {})
        bad = [g for g in got if "不存在" in g]
        if want_problems != bool(bad):
            fails.append("%s: 期望 %s，实得 %s" % (name, want_problems, bad))


def main():
    # ① 根上没有、族目录里有 → 不算断（这正是搬家后的形态）
    run_case("族目录里有",
             "见 `_rigcheck/bind_audit.py` 的判据。\n",
             {"_rigcheck/bind/bind_audit.py": '"""族目录引导"""\n',
              "_rigcheck/bind/__init__.py": ""},
             False)
    # ② 哪儿都没有 → 仍报（别把判据修成永真）
    run_case("真的没有",
             "见 `_rigcheck/no_such_tool.py`。\n",
             {"_rigcheck/bind/__init__.py": ""},
             True)
    # ③ tests/ 下沉仍算活（旧行为回归钉）
    run_case("tests 下沉",
             "见 `_rigcheck/test_x.py`。\n",
             {"_rigcheck/tests/test_x.py": "x=1\n"},
             False)
    if fails:
        print("FAIL %d" % len(fails))
        for f in fails:
            print(" -", f)
        return 1
    print("PASS 3")
    return 0


if __name__ == "__main__":
    sys.exit(main())
