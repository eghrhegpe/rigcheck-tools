# -*- coding: utf-8 -*-
"""安全清理兼容软链；默认 dry-run。

只有同时满足才删：
  1) 是指向 reports/shots 的软链
  2) 目标存在且在 shots 内
  3) 基线 JSON / 测试源码里没有该旧路径引用
"""
import argparse, json
from pathlib import Path
import audit_shots_layout as A

REPORTS = Path(__file__).resolve().parent / "reports"


def _refs(reports: Path):
    names = set()
    bp = Path(__file__).resolve().parent / "baselines/c2/baseline_edges.json"
    for a, vs in A._load(bp).get("assets", {}).items():
        for v, envs in vs.items():
            for h, e in envs.items():
                sd = e.get("shots_dir") or ""
                if "visual_proof" in sd:
                    names.add(Path(sd).name)
    for p in sorted(Path(__file__).resolve().parent.glob("test_*.py")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        for line in txt.splitlines():
            if "visual_proof" in line:
                for tok in line.replace('"', " ").replace("'", " ").split():
                    if "visual_proof" in tok:
                        names.add(Path(tok).name)
    return names


def candidates(reports: Path):
    out = []
    for sub in ("visual_proof", "vrt"):
        d = reports / sub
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
    reports = Path(a.root) if a.root else REPORTS
    shots = reports / "shots"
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
