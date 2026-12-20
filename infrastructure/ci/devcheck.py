"""本地和 CI 共用的只读开发环境预检。默认只报告；显式 --install 只安装到所选虚拟环境。"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, run_capture, git_argv, py_argv  # noqa: E402
from paths_hash import VOLUME_ASSETS, VOLUME_DIST  # noqa: E402

import argparse
import json
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from infrastructure.registry.blender_path import asset_runtime

TOOLS = TOOL_REPO_ROOT
PROFILES = ("demo", "tools", "assets")


def run(argv, cwd=None, timeout=15):
    return run_capture(argv, cwd=cwd, encoding="utf-8", errors="replace", timeout=timeout)


def command_result(argv, cwd):
    try:
        p = run(argv, cwd, timeout=45)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)
    if p.returncode == 0:
        lines = p.stdout.strip().splitlines()
        headline = next((line for line in lines if line.startswith("pkgcheck ")), None)
        return True, headline or (lines[-1] if lines else "rc=0")
    lines = (p.stdout + "\n" + p.stderr).strip().splitlines()
    return False, f"rc={p.returncode}: " + "；".join(lines[-8:])


def requirements_status(path):
    try:
        from packaging.requirements import Requirement
    except ModuleNotFoundError:
        return False, "先用本解释器安装 requirements-ci.txt（含依赖解析器）"
    missing = []
    for line in path.read_text(encoding="utf-8").splitlines():
        spec = line.split("#", 1)[0].strip()
        if not spec:
            continue
        req = Requirement(spec)
        if req.marker and not req.marker.evaluate():
            continue
        try:
            ver = metadata.version(req.name)
        except metadata.PackageNotFoundError:
            missing.append(f"{spec}（未装）")
        else:
            if req.specifier and not req.specifier.contains(ver, prereleases=True):
                missing.append(f"{spec}（当前 {ver}）")
    return not missing, "、".join(missing) if missing else path.name


def repo_state(path):
    if not path.is_dir():
        return None
    try:
        root = run(git_argv(None, "rev-parse", "--show-toplevel"), path)
        if root.returncode or Path(root.stdout.strip()).resolve() != path.resolve():
            return None
        sha = run(git_argv(None, "rev-parse", "--verify", "HEAD"), path)
        # 不刷新索引；预检不改变其他会话的工作状态。
        status = run(git_argv(None, "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"), path)
        shallow = run(git_argv(None, "rev-parse", "--is-shallow-repository"), path)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if any(p.returncode for p in (sha, status, shallow)):
        return None
    return {"commit": sha.stdout.strip(), "dirty": bool(status.stdout.strip()),
            "shallow": shallow.stdout.strip() == "true"}


def workspace(tools):
    # 延迟导入：空 venv 的 --install 必须先启动，不能先 import NumPy。
    from rigcheck_util import ALL_VOLUMES, get_roots
    root = tools.parent
    nested = {name: root / name for name in ALL_VOLUMES}
    sibling = {name: root.parent / name for name in ALL_VOLUMES}
    n = {name for name, path in nested.items() if path.exists()}
    s = {name for name, path in sibling.items() if path.exists()}
    layout = "mixed" if n and s else "A" if s else "B" if n else "missing"
    volumes = sibling if layout == "A" else nested
    return layout, {"main": root, "tools": tools, "data": get_roots(tool_root=tools).reports_root, **volumes}


def blender_status():
    exe, detail = asset_runtime()
    return exe is not None, detail


def install_argv(profile, tools=TOOLS):
    cmd = py_argv("-m", "pip", "--require-virtualenv", "install")
    if profile != "demo":
        cmd += ["-r", str(tools / "requirements-ci.txt")]
    return cmd + ["-e", str(tools)]


def has_payload(path, suffixes):
    """目录空壳和 LFS 指针不算资产：用标头排除指针，不加载模型。"""
    for p in path.rglob("*"):
        if p.suffix.lower() not in suffixes or not p.is_file():
            continue
        try:
            with p.open("rb") as f:
                head = f.read(48)
        except OSError:
            continue
        if head and not head.startswith(b"version https://git-lfs.github.com/spec/v1"):
            return True
    return False


def check(profile, expected=None):
    checks, repos = [], {}
    layout = None

    def add(name, result):
        ok, detail = result
        checks.append({"name": name, "ok": ok, "detail": detail})

    add("pkgcheck", command_result(py_argv("run.py", "pkgcheck", "--no-cache"), TOOLS))
    if profile != "demo":
        ci_requirements = TOOLS / "requirements-ci.txt"
        add("requirements-ci", requirements_status(ci_requirements))
        add("registry", command_result(py_argv("tests/test_subcommands.py"), TOOLS))
    if profile == "assets":
        layout, paths = workspace(TOOLS)
        add("layout", (layout in ("A", "B"), f"{layout}；A/B 不可混放"))
        for name, path in paths.items():
            state = repo_state(path)
            if state is not None:
                repos[name] = state
            add(f"repo:{name}", (state is not None, state["commit"] if state else f"不是独立 Git 仓：{path}"))
        add("source-models", (has_payload(paths[VOLUME_ASSETS], {".obj", ".glb", ".fbx", ".gltf"}),
                              "资源区有实际源模型，非仅索引或 LFS 指针"))
        add("blend-files", (has_payload(paths[VOLUME_DIST], {".blend"}), "成品区有实际 .blend"))
        add("blender-executable", blender_status())
        if expected is not None:
            mismatches = [name for name in paths if name not in repos or name not in expected
                          or repos[name]["dirty"] or repos[name]["commit"] != expected[name]]
            extra = sorted(expected.keys() - paths.keys())
            add("repo-pins", (not (mismatches or extra),
                              "不匹配、缺失或工作树未提交：" + "、".join(mismatches + extra)
                              if mismatches or extra else "六仓 HEAD 和干净工作树均匹配"))
    return {"profile": profile, "ok": all(c["ok"] for c in checks),
            "layout": layout, "repositories": repos, "checks": checks}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("profile", choices=PROFILES)
    p.add_argument("--install", action="store_true", help="先在当前虚拟环境安装 Python 依赖，再跑预检")
    p.add_argument("--json", action="store_true", help="包含每个已就绪仓的完整提交 SHA")
    p.add_argument("--expect", type=Path, help="assets 档：比对之前 --json 的六仓 SHA，拒绝脏树")
    args = p.parse_args(argv)
    expected = None
    if args.expect:
        if args.profile != "assets":
            p.error("--expect 只适用于 assets")
        try:
            old = read_json(args.expect)
            if old["profile"] != "assets":
                raise ValueError("不是 assets 档快照")
            expected = {name: row["commit"] for name, row in old["repositories"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            p.error(f"读取快照失败：{exc}")
    if args.install:
        if sys.prefix == sys.base_prefix:
            p.error("--install 只允许在虚拟环境中运行：先用 python -m venv 创建环境")
        # pip 输出走 stderr，避免污染 --json，失败不应继续报告就绪。
        # stderr=sys.stderr：不捕获 stderr，pip 的告警仍直出到终端（只把 stdout 偏到 stderr）。
        installed = run_capture(install_argv(args.profile), stdout=sys.stderr,
                                stderr=sys.stderr, cwd=TOOLS).returncode
        if installed:
            return installed
    report = check(args.profile, expected)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for row in report["checks"]:
            print(f"{'OK' if row['ok'] else 'BLOCK'} {row['name']}: {row['detail']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
