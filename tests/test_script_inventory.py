# -*- coding: utf-8 -*-
"""script_inventory 快照测试：在临时目录里造三源小样本，锁住分类口径。

不跑仓库真身（数字每天在变，锁不住）；只锁规则本身：
注册/入口、被引用、躺尸、索引孤立、纯孤儿、test 排除、两种覆盖口径。
用法：python _rigcheck/test_script_inventory.py
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

from infrastructure.inventory import script_inventory as si  # noqa: E402


def build(tmp):
    files = {
        "alpha.py": "print('a')\n",
        "beta.py": "import alpha\n",
        "gamma.py": "import beta\n",
        "delta.py": "pass\n",
        "test_eps.py": "pass\n",
    }
    for name, text in files.items():
        (tmp / name).write_text(text, encoding="utf-8")
    return files


def main():
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        files = build(tmp)
        registry = {
            "alpha": {"entry": "alpha.run", "runner": "py"},
            "delta": {"entry": None, "runner": "py"},
            "missing": {"entry": "x", "runner": "py"},  # 台账有、盘上没有
        }
        doc = "\n".join([
            "| `alpha.py` | 被测 |",
            "| `gamma.py` | 被测 |",
            "正文顺带提到 `delta.py` 不算表格收录。",
        ])
        indexed = si.index_names(doc)
        any_indexed = si.index_names_any(doc)
        refs = si.refs_of(sorted(files), files)
        rows = si.classify(sorted(files), registry, indexed, refs)
        summary = si.summarize(rows, registry, indexed, any_indexed)

        checks = []

        def eq(label, got, want):
            checks.append((label, got, want, got == want))

        nested = {"pkg/x.py": "from . import y", "pkg/y.py": "",
                  "other/y.py": "", "tests/test_x.py": "import pkg.x", "caller.py": "import y"}
        for rel, text in nested.items():
            path = Path(tmp) / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        tree = si.tree_inventory(Path(tmp), nested, {"alias": {"file": "pkg/x.py", "runner": "python", "entry": "probe"}})
        eq("tree.alias", tree["pkg/x.py"]["tools"], ["alias"])
        eq("tree.runner", tree["pkg/x.py"]["runners"], ["python"])
        eq("tree.entry", tree["pkg/x.py"]["entries"], ["probe"])
        eq("tree.package", tree["pkg/x.py"]["package"], "pkg")
        eq("tree.fallback", tree["pkg/x.py"]["domain_source"], "package")
        eq("tree.domain", tree["tests/test_x.py"]["domain"], "测试")
        eq("tree.relative", tree["pkg/y.py"]["imported_by"], ["pkg/x.py"])
        eq("tree.test", tree["pkg/x.py"]["test_imports"], ["tests/test_x.py"])
        eq("tree.ambiguous", tree["caller.py"]["imports"], [])

        eq("alpha.status", rows["alpha"]["status"], "entry")
        eq("beta.status", rows["beta"]["status"], "referenced")
        eq("gamma.status", rows["gamma"]["status"], "indexed_only")
        eq("delta.status", rows["delta"]["status"], "dormant")
        eq("eps.status", rows["test_eps"]["status"], "test")
        eq("alpha.refs", rows["alpha"]["referenced_by"], ["beta.py"])
        eq("gamma.refs", rows["gamma"]["referenced_by"], [])
        eq("table_indexed", len(indexed), 2)
        eq("any_indexed", len(any_indexed), 3)
        eq("prod", summary["disk_production"], 4)
        eq("tests", summary["tests"], 1)
        eq("registry", summary["registry"], 3)
        eq("docs_table", summary["docs_indexed"], 2)
        eq("uncovered_any_all", summary["uncovered_any_all"], 2)  # beta/test_eps
        eq("not_in_registry", summary["gaps"]["not_in_registry"]["count"], 2)
        eq("unlisted_count", summary["gaps"]["unlisted"]["count"], 0)
        mini = si.classify(["zeta.py"], {}, set(), {"zeta.py": []})
        eq("zeta.status", mini["zeta"]["status"], "unlisted")  # beta/gamma
        eq("not_in_docs", summary["gaps"]["not_in_docs"]["count"], 2)
        d1 = si.baseline_delta(["beta", "gamma"], ["gamma", "old"])
        eq("baseline.new", d1["new"], ["beta"])
        eq("baseline.resolved", d1["resolved"], ["old"])
        eq("baseline.empty", si.baseline_delta(["beta"], ["beta"]), {"new": [], "resolved": []})  # beta/delta（delta 只在正文）

        bad = [c for c in checks if not c[3]]
        for label, got, want, ok in checks:
            print(("PASS" if ok else "FAIL") + "|%s|got=%r|want=%r" % (label, got, want))
        if bad:
            print("FAIL|%d checks failed" % len(bad))
            return 1
        print("PASS|%d checks" % len(checks))
        return 0


if __name__ == "__main__":
    sys.exit(main())
