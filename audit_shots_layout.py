# -*- coding: utf-8 -*-
"""输出层体检：检查 reports/shots 完整性、兼容软链与旧路径引用。

只读，不移动/删除。退出码：0=可接受（有警告），1=有结构错误。
"""
from __future__ import annotations
import argparse, json, os, re
from collections import Counter
from pathlib import Path

import paths
import view_contract as VC

REPORTS = paths.REPORTS


def _load(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except Exception:
        return {}


def audit(reports: Path, root: Path | None = None):
    root = Path(root or (Path(reports) / "shots"))
    errors, warnings = [], []
    dirs = [d for d in sorted(root.iterdir()) if d.is_dir() and not d.is_symlink()]
    status = Counter()
    missing_manifest = []
    for d in dirs:
        sm = _load(d / "shot_manifest.json")
        status[sm.get("status", "missing")] += 1
        if not (d / "shot_manifest.json").exists():
            missing_manifest.append(d.name)
        for v, p in (sm.get("views") or {}).items():
            if not Path(p).exists():
                errors.append(f"{d.name}: manifest view {v} 文件不存在 {p}")
        # contact 是展示层，但它的几何必须与 canonical view_evidence 同源；漂移要报出来。
        ci = _load(d / "contact_index.json")
        ci_views = ((ci.get("info") or {}).get("views") or {})
        ve = sm.get("view_evidence") if isinstance(sm.get("view_evidence"), dict) else {}
        for v, info in ci_views.items():
            ev = ve.get(v) if isinstance(ve.get(v), dict) else {}
            for k in ("bbox", "fg_frac", "ncomp"):
                if k in info and ev.get(k) is not None and info.get(k) != ev.get(k):
                    errors.append(f"{d.name}: contact {v}.{k}={info.get(k)!r} ≠ view_evidence {ev.get(k)!r}")
    # 兼容软链
    links = []
    vp = Path(reports) / "visual_proof"
    if vp.is_dir():
        links = [p for p in sorted(vp.iterdir()) if p.is_symlink()]
    bad_links, outside = [], []
    for p in links:
        target = p.resolve()
        if not target.exists():
            bad_links.append(str(p))
        elif root not in target.parents and target != root:
            outside.append(str(p))
    # 顶层 VRT fixture
    vrt = Path(reports) / "vrt"
    vrt_dirs = [d.name for d in vrt.iterdir() if d.is_dir() and not d.is_symlink()] if vrt.is_dir() else []
    vrt_links = [d.name for d in vrt.iterdir() if d.is_symlink()] if vrt.is_dir() else []
    # 旧路径引用
    baseline_old = []
    bp = Path(__file__).resolve().parent / "baselines/c2/baseline_edges.json"
    for a, vs in (_load(bp).get("assets") or {}).items():
        for v, envs in vs.items():
            for h, e in envs.items():
                if "visual_proof" in (e.get("shots_dir") or ""):
                    baseline_old.append(f"{a}/{v}/{h}")
    code_refs = []
    for p in sorted(Path(__file__).resolve().parent.glob("test_*.py")):
        txt = p.read_text(encoding="utf-8", errors="ignore")
        if "reports/visual_proof/" in txt or "'visual_proof'" in txt or '"visual_proof"' in txt:
            code_refs.append(p.name)
    if bad_links:
        errors.append(f"{len(bad_links)} 个软链目标不存在")
    if outside:
        errors.append(f"{len(outside)} 个软链指向 shots 之外")
    if missing_manifest:
        warnings.append(f"{len(missing_manifest)} 个目录缺 shot_manifest")
    if vrt_dirs:
        warnings.append(f"顶层 reports/vrt 仍有 {len(vrt_dirs)} 个 fixture 目录")
    if vrt_links:
        warnings.append(f"顶层 reports/vrt 有 {len(vrt_links)} 个兼容软链")
    if baseline_old:
        warnings.append(f"{len(baseline_old)} 条基线 shots_dir 仍指 visual_proof，不能删链")
    if code_refs:
        warnings.append(f"{len(code_refs)} 个测试仍引用 visual_proof 路径，不能删链")
    return {
        "root": str(root), "dirs": len(dirs), "status": dict(status),
        "missing_manifest": missing_manifest, "links": len(links),
        "bad_links": bad_links, "outside": outside,
        "vrt_fixtures": vrt_dirs, "vrt_links": vrt_links, "baseline_old_refs": baseline_old,
        "code_old_refs": code_refs, "errors": errors, "warnings": warnings,
    }


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default="")
    ap.add_argument("--json", default="")
    a = ap.parse_args(argv)
    rep = audit(Path(a.root) if a.root else REPORTS)
    text = json.dumps(rep, ensure_ascii=False, indent=1)
    print(text)
    if a.json:
        Path(a.json).write_text(text, encoding="utf-8")
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
