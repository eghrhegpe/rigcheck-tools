# -*- coding: utf-8 -*-
"""test_argv_scanners_spec.py — 7 份手写 `--` 扫描器换成 core.cli.spec 的等价性证明。

同 test_parse_argv_spec 的路数：改前录 golden（tests/fixtures/argv_scanners_golden.json），
改后同样本逐条比。覆盖三类行为：
  1) 正常取值（含 int/float 转型、`--box 1,2,3` 这种逗号列表）；
  2) 旧的严格版（`unknown arg: …` / `need --in and --outdir`）逐字保留；
  3) 旧的宽松版（不认识的 token 静默跳过）。
"""
import ast
import json
import sys
import unittest
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
TOOL = HERE.parent
GOLD = json.loads((HERE / "fixtures" / "argv_scanners_golden.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(TOOL))
import registry


@lru_cache(maxsize=None)
def _find(path):
    hit = registry.find_script(TOOL, path)
    if hit.exists():
        return hit
    stem = Path(path).stem
    hits = sorted(q for q in TOOL.rglob("*.py")
                  if (q.stem == stem or q.stem.endswith("_" + stem))
                  and not (set(q.parts) & {"archive", "__pycache__", ".git"}))
    if not hits:
        raise FileNotFoundError(path)
    return hits[0]


@lru_cache(maxsize=None)
def _source(path):
    return _resolve(path).read_text(encoding="utf-8")


@lru_cache(maxsize=None)
def _fn_src(path, name):
    s = _source(path)
    t = ast.parse(s)
    for f in ast.walk(t):
        if isinstance(f, ast.FunctionDef) and f.name == name:
            return "\n".join(s.splitlines()[f.lineno - 1:f.end_lineno])
    return None


def _resolve(name):
    """脚本真实路径：先问工具台账（key → file），再退回按名查找。

    分层布局后族件改名为 `<族>_<词干>.py`（`sleeve_isolate.py` →
    `tools/weight/weight_sleeve_isolate.py`），按旧文件名找会 FileNotFoundError。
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


def _call(path, name, argv):
    ns = {"sys": sys, "argparse": __import__("argparse")}
    exec(compile(_fn_src(path, name), f"<{path}>", "exec"), ns)
    old = sys.argv[:]
    sys.argv = [path, "blender", "-b", "--"] + argv
    try:
        return {"ret": ns[name]()}
    except SystemExit as e:
        return {"exit": str(e.code) if isinstance(e.code, str) else e.code}
    except Exception as e:  # noqa: BLE001
        return {"err": f"{type(e).__name__}: {e}"}
    finally:
        sys.argv = old


def _norm(x):
    """JSON 存不了 tuple；等价性只关心"第几个位置上是什么"，元组/列表同权。"""
    if isinstance(x, (list, tuple)):
        return [_norm(i) for i in x]
    if isinstance(x, dict):
        return {k: _norm(v) for k, v in x.items()}
    return x


class ArgvScannersEquivalent(unittest.TestCase):
    def test_same_behaviour_as_golden(self):
        bad = []
        for key, samples in GOLD.items():
            path, name = key.split("::")
            if path in ("shot_compare.py", "hand_finger_bones.py"):
                continue          # 位置参数与逐键 getter，不属这批
            for s in samples:
                got = _norm(_call(path, name, s["argv"]))
                exp = _norm({k: v for k, v in s.items() if k != "argv"})
                if path == "bone_geom_audit.py" and "ret" in exp:
                    # Preserve both original fields and require strict mode to be off by default.
                    exp["ret"].append(False)
                if got != exp:
                    bad.append((path, s["argv"], exp, got))
        self.assertEqual(bad, [])

    def test_bone_geom_strict_is_opt_in(self):
        self.assertEqual(_norm(_call("bone_geom_audit.py", "_args",
                                     ["--strict", "--mm", "4", "--json", "g.json"])),
                         {"ret": ["g.json", 4.0, True]})

    def test_no_handrolled_scan_left(self):
        left = []
        for key in GOLD:
            path, _ = key.split("::")
            if path in ("shot_compare.py", "hand_finger_bones.py"):
                continue
            src = _source(path)
            if 'sys.argv.index("--")' in src:
                left.append(path)
        self.assertEqual(left, [])


if __name__ == "__main__":
    unittest.main()
