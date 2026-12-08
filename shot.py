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


def record_hit(source: str, mode: str = "", outdir: str = "", tag: str = "") -> dict:
    """把「这次调用有/没有 spec 接管」记一行（追加写，机器可数）。"""
    hits = covering(source)
    row = {"ts": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
           "source": str(source), "mode": mode, "outdir": str(outdir), "tag": tag,
           "covered": bool(hits), "specs": [s.get("name") for s in hits],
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


def hits_summary(min_runs: int = 20) -> dict:
    """读命中台账：按 tag 统计 covered 次数与资产数，判「旧链能不能退」。"""
    path = Path(os.environ.get("RIGCHECK_SPEC_HITS") or (HERE / "reports" / "shot_spec_hits.jsonl"))
    rows = []
    if path.exists():
        for ln in path.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                try:
                    rows.append(json.loads(ln))
                except json.JSONDecodeError:
                    continue                      # 坏行不挡统计，但要能被发现
    by = {}
    for r in rows:
        tag = r.get("tag") or "-"
        ent = by.setdefault(tag, {"runs": 0, "covered": 0, "bare": 0, "assets": set()})
        ent["runs"] += 1
        ent["covered" if r.get("covered") else "bare"] += 1
        if r.get("covered"):
            ent["assets"].add(str(r.get("source", "")))
    out = {}
    for tag, e in by.items():
        ready = e["covered"] >= min_runs and len(e["assets"]) >= 2
        out[tag] = {"runs": e["runs"], "covered": e["covered"], "bare": e["bare"],
                    "assets": len(e["assets"]), "ready": ready, "min_runs": min_runs}
    return out


def cmd_hits(a) -> int:
    for tag, e in hits_summary(a.min).items():
        state = "READY" if e["ready"] else "BLOCKED"
        why = ("covered 够且 ≥2 资产" if e["ready"]
               else f"covered {e['covered']}/{e['min_runs']}、资产 {e['assets']}/2")
        print(f"{state:<8}{tag:<12} runs={e['runs']} covered={e['covered']} bare={e['bare']} （{why}）")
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
    hm.set_defaults(func=cmd_hits)
    st = sub.add_parser("selftest")
    st.set_defaults(func=cmd_selftest)
    CONF_ACTIONS = [x for p in sub.choices.values() for x in p._actions]
    CONF_RENDER_ACTIONS = [x for x in sub.choices['render']._actions]
    return ap


if __name__ == "__main__":
    args = build_parser().parse_args()
    sys.exit(args.func(args))
