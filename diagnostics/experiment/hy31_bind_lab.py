"""Run and compare candidate bindings for one HuanYuan 3.1 asset.

Usage:
  python _rigcheck/hy31_bind_lab.py unicorn
  python _rigcheck/hy31_bind_lab.py run --name heat_v2 --glb path.glb --out reports.json
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from proc_io import read_json, write_json, py_argv, run_capture  # noqa: E402
from paths_hash import REPO_ROOT, tool_repo_root  # noqa: E402
import argparse, csv, json, sys
from pathlib import Path

from infrastructure.registry.blender_path import find as _find_blender, blender_argv

ROOT = REPO_ROOT
TOOL_ROOT = tool_repo_root(ROOT)

def run(cmd, cwd=ROOT):
    print("+ " + " ".join(map(str, cmd)), flush=True)
    return run_capture(cmd, cwd=cwd, check=False)

def gate(glb, out):
    rc = run(py_argv(TOOL_ROOT/"tools/glb/glb_gate.py", glb, "--out", out))
    data = read_json(out)
    rec = data["records"][0]
    return {"verdict": rec.get("verdict","FAIL"), "findings": ";".join(f.get("code", str(f)) for f in rec.get("findings",[])), "vertices": rec.get("vertices"), "joints": rec.get("joints"), "animations": len(rec.get("animations", []))}

def probe(glb, out):
    rc = run(blender_argv(_find_blender(), str(TOOL_ROOT/"tools/glb/glb_probe.py"), "--glb", str(glb), "--out", str(out), "--poses", factory_startup=True, exit_code="2", python_flag='--python'))
    if not out.exists(): return {"probe_error": rc.returncode or "missing report"}
    d = read_json(out)
    base = [x for x in d["all_poses"] if "hair_chain" not in x["bone"]]
    hair = [x for x in d["all_poses"] if "hair_chain" in x["bone"]]
    g = d["gate_mm"]
    return {"gate_mm": g, "base_poses": len(base), "base_failed": sum(x["max_mm"] > g for x in base),
            "base_worst_mm": max((x["max_mm"] for x in base), default=0), "base_gt_edges": sum(x["gt_edge"] for x in base),
            "hair_poses": len(hair), "hair_failed": sum(x["max_mm"] > g for x in hair),
            "hair_worst_mm": max((x["max_mm"] for x in hair), default=0), "hair_gt_edges": sum(x["gt_edge"] for x in hair)}

def summarize(name, glb, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    g = outdir/(name+"_gate.json"); p = outdir/(name+"_probe.json")
    row = {"name": name, "glb": str(glb)}
    row.update(gate(glb, g)); row.update(probe(glb, p)); return row

def unicorn_cases():
    trial = ROOT/"战舰少女-独角兽/.work/hy31_trial"
    return [("heat_v2", trial/"unicorn_hy31_reuse_v2.glb"), ("geodesic", trial/"unicorn_hy31_geodesic.glb"),
            ("geodesic_sharp", trial/"unicorn_hy31_geo_sharp.glb"), ("skirt_geodesic", trial/"unicorn_hy31_skirt_geo.glb"),
            ("transfer", trial/"unicorn_hy31_transfer.glb"), ("transfer_fit", trial/"unicorn_hy31_transfer_fit.glb"),
            ("fitlimb_heat", trial/"unicorn_hy31_fitlimb_heat.glb"), ("fitlimb_geodesic", trial/"unicorn_hy31_fitlimb_geodesic.glb"),
            ("fitlimb_smooth2", trial/"unicorn_hy31_fitlimb_smooth_2.glb"), ("fitlimb_smooth4", trial/"unicorn_hy31_fitlimb_smooth_4.glb"),
            ("fitlimb_smooth8", trial/"unicorn_hy31_fitlimb_smooth_8.glb"), ("fitlimb_smooth16", trial/"unicorn_hy31_fitlimb_smooth_16.glb"),
            ("fitlimb_smooth32", trial/"unicorn_hy31_fitlimb_smooth_32.glb"), ("fitlimb_smooth64", trial/"unicorn_hy31_fitlimb_smooth_64.glb")]

def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("unicorn")
    rp = sub.add_parser("run"); rp.add_argument("--name", required=True); rp.add_argument("--glb", required=True); rp.add_argument("--out", required=True)
    args = ap.parse_args()
    if args.cmd == "run":
        rows=[summarize(args.name, Path(args.glb), Path(args.out))]; outdir=Path(args.out)
    else:
        outdir = ROOT/"战舰少女-独角兽/.work/hy31_trial/lab"; rows=[summarize(n,g,outdir) for n,g in unicorn_cases()]
    write_json(outdir/"summary.json", rows, indent=2)
    with (outdir/"summary.csv").open("w", newline="", encoding="utf-8-sig") as f:
        keys=["name","glb","verdict","findings","base_poses","base_failed","base_worst_mm","base_gt_edges","hair_failed","hair_worst_mm","hair_gt_edges"]
        w=csv.DictWriter(f, fieldnames=keys, extrasaction="ignore"); w.writeheader(); w.writerows(rows)
    for r in rows: print(json.dumps(r, ensure_ascii=False))
    return 0

if __name__ == "__main__": sys.exit(main())
