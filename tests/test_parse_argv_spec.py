# -*- coding: utf-8 -*-
"""test_parse_argv_spec.py — 16 份手写 parse_argv 收成 core.cli.spec 的等价性证明。

做法是"先录再改"：改之前把每份 parse_argv 在 16 组 argv 下的输出录成
`tests/fixtures/parse_argv_golden.json`（含 16 条**崩溃**样本），改后逐条比对。
崩溃样本不算等价失败——那是本次要修的行为，改后必须**不再崩溃**且保留默认值。
"""
import ast
import json
import sys
import unittest
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
GOLD = json.loads((HERE / "fixtures" / "parse_argv_golden.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(TOOL))
import registry


@lru_cache(maxsize=None)
def _find_script(name):
    hit = registry.find_script(TOOL, f"{name}.py")
    if hit.exists():
        return hit
    hits = sorted(q for q in TOOL.rglob("*.py")
                  if (q.stem == name or q.stem.endswith("_" + name))
                  and not (set(q.parts) & {"archive", "__pycache__", ".git"}))
    if not hits:
        raise FileNotFoundError(name)
    return hits[0]


@lru_cache(maxsize=None)
def _source(name):
    return _resolve(name if name.endswith(".py") else name + ".py").read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def _parse_argv_of(name):
    src = _source(name)
    tree = ast.parse(src)
    fn = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "parse_argv"]
    if not fn:
        return None
    return "\n".join(src.splitlines()[fn[0].lineno - 1:fn[0].end_lineno])


def _resolve(name):
    """脚本真实路径：先问工具台账（key → file），再退回按名查找。

    分层布局后族件改名为 `<族>_<词干>.py`（`long_edge_cut.py` →
    `mesh/mesh_long_edge_cut.py`），按旧文件名找会 FileNotFoundError。
    台账 `rigcheck_tools.TOOLS` 是 key→file 的唯一真源，golden 里的键仍是旧名，
    所以先查台账再退回。
    """
    stem = name[:-3] if name.endswith(".py") else name
    entry = registry.tools().get(stem)
    if entry and entry.get("file"):
        p = TOOL / entry["file"]
        if p.is_file():
            return p
    return registry.find_script(TOOL, name)


def _call(name, argv):
    ns = {"sys": sys}
    sys.path.insert(0, str(TOOL))
    exec(compile(_parse_argv_of(name), f"<{name}>", "exec"), ns)
    old = sys.argv[:]
    sys.argv = [f"{name}.py", "blender", "-b", "--"] + argv
    try:
        return ns["parse_argv"]()
    finally:
        sys.argv = old


class ParseArgvEquivalent(unittest.TestCase):
    def test_same_outputs_as_golden(self):
        bad = []
        for name, samples in GOLD.items():
            for s in samples:
                if "raises" in s:
                    continue
                got = _call(name, s["argv"])
                if got != s["out"]:
                    bad.append((name, s["argv"], s["out"], got))
        self.assertEqual(bad, [])

    def test_crashing_samples_now_survive(self):
        """老实现 16 条 `--out` 落单样本全部 IndexError；新实现保留默认值。"""
        bad, n = [], 0
        for name, samples in GOLD.items():
            for s in samples:
                if "raises" not in s:
                    continue
                n += 1
                try:
                    got = _call(name, s["argv"])
                except Exception as e:
                    bad.append((name, s["argv"], f"仍崩 {type(e).__name__}"))
                    continue
                if got != GOLD[name][0]["out"]:
                    bad.append((name, s["argv"], "崩溃样本应保留默认值", got))
        self.assertGreaterEqual(n, 10, "崩溃样本太少，golden 没覆盖到落单值")
        self.assertEqual(bad, [])

    def test_no_handrolled_parser_left(self):
        """这 16 个文件里不许再有 `argv[i] == "--` 这种手写链。"""
        left = []
        for name in GOLD:
            src = _source(name)
            if 'argv[i] == "--' in src:
                left.append(name)
        self.assertEqual(left, [])

    def test_spec_is_not_a_loop_in_disguise(self):
        """反身检查：spec 必须真的按表取值，而不是把 if 链搬进 core。"""
        from core.cli import spec
        out = spec(["--", "--a", "1", "--b", "2.5", "--flag", "--a", "9"],
                   defaults={"a": 0, "b": 0.0, "flag": False},
                   flags={"flag": ("flag", True)})
        self.assertEqual(out, {"a": 9, "b": 2.5, "flag": True})


if __name__ == "__main__":
    unittest.main()
