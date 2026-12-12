# -*- coding: utf-8 -*-
"""shot_audit.py — 出图清单体检 / 两轮出图比对（系统 python 直接跑，不开 Blender；stale=清单与盘不符，不报 same）

    python3 _rigcheck/shot_audit.py --root _rigcheck/reports/shots [--json out.json]
    python3 _rigcheck/shot_audit.py <shots目录>
    python3 _rigcheck/shot_audit.py <旧目录> --compare <新目录>

为什么要这套：2026-12-07 之前的出图是**裸 PNG**——没有机位、没有 blend 指纹、没有工具版本。
于是"这张图袖口飞了"说不清是权重变了、机位变了，还是拿错 blend 渲的；两轮图也没法机器比。
现在每个出图脚本都写 `<出图目录>/manifest.json`（shotlib.stamp），本工具负责：

  1. 覆盖：目录里每张 png 都要有清单条目（漏 = 这张图来历不明）
  2. 指纹：条目里的 sha 必须与磁盘文件一致（改了图没改清单 = 有人手改过）
  3. 血缘：条目要带 blend 路径 + blend sha（否则不知道渲的是哪一版）
  4. 机位：要带 ortho_scale / loc / rot（否则没法判断"图变了是不是机位变了"）
  5. 比对：`--compare` 给出 added / removed / stale / changed，并按"机位/姿势/blend 是否同"分类——
     blend + 机位 + 姿势都同、只有图变 ⇒ **几何或权重真的变了**（这才值得报警）；
     `stale` = 盘上字节与清单 sha 不符（图被改过/清单过期），**不进 same**：
     像素指纹是清单里存的，没人从盘上重算，旧实现会把「改了图没重跑 stamp」报成 same。

退出码：0 合规；1 有硬错（漏条目/指纹不符/缺血缘/比对检出 stale 或 changed_geometry）。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os as _os, sys as _sys

import riglib

import hashlib
import json
import os
import sys
from collections import Counter
from pathlib import Path

import paths


def _guard():
    if __name__ != "__main__":
        return
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()


_guard()


def sha_of(path, short=16):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()[:short]


def load_manifest(outdir: Path):
    fp = outdir / "manifest.json"
    if not fp.exists():
        return None, "没有 manifest.json（这目录是裸 PNG，来历不明）"
    try:
        doc = json.loads(fp.read_text(encoding="utf-8"))
    except Exception as e:
        return None, "manifest 解析失败：%s" % e
    return doc, ""


def audit(outdir: Path, check_blend=None):
    doc, err = load_manifest(outdir)
    res = {"dir": str(outdir), "errors": [], "warns": [], "notes": [], "n_entries": 0}
    if err:
        res["errors"].append(err)
        return res
    entries = {e.get("file"): e for e in doc.get("entries", []) if e.get("file")}
    res["n_entries"] = len(entries)
    pngs = {p.name for p in outdir.glob("*.png")}
    missing = sorted(pngs - set(entries))
    stale = sorted(set(entries) - pngs)
    if missing:
        res["errors"].append("png 无清单条目 %d 张：%s" % (len(missing), ", ".join(missing[:6])))
    if stale:
        res["warns"].append("清单有、磁盘没有 %d 张：%s" % (len(stale), ", ".join(stale[:6])))
    for name, e in entries.items():
        fp = outdir / name
        if not fp.exists():
            continue
        if e.get("sha") and sha_of(fp) != e["sha"]:
            res["errors"].append("%s 指纹不符（图被改过但清单没更新）" % name)
        b = e.get("blend") or {}
        src = e.get("source") or {}
        der = (e.get("extra") or {}).get("derived_from")
        if not b.get("path"):
            if src.get("path"):
                if src.get("sha") and os.path.exists(src["path"]) and sha_of(src["path"], 12) != src["sha"]:
                    res["warns"].append("%s 的模型源已改（清单 sha 对不上）" % name)
                if str(src["path"]).lower().endswith(".glb"):
                    res["notes"].append("%s 由 .glb 直接渲染，无 blend 血缘（设计如此）" % name)
                else:
                    res["warns"].append("%s 无 blend 血缘（源=模型 %s）" % (name, os.path.basename(src["path"])))
            elif der:
                pass                      # 拼图/派生图：由 derived_from 自证，不要求 blend
            else:
                res["errors"].append("%s 缺 blend 血缘" % name)
        elif check_blend and os.path.abspath(check_blend) != b["path"]:
            res["warns"].append("%s 渲的不是指定的 blend（清单=%s）" % (name, b["path"]))
        elif b.get("path") and not b.get("sha"):
            res["warns"].append("%s 的 blend 没落 sha（blend 可能已被改）" % name)
        if not (e.get("cam") or {}).get("ortho_scale") and not der:
            res["warns"].append("%s 缺机位参数（无法判断图变是不是机位变）" % name)
    return res


def compare(old: Path, new: Path):
    o, e1 = load_manifest(old)
    n, e2 = load_manifest(new)
    out = {"errors": [x for x in (e1, e2) if x], "added": [], "removed": [],
           "stale": [], "changed_geometry": [], "changed_camera": [], "changed_input": [],
           "same": []}
    if e1 or e2:
        return out
    oe = {e["file"]: e for e in o.get("entries", [])}
    ne = {e["file"]: e for e in n.get("entries", [])}
    out["added"] = sorted(set(ne) - set(oe))
    out["removed"] = sorted(set(oe) - set(ne))
    for f in sorted(set(oe) & set(ne)):
        a, b = oe[f], ne[f]
        # 0）先验「清单还算不算数」：盘上字节与清单 sha 不符 = 图被改过/清单过期。
        #    2026-12-07 实测：把图改了但没重跑 stamp，两边清单里的 pix 还是同一个旧值，
        #    旧实现于是报 same——像素指纹是**清单里存的**，没人从盘上重算。
        stale = False
        for p, e in ((old / f, a), (new / f, b)):
            if p.exists() and e.get("sha") and sha_of(p) != e["sha"]:
                stale = True
                break
        if stale:
            out["stale"].append(f)
            continue
        # 优先比像素指纹：PNG 元数据每次可能不同，画面相同就不是变化
        if a.get("pix") and b.get("pix"):
            same = a["pix"] == b["pix"]
        else:
            same = a.get("sha") == b.get("sha")
        if same:
            out["same"].append(f)
            continue
        same_cam = (a.get("cam") == b.get("cam") and a.get("view") == b.get("view")
                    and a.get("pose") == b.get("pose") and a.get("res") == b.get("res"))
        same_blend = (a.get("blend") or {}).get("sha") == (b.get("blend") or {}).get("sha")
        if same_cam and same_blend:
            out["changed_geometry"].append(f)     # 机位和 blend 都没变，画面变了 ⇒ 几何/权重变了
        elif same_cam and not same_blend:
            out["changed_input"].append(f)        # 换了一份 blend（重绑/重切后的对比属这一类）
        else:
            out["changed_camera"].append(f)
    return out


def _load(p):
    return riglib.read_json_or(p, {})


def audit_root(reports: Path, root: Path | None = None):
    """全树结构体检：manifest 路径、contact/evidence 一致性、软链、旧引用。

    这是 layout 体检的唯一实现。路径统一经 paths 解析，避免审计器自己
    再造一套 reports/shots、visual_proof、vrt 的拼接规则。
    """
    reports = Path(reports).resolve()
    root = Path(root or (reports / "shots")).resolve()
    errors, warnings = [], []
    dirs = [d for d in sorted(root.iterdir()) if d.is_dir() and not d.is_symlink()]
    status = Counter()
    ev_status = Counter()
    qa = Counter()
    scope_drift = []
    missing_manifest = []
    for d in dirs:
        sm = _load(d / "shot_manifest.json")
        status[sm.get("status", "missing")] += 1
        # evidence_status 是 status 的规范名；旧清单只有 status，回退读它。
        ev = sm.get("evidence_status") or sm.get("status") or "missing"
        ev_status[ev] += 1
        if sm.get("status_scope") and sm.get("status_scope") != "evidence":
            scope_drift.append(f"{d.name}: status_scope={sm.get('status_scope')!r}")
        if sm.get("evidence_status") and sm.get("status") and sm["evidence_status"] != sm["status"]:
            scope_drift.append(f"{d.name}: status={sm['status']!r} ≠ evidence_status={sm['evidence_status']!r}")
        qa[sm.get("qa_verdict") or "missing"] += 1
        if not (d / "shot_manifest.json").exists():
            missing_manifest.append(d.name)
        for v, p in (sm.get("views") or {}).items():
            if not Path(p).exists():
                errors.append(f"{d.name}: manifest view {v} 文件不存在 {p}")
        # contact 是展示层，但它的几何必须与 canonical view_evidence 同源；漂移要报出来。
        ci = _load(d / "contact_index.json")
        ci_info = ci.get("info") if isinstance(ci.get("info"), dict) else {}
        ci_views = (ci_info.get("views") or {})
        if ci_info.get("selfcheck") and ci_info.get("views"):
            # contact_index/v2：有 selfcheck 引用时不得再写 views 副本。
            errors.append(f"{d.name}: contact_index 同时写 selfcheck 与 views（v2 禁止）")
        if not ci_views and ci_info.get("selfcheck"):
            # contact 不复制几何时，引用 selfcheck.views；审计仍按同一字段比对。
            ci_views = (_load(ci_info["selfcheck"]).get("views") or {})
        ve = sm.get("view_evidence") if isinstance(sm.get("view_evidence"), dict) else {}
        for v, info in ci_views.items():
            ev = ve.get(v) if isinstance(ve.get(v), dict) else {}
            for k in ("bbox", "fg_frac", "ncomp"):
                if k in info and ev.get(k) is not None and info.get(k) != ev.get(k):
                    errors.append(f"{d.name}: contact {v}.{k}={info.get(k)!r} ≠ view_evidence {ev.get(k)!r}")
    # 兼容软链
    links = []
    vp = paths.compat_visual_proof_root(reports)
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
    vrt = paths.compat_vrt_root(reports)
    vrt_dirs = [d.name for d in vrt.iterdir() if d.is_dir() and not d.is_symlink()] if vrt.is_dir() else []
    vrt_links = [d.name for d in vrt.iterdir() if d.is_symlink()] if vrt.is_dir() else []
    # 旧路径引用
    baseline_old = []
    bp = paths.baseline_compat_path()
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
    if scope_drift:
        warnings.append(f"{len(scope_drift)} 个 manifest 的 status 口径不自洽")
    return {
        "root": str(root), "dirs": len(dirs),
        # status 是原始字段（兼容读），evidence_status 是规范口径，两者应恒等。
        "status": dict(status), "evidence_status": dict(ev_status),
        "status_scope_drift": scope_drift,
        "qa_verdict": dict(qa),
        "missing_manifest": missing_manifest, "links": len(links),
        "bad_links": bad_links, "outside": outside,
        "vrt_fixtures": vrt_dirs, "vrt_links": vrt_links, "baseline_old_refs": baseline_old,
        "code_old_refs": code_refs, "errors": errors, "warnings": warnings,
    }


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法：shot_audit.py <目录> [--compare <另一目录>] [--blend <blend>]")
        print("      shot_audit.py --root <reports/shots>   # 全树 raw + layout 一次审计")
        return 2
    # 全树只读审计：raw manifest 与 layout/contact 不一致一次报出来；旧单目录入口保持。
    if args[0] in ("--root", "-r"):
        if len(args) < 2 or args[1].startswith("-"):
            print("--root 需要 reports/shots 路径")
            return 2
        root = Path(args[1])
        json_out = ""
        if "--json" in args:
            i = args.index("--json")
            if i + 1 < len(args):
                json_out = args[i + 1]
        shots = root if root.name == "shots" else root / "shots"
        layout = audit_root(shots.parent, shots)
        assets = {}
        for d in sorted(shots.iterdir()):
            if not d.is_dir() or d.is_symlink():
                continue
            r = audit(d)
            if r["errors"] or r["warns"] or r.get("notes"):
                assets[d.name] = r
        out = {"root": str(shots.resolve()), "layout": layout, "assets": assets,
               "errors": len(layout.get("errors") or []) +
                         sum(len(r.get("errors") or []) for r in assets.values()),
               "warnings": len(layout.get("warnings") or []) +
                           sum(len(r.get("warns") or []) for r in assets.values())}
        text = json.dumps(out, ensure_ascii=False, indent=1)
        print(text)
        if json_out:
            Path(json_out).write_text(text, encoding="utf-8")
        return 1 if out["errors"] else 0
    target = Path(args[0])
    cmp_dir = None
    blend = None
    i = 1
    while i < len(args):
        if args[i] == "--compare" and i + 1 < len(args):
            cmp_dir = Path(args[i + 1]); i += 2
        elif args[i] == "--blend" and i + 1 < len(args):
            blend = args[i + 1]; i += 2
        else:
            i += 1
    if cmp_dir:
        r = compare(target, cmp_dir)
        for e in r["errors"]:
            print("× %s" % e)
        print("比对 %s → %s" % (target, cmp_dir))
        print("  added %d / removed %d / same %d" % (len(r["added"]), len(r["removed"]), len(r["same"])))
        if r["stale"]:
            print("  × 清单与盘不符（图被改过或清单过期）%d 张：%s"
                  % (len(r["stale"]), ", ".join(r["stale"][:6])))
        if r["changed_geometry"]:
            print("  × 几何/权重变了（机位与 blend 都没变）%d 张：%s"
                  % (len(r["changed_geometry"]), ", ".join(r["changed_geometry"][:6])))
        if r["changed_input"]:
            print("  · 换了 blend（机位没变）%d 张：%s"
                  % (len(r["changed_input"]), ", ".join(r["changed_input"][:6])))
        if r["changed_camera"]:
            print("  · 机位/姿势/blend 变了 %d 张（不是几何变化）：%s"
                  % (len(r["changed_camera"]), ", ".join(r["changed_camera"][:6])))
        bad = len(r["errors"]) + len(r["stale"]) + len(r["changed_geometry"])
        return 1 if bad else 0
    r = audit(target, blend)
    for e in r["errors"]:
        print("× E %s" % e)
    for w in r["warns"]:
        print("· W %s" % w)
    print("SHOT_AUDIT %s：条目 %d / 硬错 %d / 告警 %d"
          % (target, r["n_entries"], len(r["errors"]), len(r["warns"])))
    return 1 if r["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
