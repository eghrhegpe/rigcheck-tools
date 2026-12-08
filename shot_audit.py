# -*- coding: utf-8 -*-
"""shot_audit.py — 出图清单体检 / 两轮出图比对（系统 python 直接跑，不开 Blender；stale=清单与盘不符，不报 same）

    python3 _rigcheck/shot_audit.py <shots目录>
    python3 _rigcheck/shot_audit.py <旧目录> --compare <新目录>
    python3 _rigcheck/shot_audit.py --root _rigcheck/reports/shots   # raw + layout 全树审计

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

import hashlib
import json
import os
import sys
from pathlib import Path


def _guard():
    if __name__ != "__main__":
        return
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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
    res = {"dir": str(outdir), "errors": [], "warns": [], "n_entries": 0}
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


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if not args:
        print("用法：shot_audit.py <目录> [--compare <另一目录>] [--blend <blend>]")
        print("      shot_audit.py --root <reports/shots>   # 全树 raw + layout 一次审计")
        return 2
    # 全树只读审计：raw manifest 与 layout/contact 不一致一次报出来；旧单目录入口保持。
    if args[0] in ("--root", "-r"):
        if len(args) < 2:
            print("--root 需要 reports/shots 路径")
            return 2
        root = Path(args[1])
        shots = root if root.name == "shots" else root / "shots"
        import audit_shots_layout as L
        layout = L.audit(shots.parent, shots)
        assets = {}
        for d in sorted(shots.iterdir()):
            if not d.is_dir() or d.is_symlink():
                continue
            r = audit(d)
            if r["errors"] or r["warns"]:
                assets[d.name] = r
        out = {"root": str(shots), "layout": layout, "assets": assets,
               "errors": len(layout.get("errors") or []) +
                         sum(len(r.get("errors") or []) for r in assets.values()),
               "warnings": len(layout.get("warnings") or []) +
                           sum(len(r.get("warns") or []) for r in assets.values())}
        print(json.dumps(out, ensure_ascii=False, indent=1))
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
