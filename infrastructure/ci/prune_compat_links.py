# -*- coding: utf-8 -*-
"""安全清理兼容软链；默认 dry-run。

只有同时满足才删：
  1) 是指向 reports/shots 的软链
  2) 目标存在且在 shots 内
  3) 基线 JSON / 测试源码里没有该旧路径引用
"""
import argparse, json, re
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from pathlib import Path
import riglib   # read_json_or：根级公共层（基础设施不 import shot 领域包）
import paths
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

REPORTS = paths.REPORTS


def _load(p):
    """读基线（坏/缺 → {}）；与 shot.shot_audit._load 同一实现（riglib.read_json_or）。"""
    return riglib.read_json_or(p, {})


def _refs(reports: Path):
    names = set()
    bp = paths.baseline_compat_path()
    for a, vs in _load(bp).get("assets", {}).items():
        for v, envs in vs.items():
            for h, e in envs.items():
                sd = e.get("shots_dir") or ""
                if "visual_proof" in sd:
                    names.add(Path(sd).name)
    for p in sorted((TOOL_REPO_ROOT / "tests").glob("test_*.py")):
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "visual_proof" not in line:
                continue
            # 引号里的路径片段 + 裸标识符；宁可多跳过，不误删
            for m in re.findall(r'["\']([^"\']+)["\']', line):
                for part in Path(m).parts:
                    if part and part not in (".", ".."):
                        names.add(part)
            for tok in re.findall(r'[A-Za-z0-9_\-\u4e00-\u9fff]+', line):
                names.add(tok)
    return names


def candidates(reports: Path):
    out = []
    for d in (paths.compat_visual_proof_root(reports), paths.compat_vrt_root(reports)):
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.is_symlink():
                out.append(p)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    reports = Path(a.root).resolve() if a.root else REPORTS
    shots = (reports / "shots").resolve()
    refs = _refs(reports)
    removed = planned = skipped = 0
    for p in candidates(reports):
        target = p.resolve()
        if not target.exists() or shots not in target.parents:
            print(f"SKIP 目标异常 {p} -> {target}")
            skipped += 1
            continue
        if p.name in refs:
            print(f"SKIP 仍有引用 {p.name}")
            skipped += 1
            continue
        print(f"{'UNLINK' if a.apply else 'DRY   '} {p} -> {target}")
        if a.apply:
            p.unlink()
            removed += 1
        else:
            planned += 1
    print(f"{'removed' if a.apply else 'dry-run'}: {removed if a.apply else planned} / skipped {skipped}")
    return 0


if __name__ == "__main__":
    main()
