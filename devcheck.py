"""本地和 CI 共用的只读开发环境预检。只报告，不安装、不拉仓、不修资产。"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from importlib import metadata
from pathlib import Path

from blender_path import try_find
from rigcheck_util import ALL_VOLUMES

TOOLS = Path(__file__).resolve().parent
PROFILES = ("demo", "tools", "assets")
# 成品工程写入格式为 5.2；README 的验收基线是 5.2.5。
MIN_BLEND = (5, 2, 0)


def run(argv, cwd=None, timeout=15):
    return subprocess.run(argv, cwd=cwd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=timeout)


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
        root = run(["git", "rev-parse", "--show-toplevel"], path)
        if root.returncode or Path(root.stdout.strip()).resolve() != path.resolve():
            return None
        sha = run(["git", "rev-parse", "--verify", "HEAD"], path)
        # 不刷新索引；预检不改变其他会话的工作状态。
        status = run(["git", "--no-optional-locks", "status", "--porcelain", "--untracked-files=normal"], path)
        shallow = run(["git", "rev-parse", "--is-shallow-repository"], path)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if any(p.returncode for p in (sha, status, shallow)):
        return None
    return {"commit": sha.stdout.strip(), "dirty": bool(status.stdout.strip()),
            "shallow": shallow.stdout.strip() == "true"}


def workspace(tools):
    root = tools.parent
    nested = {name: root / name for name in ALL_VOLUMES}
    sibling = {name: root.parent / name for name in ALL_VOLUMES}
    n = {name for name, path in nested.items() if path.exists()}
    s = {name for name, path in sibling.items() if path.exists()}
    layout = "mixed" if n and s else "A" if s else "B" if n else "missing"
    volumes = sibling if layout == "A" else nested
    return layout, {"main": root, "tools": tools, "data": tools / "reports", **volumes}


def blender_status():
    exe = try_find()
    if not exe:
        return False, "未找到 Blender 可执行文件；可设置 RIGCHECK_BLENDER"
    try:
        p = run([exe, "--version"])
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Blender 版本查询失败：{exc}"
    m = re.search(r"(?m)^Blender (\d+)\.(\d+)\.(\d+)\b", p.stdout)
    if p.returncode != 0 or not m:
        return False, f"无法识别版本：{exe}"
    version = tuple(map(int, m.groups()))
    label = f"Blender {m[1]}.{m[2]}.{m[3]} ({exe})"
    if version < MIN_BLEND:
        return False, f"{label}；需要 5.2+ 可执行文件（RIGCHECK_BLENDER），bpy 不替代 CLI"
    return True, label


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

    add("pkgcheck", command_result([sys.executable, "run.py", "pkgcheck", "--no-cache"], TOOLS))
    if profile != "demo":
        ci_requirements = TOOLS / "requirements-ci.txt"
        add("requirements-ci", requirements_status(ci_requirements))
        add("registry", command_result([sys.executable, "tests/test_subcommands.py"], TOOLS))
    if profile == "assets":
        layout, paths = workspace(TOOLS)
        add("layout", (layout in ("A", "B"), f"{layout}；A/B 不可混放"))
        for name, path in paths.items():
            state = repo_state(path)
            if state is not None:
                repos[name] = state
            add(f"repo:{name}", (state is not None, state["commit"] if state else f"不是独立 Git 仓：{path}"))
        add("source-models", (has_payload(paths["rigcheck-assets"], {".obj", ".glb", ".fbx", ".gltf"}),
                              "资源区有实际源模型，非仅索引或 LFS 指针"))
        add("blend-files", (has_payload(paths["rigcheck-dist"], {".blend"}), "成品区有实际 .blend"))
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
    p.add_argument("--json", action="store_true", help="包含每个已就绪仓的完整提交 SHA")
    p.add_argument("--expect", type=Path, help="assets 档：比对之前 --json 的六仓 SHA，拒绝脏树")
    args = p.parse_args(argv)
    expected = None
    if args.expect:
        if args.profile != "assets":
            p.error("--expect 只适用于 assets")
        try:
            old = json.loads(args.expect.read_text(encoding="utf-8"))
            if old["profile"] != "assets":
                raise ValueError("不是 assets 档快照")
            expected = {name: row["commit"] for name, row in old["repositories"].items()}
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            p.error(f"读取快照失败：{exc}")
    report = check(args.profile, expected)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        for row in report["checks"]:
            print(f"{'OK' if row['ok'] else 'BLOCK'} {row['name']}: {row['detail']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
