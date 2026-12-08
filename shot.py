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
import os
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


def engine_sha() -> str:
    """CAS 的 engine_ver 三元组之一：引擎代码 git sha（不在仓里时记 unknown）。"""
    try:
        p = subprocess.run(["git", "-C", str(HERE), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
        return p.stdout.strip() or "unknown"
    except Exception:
        return "unknown"


def registry() -> dict:
    path = SPECS.parent / "front_axis_registry.yaml"
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def resolve_front_axis(spec: dict) -> str:
    """朝向只从登记表来；spec 手写的值必须与表一致，否则报错（不落到默认）。"""
    reg = registry()
    asset = str(spec.get("asset", ""))
    declared = str(spec.get("front_axis", "") or "").strip()
    resolved = (reg.get("assets") or {}).get(asset)
    if not resolved:
        resolved = (reg.get("series") or {}).get(asset.split("-")[0])
    if not resolved:
        raise SystemExit(f"FRONT_AXIS_UNREGISTERED {asset}：先在 shots/front_axis_registry.yaml 登记"
                         f"（实测 FACING 后再写，别默认）")
    if declared and declared != resolved:
        raise SystemExit(f"FRONT_AXIS_CONFLICT {asset}：spec={declared} registry={resolved}")
    return str(resolved)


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
        clean = {k: v for k, v in s.items() if not k.startswith("_")}
        clean["front_axis"] = resolve_front_axis(s)          # 资产属性，解析后落 runtime
        clean["_engine_sha"] = engine_sha()
        tmp = HERE / "reports" / "specs_runtime" / f"{s['name']}.json"
        tmp.parent.mkdir(parents=True, exist_ok=True)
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
    """三条机械断言：入口税、朝向可解析、朝向不二写。"""
    args = [x.dest for x in CONF_RENDER_ACTIONS if x.required]
    bad = [n for n in args if "spec" in n and n not in ("asset",)]
    print(f"必填参数：{args}")
    rc = 0
    if bad:
        print(f"ENTRY_TAX_FAIL 必填里出现 spec 相关参数：{bad}")
        rc = 1
    else:
        print("ENTRY_TAX_PASS（spec 自动发现；--spec 仅作单镜头覆盖）")

    unresolved, conflict = [], []
    for s in specs():
        declared = str(s.get("front_axis", "") or "").strip()
        try:
            resolved = resolve_front_axis(s)
        except SystemExit as e:
            unresolved.append(f"{s.get('name')}: {e}")
            continue
        if declared and declared != resolved:
            conflict.append(str(s.get("name")))
    if unresolved:
        print("FRONT_AXIS_UNREGISTERED " + "；".join(unresolved))
        rc = 1
    else:
        print(f"FRONT_AXIS_PASS（{len(specs())} 份 spec 全部可从 registry 解析）")
    if conflict:
        print(f"FRONT_AXIS_CONFLICT {'；'.join(conflict)}")
        rc = 1
    return rc


def covering(source: str) -> list[dict]:
    """哪些 spec 覆盖这个源文件（按 spec 的 source 字段判，不看文件名相似度）。

    退役判据要的是「旧脚本今天还有几次调用」，所以匹配必须严：源路径不同就不是同一件活。
    """
    src = str(source).replace("\\", "/")
    out = []
    for sp in specs():
        want = str(sp.get("source", "")).replace("\\", "/")
        if not want:
            continue
        if src.endswith(want) or want.endswith(src):
            out.append(sp)
    return out


def record_hit(source: str, mode: str = "", outdir: str = "", tag: str = "",
               grid: bool | None = None) -> dict:
    """把「这次调用有/没有 spec 接管」记一行（追加写，机器可数）。"""
    hits = covering(source)
    row = {"ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
           "source": str(source), "mode": mode, "outdir": str(outdir), "tag": tag,
           "covered": bool(hits), "specs": [s.get("name") for s in hits],
           "grid_emitted": grid,          # 全功能与否：None=未知（旧行/未测）
           "views": sorted({v for s in hits for v in (s.get("views") or [])})}
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (HERE / "reports" / "shot_spec_hits.jsonl"))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


def cmd_cover(a) -> int:
    row = record_hit(a.source, a.mode, a.outdir, a.tag)
    print(("COVERED " if row["covered"] else "BARE ") + f"{row['source']} specs={row['specs']}")
    return 0 if row["covered"] else 3


def hits_summary(min_runs: int = 20, min_each: int = 5, min_days: int = 7,
                 require_grid: bool = True) -> dict:
    """退役判据（2026-12-08 评审后收紧）：次数够、资产够**且每个资产各自够**、跨度够、且都是全功能跑。

    三个结构性漏洞，各有一条断言挡着：
    - 「19 次 A + 1 次 B」→ `min_each`（每资产下限），不是只数资产个数；
    - 「引擎没出 grid 也算 covered」→ `require_grid`（`grid_emitted` 为真才计数，缺字段=未知，不计）；
    - 「20 次集中在一小时内」→ `min_days`（首个与最后一个 covered 的日历跨度）。
    """
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (HERE / "reports" / "shot_spec_hits.jsonl"))
    rows = []
    if path.exists():
        for ln in path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue                      # 坏行不挡统计
    by = {}
    for r in rows:
        tag = r.get("tag") or "-"
        e = by.setdefault(tag, {"runs": 0, "covered": 0, "bare": 0,
                                "valid": 0, "unknown_grid": 0, "per_asset": {},
                                "first": None, "last": None})
        e["runs"] += 1
        if not r.get("covered"):
            e["bare"] += 1
            continue
        e["covered"] += 1
        if require_grid and r.get("grid_emitted") is not True:
            e["unknown_grid"] += 1
            continue
        e["valid"] += 1
        src = str(r.get("source", ""))
        e["per_asset"][src] = e["per_asset"].get(src, 0) + 1
        ts = str(r.get("ts") or "")
        if ts:
            e["first"] = min(e["first"] or ts, ts)
            e["last"] = max(e["last"] or ts, ts)
    out = {}
    for tag, e in by.items():
        span = 0.0
        if e["first"] and e["last"]:
            from datetime import datetime as _dt
            try:
                span = (_dt.fromisoformat(e["last"]) - _dt.fromisoformat(e["first"])).total_seconds() / 86400
            except ValueError:
                span = 0.0
        assets = len(e["per_asset"])
        thin = [k for k, v in e["per_asset"].items() if v < min_each]
        reasons = []
        if e["valid"] < min_runs:
            reasons.append("全功能 covered %d/%d" % (e["valid"], min_runs))
        if assets < 2:
            reasons.append("资产 %d/2" % assets)
        if thin:
            reasons.append("单资产不足 %d 次：%d 个（%s）"
                           % (min_each, len(thin), ", ".join(os.path.basename(k) for k in thin[:3])))
        if span < min_days:
            reasons.append("跨度 %.1f 天 < %d 天" % (span, min_days))
        if e["unknown_grid"]:
            reasons.append("grid 未知 %d 行（不算数）" % e["unknown_grid"])
        out[tag] = {"runs": e["runs"], "covered": e["covered"], "bare": e["bare"],
                    "valid": e["valid"], "assets": assets, "per_asset": e["per_asset"],
                    "span_days": round(span, 1), "ready": not reasons, "reasons": reasons}
    return out


def cmd_hits(a) -> int:
    for tag, e in hits_summary(a.min, a.min_each, a.min_days).items():
        state = "READY" if e["ready"] else "BLOCKED"
        print(f"{state:<8}{tag:<12} runs={e['runs']} covered={e['covered']} valid={e['valid']} "
              f"bare={e['bare']} 资产={e['assets']} 跨度={e['span_days']}d")
        for src, n in sorted(e["per_asset"].items()):
            print(f"         · {os.path.basename(src)}: {n}")
        for why in e["reasons"]:
            print(f"         ! {why}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    global CONF_ACTIONS, CONF_RENDER_ACTIONS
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
    cv = sub.add_parser("cover")
    cv.add_argument("--source", required=True)
    cv.add_argument("--mode", default="")
    cv.add_argument("--outdir", default="")
    cv.add_argument("--tag", default="")
    cv.set_defaults(func=cmd_cover)
    hm = sub.add_parser("hits")
    hm.add_argument("--min", type=int, default=20)
    hm.add_argument("--min-each", type=int, default=5, help="每个资产各自的下限")
    hm.add_argument("--min-days", type=int, default=7, help="首末 covered 的日历跨度下限")
    hm.set_defaults(func=cmd_hits)
    st = sub.add_parser("selftest")
    st.set_defaults(func=cmd_selftest)
    CONF_ACTIONS = [x for p in sub.choices.values() for x in p._actions]
    CONF_RENDER_ACTIONS = [x for x in sub.choices['render']._actions]
    return ap


if __name__ == "__main__":
    args = build_parser().parse_args()
    sys.exit(args.func(args))
