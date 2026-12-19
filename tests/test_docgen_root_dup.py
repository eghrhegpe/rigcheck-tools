"""`docgen._is_root_dup`：仓库根的 md 什么时候算「docs/ 下同名件的副本」（2026-12-11）。

踩过的两次：
  ① 按「有没有同名文件」判 → 根 `README.md` 被当副本挡掉（它是 GitHub 首页的有意镜像，两份都进 git）；
  ② 只按文件名排除 README → 根 `016-…md` 这种真副本每跑一次 `table --write` 就被重写一遍。
所以判据落在**内容**上。本文件把五种形态钉住。

用法: python3 tests/test_docgen_root_dup.py
"""
import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from infrastructure.docs import docgen

fails = []


def case(name, want, mk):
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        (root / "docs").mkdir()
        doc = mk(root)
        text = docgen._normalize(doc.read_text(encoding="utf-8"))
        got = docgen._is_root_dup(doc, root, text)
    if got != want:
        fails.append("%s: 期望 %s，实得 %s" % (name, want, got))


def dup_non_readme(root):
    body = "# 016 索引\n\n<!-- auto:x -->1<!-- /auto -->\n"
    (root / "docs" / "016.md").write_text(body, encoding="utf-8")
    p = root / "016.md"
    p.write_text(body, encoding="utf-8")
    return p


def dup_readme(root):
    body = "# 入门\n"
    (root / "docs" / "README.md").write_text(body, encoding="utf-8")
    p = root / "README.md"
    p.write_text(body, encoding="utf-8")
    return p


def different(root):
    (root / "docs" / "016.md").write_text("# 正本\n", encoding="utf-8")
    p = root / "016.md"
    p.write_text("# 另一个文档\n", encoding="utf-8")
    return p


def nested(root):
    (root / "docs" / "016.md").write_text("# 正本\n", encoding="utf-8")
    p = root / "docs" / "016.md"
    return p


def no_twin(root):
    p = root / "orphan.md"
    p.write_text("# 无对照\n", encoding="utf-8")
    return p


case("逐字相同的根级非 README → 副本", True, dup_non_readme)
case("README 是有意镜像 → 不是副本", False, dup_readme)
case("内容不同 → 不是副本", False, different)
case("docs/ 内部文档 → 不是副本", False, nested)
case("docs/ 下没有同名件 → 不是副本", False, no_twin)

print("tests/test_docgen_root_dup.py: %s" % ("FAIL %d" % len(fails) if fails else "OK"))
for f in fails:
    print("  - " + f)
raise SystemExit(1 if fails else 0)
