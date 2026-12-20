# -*- coding: utf-8 -*-
"""smoke_start.py — 启动冒烟：每个登记脚本空参跑一次，只判「起不起来」。

存在的理由：`testrun` 按文件 import 测试，测不到「脚本作为 CLI 启动」这条路。
第 30 批我修过 30 个脚本 `import riglib` 早于 `sys.path.insert`、启动必崩，
而 testrun 一直全绿 —— 因为那些文件要么缺 bpy 被 SKIP，要么测试只 import 函数。

判据只有一条：**不许出现导入期错误**。
    IMPORT_FAIL   ModuleNotFoundError / ImportError / 找不到模块
    SYNTAX_FAIL   SyntaxError
其余（参数缺失、SystemExit、业务断言失败、KeyError: 骨名）一律算 OK ——
空参本来就跑不完业务，我们要的只是「模块能装进来」。

用法：
  python3 infrastructure/ci/smoke_start.py                 # 只跑 py/python runner（快）
  python3 infrastructure/ci/smoke_start.py --blender       # 加上 blender_script / blender_file（慢，约 3s/个）
  python3 infrastructure/ci/smoke_start.py --only X.py --json out.json
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import write_json, run_capture, py_argv  # noqa: E402
import argparse
import json
import re
import subprocess
import os as _os
from pathlib import Path

# tests/ 下的件 sys.path[0] 不是 _rigcheck/，`import core` / `import blender_path` 一律失败。
# 一条 PYTHONPATH 解决（与 testrun._CHILD_ENV 同口径）。
_PYPATH = [str(Path(__file__).resolve().parents[2]), str(Path(__file__).resolve().parents[2] / "tests")]
if _os.environ.get("PYTHONPATH"):
    _PYPATH.append(_os.environ["PYTHONPATH"])
# 外层若在 git hook 里跑（GIT_DIR / GIT_INDEX_FILE 被导出），子进程里任何建临时仓的
# 测试/脚本都会把提交写到活仓 HEAD（2026-12-19 实测：hook 冒烟把 tests/ 跑了一遍，
# 活仓 HEAD 被临时仓的 base/cake 提交反复改写）。子进程一律不继承 git 定位变量。
_CHILD_ENV = {k: v for k, v in _os.environ.items() if not k.startswith("GIT_")}
_CHILD_ENV["PYTHONPATH"] = ":".join(_PYPATH)


import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parents[2]
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
IMPORT_ERR = re.compile(r"(ModuleNotFoundError|ImportError|SyntaxError|No module named)")
# 「要 blender 才能 import」的正则：`import bpy` / `import sys, os, bpy` / `from mathutils import V`
NEED_BPY = re.compile(r"^\s*(?:import|from)\s+[^#\n]*\b(bpy|bmesh|bpy_extras|mathutils)\b", re.M)
# 包内模块：相对导入，靠 `python -m pkg.mod` 跑，作为文件直跑必炸，不进冒烟
RELATIVE = re.compile(r"^\s*from\s+\.", re.M)
HAS_MAIN = re.compile(r"^if\s+__name__\s*==", re.M)


def imported_modules(skip_dirs):
    """被别的文件 import 过的模块名 —— 用来区分「库」和「脚本」。

    riglib.py 这种被 138 个文件 import、自己没有 __main__ 的，直跑必然
    No module named 'limb_geom'（blender 的 sys.path 不含脚本目录），
    但它根本不是脚本，不该进启动门。
    """
    mods = set()
    pat = re.compile(r"^\s*(?:import|from)\s+([A-Za-z_][\w.]*)", re.M)
    for p in HERE.rglob("*.py"):
        rel = p.relative_to(HERE).as_posix()
        if any(k in rel.split("/") for k in skip_dirs):
            continue
        try:
            t = p.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in pat.finditer(t):
            full = m.group(1)
            # `from core.part_vote import vote` 要记的是末段 part_vote，
            # 只记首段 core 会让 core/part_vote.py 被当成脚本拉进启动门（实测漏过）
            mods.add(full.split(".")[0])
            mods.add(full.rsplit(".", 1)[-1])
    return mods


def runner_of(src):
    """按源码猜 runner；返回 None 表示不该进冒烟（包内模块）。"""
    if RELATIVE.search(src):
        return None
    return "blender_script" if NEED_BPY.search(src) else "py"
# 业务层的「没找到」不算启动失败，单独排掉避免误判
BENIGN = re.compile(r"KeyError|SystemExit|argparse|所需参数|缺少参数|usage:|Usage:|Add-on not loaded")


def run_import(path, timeout):
    """有 __main__ 守卫的脚本：只执行顶层（import/常量/函数定义），不跑 main。

    判据本来就只要「导入期不许崩」；真跑空参 main 会落盘（如 build_strata 改写
    baselines/g1/strata.json）或等待输入，冒烟把仓库写脏后再算 OK 没有意义。
    """
    code = ("import os, runpy, sys; p = sys.argv[1]; "
            "sys.path.insert(0, os.path.dirname(os.path.abspath(p))); "
            "runpy.run_path(p, run_name='smoke_start')")
    try:
        cp = run_capture(py_argv("-c", code, str(path)), cwd=str(HERE), env=_CHILD_ENV, timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""


def run_py(path, timeout):
    try:
        # 读全文：__main__ 守卫常在 6000 字以后（长脚本底部），截断会误判成无守卫。
        src = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        src = ""
    if HAS_MAIN.search(src):
        return run_import(path, timeout)
    try:
        cp = run_capture(py_argv(path), cwd=str(HERE), env=_CHILD_ENV, timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""


def run_blender(path, timeout):
    try:
        cp = run_capture(blender_path.blender_argv(BLENDER, str(path), factory_startup=True, exit_code="1"), cwd=str(HERE), timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""


def run_blender_import(path, timeout):
    """Blender 脚本同样只验导入期：有 __main__ 守卫时用 runpy 跳过 main。"""
    expr = ("import os, runpy, sys; p = %r; "
            "sys.path.insert(0, os.path.dirname(os.path.abspath(p))); "
            "runpy.run_path(p, run_name='smoke_start')") % _os.fspath(path)
    try:
        cp = run_capture(blender_path.blender_argv(BLENDER, None, factory_startup=True,
                                                   exit_code="1", python_expr=expr),
                         cwd=str(HERE), timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""


EXT_MOD = re.compile(r"No module named '([\w.]+)'")


def external_missing(err, out):
    """报缺的模块在仓库里根本不存在 → 是外部 addon/site-packages，不是脚本缺陷。

    skirt_autobone / skirt_topo_pipeline 都 `import skirt_bone_generator`（Tripo 裙骨
    插件，从不入库），在干净环境里必然缺；这类不该让启动门变红。
    """
    m = EXT_MOD.search((err or "") + (out or ""))
    if not m:
        return False
    name = m.group(1).split(".")[0]
    return not ((HERE / f"{name}.py").exists() or (HERE / name).is_dir())


def run_module(path, timeout):
    """服务/模块入口（runner="module"）：不跑 __main__，只验「能不能 import 起来」。

    viewer_serve 这类启动就是 listen 一个端口，跑它等于挂住不返回；
    真正要查的是它 import 期会不会崩。
    包内模块（core/xxx.py，带相对导入）按文件相对仓根的 dotted path 导，不能只拿 stem。
    """
    p = Path(path).resolve()
    try:
        mod = p.relative_to(HERE).with_suffix("").as_posix().replace("/", ".")
    except ValueError:
        mod = p.stem
    try:
        cp = run_capture(py_argv("-c", f"import importlib; importlib.import_module({mod!r})"),
                         cwd=str(HERE), env=_CHILD_ENV, timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except subprocess.TimeoutExpired:
        return "TIMEOUT", "", ""


def run_node(path, timeout):
    """node 件（runner="node"）：直接 `node <file>`，空参跑不动是正常的。"""
    try:
        cp = run_capture(["node", str(path)], cwd=str(HERE), env=_CHILD_ENV, timeout=timeout)
        return cp.returncode, (cp.stdout or ""), (cp.stderr or "")
    except (FileNotFoundError, subprocess.TimeoutExpired) as e:
        return ("TIMEOUT" if isinstance(e, subprocess.TimeoutExpired) else 127), "", str(e)


def classify(rc, out, err):
    blob = (err or "") + "\n" + (out or "")
    if rc == "TIMEOUT":
        return "SLOW"
    m = IMPORT_ERR.search(blob)
    if m and not BENIGN.search(blob.split(m.group(0))[0][-200:]):
        if external_missing(err, out):
            return "EXTERNAL"
        return "IMPORT_FAIL"
    return "OK"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--blender", action="store_true")
    ap.add_argument("--all", action="store_true",
                    help="扫全仓所有 .py（不只 TOOLS 登记的；规则 26 那批 44 个就是盲区）")
    ap.add_argument("--only")
    ap.add_argument("--files", help="逗号分隔的文件名，只跑这些")
    ap.add_argument("--json")
    ap.add_argument("--timeout", type=int, default=6)
    ap.add_argument("--jobs", type=int, default=6, help="并发数（blender 每进程吃满一核）")
    ap.add_argument("--kind", choices=("py", "blender"), help="只跑某一类 runner（分批跑全仓用）")
    a = ap.parse_args()

    sys.path.insert(0, str(HERE))
    from rigcheck_tools import TOOLS

    kinds = {"py", "python", "module", "lib", "node"}
    if a.blender:
        kinds |= {"blender_script", "blender_file", "blender", "blender+python"}
    # --files 指定的文件即使没登记也跑：按有没有 import bpy 猜用哪个 runner
    wanted = set(a.files.split(",")) if a.files else set()
    specs = dict(TOOLS)
    if a.all:
        # 全仓模式：TOOLS 只是登记表，不等于全集。规则 26 扫出的 44 个文件里
        # foot_claim 就不在 TOOLS，smoke 一直报 0 异常。--all 补这个盲区。
        # legacy/ 旧副本、papers/ 论文实验代码：都不是产线脚本，不进启动门
        SKIP_DIR = ("_archive", "archive", "baselines", "legacy", "papers", "__pycache__",
                    ".git", "node_modules", ".venv", "venv")
        libs = imported_modules(SKIP_DIR)
        for p in sorted(HERE.rglob("*.py")):
            rel = p.relative_to(HERE).as_posix()
            if any(k in rel.split("/") for k in SKIP_DIR):
                continue
            if rel in {v.get("file") for v in TOOLS.values()}:
                continue
            src = p.read_text(encoding="utf-8", errors="replace")[:6000]
            kind = runner_of(src)
            if kind is None:
                continue                      # 包内模块，直跑必炸，不算脚本
            if not HAS_MAIN.search(src) and p.stem in libs:
                continue                      # 无 __main__ 且被 import → 库，不是脚本
            specs[f"__all__{rel}"] = {"file": rel, "runner": kind}
    for f in sorted(wanted - {v.get("file") for v in TOOLS.values()}):
        p0 = HERE / f
        if not p0.exists():
            continue
        src = p0.read_text(encoding="utf-8", errors="replace")[:4000]
        # --files 显式点名就跑：包内相对导入模块只验 import 期（直跑必 ImportError），其余按猜的 runner
        kind = runner_of(src) or "module"
        specs[f"__file__{f}"] = {"file": f, "runner": kind}

    jobs = []
    for name, spec in sorted(specs.items()):
        # TOOLS 里有 12 个件的 runner 是 None / "none"，此前被 kinds 过滤静默跳过 ——
        # 既没进冒烟也没进 testrun。按源码猜一次，别让「没写 runner」等于「不用测」。
        if spec.get("runner") in (None, "", "none"):
            p0 = HERE / str(spec.get("file") or "")
            if p0.exists():
                spec = dict(spec, runner=runner_of(
                    p0.read_text(encoding="utf-8", errors="replace")[:6000]) or "py")
        if spec.get("runner") not in kinds:
            continue
        if a.kind == "blender" and "blender" not in (spec.get("runner") or ""):
            continue
        if a.kind == "py" and "blender" in (spec.get("runner") or ""):
            continue
        f = spec.get("file")
        if a.files and f not in wanted:
            continue
        if not f or (a.only and a.only != f):
            continue
        jobs.append((name, spec, f, HERE / f))

    def one(job):
        name, spec, f, p = job
        if not p.exists():
            return {"tool": name, "file": f, "status": "MISSING_FILE"}
        runner = spec.get("runner") or ""
        try:
            has_main = bool(HAS_MAIN.search(p.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            has_main = False
        if runner == "node":
            rc, out, err = run_node(p, a.timeout)
        elif runner in ("module", "lib"):   # 库与服务都只验 import 期
            rc, out, err = run_module(p, a.timeout)
        elif "blender" in runner:
            rc, out, err = (run_blender_import if has_main else run_blender)(p, a.timeout)
        else:
            rc, out, err = run_py(p, a.timeout)
        # py 跑报「没有 bpy/mathutils」= 依赖链里有 blender-only 模块，不是脚本坏了，
        # 换 blender 再跑一次（静态判据只能看直接 import，看不到传递依赖）
        if "blender" not in runner and re.search(r"No module named '(bpy|mathutils|bmesh)'", (err or "") + (out or "")):
            runner = "blender_script(重试)"
            rc, out, err = (run_blender_import if has_main else run_blender)(p, a.timeout)
        st = classify(rc, out, err)
        detail = ""
        if st == "IMPORT_FAIL":
            line = next((l for l in (err or out).splitlines() if IMPORT_ERR.search(l)), "")
            detail = line.strip()[:160]
        print(f"  {st:11} {f}", flush=True)
        return {"tool": name, "file": f, "runner": runner, "status": st, "detail": detail}

    with ThreadPoolExecutor(max_workers=a.jobs) as ex:
        rows = list(ex.map(one, jobs))

    bad = [r for r in rows if r["status"] not in ("OK", "SLOW", "EXTERNAL")]
    if a.json:
        write_json(Path(a.json), rows, indent=1)
    for r in bad:
        print(f"{r['status']:11} {r['file']:38} {r.get('detail','')}")
    n_ok = len(rows) - len(bad)
    slow = sum(1 for r in rows if r["status"] == "SLOW")
    ext = sum(1 for r in rows if r["status"] == "EXTERNAL")
    print(f"SMOKESTART {len(rows)} 个 | OK {n_ok - slow - ext} | 空参也在跑(SLOW) {slow}"
          f" | 外部依赖缺失(EXTERNAL) {ext} | 异常 {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
