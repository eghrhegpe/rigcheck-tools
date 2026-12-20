"""asset_perf.py：单角色「防御性体检电池」——把 40mm 单点读数扩成多尺度 × 多维度。

为什么要有这支：`seam_relax --survey` 只回答「40mm 那一刻最差值是多少」，一个数字过线
就判 ok，容易把问题盖住。真正要看一个角色的实际表现，至少得同时问六件事：

  1) 尺度依赖：25 / 30 / 40mm 三档（正常步幅 / 常见最大 / 压力线），看地板是不是随尺度等比走；
  2) 旋转依赖：`--footrot` 去掉脚掌跟随旋转，看接缝是不是只在「脚掌跟着转」时才好看；
  3) 拉伸依赖：`--nostretch` 关 STRETCH_TO，看毫米是权重台阶造成的还是 stretchy 骨拉长造成的；
  4) 峰值落点：最差边落在踝上哪一段（claim 带 / 边界带 / 胫中段 / 膝下），防「峰值搬家」——
     `foot_claim` 把踝下补齐之后，接缝很可能往上挪一档而不是消失；
  5) 可达域：ratio 是否越 0.95–1.05（超程与接缝是两类问题，不能混账）；
  6) 结构前提：IK 开关求值、脚骨主导权重、膝角增量——任一不成立，毫米读数就是假的。

六档 Verdict + 退出码：0 PASS_STRICT / 1 PASS / 2 CONDITIONAL_OVER / 3 SKIP_NO_SWITCH /
4 FAIL_SEAM / 5 FAIL_STRUCT / 8 REJECT_TOPO。警告位（不进 verdict）：STRETCH_COUPLED、PEAK_AT_BOUNDARY、
ASYM、FOOT_THIN、KNEE_STIFF。

用法：python3 _rigcheck/asset_perf.py --blend <x.blend> [--outdir .work/perf] [--fast] [--json out.json]
      （本脚本是宿主侧编排，内部按需起 blender；--fast 跳过 rot/nostretch 两档与 worst_edges）
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json, write_json, run_capture  # noqa: E402
from paths_hash import TOOL_REPO_ROOT  # noqa: E402  工具仓根唯一来源
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

HERE = TOOL_REPO_ROOT   # 仓库根（子脚本按 HERE/script 定位）
from infrastructure.registry import blender_path
BLENDER = blender_path.find()
BASELINE = 3.69          # 人工作者参照件 abs max
GATE = {"seam40": 3.69, "rot40": 5.00}
NORM_TOL = 1.05          # 尺度归一容差
RATIO_RANGE = (0.95, 1.05)
FOOT_MIN_W = 0.85
KNEE_MIN_DEG = 5.0
NOSTRETCH_DELTA = 2.00   # 关拉伸后峰值变化超过这个 → 视作拉伸耦合
REACH_MIN_MM = 30.0      # 关拉伸时可达上限低于正常步幅线 → 记可达不足（不是接缝问题）
BIN_ORDER = ["claim", "ankle_up", "calf_low", "calf_up"]
ALLOW_UNBALANCED = False  # 默认 UNBALANCED 也拦；--allow-unbalanced 放行（仅用于已建档观察件）

E_RE = re.compile(r"^E (\S+) mm\s+l0 (\S+)\s+mid\(x,y,z\)mm \[(\S+), (\S+), (\S+)\]")
STRAIN_TOL = 0.15        # 15% 应变是视觉可接受上限；超过就要算权重问题
SPARSE_L0_MM = 25.0      # 边长中位超过这个 → 低密度区，mm 口径会被放大


def sh(script, *args, timeout=280):
    cmd = blender_path.blender_argv(BLENDER, str(HERE / script), *map(str, args), factory_startup=True, exit_code="1")
    p = run_capture(cmd, timeout=timeout)
    return p.stdout + p.stderr


def probe(blend, tmpdir, tag, extra=()):
    out = Path(tmpdir) / f"{tag}.json"
    txt = sh("ik_mode_probe.py", blend, out, *extra)
    for line in txt.splitlines():
        if line.startswith("IKM "):
            return json.loads(line[4:])
    return {"verdict": "ERROR", "why": "probe 未产出 IKM 行"}


def topo_gate(blend):
    """拓扑准入（第 49 块校准 + 第 50 块接闸）：臂-裙同壳边密度分档。"""
    txt = sh("mesh/mesh_topo_gate.py", blend)
    for line in txt.splitlines():
        if line.startswith("TOPOGATE "):
            return json.loads(line[len("TOPOGATE "):])
    return {"err": "TOPO_GATE 未产出"}


def chain_gate(blend):
    """CHAIN 前置门：先判骨链覆盖，烂链不再进探针循环（第 39 块）。"""
    txt = sh("chain_scan.py", blend)
    for line in txt.splitlines():
        if line.startswith("CHAINSCAN "):
            d = json.loads(line.split(" ", 1)[1])
            hard, soft, warn = [], [], []
            for side, res in d["sides"].items():
                # 只对 shin（决定踝部形变）做硬判；thigh 段失衡很常见，降为警告，避免误杀全过件
                v = res["shin"]["verdict"]
                if v in ("CHAIN_BROKEN", "CHAIN_ABSENT"):
                    hard.append("shin/%s=%s(%s)" % (side, v, res["shin"]["why"]))
                elif v == "CHAIN_UNBALANCED":
                    soft.append("shin/%s=%s(%s)" % (side, v, res["shin"]["why"]))
                if res["thigh"]["verdict"] != "CHAIN_OK":
                    warn.append("thigh/%s=%s(%s)" % (side, res["thigh"]["verdict"], res["thigh"]["why"]))
            return {"hard": hard, "soft": soft, "warn": warn, "raw": d}
    return {"hard": ["CHAINSCAN 未产出"], "soft": [], "raw": {}}


def hand_skirt(blend):
    """手掌/手指骨权重落在裙摆·胯区的顶点数（摘手掌动作的效果读数，见第 46 块）。"""
    txt = sh("tools/weight/weight_handskirt.py", blend)
    for line in txt.splitlines():
        if line.startswith("HANDSKIRT "):
            return json.loads(line[len("HANDSKIRT "):])
    return {"n": None}


def worst_edges(blend, side, top=24):
    txt = sh("ik_worst_edges.py", blend, "--side", side, "--top", str(top))
    rows = []
    for line in txt.splitlines():
        m = E_RE.match(line)
        if m:
            mm, l0 = float(m.group(1)), float(m.group(2))
            rows.append({"mm": mm, "l0": l0, "z": float(m.group(5)),
                         "strain": round(mm / max(l0, 1e-6), 3)})
    return rows


def ankle_z(blend, tmpdir, side):
    txt = sh("tools/weight/weight_foot_claim.py", blend, str(Path(tmpdir) / f"claim_{side}.blend"),
             "--side", side, "--report", str(Path(tmpdir) / f"claim_{side}.json"))
    for line in txt.splitlines():
        if line.startswith("FOOTCLAIM "):
            d = json.loads(line[10:])
            return d.get("ankle_z_mm"), d
    return None, {}


def bin_of(z, ankle, claim_band=12.0):
    if z is None or ankle is None:
        return "unknown"
    dz = z - ankle
    if dz <= 0:
        return "claim"
    if dz <= 18:
        return "ankle_up"
    if dz <= 40:
        return "calf_low"
    return "calf_up"


def perf(blend, outdir, fast=False):
    blend = str(blend)
    stem = Path(blend).stem
    tmp = Path(outdir) / stem
    tmp.mkdir(parents=True, exist_ok=True)
    scales = [("seam25", ["--mm", "25"]), ("seam30", ["--mm", "30"]), ("seam40", ["--mm", "40"])]
    runs = {}
    for tag, extra in scales:
        runs[tag] = probe(blend, tmp, tag, extra)
    if not fast:
        runs["rot40"] = probe(blend, tmp, "rot40", ["--mm", "40", "--footrot"])
        runs["nostretch40"] = probe(blend, tmp, "nostretch40", ["--mm", "40", "--nostretch"])

    rec = {"file": Path(blend).name, "scales": {}, "worst": {}, "ankle": {}}
    gate = chain_gate(blend)
    rec["chain"] = {"hard": gate["hard"], "soft": gate["soft"], "warn": gate.get("warn", []),
                    "sides": {k: {kk: vv["verdict"] for kk, vv in v.items()}
                              for k, v in (gate["raw"].get("sides") or {}).items()}}
    if gate["hard"] or (gate["soft"] and not ALLOW_UNBALANCED):
        code = 6 if gate["hard"] else 7
        verdict = "REJECT_CHAIN" if gate["hard"] else "REJECT_UNBALANCED"
        why = (gate["hard"] or gate["soft"])
        rec["topo"] = topo_gate(blend)
        rec.update({"verdict": verdict, "exit_code": code, "warnings": [], "struct_why": why,
                    "seam40_worst": None,
                    "note": "骨链前置门拦截，未进探针循环；修链或拆件后重跑"})
        print("PERF", json.dumps({"file": rec["file"], "verdict": verdict, "exit_code": code,
                                  "chain": rec["chain"], "struct_why": why}, ensure_ascii=False))
        write_json((Path(outdir) / f"{stem}.perf.json"), rec, indent=1)
        return rec
    rec["hand_skirt"] = hand_skirt(blend)
    rec["topo"] = topo_gate(blend)
    for tag, r in runs.items():
        rec["scales"][tag] = {"mm": r.get("mm"), "verdict": r.get("verdict"),
                              "sides": {s: {k: (v.get(k) if isinstance(v, dict) else None)
                                            for k in ("ratio", "abs_p99_mm", "abs_max_mm", "foot_max_w",
                                                      "foot_verts", "knee_deg", "move_mm", "closure_mm")}
                                      for s, v in (r.get("sides") or {}).items()}}
    for side in ("L", "R"):
        az, claim = ankle_z(blend, tmp, side)
        rec["ankle"][side] = {"ankle_z_mm": az, "claim": {k: claim.get(k) for k in
                                                         ("candidates", "changed_verts", "foot_max_before",
                                                          "foot_max_after")}}
        if not fast:
            rows = worst_edges(blend, side)
            bins = {b: {"n": 0, "max": 0.0} for b in BIN_ORDER}
            for row in rows:
                b = bin_of(row["z"], az)
                if b not in bins:
                    b = "calf_up"
                bins[b]["n"] += 1
                bins[b]["max"] = max(bins[b]["max"], row["mm"])
            top = max(rows, key=lambda r: r["mm"]) if rows else {"mm": 0, "l0": 0, "strain": 0, "z": 0}
            med_l0 = sorted(r["l0"] for r in rows)[len(rows) // 2] if rows else 0
            rec["worst"][side] = {"bins": bins,
                                  "peak_bin": max(BIN_ORDER, key=lambda b: bins[b]["max"]),
                                  "worst_mm": round(top["mm"], 2), "worst_l0_mm": round(top["l0"], 2),
                                  "worst_strain": top["strain"], "median_l0_mm": round(med_l0, 2),
                                  "rows": [{k: r[k] for k in ("mm", "l0", "strain", "z")} for r in rows[:12]]}

    decide(rec, fast)
    print("PERF", json.dumps({k: rec[k] for k in ("file", "verdict", "exit_code", "seam40_worst",
                                                  "warnings", "struct_why")}, ensure_ascii=False))
    write_json((Path(outdir) / f"{stem}.perf.json"), rec, indent=1)
    return rec


SCALE_KEYS = {"seam25": 25.0, "seam30": 30.0, "seam40": 40.0}


def scale_gate(mm):
    """尺度归一红线：参照件 3.69mm@40mm 按位移线性折算，再放 5% 容差。"""
    return BASELINE * mm / 40.0 * NORM_TOL


def _all_sparse(rec):
    """两侧越基线是不是都只因低密度长边（应变 ≤15% 且 l0 ≥25mm）。"""
    for s in ("L", "R"):
        wsr = rec["worst"].get(s) or {}
        v = ((rec["scales"]["seam40"]["sides"].get(s) or {}).get("abs_max_mm"))
        if v is None or v <= BASELINE:
            continue
        st, l0 = wsr.get("worst_strain"), wsr.get("worst_l0_mm") or 0
        if st is None or st > STRAIN_TOL or l0 < SPARSE_L0_MM:
            return False
    return True


def decide(rec, fast=False):
    """把 5 个尺度的读数压成六档 Verdict + 警告位。纯函数，可脱离 blender 重算。"""
    s40 = rec["scales"]["seam40"]["sides"]
    ok40 = all((s40.get(s) or {}).get("abs_max_mm") is not None for s in ("L", "R"))
    struct_why = []
    if rec["scales"]["seam40"]["verdict"] in ("NO_SWITCH", "ERROR", "NO_MESH"):
        struct_why.append(f"probe={rec['scales']['seam40']['verdict']}")
    if not ok40 and not struct_why:
        struct_why.append("NO_FOOT_VERTS / 读数缺失")
    for s in ("L", "R"):
        v = s40.get(s) or {}
        if v.get("knee_deg") is not None and v["knee_deg"] < KNEE_MIN_DEG and not struct_why:
            struct_why.append(f"{s} 膝角增量 {v['knee_deg']}° < {KNEE_MIN_DEG}°")

    warn = []
    tp = rec.get("topo") or {}
    tband = tp.get("band")
    if tband == "red":
        if tp.get("known_limit"):
            warn.append("TOPO_KNOWN_LIMIT:dens=%.1f" % (tp.get("dens") or 0))
        else:
            warn.append("TOPO_ARMSKIRT_RED:dens=%.1f,edges=%s" % (tp.get("dens") or 0, tp.get("armskirt")))
    elif tband == "yellow":
        warn.append("TOPO_ARMSKIRT_YELLOW:dens=%.1f,edges=%s" % (tp.get("dens") or 0, tp.get("armskirt")))
    hs = (rec.get("hand_skirt") or {}).get("n")
    if hs and hs > 50:
        warn.append(f"HAND_ON_SKIRT:{hs}")
    for s in ("L", "R"):
        fw = (s40.get(s) or {}).get("foot_max_w")
        if fw is not None and fw < FOOT_MIN_W:
            warn.append(f"FOOT_THIN:{s}={fw}")
    # 尺度归一：绝对 1.6/2.0 那套是拍的，实测 25mm 下 koharu 2.39 属正常折算 → 改成归一红线
    for tag, mm in SCALE_KEYS.items():
        if tag == "seam40":
            continue
        g = round(scale_gate(mm), 2)
        for s in ("L", "R"):
            v = (rec["scales"][tag]["sides"].get(s) or {})
            val = v.get("abs_max_mm")
            if val is not None and val > g:
                warn.append(f"NORM_HARD:{tag}:{s}={val}>{g}")
    ratios = [(s40.get(s) or {}).get("ratio") for s in ("L", "R")]
    if len([r for r in ratios if r is not None]) == 2 and abs(ratios[0] - ratios[1]) > 0.06:
        warn.append(f"ASYM:{abs(ratios[0]-ratios[1]):.3f}")
    reach = []
    for s, r in zip(("L", "R"), ratios):
        if r is None:
            continue
        if r > RATIO_RANGE[1]:
            reach.append(f"OVER_DRIVE:{s}={r}")
        elif r < RATIO_RANGE[0]:
            reach.append(f"UNDER_REACH:{s}={r}")
    if not fast:
        ns = (rec["scales"].get("nostretch40") or {}).get("sides", {})
        nm = {s: (ns.get(s) or {}).get("abs_max_mm") for s in ("L", "R")}
        for s in ("L", "R"):
            a, b = (s40.get(s) or {}).get("abs_max_mm"), nm.get(s)
            if a is not None and b is not None and abs(a - b) > NOSTRETCH_DELTA:
                warn.append(f"STRETCH_COUPLED:{s}:{abs(a-b):.2f}mm")
            nr = (ns.get(s) or {}).get("ratio")
            if nr is not None:
                ceil = round(nr * 40.0, 1)     # 关拉伸时的真实可达上限（纯骨层）
                rec.setdefault("reach_ceiling_mm", {})[s] = ceil
                if ceil < REACH_MIN_MM:
                    warn.append(f"REACH_LIMIT:{s}={ceil}mm<{REACH_MIN_MM}")
        for s in ("L", "R"):
            wsr = rec["worst"].get(s) or {}
            if wsr.get("peak_bin") == "ankle_up" and (wsr["bins"]["ankle_up"]["max"] or 0) > BASELINE * 0.8:
                warn.append(f"PEAK_AT_ANKLE_UP:{s}={wsr['bins']['ankle_up']['max']:.2f}mm")

    sparse = []
    for s in ("L", "R"):
        wsr = rec["worst"].get(s) or {}
        st = wsr.get("worst_strain")
        l0 = wsr.get("worst_l0_mm") or 0
        if st is not None and st <= STRAIN_TOL and l0 >= SPARSE_L0_MM:
            sparse.append(f"TOPO_SPARSE:{s}={wsr.get('worst_mm')}mm/{l0}mm(l0)={st:.2f}")
    warn += sparse
    maxs = [(s40.get(s) or {}).get("abs_max_mm") for s in ("L", "R")]
    maxs = [v for v in maxs if v is not None]
    seam_worst = max(maxs) if maxs else None
    if rec["scales"]["seam40"]["verdict"] == "NO_SWITCH":
        verdict, code = "SKIP_NO_SWITCH", 3
    elif struct_why or seam_worst is None:
        verdict, code = "FAIL_STRUCT", 5
    elif (rec.get("topo") or {}).get("band") == "red" and not (rec.get("topo") or {}).get("known_limit"):
        verdict, code = "REJECT_TOPO", 8
    elif (seam_worst > BASELINE and not _all_sparse(rec)) or any(w.startswith("NORM_HARD") for w in warn):
        verdict, code = "FAIL_SEAM", 4
    elif reach:
        verdict, code = "CONDITIONAL_REACH", 2
    elif warn:
        verdict, code = "PASS", 1
    else:
        verdict, code = "PASS_STRICT", 0

    rec.update({"verdict": verdict, "exit_code": code, "seam40_worst": seam_worst,
                "warnings": warn, "struct_why": struct_why, "reach": reach,
                "gates": {"baseline_mm": BASELINE, "norm_tol": NORM_TOL,
                          "norm_gate_25": round(scale_gate(25), 2), "norm_gate_30": round(scale_gate(30), 2),
                          "ratio": RATIO_RANGE, "foot_max_w": FOOT_MIN_W,
                          "knee_min_deg": KNEE_MIN_DEG, "nostretch_delta_mm": NOSTRETCH_DELTA,
                          "reach_min_mm": REACH_MIN_MM, "strain_tol": STRAIN_TOL,
                          "sparse_l0_mm": SPARSE_L0_MM}})
    return rec


def main():
    ap = argparse.ArgumentParser(prog="asset_perf.py")
    ap.add_argument("--blend", default="")
    ap.add_argument("--outdir", default=".work/perf")
    ap.add_argument("--fast", action="store_true")
    ap.add_argument("--json", default="")
    ap.add_argument("--allow-unbalanced", action="store_true", help="放行 CHAIN_UNBALANCED（仅已建档观察件）")
    ap.add_argument("--reeval", default="", help="不开 blender：读既有 perf.json 重算判据")
    a = ap.parse_args()
    global ALLOW_UNBALANCED
    ALLOW_UNBALANCED = a.allow_unbalanced
    if a.reeval:
        rec = read_json(Path(a.reeval))
        decide(rec, fast=a.fast)
        write_json(Path(a.reeval), rec, indent=1)
        print("PERF", json.dumps({k: rec[k] for k in ("file", "verdict", "exit_code", "seam40_worst",
                                                      "warnings", "reach", "struct_why")}, ensure_ascii=False))
        return rec["exit_code"]
    rec = perf(a.blend, a.outdir, a.fast)
    if a.json:
        write_json(Path(a.json), rec, indent=1)
    return rec["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
