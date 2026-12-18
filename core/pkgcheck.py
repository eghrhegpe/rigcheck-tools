# -*- coding: utf-8 -*-
"""pkgcheck.py — 「干净环境能装能跑」的自检（不进判据，只判交付形态）。

    python3 run.py pkgcheck [--json]

判六件事，全是「新访客按 README 敲命令会撞上」的：
1. `pyproject.toml` 存在、声明了 numpy（缺了干净 venv 跑不起来）；
2. console script 目标 `rigcheck_cli:main` 真能 import 且可调用；
3. 公开样例在盘、sha256 与 manifest 一致（样例坏了 Demo 就假了）；
4. 样例真跑一遍 quickcheck：结论 FAIL、关键判词在（不是「能跑但没判」）；
5. README 里 Demo 命令指向的文件真存在；
6. README 里整仓命令指向的 `run.py` 真存在。

退出码：0 全绿 / 1 有红 / 2 没判成（读不到 pyproject 之类）。
"""
from __future__ import annotations
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
from paths_hash import sha256_file  # noqa: E402

import hashlib
import json
import re
import sys
from pathlib import Path

def _toml_loader():
    """返回 TOML 解析器。3.11+ 用 tomllib；3.10 用 tomli（pyproject 里是 marker 依赖）。

    为什么不做成「直接 import tomllib」：requires-python 承诺 >=3.10，CI 也真跑 3.10，
    而 tomllib 是 3.11 才进标准库 —— 那边自检会以「ModuleNotFoundError 被自带 catch 吞掉」
    的形式红掉，读数却只说「pyproject.deps: ModuleNotFoundError」，看不出是版本问题。
    """
    try:
        import tomllib
        return tomllib
    except ModuleNotFoundError:
        pass
    try:
        import tomli
        return tomli
    except ModuleNotFoundError as e:
        raise ModuleNotFoundError(
            "读 pyproject 需要 tomli：pip install 'tomli>=2'"
            "（Python 3.11+ 自带 tomllib，3.10 必须单独装；本项目 requires-python >=3.10）"
        ) from e


def _check(root: Path, cid: str, fn) -> dict:
    try:
        ok, detail = fn()
    except Exception as e:                       # noqa: BLE001 - 自检本身不许崩
        return {"id": cid, "ok": False, "detail": f"{type(e).__name__}: {e}"}
    return {"id": cid, "ok": bool(ok), "detail": str(detail)}


def self_check(root: Path, venv: bool = False) -> dict:
    root = Path(root)

    def deps():
        py = _toml_loader().loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        d = " ".join(py["project"].get("dependencies", []))
        return ("numpy" in d), (d or "（无依赖声明）")

    def license_file():
        py = _toml_loader().loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        lic = py["project"].get("license", "")
        if isinstance(lic, dict):
            # PEP 639：license 必须是 SPDX 表达式字符串；表格式写法在 setuptools>=77 直接构建失败
            return False, "license 写成表（{text=...}）了，setuptools>=77 会拒绝构建"
        text = str(lic)
        if not text:
            return True, "未声明协议（保留所有权利）"
        f = root / "LICENSE"
        if not f.is_file():
            return False, f"声明了 {text} 但没有 LICENSE 文件"
        body = f.read_text(encoding="utf-8")
        return (("MIT" in body) if text.upper().startswith("MIT") else True), f"{text} / {len(body)} B"

    def entry():
        import importlib
        mod = importlib.import_module("rigcheck_cli")
        return callable(getattr(mod, "main", None)), "rigcheck_cli:main"

    def demo_sha():
        fx = root / "fixtures" / "demo"
        glb = fx / "demo_bad_rig.glb"
        man = read_json(fx / "demo_manifest.json")
        h = sha256_file(glb)
        return h == man["sha256"], f"{h[:16]} vs manifest {man['sha256'][:16]}"

    def demo_run():
        fx = root / "fixtures" / "demo"
        try:
            from .quickcheck import check as qc_check      # 作为包导入（run.py 走这条）
        except ImportError:                                # 直接跑本文件时
            from quickcheck import check as qc_check
        import tempfile
        import contextlib, io
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
            rc = qc_check(str(fx / "demo_bad_rig.glb"), "quest", d)
            rep = read_json(Path(d, "quickcheck.json"))
        codes = {f.get("code") for f in rep["structure"]["findings"]}
        want = {"WEIGHT_SUM", "UNWEIGHTED_VERTS"}
        return (rc == 1 and want <= codes), f"rc={rc} codes={sorted(codes)}"

    def readme():
        return (root / "README.md").read_text(encoding="utf-8")

    def readme_demo():
        txt = readme()
        m = re.search(r"(rigcheck quickcheck\s+\S+)", txt)
        if not m:
            return False, "README 里没有 quickcheck 示例命令"
        rel = m.group(1).split()[-1].replace("_rigcheck/", "", 1)
        return (root / rel).is_file(), rel

    def readme_run():
        txt = readme()
        cmds = re.findall(r"python3?\s+(_rigcheck/run\.py)\s+\w+", txt)
        if not cmds:
            return False, "README 里没有 python3 _rigcheck/run.py 示例"
        return (root / "run.py").is_file(), f"{len(cmds)} 条"

    checks = [
        _check(root, "pyproject.deps", deps),
        _check(root, "license.file", license_file),
        _check(root, "console.entry", entry),
        _check(root, "demo.sha", demo_sha),
        _check(root, "demo.run", demo_run),
        _check(root, "readme.demo_cmd", readme_demo),
        _check(root, "readme.run_cmd", readme_run),
    ]
    if venv:
        checks.extend(venv_checks(root))
    ok = all(c["ok"] for c in checks)
    return {"tool": "pkgcheck", "verdict": "PASS" if ok else "FAIL", "checks": checks}


def _run(cmd, cwd=None, timeout=300):
    import subprocess
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).strip()


def venv_checks(root: Path) -> list:
    """真建一个空 venv、pip install -e 工具仓、再照 README 跑两条命令。

    联网装 numpy/setuptools，所以只在 --venv 时跑；离线环境不传这个开关就不受影响。
    """
    import tempfile
    root = Path(root).resolve()
    checks = []
    with tempfile.TemporaryDirectory() as d:
        v = Path(d, "venv")
        rc, out = _run([sys.executable, "-m", "venv", str(v)], timeout=120)
        if rc != 0:
            return [{"id": "venv.create", "ok": False, "detail": out[-200:]}]
        py = v / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        rc, out = _run([str(py), "-m", "pip", "install", "-e", str(root), "-q"], timeout=600)
        checks.append({"id": "venv.install", "ok": rc == 0, "detail": "pip install -e" if rc == 0 else out[-300:]})
        if rc != 0:
            return checks
        rig = v / ("Scripts/rigcheck.exe" if sys.platform == "win32" else "bin/rigcheck")
        rc, out = _run([str(rig), "--help"], timeout=120)
        checks.append({"id": "venv.help", "ok": rc == 0 and "quickcheck" in out,
                       "detail": f"rc={rc}" + ("" if rc == 0 else f" {out[-200:]}")})
        fx = root / "fixtures" / "demo" / "demo_bad_rig.glb"
        rc, out = _run([str(rig), "quickcheck", str(fx), "--target", "quest"],
                       cwd=d, timeout=180)
        ok = rc == 1 and "UNWEIGHTED_VERTS" in out and "WEIGHT_SUM" in out
        checks.append({"id": "venv.demo", "ok": ok, "detail": f"rc={rc} 判词{'齐' if ok else '缺'}"})
    return checks


def render(rep: dict) -> str:
    lines = [f"pkgcheck  {rep['verdict']}  {sum(c['ok'] for c in rep['checks'])}/{len(rep['checks'])}"]
    for c in rep["checks"]:
        lines.append(f"  {'✓' if c['ok'] else '×'} {c['id']:16} {c['detail']}")
    if rep["verdict"] != "PASS":
        lines.append("  → 红项会直接砸掉 README 快速开始；修完再提交文档或打包改动")
    return "\n".join(lines)


def main(argv=None) -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="pkgcheck", description="干净环境能装能跑的自检")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--venv", action="store_true",
                    help="真建空 venv + pip install -e 再跑 README 两条命令（需联网，约 1 分钟）")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.is_dir():
        print(f"× 找不到工具仓根：{root}", file=sys.stderr)
        return 2
    rep = self_check(root, venv=a.venv)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(render(rep))
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
