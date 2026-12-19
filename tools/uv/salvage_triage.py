#!/usr/bin/env python3
"""脚本清点：把一堆散落的 .py 分成「已上图 / 一次性 / 待抽」三档，判定必须给证据。

起因：绑定区清空前有 267 个 py，靠人肉判断"哪个还能用"不可能，也不可复跑。
本件只看**可判的事实**，不做语义猜测：

出证字段
  lines / defs        规模与是否成函数（一次性脚本常是几十行直线）
  argc                argparse 有无（有 CLI ≈ 想给别人用）
  asset_hits          正文写死的资产名（茉子/丛雨/…）——写死 = 认定了具体件
  abs_paths           写死的绝对路径（D:/ 、/home/user/…）——换台机器就废
  writer              写盘/存档调用（save_as_mainfile / obj_export / open(…,'w')）——stage 跑器特征
  keys                从 docstring + 头 40 行抓的能力词
  cover               共享区里撞到这些能力词的工具（台账 digest+purpose）

判定（顺序即优先级）
  PROMOTED  同名工具已在共享区，或撞到 ≥2 个共享工具且自身无写死资产/路径
  ONESHOT   写死资产名 ≥1、或写死绝对路径 ≥1、或（writer 且无 argparse 且 defs<3）、
            或短探针（<60 行、defs≤2、无 CLI）——这类在绑定区就是现场敲的
  CANDIDATE 其余（含"撞到 1 个但仍有 CLI/多函数"的）

用法：
  python3 tools/uv/salvage_triage.py <dir> [<dir> ...] --md out.md --json out.json [--top 20]
"""
# path bootstrap: repo root + script dir (layered migration)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
from pathlib import Path
import argparse
import glob
import json
import os
import re
import sys
import os as _os, sys as _sys  # noqa: E402  （Blender -P 下脚本目录不在 sys.path）
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import write_json  # noqa: E402

ASSETS = ("茉子", "丛雨", "小春", "芳乃", "芦花", "莲", "独角兽", "百可花", "静羽", "蕾娜", "所长",
          "matsuri", "congyu", "koharu", "fangnai", "luhua", "unicorn", "hyakka", "shizuhane")
KEYWORDS = (
    "overlap", "island", "seam", "uv", "weight", "bone", "rig", "pose", "bake", "tex", "texture",
    "shell", "voxel", "normal", "distort", "densit", "humanoid", "vrm", "glb", "pmx", "mmd",
    "anim", "ik", "spline", "lathe", "render", "shot", "verdict", "meter", "profile", "crop",
    "split", "weld", "merge", "hole", "flip", "mirror", "chain", "skirt", "hand", "foot",
)
WRITER = re.compile(r"save_as_mainfile|obj_export|export_scene|open\([^)]*['\"]w['\"]|json\.dump\(")
ABSPATH = re.compile(r"[A-Za-z]:[/\\]|/home/user/|/mnt/[a-z]/")


def ledger_purposes(ledger_py):
    """读共享区台账：工具名 → 检索串（digest + purpose）。不 import（台账可能在别的解释器里）。"""
    out = {}
    try:
        src = Path(ledger_py).read_text(encoding="utf-8")
    except OSError:
        return out
    ns = {}
    try:
        exec(compile(src, ledger_py, "exec"), ns)          # noqa: S102 —— 自己的台账文件
    except Exception:                                       # noqa: BLE001
        return out
    tools = ns.get("TOOLS") or {}
    for name, rec in tools.items():
        if not isinstance(rec, dict):
            continue
        blob = " ".join(str(rec.get(k, "")) for k in ("purpose", "what", "doc", "digest", "file"))
        out[name] = blob.lower()
    return out


def scan(path):
    src = Path(path).read_text(encoding="utf-8", errors="ignore")
    head = "\n".join(src.splitlines()[:40])
    defs = len(re.findall(r"^def ", src, re.M))
    keys = sorted({k for k in KEYWORDS if k in head.lower() or k in src.lower()})
    return {
        "path": path,
        "name": os.path.basename(path)[:-3],
        "lines": src.count("\n"),
        "defs": defs,
        "argc": "argparse" in src,
        "bpy": "import bpy" in src,
        "asset_hits": sum(1 for a in ASSETS if a in src),
        "abs_paths": len(ABSPATH.findall(src)),
        "writer": bool(WRITER.search(src)),
        "keys": keys,
        "doc": (src.splitlines()[1].strip() if len(src.splitlines()) > 1 else "")[:70],
    }


def cover_of(rec, ledger):
    """撞到哪些共享工具（按能力词，≥2 个词命中同一工具才算撞上）。"""
    hits = []
    for name, blob in ledger.items():
        n = sum(1 for k in rec["keys"] if k in blob)
        if n >= 2:
            hits.append((n, name))
    hits.sort(reverse=True)
    return hits


def shared_stems(root):
    """共享区 = 根级 + 各族目录的全部脚本 stem。

    2026-12-13：原来只 glob(root/"*.py")。族目录化后 250 个脚本搬进 anim/ body/ …
    再按根级算，归档区里与族内工具同名的件会被判成一次性/CANDIDATE，
    而实际"已上图"。这里走 registry.family_dirs，与 find_script 同一事实源。
    """
    import registry
    from pathlib import Path
    R = Path(root)
    out = {q.stem for q in R.glob("*.py")}
    for d in registry.family_dirs(R):
        out |= {q.stem for q in d.glob("*.py") if q.name != "__init__.py"}
    return out


def classify(rec, ledger, shared_names):
    cov = cover_of(rec, ledger)
    rec["cover"] = [n for _, n in cov[:3]]
    if rec["name"] in shared_names:
        return "PROMOTED", "同名工具已在共享区"
    if len(cov) >= 2 and rec["asset_hits"] == 0 and rec["abs_paths"] == 0:
        return "PROMOTED", "撞到 %d 个共享工具：%s" % (len(cov), ",".join(rec["cover"]))
    why = []
    if rec["asset_hits"]:
        why.append("写死资产名×%d" % rec["asset_hits"])
    if rec["abs_paths"]:
        why.append("写死绝对路径×%d" % rec["abs_paths"])
    if rec["writer"] and not rec["argc"] and rec["defs"] < 3:
        why.append("stage 跑器（写盘、无 CLI、defs<%d）" % 3)
    if rec["lines"] < 60 and rec["defs"] <= 2 and not rec["argc"]:
        why.append("短探针（%d 行 / defs=%d / 无 CLI）" % (rec["lines"], rec["defs"]))
    if why:
        return "ONESHOT", "；".join(why)
    return "CANDIDATE", "无写死资产/路径，撞到 %d 个共享工具（未达 2 个）" % len(cov)


def table(rows):
    head = ("判定", "文件", "行", "defs", "CLI", "写死资产", "硬路径", "写盘", "覆盖/理由")
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in rows:
        out.append("| %s | %s | %d | %d | %s | %d | %d | %s | %s |" % (
            r["verdict"], r["path"], r["lines"], r["defs"], "Y" if r["argc"] else "-",
            r["asset_hits"], r["abs_paths"], "Y" if r["writer"] else "-",
            (r["reason"] + (" ← " + ",".join(r["cover"]) if r["cover"] else ""))[:110]))
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dirs", nargs="+")
    ap.add_argument("--ledger", default=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                                                     "rigcheck_tools.py"))
    ap.add_argument("--md", default=None)
    ap.add_argument("--json", dest="js", default=None)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()
    ledger = ledger_purposes(a.ledger)
    shared_names = shared_stems(os.path.dirname(os.path.abspath(a.ledger)))
    rows = []
    for d in a.dirs:
        # 必须用 os.walk：glob 的 "**" 不会钻进以 "." 开头的目录，而归档区恰恰在 _archive/…/.work/ 下
        for root, _dn, fns in os.walk(d):
            for fn in fns:
                if not fn.endswith(".py"):
                    continue
                f = os.path.join(root, fn)
                rec = scan(f)
                v, why = classify(rec, ledger, shared_names)
                rec.update(verdict=v, reason=why)
                rows.append(rec)
    cnt = {}
    for r in rows:
        cnt[r["verdict"]] = cnt.get(r["verdict"], 0) + 1
    print("TRIAGE 共 %d 个脚本：%s（台账工具 %d 个）" % (
        len(rows), " ".join("%s=%d" % kv for kv in sorted(cnt.items())), len(ledger)))
    order = {"CANDIDATE": 0, "ONESHOT": 1, "PROMOTED": 2}
    rows.sort(key=lambda r: (order[r["verdict"]], -r["defs"], -r["lines"]))
    cand = [r for r in rows if r["verdict"] == "CANDIDATE"]
    print("TRIAGE 待抽前 %d 个：" % min(a.top, len(cand)))
    for r in cand[:a.top]:
        print("TRIAGE   %-52s 行=%4d defs=%2d CLI=%s keys=%s" % (
            r["path"][-52:], r["lines"], r["defs"], "Y" if r["argc"] else "-", ",".join(r["keys"][:5])))
    md = "## 脚本清点（%s）\n\n共 %d 个脚本：%s\n\n%s\n" % (
        ", ".join(a.dirs), len(rows), "、".join("%s %d" % kv for kv in sorted(cnt.items())), table(rows))
    if a.md:
        with open(a.md, "w", encoding="utf-8") as _wf_out:
            _wf_out.write(md)
        print("TRIAGE MD", a.md)
    if a.js:
        write_json(a.js, {'counts': cnt, 'rows': rows}, indent=1)
        print("TRIAGE JSON", a.js)
    return 0


if __name__ == "__main__":
    sys.exit(main())
