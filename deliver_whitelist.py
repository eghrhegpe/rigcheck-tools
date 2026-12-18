# -*- coding: utf-8 -*-
"""deliver_whitelist.py — 12 件老件「今天还能不能重交付」的定量白名单

    python _rigcheck/deliver_whitelist.py --root rigcheck-dist
    python _rigcheck/deliver_whitelist.py --root rigcheck-dist --json _rigcheck/baselines/deliver_whitelist_2026-12-09.json

为什么需要：`deliver --shots auto` 上线后，现状图体检的分母一直挂 0/12——12 件交付件都是
12-06 之前出的，全在当前拆件闸下 `SPLIT_FAIL_REGEN`。要给它们补图，先得回答一个更基本的问题：
**哪些件今天重跑能过闸、哪些必须重拆、哪些只能标历史件。** 靠记忆答不算数，所以直接拿
`split_gate.probe_glb`（纯 python，3–4s/件）对每件交付 GLB 重跑一遍今天的判据。

分类（三档，互斥）：

  REDELIVER_OK   交付 GLB 过今天的拆件闸 → 可直接重跑 deliver，补现状图
  RESPLIT_NEEDED 交付 GLB 件数不足，但源 .blend 过今天的拆件闸 → 重导即可
  REWORK_NEEDED  源 .blend 件数够但门禁不过（典型：G5 未绑 / G2 大头）→ 拆件+绑骨返工
  REGEN_NEEDED   源 .blend 也是整模（<8 件） → 拆不开，只能回生成端重出
  HISTORICAL     交付 GLB 或源 .blend 丢了 → 只能标历史件，不追图

`--blend-probe`（默认开）会用 `run.py splitgate <blend>` 实测源文件件数（7–8s/件），
不估；不想等就 `--no-blend-probe`，那时 RESPLIT/REGEN 无法区分，一律按 REGEN 记并标注 unprobed。

退出码：0（这是分类不是门；要不要卡由调用方决定）。
"""
from __future__ import annotations
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def classify(probe: dict | None, *, blend_ok: bool, blend: dict | None = None) -> tuple[str, str]:
    """(档, 一句话理由)。

    probe=None：GLB 不存在/读不出；blend=None：源 blend 未实测（按未知处理）。
    blend = {"parts": int, "ok": bool, "verdict": str}。**只看件数不够**：105 件的 blend
    也可能是未绑定的 tripo_part_N 碎件（G5 全红），重导出来照样不过闸。
    """
    if probe is None:
        return "HISTORICAL", "交付 GLB 缺失/读不出"
    if probe.get("ok"):
        return "REDELIVER_OK", f"{probe['stats']['parts']} 件，过 G1–G6"
    errs = [c for c in (probe.get("codes") or []) if c.get("level") == "ERROR"]
    root = (errs[0].get("msg") if errs else probe.get("verdict") or "")[:80]
    if not blend_ok:
        return "HISTORICAL", f"源 blend 缺失，无法重出（{root}）"
    if blend is None:
        return "REWORK_NEEDED", f"源 blend 未实测（--no-blend-probe），按需返工处理（{root}）"
    if blend.get("parts", 0) < 8:
        return "REGEN_NEEDED", f"源 blend 也只有 {blend['parts']} 件（整模），拆不开（{root}）"
    if blend.get("ok"):
        return "RESPLIT_NEEDED", f"源 blend {blend['parts']} 件过闸 → 重导可救"
    berr = [c for c in (blend.get("codes") or []) if c.get("level") == "ERROR"]
    bmsg = (berr[0].get("msg") if berr else blend.get("verdict") or "")[:70]
    return "REWORK_NEEDED", f"源 blend {blend['parts']} 件但门禁不过（{bmsg}）"


def _probe(p: Path) -> dict | None:
    if not p.exists():
        return None
    sys.path.insert(0, str(HERE))
    from split import split_gate
    try:
        return split_gate.probe_glb(p)
    except Exception:  # 坏 GLB 不该把整份白名单带崩
        return None


def _probe_blend(blend: Path, timeout: int = 180) -> dict | None:
    """实测源 .blend（走 run.py splitgate，blender 侧权威）：件数 + 门禁判词。"""
    import json as _json
    import subprocess
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "sg.json"
        try:
            subprocess.run([sys.executable, str(HERE / "run.py"), "splitgate", str(blend),
                            "--out", str(out)], capture_output=True, timeout=timeout)
            with open(out, encoding="utf-8") as f:
                r = _json.load(f)
            st = r.get("stats") or {}
            return {"parts": int(st.get("parts") or 0),
                    "ok": bool(r.get("ok")), "verdict": r.get("verdict") or "",
                    "codes": r.get("codes") or []}
        except Exception:
            return None


def scan(root: Path, *, blend_probe: bool = True) -> list[dict]:
    rows = []
    for aj in sorted(root.rglob("asset.json")):
        try:
            with open(aj, encoding="utf-8") as f:
                a = json.load(f)
        except (OSError, ValueError):
            continue
        files = a.get("files") or {}
        glb = files.get("glb") or ""
        blend = files.get("blend") or ""
        gp = root / glb if glb else None
        probe = _probe(gp) if gp else None
        blend_p = root / blend if blend else None
        blend_ok = bool(blend_p) and blend_p.exists()
        bp = _probe_blend(blend_p) if (blend_ok and blend_probe) else None
        level, why = classify(probe, blend_ok=blend_ok, blend=bp)
        pst = (probe or {}).get("stats") or {}
        rows.append({
            "asset": a.get("asset") or aj.parent.name,
            "dir": aj.parent.name,
            "status": a.get("status") or "",
            "glb": glb, "blend": blend,
            "parts": pst.get("parts"),
            "gate": (probe or {}).get("verdict") or "",
            "blend_ok": blend_ok,
            "blend_parts": (bp or {}).get("parts"),
            "blend_gate": (bp or {}).get("verdict") or "",
            "level": level, "why": why,
            "outfits": len(files.get("outfits") or {}),
        })
    return rows


def main(argv=None) -> int:
    from rigcheck_util import ensure_utf8_stdio
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="老件重交付白名单（今天过不过拆件闸）")
    ap.add_argument("--root", default=str(ROOT / "rigcheck-dist"))
    ap.add_argument("--json", default="")
    ap.add_argument("--blend-probe", dest="blend_probe", action="store_true", default=True,
                    help="实测源 .blend 件数（默认开，7–8s/件）")
    ap.add_argument("--no-blend-probe", dest="blend_probe", action="store_false")
    ap.add_argument("--mark", default="",
                    help="把本次判定写成「历史件」台账（一个 json），体检拿它把缺图从分母里摘出去")
    a = ap.parse_args(argv)
    root = Path(a.root)
    if not root.exists():
        print(f"找不到 {root}")
        return 2
    rows = scan(root, blend_probe=a.blend_probe)
    tally: dict[str, int] = {}
    for r in rows:
        tally[r["level"]] = tally.get(r["level"], 0) + 1
    print(f"交付件 {len(rows)} 件（{root}）")
    for r in rows:
        print(f"  [{r['level']:<14}] {r['asset']:<22} 件数={r['parts'] if r['parts'] is not None else '-':<3} {r['gate']}")
        print(f"                    {r['why']}")
    print("合计：" + " / ".join(f"{k} {v}" for k, v in sorted(tally.items())))
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        Path(a.json).write_text(json.dumps({"root": str(root), "rows": rows, "tally": tally},
                                           ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"json → {a.json}")
    if a.mark:
        import datetime
        led = {"date": datetime.date.today().isoformat(), "root": str(root),
               "note": "标历史=不再追现状图；重出/重拆后应删掉本行再交付",
               "rows": [{"dir": r["dir"], "asset": r["asset"], "level": r["level"], "why": r["why"]}
                        for r in rows]}
        Path(a.mark).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(a.mark), led, indent=1)
        print(f"历史件台账 → {a.mark}（{len(rows)} 件）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
