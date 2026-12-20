# -*- coding: utf-8 -*-
"""test_dep_direction.py — 依赖方向契约：core 是地基、infrastructure 不碰业务、领域只依赖 core。

为什么要有（2026-12-20）：项目已经能说清「文件该放在哪」（architecture.json 的 layers +
registry/toollint 台账），但说清不了「模块之间怎么相处」——实测 core/ 反向 import 了
bind/weight/pose/rig/mesh/tools 六个包，infrastructure/ 反向 import 了 tools/diagnostics/
uv/glb/shot/spring/part/view，领域之间直连 200+ 个文件。AI 每改一个功能都不需要知道这些，
于是 core 逐渐变成「谁都能往里塞东西的公共抽屉」。本文件把三条方向写成可执行测试：

  · core            只允许 import core 自己（地基不是公共抽屉）
  · infrastructure  只允许 import core（基础设施不反向绑业务/工具/诊断）
  · domain          只允许 import core（领域互通走 core，不直连；domain=其余所有顶层包）

契约数据在根 `architecture.json` 的 `imports.rules`（改规则只改那一处，本文件不写死名单）；
存量越界边按「文件 × 命中」冻结在根 `dependency_direction_baseline.json`，走既有
`infrastructure.lint.ratchet.apply_ratchet` 只减不增：
  · 超出基线 → 新增越界边，测试红，报 `file:line  源组: 源包 -> 目标包`
  · 低于基线 → 只提示「可下调」，不红
  · 更新基线：`python3 tests/test_dep_direction.py --write-baseline`（只该随清理变小）

口径（写清楚，别当完整调用图）：
  · 扫描面：当前工作树里每个顶层包（有 __init__.py 的顶层目录）下的 *.py，含未提交新文件；
    tests/、archive/、reports/ 等非包目录天然不在内；根级装配脚本（run.py 等）不受限；
    tools/、diagnostics/、workflows/ 与将来新增的 layers 键都是自由层。
  · 只认 AST 的 `import x` / `from x.y import z`（level==0）；函数体内的 import 照算；
    `importlib` / `__import__` / 子进程拉脚本不算 import 边（与 code_index 口径一致）。
  · 同包内 import 恒允许；目标必须是「顶层包名」才算边（`import core.foo` 记 core）。
  · 先正则粗筛再 AST：粗筛只决定哪些文件值得 parse，命中与否以 AST 为准；
    包内任何 .py 解析失败都单独报出来（不静默放过）。
"""
from __future__ import annotations

import ast
import json
import os
import re
import sys
import tempfile
import unittest
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from infrastructure.lint.ratchet import apply_ratchet  # noqa: E402

BASELINE = HERE / "dependency_direction_baseline.json"
MANIFEST = HERE / "architecture.json"
SKIP_DIRS = {"__pycache__", ".git", ".work", "node_modules"}

# 粗筛：一行里出现 import/from 的载荷（`;` 与冒号后同行语句也算），之后按标识符切词再和包名求交
_IMPORT_LINE = re.compile(r"(?m)(?:^|[;:])\s*(?:from|import)[ \t]+([^\n#]+)")
_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def load_contract(root=HERE):
    """读 architecture.json → (layers:set, rules:dict)。坏文件直接抛，不静默回空表。"""
    p = Path(root) / "architecture.json"
    manifest = json.loads(p.read_text(encoding="utf-8"))
    layers = set((manifest.get("layers") or {}).keys())
    imports = manifest.get("imports") or {}
    rules = imports.get("rules")
    if not isinstance(rules, dict) or not rules:
        raise AssertionError("architecture.json 缺 imports.rules（依赖方向契约）")
    return layers, rules


def top_packages(root=HERE):
    """顶层包：有 __init__.py 的一级目录（与 code_index.families 的结构事实同源）。"""
    root = Path(root)
    return {d.name for d in root.iterdir()
            if d.is_dir() and not d.name.startswith(".") and (d / "__init__.py").is_file()}


def group_of(pkg, layers):
    """包 → 契约组名：core / 某个 layers 键 / domain。"""
    if pkg == "core":
        return "core"
    if pkg in layers:
        return pkg
    return "domain"


def expand_allow(allow, group, layers, pkgs):
    """allow 名单（组 token 或顶层包名）→ 允许的目标顶层包集合（不含同包自引用）。"""
    out = set()
    for name in allow:
        if name == "domain":
            out |= {p for p in pkgs if group_of(p, layers) == "domain"}
        elif name in layers or name == "core" or name in pkgs:
            out.add(name)
        else:
            raise AssertionError(f"规则 {group!r} 的 allow 里有未知名字 {name!r}")
    return out


def _iter_py(pkg_dir):
    for dp, dns, fns in os.walk(pkg_dir):
        dns[:] = sorted(d for d in dns if d not in SKIP_DIRS)
        for fn in sorted(fns):
            if fn.endswith(".py"):
                yield Path(dp) / fn


def _import_targets(tree):
    """AST 里的 import 边 → [(lineno, 顶层模块名)]。"""
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                out.append((n.lineno, a.name.split(".")[0]))
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.append((n.lineno, n.module.split(".")[0]))
    return out


def scan(root=HERE):
    """全量扫描 → (hits, stats)。hits=[(rel, lineno, why)]，按 (rel, lineno, why) 排序。"""
    root = Path(root)
    layers, rules = load_contract(root)
    pkgs = top_packages(root)
    hits, parse_errors = [], []
    scanned = 0
    for pkg in sorted(pkgs):
        group = group_of(pkg, layers)
        if group not in rules:
            continue                      # 自由层（tools/diagnostics/workflows…）：不受限
        allowed = expand_allow(rules[group].get("allow") or [], group, layers, pkgs) | {pkg}
        forbidden = pkgs - allowed
        for f in _iter_py(root / pkg):
            scanned += 1
            rel = f.relative_to(root).as_posix()
            try:
                src = f.read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                parse_errors.append(f"{rel}: {e}")
                continue
            cands = set()
            for m in _IMPORT_LINE.finditer(src):
                cands.update(_TOKEN.findall(m.group(1)))
            if not (cands & forbidden):
                continue
            try:
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore")
                    tree = ast.parse(src)
            except (SyntaxError, ValueError) as e:
                parse_errors.append(f"{rel}: {e}")
                continue
            for lineno, target in _import_targets(tree):
                if target in forbidden:
                    hits.append((rel, lineno, f"{group}: {pkg} -> {target}"))
    hits.sort()
    return hits, {"scanned": scanned, "parse_errors": parse_errors,
                  "packages": len(pkgs), "groups": sorted(rules)}


def load_baseline(path=BASELINE):
    """冻结基线 {rel: 允许的越界 import 条数}；文件不存在按空基线（全量拦截）。"""
    p = Path(path)
    if not p.is_file():
        return {}
    raw = json.loads(p.read_text(encoding="utf-8"))
    frozen = raw.get("frozen") if isinstance(raw, dict) else None
    if not isinstance(frozen, dict):
        raise AssertionError(f"{p.name} 缺 frozen（应为 {{组: {{rel: 条数}}}}）")
    out = {}
    for group, files in frozen.items():
        if not isinstance(files, dict):
            raise AssertionError(f"{p.name} frozen[{group!r}] 应为 {{rel: 条数}}")
        for rel, n in files.items():
            out[rel] = int(n)
    return out


def build_baseline(hits, root=HERE):
    """当前命中 → 基线对象 {schema, note, frozen:{组:{rel:条数}}}（分组只为可读，对账时摊平）。"""
    layers, _ = load_contract(root)
    frozen = {}
    for rel, _lineno, _why in hits:
        group = group_of(rel.split("/", 1)[0], layers)
        bucket = frozen.setdefault(group, {})
        bucket[rel] = bucket.get(rel, 0) + 1
    frozen = {g: dict(sorted(files.items())) for g, files in sorted(frozen.items())}
    return {
        "schema": 1,
        "note": "依赖方向存量冻结（tests/test_dep_direction.py --write-baseline 生成；只减不增）",
        "frozen": frozen,
    }


def check(root=HERE, baseline_path=BASELINE):
    """对账入口 → (ratchet 结果, stats)。"""
    hits, stats = scan(root)
    res = apply_ratchet(hits, load_baseline(baseline_path))
    return res, stats


def _format_new(new, limit=40):
    lines = [f"  {rel}:{ln}  {why}" for rel, ln, why in new[:limit]]
    if len(new) > limit:
        lines.append(f"  … 还有 {len(new) - limit} 条")
    return "\n".join(lines)


class DepDirectionTest(unittest.TestCase):
    def test_contract_is_well_formed(self):
        layers, rules = load_contract()
        pkgs = top_packages()
        for group, spec in rules.items():
            self.assertIn(group, layers | {"core", "domain"}, f"未知规则组 {group!r}")
            self.assertIsInstance(spec, dict, f"规则 {group!r} 应为对象")
            for name in spec.get("allow") or []:
                self.assertIn(name, layers | {"core", "domain"} | pkgs,
                              f"规则 {group!r} 的 allow 名字 {name!r} 不是已知组/顶层包")

    def test_no_new_violations(self):
        res, stats = check()
        self.assertEqual(stats["parse_errors"], [],
                         f"包内有 .py 解析失败，本闸判不了它们：{stats['parse_errors']}")
        self.assertEqual(res["new"], [],
                         "新增越界依赖（存量已按 dependency_direction_baseline.json 冻结；"
                         "要么改回走 core，要么在评审里明确后 --write-baseline）：\n"
                         + _format_new(res["new"]))

    def test_scanner_catches_violations(self):
        """检测器自身的正例：三条规则各摆一条越界边，必须都报出来。"""
        with tempfile.TemporaryDirectory() as td:
            files = {
                "architecture.json": json.dumps({
                    "layers": {"tools": {"scripts": True},
                               "infrastructure": {"scripts": True}},
                    "imports": {"rules": {
                        "core": {"allow": []},
                        "infrastructure": {"allow": ["core"]},
                        "domain": {"allow": ["core"]},
                    }},
                }, ensure_ascii=False),
                "core/__init__.py": "",
                "core/core_a.py": "import core.core_b\n",
                "core/core_b.py": "x = 1\n",
                "core/core_bad.py": "from mesh.mesh_a import f\n",
                "infrastructure/__init__.py": "",
                "infrastructure/infra_ok.py": "from core.core_b import x\n",
                "infrastructure/infra_bad.py": "import tools.tool_a\n",
                "tools/__init__.py": "",
                "tools/tool_a.py": "import mesh.mesh_a\n",
                "tools/sub/__init__.py": "",
                "tools/sub/free.py": "import mesh.mesh_a\n",
                "mesh/__init__.py": "",
                "mesh/mesh_a.py": "def f():\n    return 1\n",
                "mesh/mesh_bad.py": "from weight.weight_a import g\n",
                "weight/__init__.py": "",
                "weight/weight_a.py": "def g():\n    return 1\n",
                "root_script.py": "import mesh.mesh_a\n",
            }
            root = Path(td)
            for rel, body in files.items():
                p = root / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(body, encoding="utf-8")
            hits, stats = scan(root)
            got = {(rel, why) for rel, _ln, why in hits}
            self.assertEqual(stats["parse_errors"], [])
            self.assertEqual(got, {
                ("core/core_bad.py", "core: core -> mesh"),
                ("infrastructure/infra_bad.py", "infrastructure: infrastructure -> tools"),
                ("mesh/mesh_bad.py", "domain: mesh -> weight"),
            })

    def test_ratchet_blocks_only_growth(self):
        """棘轮语义：基线内通过；多一条红；少一条只算可下调。"""
        hits = [("core/core_a.py", 1, "core: core -> mesh"),
                ("core/core_a.py", 2, "core: core -> mesh")]
        res = apply_ratchet(hits, {"core/core_a.py": 2})
        self.assertEqual((res["new"], res["shrunk"]), ([], []))
        res = apply_ratchet(hits, {"core/core_a.py": 1})
        self.assertEqual(len(res["new"]), 1)
        res = apply_ratchet(hits, {"core/core_a.py": 3})
        self.assertEqual((res["new"], res["shrunk"]), ([], ["core/core_a.py"]))


def write_baseline(root=HERE):
    hits, stats = scan(root)
    obj = build_baseline(hits, root)
    from proc_io import write_json
    write_json(str(BASELINE), obj, indent=1)
    total = sum(sum(files.values()) for files in obj["frozen"].values())
    print(f"baseline 已写入 {BASELINE.name}：{total} 条 / "
          f"{sum(len(v) for v in obj['frozen'].values())} 个文件 / 扫了 {stats['scanned']} 个 py")
    for g, files in obj["frozen"].items():
        print(f"  {g}: {sum(files.values())} 条 / {len(files)} 文件")
    return 0


if __name__ == "__main__":
    if "--write-baseline" in sys.argv[1:]:
        raise SystemExit(write_baseline())
    unittest.main()