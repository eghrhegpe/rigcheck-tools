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

import hashlib
import json
import re
import sys
from pathlib import Path

def _check(root: Path, cid: str, fn) -> dict:
    try:
        ok, detail = fn()
    except Exception as e:                       # noqa: BLE001 - 自检本身不许崩
        return {"id": cid, "ok": False, "detail": f"{type(e).__name__}: {e}"}
    return {"id": cid, "ok": bool(ok), "detail": str(detail)}


def self_check(root: Path) -> dict:
    root = Path(root)

    def deps():
        import tomllib
        py = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
        d = " ".join(py["project"].get("dependencies", []))
        return ("numpy" in d), (d or "（无依赖声明）")

    def entry():
        import importlib
        mod = importlib.import_module("rigcheck_cli")
        return callable(getattr(mod, "main", None)), "rigcheck_cli:main"

    def demo_sha():
        fx = root / "fixtures" / "demo"
        glb = fx / "demo_bad_rig.glb"
        man = json.loads((fx / "demo_manifest.json").read_text(encoding="utf-8"))
        h = hashlib.sha256(glb.read_bytes()).hexdigest()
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
            rep = json.loads(Path(d, "quickcheck.json").read_text(encoding="utf-8"))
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
        _check(root, "console.entry", entry),
        _check(root, "demo.sha", demo_sha),
        _check(root, "demo.run", demo_run),
        _check(root, "readme.demo_cmd", readme_demo),
        _check(root, "readme.run_cmd", readme_run),
    ]
    ok = all(c["ok"] for c in checks)
    return {"tool": "pkgcheck", "verdict": "PASS" if ok else "FAIL", "checks": checks}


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
    ap.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.is_dir():
        print(f"× 找不到工具仓根：{root}", file=sys.stderr)
        return 2
    rep = self_check(root)
    if a.json:
        print(json.dumps(rep, ensure_ascii=False, indent=1))
    else:
        print(render(rep))
    return 0 if rep["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
