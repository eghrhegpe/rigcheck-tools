# -*- coding: utf-8 -*-
"""seam_relax.py — 绑完自动定位并松弛装配接缝（把「人肉找最差边」变成流水线一步）

    python3 _rigcheck/seam_relax.py --blend x.blend --out x.relaxed.blend \
        --json reports/seam_relax.json [--sides L,R] [--base 40] \
        [--band 14] [--rings 2] [--iters 2] [--passes 2] \
        [--baseline 3.69] [--min-gain 0.15] [--force]

为什么要有：2026-12-10 之前，接缝超基线只能靠人一路
`ik_mode_probe` 读数 → `ik_worst_edges` 取 mid(x,y,z) → 手敲 `wsmooth_band --zmin/--zmax/--side`
→ 再 probe 比对。五个资产各修一遍，人就写了五组坐标；换一件资产要重来一次。
本脚本把这条链固化：**定位 → 开带 → 平滑 → 复测 → 接受或回退**，全自动。

判据（沿用 skill `ik-acceptance` 的口径）：
  - 触发：该侧 `abs_max_mm` 高于 `--baseline`（人工作者 3.69）；`--force` 时不看触发条件；
  - 接受：新 `abs_max` 至少降 `--min-gain`（默认 15%），且 `abs_p99` 不超过 1.6 门；
  - 回退：不接受就丢掉这一轮产物，保留上一版，写 `rejected` 原因。

边界：只改权重、不动几何与骨架；每轮产物落 `.work/seam_relax/`，`--out` 才是最终件。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json, run_capture  # noqa: E402
from infrastructure.registry import blender_path
from paths_hash import REPO_ROOT  # noqa: E402
BLENDER = blender_path.find()
DEFAULT_WORKDIR = Path(REPO_ROOT) / ".work" / "seam_relax"
P99_GATE = 1.6
MAX_TRIES = 6          # 每侧每轮最多起 6 次 Blender（3 候选带 × 2 符号），防止无解时死跑

WORST_RE = re.compile(
    r"^E\s+(\S+)\s+mm\s+l0\s+(\S+)\s+mid\(x,y,z\)mm\s+\[(\S+),\s*(\S+),\s*(\S+)\]")


def parse_worst(text: str):
    """把 ik_worst_edges 的 stdout 解析成 [{delta, len0, x, y, z}]，按输出顺序（最差在前）。"""
    out = []
    for line in text.splitlines():
        m = WORST_RE.match(line.strip())
        if not m:
            continue
        out.append({
            "delta_mm": float(m.group(1)),
            "len0_mm": float(m.group(2)),
            "x": float(m.group(3)),
            "y": float(m.group(4)),
            "z": float(m.group(5)),
        })
    return out

def band_from(z: float, band: float):
    """以最差边 z 为中心开带；下沿不低于 0（脚底不越地）。"""
    return round(max(-3.0, z - band), 1), round(max(z + band, z - band + 8), 1)

def accept(old, new, min_gain=0.15, p99_gate=P99_GATE):
    """接受条件：峰值降幅达标，且 p99 仍在门内。返回 (bool, 原因)。"""
    if old is None or new is None:
        return False, "missing_reading"
    if new.get("abs_max_mm") is None:
        return False, "no_max"
    if new["abs_max_mm"] > old["abs_max_mm"] * (1.0 - min_gain):
        return False, "gain_too_small"
    if new.get("abs_p99_mm") is not None and new["abs_p99_mm"] > p99_gate:
        return False, "p99_over_gate"
    if new.get("move_mm") is not None and new["move_mm"] < 0.9 * 40:
        return False, "follow_lost"
    return True, "ok"

def _run(args, timeout=900):
    p = run_capture(args, timeout=timeout, errors="replace")
    return p.returncode, (p.stdout or "") + (p.stderr or "")

def _blender(script, *args):
    return _run(blender_path.blender_argv(BLENDER, str(HERE / script), *args, factory_startup=True, exit_code="1"))

def probe(blend: str, out_json: str, base: float):
    rc, txt = _blender("ik_mode_probe.py", blend, out_json, "--mm", str(base))
    data = None
    for line in txt.splitlines():
        if line.startswith("IKM "):
            data = json.loads(line[4:])
    if data is None:
        tail = "\n".join([ln for ln in txt.splitlines() if ln.strip()][-3:])
        raise RuntimeError(f"probe 未产出 IKM 行（rc={rc}）: {blend}\n{tail}")
    return data

def worst(blend: str, side: str, top: int = 3, base: float = 40):
    rc, txt = _blender("ik_worst_edges.py", blend, "--side", side, "--top", str(top), "--mm", str(base))
    rows = parse_worst(txt)
    if not rows:
        raise RuntimeError(f"worst_edges 未产出边行: {blend} {side}")
    return rows

def foot_claim(blend: str, out: str, side, floor, band):
    """脚骨主导下限：NO_FOOT_VERTS 类缺陷在权重源头补一刀（只动踝下区域）。"""
    rc, txt = _blender("weight/weight_foot_claim.py", blend, out, "--side", side,
                       "--floor", str(floor), "--band", str(band))
    for line in txt.splitlines():
        if line.startswith("FOOTCLAIM "):
            return json.loads(line[10:])
    raise RuntimeError("foot_claim 未产出 FOOTCLAIM 行")


def smooth(blend: str, out: str, zmin, zmax, side, rings, iters, xsign=None):
    args = [blend, out, "--zmin", str(zmin), "--zmax", str(zmax), "--side", side,
            "--rings", str(rings), "--iters", str(iters)]
    if xsign:
        args += ["--xsign", str(int(xsign))]
    rc, txt = _blender("weight/weight_smooth_band.py", *args)
    for line in txt.splitlines():
        if line.startswith("WSBAND "):
            return json.loads(line[7:])
    raise RuntimeError("wsmooth_band 未产出 WSBAND 行")

def relax(blend: str, out: str, sides, base, band, rings, iters, passes, baseline, min_gain,
          force, workdir: Path, foot_claim_enable=False, claim_floor=0.90, claim_band=12.0,
          target=None):
    workdir.mkdir(parents=True, exist_ok=True)
    cur_path = blend
    target = baseline if target is None else target
    rec = {"src": blend, "out": out, "base_mm": base, "baseline_mm": baseline, "target_mm": target,
           "params": {"band": band, "rings": rings, "iters": iters, "passes": passes},
           "sides": {}}
    before_all = probe(cur_path, str(workdir / "p0.json"), base)
    if foot_claim_enable:
        claimed = False
        for side in sides:
            st = before_all["sides"].get(side) or {}
            if not st.get("error"):
                continue
            tmp = str(workdir / f"{Path(out).stem}.claim.{side}.blend")
            try:
                info = foot_claim(cur_path, tmp, side, claim_floor, claim_band)
            except Exception as e:                # noqa: BLE001
                rec.setdefault("claim_errors", {})[side] = str(e).splitlines()[0][:120]
                continue
            cur_path = tmp
            claimed = True
            rec.setdefault("claim", {})[side] = info
        if claimed:
            before_all = probe(cur_path, str(workdir / "p1.json"), base)
    for side in sides:
        st = before_all["sides"].get(side) or {}
        if st.get("abs_max_mm") is None:
            rec["sides"][side] = {"status": "skip", "why": st.get("error") or "no_max"}
            continue
        old = {"abs_max_mm": st["abs_max_mm"], "abs_p99_mm": st.get("abs_p99_mm"), "move_mm": st.get("move_mm")}
        hist = []
        if old["abs_max_mm"] <= target and not force:
            rec["sides"][side] = {"status": "in_baseline", "before": old}
            continue
        cur = old
        for p in range(passes):
            rows = worst(cur_path, side, top=2, base=base)
            # 候选带：起点是「最差边 z ± band」，不涨就逐级加宽（芳乃右脚要 z±2.5band、3 环才命中）
            cands = [(band, rings, rows[0]["z"])]
            cands.append((band * 2.0, rings + 1, rows[0]["z"]))
            if len(rows) > 1:
                cands.append((band * 2.0, rings + 1, rows[1]["z"]))
            cands.append((band * 2.6, rings + 1, rows[0]["z"]))
            # 侧别符号：先用最差边自己的 x 符号；不涨就翻号再试一次
            # （2026-12-10 踩到：同角色不同件左右符号不一致，写死自判会打到对侧）
            s1 = 1 if rows[0]["x"] > 0 else -1
            ok = False
            tries = 0
            for (bd, rg, cz) in cands:
                if ok:
                    break
                if tries >= MAX_TRIES:
                    break
                zmin, zmax = band_from(cz, bd)
                for xsign in (s1, -s1):
                    if tries >= MAX_TRIES:
                        break
                    tries += 1
                    tmp = str(workdir / f"{Path(out).stem}.{side}.p{p}.{tries}.blend")
                    info = smooth(cur_path, tmp, zmin, zmax, side, rg, iters, xsign)
                    new = probe(tmp, str(workdir / f"p_{side}_{p}_{tries}.json"), base)["sides"].get(side) or {}
                    ok, why = accept(cur, new, min_gain)
                    hist.append({"pass": p, "worst": rows[0], "band": [zmin, zmax],
                                 "rings": rg, "xsign": xsign,
                                 "seed": info.get("seed"), "ring_verts": info.get("ring_verts"),
                                 "max_from": cur.get("abs_max_mm"), "max_to": new.get("abs_max_mm"),
                                 "p99_to": new.get("abs_p99_mm"), "accepted": ok, "reason": why})
                    if ok:
                        cur = {"abs_max_mm": new["abs_max_mm"], "abs_p99_mm": new.get("abs_p99_mm"),
                               "move_mm": new.get("move_mm")}
                        cur_path = tmp
                        break
            if not ok:
                break

        rec["sides"][side] = {"status": "relaxed" if cur is not old else "unchanged",
                              "before": old, "after": cur, "history": hist}
    after = probe(cur_path, str(workdir / "p_final.json"), base)
    rec["final"] = {s: (after["sides"].get(s) or {}).get("abs_max_mm") for s in sides}
    if cur_path != blend:
        import shutil
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(cur_path, out)
        rec["written"] = out
    return rec, after.get("verdict")

def survey(files, base, baseline, workdir: Path):
    """只读普查：逐件探针，按「在基线 / 超线 / 无脚权 / 无开关」分类，不写资产。"""
    workdir.mkdir(parents=True, exist_ok=True)
    rows = []
    for f in files:
        name = Path(f).stem
        try:
            d = probe(f, str(workdir / ("survey_" + name + ".json")), base)
        except Exception as e:                    # noqa: BLE001
            rows.append({"file": f, "status": "ERROR", "why": str(e).splitlines()[0][:120]})
            continue
        if d.get("verdict") == "NO_SWITCH":
            rows.append({"file": f, "status": "NO_SWITCH", "why": "无 IK_FK 控制层"})
            continue
        sides = {}
        for s in ("L", "R"):
            st = (d.get("sides") or {}).get(s) or {}
            mx = st.get("abs_max_mm")
            if st.get("error"):
                sides[s] = {"status": st["error"], "foot_max_w": st.get("foot_max_w")}
            elif mx is None:
                sides[s] = {"status": "NA"}
            else:
                sides[s] = {"max": mx, "p99": st.get("abs_p99_mm"),
                            "status": "over" if mx > baseline else "ok"}
        worst = max([v.get("max") or 0 for v in sides.values()], default=0)
        # 分类优先级：defect（读到不可用的缺陷）> over（超基线）> ok。
        # NO_FOOT_VERTS 是「脚骨没主导任何顶点」，权重层修不好，不能算 ok（2026-12-10 踩到）。
        defect = any(v.get("status") not in ("ok", "over") for v in sides.values())
        status = "defect" if defect else ("over" if worst > baseline else "ok")
        rows.append({"file": f, "sides": sides, "worst": worst, "status": status})
    over = [r for r in rows if r.get("status") == "over"]
    defect = [r for r in rows if r.get("status") == "defect"]
    return {"baseline": baseline, "n": len(rows), "over": len(over),
            "defect": len(defect), "rows": rows}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--blend", default="", help="单件模式必填；--survey 时可省")
    ap.add_argument("--survey", nargs="*", default=[], help="只读普查：给若干 blend（或目录），逐件探针分类")
    ap.add_argument("--survey-file", default="", help="只读普查：从文件读路径清单（每行一个）")
    ap.add_argument("--out", default="", help="单件模式必填；--survey 时忽略")
    ap.add_argument("--json", default="")
    ap.add_argument("--sides", default="L,R")
    ap.add_argument("--base", type=float, default=40.0)
    ap.add_argument("--band", type=float, default=14.0)
    ap.add_argument("--rings", type=int, default=2)
    ap.add_argument("--iters", type=int, default=2)
    ap.add_argument("--passes", type=int, default=2)
    ap.add_argument("--baseline", type=float, default=3.69)
    ap.add_argument("--min-gain", type=float, default=0.15)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--target", type=float, default=None,
                    help="抽到多少毫米才收工（默认=baseline 3.69）；给 2.5 这类值时基线内也继续压")
    ap.add_argument("--foot-claim", action="store_true",
                    help="探针报 NO_FOOT_VERTS 时先做脚骨主导下限（floor 0.90，踝下 12mm 带）")
    ap.add_argument("--claim-floor", type=float, default=0.90)
    ap.add_argument("--claim-band", type=float, default=12.0)
    ap.add_argument("--workdir", default="")
    a = ap.parse_args(argv)
    if a.survey or a.survey_file:
        files = []
        if a.survey_file:
            files += [ln.strip() for ln in Path(a.survey_file).read_text().splitlines() if ln.strip()]
        for it in a.survey:
            p = Path(it)
            if p.is_dir():
                files += sorted(str(x) for x in p.rglob("*.blend") if x.suffix == ".blend")
            elif p.is_file():
                files.append(str(p))
        rec = survey(files, a.base, a.baseline, Path(a.workdir) if a.workdir else DEFAULT_WORKDIR)
        if a.json:
            Path(a.json).parent.mkdir(parents=True, exist_ok=True)
            write_json(Path(a.json), rec, indent=1)
        for r in rec["rows"]:
            if r.get("status") == "ok":
                continue
            print("SURVEY", json.dumps(r, ensure_ascii=False))
        print("SURVEY_SUM", json.dumps({"n": rec["n"], "over": rec["over"],
                                        "defect": rec["defect"]}, ensure_ascii=False))
        return 0
    if not a.blend or not a.out:
        ap.error("单件模式需要 --blend 与 --out（普查用 --survey）")
    work = Path(a.workdir) if a.workdir else DEFAULT_WORKDIR
    try:
        rec, verdict = relax(a.blend, a.out, [s for s in a.sides.split(",") if s],
                             a.base, a.band, a.rings, a.iters, a.passes,
                             a.baseline, a.min_gain, a.force, work,
                             a.foot_claim, a.claim_floor, a.claim_band, a.target)
    except Exception as e:                        # noqa: BLE001
        print("SEAMRELAX_ERROR", json.dumps({"error": str(e)}, ensure_ascii=False))
        return 2
    rec["probe_verdict"] = verdict
    if a.json:
        Path(a.json).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(a.json), rec, indent=1)
    print("SEAMRELAX", json.dumps({s: rec["sides"][s].get("status") for s in rec["sides"]}, ensure_ascii=False))
    print("SEAMRELAX_FINAL", json.dumps(rec["final"], ensure_ascii=False))
    return 0

if __name__ == "__main__":
    sys.exit(main())
