# -*- coding: utf-8 -*-
"""guard.py — 仓库级守卫的编排流（纯 stdlib）

为什么有它：仓库级守卫已经有六七个（文档 lint、入口收敛、工具规约、口径复述……），
每个都靠人记得单独跑。接进 `status` 又不对——`status` 是按**资产**一行的，而文档/入口
这些是**全仓**属性，硬塞进去会变成「每行都一样的列」，第二次就得为它写特判。

所以单开一层：注册表 → 逐个跑 → 一张总表 → 一个聚合退出码。加新守卫只加一条 dict，
不改调度。

    python3 _rigcheck/run.py guard            # 全跑
    python3 _rigcheck/run.py guard --fast     # 跳过 slow（toollint/docslint）
    python3 _rigcheck/run.py guard --only spec,docs
"""
import json
import subprocess
import sys
import time
from pathlib import Path

from rigcheck_util import ensure_utf8_stdio

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORTS = HERE / "reports" / "checks"

# level: block = 失败即 GUARD_BLOCKED（退出码 1）；warn = 只报
# slow:  --fast 时跳过
CHECKS = [
    {"key": "entry", "argv": ["entrycheck"], "level": "block", "slow": False,
     "what": "AGENTS ≤70 行 / skill 单一事实源"},
    {"key": "spec", "argv": ["spec", "--check"], "level": "warn", "slow": False,
     "what": "非权威文档复述阈值"},
    {"key": "retire", "argv": ["archive", "--list"], "level": "info", "slow": False,
     "what": "归档候选（只报不红，拍板后 run.py archive <stem>）"},
    {"key": "docs", "argv": ["docslint"], "level": "block", "slow": True,
     "what": "文档编号/字段/索引收录"},
    {"key": "tools", "argv": ["toollint"], "level": "block", "slow": True,
     "what": "硬编码资产名/工具规约"},
]


def _last_line(text: str) -> str:
    lines = [l.strip() for l in text.splitlines()
             if l.strip() and "Warning" not in l]
    return lines[-1] if lines else ""


def run(only=None, fast=False, timeout=600):
    rows = []
    for c in CHECKS:
        if only and c["key"] not in only:
            continue
        if fast and c["slow"]:
            rows.append({"key": c["key"], "level": c["level"], "what": c["what"],
                         "rc": None, "ok": None, "secs": 0.0, "summary": "跳过（--fast）"})
            continue
        t = time.time()
        try:
            p = subprocess.run([sys.executable, "_rigcheck/run.py"] + c["argv"],
                               cwd=ROOT, capture_output=True, text=True, timeout=timeout)
            rc, out = p.returncode, (p.stdout.strip() or p.stderr)
        except subprocess.TimeoutExpired:
            rc, out = 124, "超时"
        rows.append({"key": c["key"], "level": c["level"], "what": c["what"],
                     "rc": rc, "ok": rc == 0, "secs": round(time.time() - t, 1),
                     "summary": _last_line(out)[:64]})
    blocked = [r for r in rows if r["level"] == "block" and r["ok"] is False]
    warned = [r for r in rows if r["level"] == "warn" and r["ok"] is False]
    verdict = "GUARD_BLOCKED" if blocked else ("GUARD_WARN" if warned else "GUARD_OK")
    doc = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "verdict": verdict,
           "blocked": len(blocked), "warned": len(warned), "rows": rows}
    REPORTS.mkdir(parents=True, exist_ok=True)
    (REPORTS / "guard.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    return doc


def render(doc):
    out = ["仓库守卫 guard（block 失败即停用整条交付）"]
    for r in doc["rows"]:
        mark = "跳过" if r["ok"] is None else ("PASS" if r["ok"] else "FAIL")
        out.append(f"  {r['key']:6s} {r['level']:5s} {mark:4s} {r['secs']:5.1f}s  {r['summary']}")
    out.append(f"  判词: {doc['verdict']}（block {doc['blocked']} / warn {doc['warned']}）")
    return "\n".join(out)


def status_line():
    """给 status 页脚用：读缓存，不现跑。"""
    p = REPORTS / "guard.json"
    if not p.exists():
        return "守卫：未跑（python3 _rigcheck/run.py guard）"
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return "守卫：缓存损坏（重跑 run.py guard）"
    ts = d.get("ts", "")[5:16].replace("T", " ")
    return f"守卫：{d.get('verdict')}（{len(d.get('rows', []))} 项，{ts} 缓存）"


def main(argv=None):
    ensure_utf8_stdio()
    argv = argv if argv is not None else sys.argv[1:]
    only = None
    for i, a in enumerate(argv):
        if a == "--only" and i + 1 < len(argv):
            only = {x.strip() for x in argv[i + 1].split(",")}
    doc = run(only=only, fast="--fast" in argv)
    print(render(doc))
    return 0 if doc["verdict"] != "GUARD_BLOCKED" else 1


if __name__ == "__main__":
    sys.exit(main())
