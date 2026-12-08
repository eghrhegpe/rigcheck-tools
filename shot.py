# -*- coding: utf-8 -*-
"""shot.py — 截图栈唯一入口（T6 vertical slice）

    python3 _rigcheck/shot.py list  [--asset 子串]
    python3 _rigcheck/shot.py render --asset 子串 [--spec name] [--size 512] [--only front]
    python3 _rigcheck/shot.py selftest

入口税归零的机械断言：`--asset` 是唯一必填；`--spec` 永远可选（默认 None）。
spec 按资产自动发现，人不需要记 spec 文件名。
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SPECS = HERE / "shots" / "specs"
ENGINE = HERE / "shot_engine.py"


def specs() -> list[dict]:
    rows = []
    if not SPECS.exists():
        return rows
    for p in sorted(SPECS.rglob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
        data["_path"] = p
        rows.append(data)
    return rows


def match(asset: str) -> list[dict]:
    return [s for s in specs() if asset in str(s.get("asset", "")) or asset in str(s.get("name", ""))]


def blender() -> str:
    import blender_path
    return blender_path.find()


def cmd_list(a) -> int:
    rows = match(a.asset) if a.asset else specs()
    if not rows:
        print("没有匹配的 spec")
        return 2
    for s in rows:
        print(f"{s.get('name', '?'):<24} {str(s.get('asset', '')):<28} "
              f"views={','.join(s.get('views', []))} {s.get('shading', 'gray')}")
    return 0


def cmd_render(a) -> int:
    rows = match(a.asset) if a.asset else specs()
    if a.spec:
        rows = [s for s in rows if s.get("name") == a.spec] or \
               [s for s in specs() if s.get("name") == a.spec]
    if not rows:
        print(f"没有匹配的 spec：asset={a.asset!r} spec={a.spec!r}")
        return 2
    rc = 0
    for s in rows:
        tmp = HERE / "reports" / "specs_runtime" / f"{s['name']}.json"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        clean = {k: v for k, v in s.items() if not k.startswith("_")}
        tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=1), encoding="utf-8")
        argv = [blender(), "-b", "--factory-startup", "--python-exit-code", "2",
                "-P", str(ENGINE), "--", str(tmp)]
        if a.size:
            argv += ["--size", str(a.size)]
        if a.outdir:
            argv += ["--outdir", a.outdir]
        if a.only:
            argv += ["--only", a.only]
        print(f"render {s['name']} …")
        p = subprocess.run(argv, capture_output=True, text=True, errors="replace")
        tail = [ln for ln in (p.stdout or "").splitlines() if ln.startswith(("SHOT_OK", "Error", "Traceback"))]
        print("\n".join(tail[-4:]) or (p.stderr or "")[-400:])
        rc = rc or p.returncode
    return rc


def cmd_selftest(a) -> int:
    """入口税断言：全仓唯一入口不得要求 spec 路径。"""
    args = [x.dest for x in CONF_ACTIONS if x.required]
    bad = [n for n in args if "spec" in n and n not in ("asset",)]
    print(f"必填参数：{args}")
    if bad:
        print(f"ENTRY_TAX_FAIL 必填里出现 spec 相关参数：{bad}")
        return 1
    print("ENTRY_TAX_PASS（spec 自动发现；--spec 仅作单镜头覆盖）")
    return 0


def build_parser() -> argparse.ArgumentParser:
    global CONF_ACTIONS
    ap = argparse.ArgumentParser(description="截图栈唯一入口")
    sub = ap.add_subparsers(dest="verb", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--asset", default="")
    ls.set_defaults(func=cmd_list)
    rd = sub.add_parser("render")
    rd.add_argument("--asset", required=True)
    rd.add_argument("--spec", default=None, help="只在需要单镜头覆盖时给")
    rd.add_argument("--size", type=int, default=0)
    rd.add_argument("--outdir", default="")
    rd.add_argument("--only", default="")
    rd.set_defaults(func=cmd_render)
    st = sub.add_parser("selftest")
    st.set_defaults(func=cmd_selftest)
    CONF_ACTIONS = [x for p in sub.choices.values() for x in p._actions]
    return ap


if __name__ == "__main__":
    args = build_parser().parse_args()
    sys.exit(args.func(args))
