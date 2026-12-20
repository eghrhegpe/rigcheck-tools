# -*- coding: utf-8 -*-
"""cleanroom_audit.py — 「本机绿、干净检出红」的三类来源，静态判据（2026-12-13）。

为什么要有（12-13 实测）：同一份代码，本机 `testrun` 全绿，干净检出
`TESTRUN 426 文件 | FAIL=2 ERROR=5`。差的 15 处全不是代码 bug，是**环境偶然**：

  ① 第三方 import 没进 requirements（rtree → test_proximity 唯一红）
  ② tests/ 里用裸顶层名 import 族目录里的件（`import baseline_store`），
     testrun 恰好能过 / 换个跑法就 ModuleNotFound
  ③ import 的仓内模块只在某人工作树里（untracked），别人 clone 必崩

这三类的共同点：**在本机永远抓不到**。所以判据的基准是
「HEAD 的文件清单 + requirements 声明」，不是盘面。

判据（静态 AST，不执行被测代码）：
  A1 scan_deps           第三方 import ⇒ requirements*.txt 声明，或 ALLOW_EXTERNAL（带理由）
  A2 scan_test_bootstrap tests/*.py 用裸顶层名 import 族件 ⇒ 必须自己 sys.path.insert
  A3 scan_untracked      import 的仓内模块文件必须在 git tracked 名单里

两条棘轮（都只减不增，基线在 baselines/cleanroom.json）：
  · ALLOW_EXTERNAL 条数：豁免要写理由，只许少不许多
  · 裸名测试存量：A2 的老账冻结，**新增即红**，修一条就 --write 下调

用法：
  python3 cleanroom_audit.py            # 人读
  python3 cleanroom_audit.py --json     # 机读
  python3 cleanroom_audit.py --check    # 任一判据越界 → rc=1（CI 用）
  python3 cleanroom_audit.py --write    # 重写基线（收敛后同步）
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import write_json, run_capture, git_argv  # noqa: E402

import argparse
import ast
import warnings
import json
import re
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

HERE = TOOL_REPO_ROOT
BASE = HERE / "baselines" / "cleanroom.json"

SKIP_PARTS = {"reports", "__pycache__", ".git", ".work", "archive", "vendor", "node_modules"}

# Blender 自带模块：随 bpy wheel 一起来，不需要也不该在 requirements 里单独声明
BPY_FAMILY = {"bpy", "bmesh", "mathutils", "addon_utils", "bpy_extras", "bpy_types",
              "bgl", "gpu", "blf", "idprop", "rna_prop_ui", "aud", "bl_math"}

# import 名 → pip 分发名（不认别名会把合法件报成红）
ALIAS = {"PIL": "pillow", "yaml": "pyyaml", "cv2": "opencv-python",
         "dateutil": "python-dateutil", "sklearn": "scikit-learn"}

# 负控夹具里「故意不存在」的依赖名统一这个前缀，扫描时豁免
FIXTURE_PREFIX = "no_such"

# 有理由的豁免：名字 → 为什么不能进 requirements。棘轮只减不增。
ALLOW_EXTERNAL = {
    "mmd_tools": "Blender 插件（mmd_tools），随 Blender 装，不是 pip 包",
    "retopo_core": "外部 SKILL 路径注入（/home/user/dev/_ref/quad-retopology/scripts）",
    "skirt_bone_generator": "Blender 插件，脚本运行时从 /tmp 注入",
    "pymeshio": "PMX 参照件解析，料不进库、只在有样本时手动跑",
    "cv2": "OpenCV：piece_texture / rebake_probe 手动跑，无测试覆盖",
    "requests": "gen3d_fetch 联网取件，手动跑，CI 不联网",
}


@lru_cache(maxsize=None)
def _read(path: str) -> str:
    return Path(path).read_text(encoding="utf-8", errors="ignore")


def _safe_read(path: str) -> str:
    try:
        return _read(path)
    except OSError:
        return ""


@lru_cache(maxsize=None)
def _imports_of(path: str) -> tuple:
    """(顶层名字, 行号) 元组。AST 而非正则：源码里有 JS 片段
    （`import fs from "node:fs"`）和字符串里的假 import，正则会把它们当依赖。"""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            tree = ast.parse(_read(path))
    except (SyntaxError, ValueError):
        return ()
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            out += [(a.name.split(".")[0], n.lineno) for a in n.names]
        elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
            out.append((n.module.split(".")[0], n.lineno))
    return tuple(out)


@lru_cache(maxsize=None)
def _py_files(root: str) -> tuple:
    """全树的 .py 清单。优先 `git ls-files -co`（一次调用 0.1s），
    rglob 在这台机上要 22s——沙盒盘每个 stat 都贵，1475 个文件就顶不住。
    `-c` 含 tracked、`-o` 含 untracked，正好是 A3 需要的盘面，且自动尊重 .gitignore。"""
    root = Path(root)
    try:
        cp = run_capture(git_argv(str(root), "ls-files", "-z", "-co", "--exclude-standard", "--", "*.py"),
                         timeout=120, text=False)
        names = [n for n in (cp.stdout or b"").decode("utf-8", "ignore").split("\0") if n]
    except (OSError, subprocess.SubprocessError):
        names = []
    if not names:
        names = [p.relative_to(root).as_posix() for p in root.rglob("*.py")]
    out = []
    for n in names:
        if SKIP_PARTS & set(Path(n).parts):
            continue
        out.append(str(root / n))
    return tuple(sorted(out))


def _iter_py(root: Path):
    return (Path(f) for f in _py_files(str(Path(root).resolve())))


def _preload(files) -> None:
    """并发预热文件缓存。单线程读在这台机上 0.46s/文件（1475 件 ≈ 11 分钟），
    16 路并发后 ~5s：瓶颈是 FS 延迟不是 CPU。"""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=16) as ex:
        list(ex.map(lambda f: _safe_read(str(f)), files))


_REQ_NAME = re.compile(r"[<>=!~;\[\s]")
# 依赖 spec 到包名的切分：`requests[socks]==2.31.0 ; python_version >= '3.8'` → requests
#                          `tomli>=2 ; python_version < '3.11'`          → tomli


def _pyproject_declared(path: Path) -> set[str]:
    """读 pyproject 的 project.dependencies / optional-dependencies。

    这条必须存在：本仓用 pyproject 作唯一依赖清单，没有 requirements*.txt；
    只扫 requirements 会让 pyproject 里声明过的包被误判成「未声明」。
    pyproject 解析失败 → 返回空集（按「没声明」处理，A1 会照常报，不吞异常）。
    """
    from core.pkgcheck import _toml_loader
    try:
        data = _toml_loader().loads(path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    deps = list((data.get("project") or {}).get("dependencies") or [])
    for extra in ((data.get("project") or {}).get("optional-dependencies") or {}).values():
        deps.extend(extra or [])
    names: set[str] = set()
    for spec in deps:
        if not isinstance(spec, str):
            continue
        head = _REQ_NAME.split(spec.strip())[0]
        if head:
            names.add(head.lower().replace("-", "_"))
    return names


def _declared(root: Path) -> set[str]:
    names: set[str] = set()
    for f in sorted(root.glob("requirements*.txt")):
        for ln in _read(str(f)).splitlines():
            ln = ln.split("#")[0].strip()
            m = re.match(r"([A-Za-z0-9_.\-]+)", ln)
            if m:
                names.add(m.group(1).lower().replace("-", "_"))
    py = Path(root) / "pyproject.toml"
    if py.is_file():
        names |= _pyproject_declared(py)
    return names


def _local_names(root: Path) -> tuple[set, set, set]:
    """(根/族模块名, 包目录名, tests 模块名)。

    分开的理由：tests 互相 `import test_xxx` 是同目录互引，不是第三方；
    但它也不需要仓库根自举。

    分层布局后族件不再只在一级目录（`self_intersect.py` → `tools/geometry/`、
    `limits.py` → `infrastructure/registry/`、`assetrules.py` → `tools/rig/`），
    原来只扫一级的写法认不到它们，A1 闸会把自家族件当成未声明的第三方依赖。
    这里递归下钻（跳过 SKIP_PARTS 与隐藏目录），让族件按**件名**（裸顶层名）
    继续被认作本地件——A1 判的是 import 的顶层名，与它在树上几层无关。
    """
    mods = {p.stem for p in root.glob("*.py")}
    pkgs: set[str] = set()
    fam_dirs = [d for d in root.iterdir()
                if d.is_dir() and d.name not in SKIP_PARTS
                and not d.name.startswith(".") and d.name != "tests"]
    for d in fam_dirs:
        pkgs.add(d.name)
        mods |= {p.stem for p in d.glob("*.py")}
    # 二级及以下：族件归位后（tools/geometry/…、infrastructure/registry/…）
    # 裸名 import 仍指向同一个件名，按件名收进 mods。
    # 用 git ls-files 取清单而不是 rglob——本机是 FUSE 盘，rglob 一次 10 秒级
    # （AGENTS「机器契约与回归」）；且 git 清单天然跳过 .git/reports 等。
    for f in _py_files(str(root)):
        p = Path(f)
        try:
            rel = p.relative_to(root)
        except ValueError:
            continue
        parts = rel.parts
        if len(parts) < 2 or parts[0] == "tests":
            continue
        if parts[0] not in {d.name for d in fam_dirs}:
            continue
        if any(x in SKIP_PARTS or x.startswith(".") for x in parts):
            continue
        mods.add(p.stem)
    tdir = root / "tests"
    tmods = {p.stem for p in tdir.glob("*.py")} if tdir.is_dir() else set()
    return mods, pkgs, tmods


def scan_deps(root: Path) -> list[dict]:
    """A1：第三方 import 必须在 requirements 里声明，或有理由地豁免。"""
    root = Path(root).resolve()
    std = set(sys.stdlib_module_names)
    declared = _declared(root)
    mods, pkgs, tmods = _local_names(root)
    hits = []
    for p in _iter_py(root):
        for name, line in _imports_of(str(p)):
            if name in std or name in mods or name in pkgs or name in tmods:
                continue
            if name in BPY_FAMILY or name.startswith("bpy_"):
                continue
            if name.startswith(FIXTURE_PREFIX):
                continue
            dist = ALIAS.get(name, name).lower().replace("-", "_")
            if dist in declared or name.lower() in declared:
                continue
            if name in ALLOW_EXTERNAL:
                continue
            hits.append({"pkg": name, "at": f"{p.relative_to(root)}:{line}"})
    return hits


def _boot_dirs(src: str) -> set[str]:
    """文件里 sys.path 自举时塞进去的路径片段（字符串常量）。

    为什么必须解析参数：`sys.path.insert(0, ROOT)` 只能解析根级件；族件
    （`import mesh_tint`）要 `ROOT/"mesh"` 才行。只看「有没有 sys.path.insert」
    会把「插了根、import 族件」判成已自举——CI 实测就是这么假绿的。
    """
    frags: set[str] = set()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return frags
    def take(node):
        for sub in ast.walk(node):
            if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                frags.add(sub.value)
        frags.add(ast.unparse(node))
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) \
                and n.func.attr in ("insert", "append") and n.args:
            take(n.args[-1])
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Subscript):
                    take(n.value)
    return frags


def scan_test_bootstrap(root: Path) -> list[dict]:
    """A2：tests 里用**裸顶层名** import 族件时必须自举路径。

    包路径（`from core.eval import`）不算：testrun 给子进程 PYTHONPATH=ROOT:tests，
    干净检出同样成立。裸名（`import baseline_store`）才是靠「谁顺手塞了族目录」过的。
    """
    root = Path(root).resolve()
    tests = root / "tests"
    if not tests.is_dir():
        return []
    mods, pkgs, _t = _local_names(root)
    root_mods = {p.stem for p in root.glob("*.py")}
    fam_mods = (mods - root_mods) - set(sys.stdlib_module_names)  # `import io` 是 stdlib，不是 io/ 族
    boot_rx = re.compile(r"sys\.path\s*(?:\.insert\(|\.append\(|\[)")
    hits = []
    fam_of = {}
    fam_members: dict[str, set] = {}
    for d in root.iterdir():
        if d.is_dir() and d.name not in SKIP_PARTS and not d.name.startswith(".") \
                and d.name != "tests":
            for q in d.rglob("*.py"):
                if any(x in SKIP_PARTS or x.startswith(".") for x in q.relative_to(root).parts):
                    continue
                fam = q.parent.relative_to(root).as_posix()
                fam_of.setdefault(q.stem, fam)
                fam_members.setdefault(fam, set()).add(q.stem)
    for p in sorted(tests.glob("test_*.py")):
        src = _read(str(p))
        frags = _boot_dirs(src)
        bare = sorted({n for n, _ in _imports_of(str(p))
                       if n in fam_mods and n not in pkgs and n not in root_mods})
        # 放行条件：自举里**真的出现了该族目录名**（`ROOT/"head"`、`sys.path[:0]=[...]`）。
        # 只插根不算——`import mesh_tint` 在只插根的路径里仍然 ImportError。
        # 第三种合法写法：`registry.find_script(..., "x.py").parent` 动态插族目录。
        # 判据认不出族名，但认得出 `<件>.py` 字样——那是按真实位置解析，不靠 cwd。
        def _inserted(n: str) -> bool:
            fam = fam_of.get(n)
            if not fam:
                return True
            if fam in frags or n in frags:
                return True
            parts = fam.split("/")
            if len(parts) > 1 and all(part in frags for part in parts):
                return True
            # 插的是「族里另一件」的父目录（`find_script(..., "head_anchor_core.py").parent`）
            # ——等价于插了族目录，同族裸名都能解析。
            return any(f"{m}.py" in frags for m in fam_members.get(fam, ()))

        missing = [n for n in bare if not _inserted(n)]
        if missing:
            hits.append({"file": f"tests/{p.name}", "mods": missing})
    return hits


def _tracked(root: Path) -> set[str]:
    """「别人 clone 会拿到什么」= HEAD tree ∪ index。

    只读 `git ls-files`（index）不够：用临时索引提交后 index 仍是旧的（本仓的
    提交纪律就是 `GIT_INDEX_FILE=/tmp/idx`），会把刚提交的件报成未入库。
    只读 HEAD 也不够：新 `git add` 未提交的件已经「可被 clone 到」（若随后提交）。
    """
    names: set[str] = set()
    for args in (["ls-tree", "-r", "--name-only", "HEAD"], ["ls-files"]):
        try:
            cp = run_capture(git_argv(str(root), *args), timeout=60)
        except (OSError, subprocess.SubprocessError):
            continue
        if cp.returncode == 0:
            names |= {ln.strip() for ln in (cp.stdout or "").splitlines() if ln.strip()}
    return names


def scan_untracked(root: Path, tracked: set[str] | None = None) -> list[dict]:
    """A3：import 的仓内模块文件必须在 tracked 名单里（否则别人 clone 必崩）。"""
    root = Path(root).resolve()
    tracked = _tracked(root) if tracked is None else tracked
    if not tracked:
        return []
    on_disk: dict[str, str] = {}
    for p in _iter_py(root):
        if p.name != "__init__.py":
            on_disk.setdefault(p.stem, p.relative_to(root).as_posix())
    hits = []
    for p in _iter_py(root):
        for name, line in _imports_of(str(p)):
            rel = on_disk.get(name)
            if rel is None or rel in tracked:
                continue
            hits.append({"mod": name, "at": f"{p.relative_to(root)}:{line}", "file": rel})
    return hits


def baseline() -> dict:
    if BASE.exists():
        return json.loads(_read(str(BASE)))
    return {"allow_external": len(ALLOW_EXTERNAL), "bare_test_imports": None}


def evaluate(root: Path) -> dict:
    _preload(_iter_py(root))
    deps = scan_deps(root)
    bare = scan_test_bootstrap(root)
    untr = scan_untracked(root)
    base = baseline()
    frozen = set(base.get("bare_test_imports") or ())
    bare_files = {h["file"] for h in bare}
    new_bare = sorted(bare_files - frozen) if frozen else []
    fixed = sorted(frozen - bare_files) if frozen else []
    allow_base = base.get("allow_external")
    grown = allow_base is not None and len(ALLOW_EXTERNAL) > allow_base
    return {"deps": deps, "bare": bare, "untracked": untr,
            "new_bare": new_bare, "fixed_bare": fixed,
            "allow_external": len(ALLOW_EXTERNAL), "allow_baseline": allow_base,
            "allow_grown": grown,
            "bad": bool(deps or new_bare or untr or grown)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("root", nargs="?", default=str(HERE))
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--write", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    from core.cli import require_input_dir
    if not require_input_dir(root, "待审根目录"):
        return 2

    ev = evaluate(root)
    if a.write:
        write_json(BASE, {"allow_external": ev["allow_external"],
                          "bare_test_imports": sorted({h["file"] for h in ev["bare"]})},
                   indent=1, newline=True)
        print(f"基线已写：豁免 {ev['allow_external']} 条 / 裸名测试 {len(ev['bare'])} 个")
        return 0

    if a.json:
        print(json.dumps(ev, ensure_ascii=False, indent=1))
    else:
        if ev["deps"]:
            print(f"× 第三方 import 未声明 {len(ev['deps'])} 处（声明进 requirements，"
                  "或进 ALLOW_EXTERNAL 写理由）：")
            for h in ev["deps"][:12]:
                print(f"   - {h['pkg']}  @ {h['at']}")
        else:
            print(f"cleanroom/依赖声明：{ev['allow_external']} 条有理由豁免，"
                  "其余第三方 import 都有 requirements")
        frozen = set(baseline().get("bare_test_imports") or ())
        if ev["bare"]:
            print(f"· tests 裸名 import 族件：{len(ev['bare'])} 个（冻结 {len(frozen)}，只罚增量）")
            for h in ev["bare"][:10]:
                print(f"   - {h['file']}  {', '.join(h['mods'])}")
            if ev["new_bare"]:
                print(f"× 本次新增裸名 import {len(ev['new_bare'])} 个（改成 "
                      "`from <族>.<件> import` 或补 sys.path.insert）：")
                for f in ev["new_bare"]:
                    print(f"   - {f}")
            if ev["fixed_bare"]:
                print(f"· 已收敛 {len(ev['fixed_bare'])} 个（跑 --write 下调基线）："
                      f"{', '.join(ev['fixed_bare'][:6])}")
        else:
            print("cleanroom/测试自举：tests 里没有裸名 import 族件")
        if ev["untracked"]:
            print(f"× import 的仓内模块未入库 {len(ev['untracked'])} 处"
                  "（干净检出必 ModuleNotFound）：")
            for h in ev["untracked"][:8]:
                print(f"   - {h['mod']}  @ {h['at']}  （{h['file']} 未 tracked）")
        else:
            print("cleanroom/入库完整性：被 import 的仓内模块都在 tracked 名单里")
        if ev["allow_grown"]:
            print(f"× ALLOW_EXTERNAL 涨了：{ev['allow_baseline']} → {ev['allow_external']}"
                  "（只减不增）")

    return 1 if (a.check and ev["bad"]) else 0


if __name__ == "__main__":
    # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    from rigcheck_util import ensure_utf8_stdio as _u8
    _u8()
    sys.exit(main())
