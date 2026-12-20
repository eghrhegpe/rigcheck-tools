# -*- coding: utf-8 -*-
"""dep_contract —— 读数契约闸：`dep_*.json` 必须带同指纹的旁挂 meta。

判据（2026-12-14，Expand 期）：
    PASS    主文件 + meta，data_sha256 对得上，五个口径字段合法
    LEGACY  无 meta，但命中历史白名单（路径 + 原 sha256 都不变）
    FAIL    其余一切：缺 meta、孤立 meta、脱钩、未知版本、坏指纹、非法 stat/unit/sample

为什么要有这道闸：
    899 之前这些读数是 `[{f, depth, n}]` 纯数组，跨版本对比时无法证明
    「两次读数是在同一 rest / 同一批边 / 同一单位 / 同一统计口径下量的」，
    于是只能靠人肉在文档里写 INCOMPARABLE。协议进闸之后，脱钩与伪造会自己红。

用法：
    python3 tools/gate/dep_contract.py --check                 # 默认根 = 工具仓
    python3 tools/gate/dep_contract.py --check --root /path    # 判别的树
    python3 tools/gate/dep_contract.py --json                  # 机读
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, run_capture, git_argv  # noqa: E402

import argparse
import json
import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT
sys.path.insert(0, str(HERE))

from diagnostics.probes import dep_meta as D  # noqa: E402

WHITELIST = HERE / "baselines" / "readout_legacy.json"
SKIP_DIRS = {".git", ".gate_cache", "_archive", "__pycache__", "vendor"}


def load_whitelist(path) -> dict:
    p = Path(path)
    if not p.is_file():
        return {}
    raw = read_json(p)
    out = {}
    for row in raw.get("legacy", []):
        out[row["path"]] = row["sha256"]
    return out


def _git_ls(root: Path):
    """git 视角的 dep_* 文件（已跟踪 + 未忽略的未跟踪）；不是 git 树返回 None。"""
    out = []
    for argv in (["ls-files", "-z", "--", "dep_*.json", "dep_*.meta.json"],
                 ["ls-files", "-z", "--others", "--exclude-standard", "--",
                  "dep_*.json", "dep_*.meta.json"]):
        try:
            r = run_capture(git_argv(str(root), argv), timeout=30)
        except (OSError, subprocess.SubprocessError):
            return None
        if r.returncode != 0:
            return None
        out += [x for x in r.stdout.split("\0") if x]
    return out


def _all_dep_files(root: Path) -> list:
    """git 树走 `git ls-files`（~0.1s）；非 git 树退回 rglob。

    2026-12-17：两次 rglob 在 6000+ 文件的工具仓实测 48s（每个目录项都要 stat），
    pre-push 因此放不回去。判据不变：仍按 SKIP_DIRS 过滤，仍只看盘上真有的件。
    """
    names = _git_ls(root)
    if names is not None:
        return [root / x for x in names]
    return list(root.rglob("dep_*.json")) + list(root.rglob("dep_*" + D.META_SUFFIX))


def find_readouts(root: Path) -> list:
    root = Path(root)
    out = []
    for p in _all_dep_files(root):
        if p.name.endswith(D.META_SUFFIX):
            continue
        if SKIP_DIRS & set(p.parts):
            continue
        if not p.is_file():
            continue
        out.append(p)
    return sorted(out)


def run(root, whitelist) -> dict:
    root = Path(root)
    rows = []
    for p in find_readouts(root):
        r = D.inspect_pair(p, whitelist)
        r["rel"] = str(p.relative_to(root))
        rows.append(r)
    # 孤立 meta：主文件不在、meta 还在 —— 不能因为「没有主文件」就从扫描里消失
    metas = [p for p in _all_dep_files(root) if p.name.endswith(D.META_SUFFIX)]
    for m in sorted(metas):
        if SKIP_DIRS & set(m.parts):
            continue
        main = m.with_name(m.name[: -len(D.META_SUFFIX)] + ".json")
        if not main.is_file():
            rows.append({"status": D.FAIL, "path": main.name,
                         "rel": str(m.relative_to(root)),
                         "reasons": ["孤立 meta：主文件不存在"]})
    n_fail = sum(1 for r in rows if r["status"] == D.FAIL)
    return {"ok": n_fail == 0, "fail": n_fail,
            "legacy": sum(1 for r in rows if r["status"] == D.LEGACY),
            "pass": sum(1 for r in rows if r["status"] == D.PASS),
            "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="读数契约闸（dep_*.json + 旁挂 meta）")
    ap.add_argument("--check", action="store_true", help="只判不改（默认行为）")
    ap.add_argument("--root", default=str(HERE), help="要判的树，默认工具仓")
    ap.add_argument("--whitelist", default=str(WHITELIST), help="历史白名单")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args(argv)
    res = run(a.root, load_whitelist(a.whitelist))
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for r in res["rows"]:
            if r["status"] == D.FAIL:
                print("× %s：%s" % (r["rel"], "；".join(r["reasons"])))
            elif r["status"] == D.LEGACY:
                print("· %s：LEGACY（%s）" % (r["rel"], r["reasons"][0]))
        print("dep-contract：%d 通过 / %d LEGACY / %d 失败"
              % (res["pass"], res["legacy"], res["fail"]))
        if res["fail"]:
            print("修法：读数要用 skirt/dep_meta.write_dep 写（主文件 + meta 同批落盘）；"
                  "历史件进 baselines/readout_legacy.json 时必须带原 sha256。")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())