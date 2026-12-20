"""runtime 甩测的判词层（四十九轮）：只从逐帧表派生，不手填任何一个数。

为什么单独一层：`173.84° 翻折` 与 `15.21° 稳态` 在"最大摆角"一列上分不出性质。所以表按
（轴 × 链 × 帧）落全量：每帧每 joint 摆角 + 到 collider 净距；派生一律在下面这些函数里算：
  peak_deg / peak_frame / steady_deg / converged / flipped(>90°) / min_clear_mm / clear_frame / penetrated
判词只由这些字段拼，人不许往里填数。

用法：
  python _rigcheck/tools/gate/runtime_accept.py table <dir_with_runs> --out runtime_table.json
  python _rigcheck/tools/gate/runtime_accept.py run --vrm X.vrm --fps 60 --axis x --out run.json [--node-dir /tmp/vrmtest]
"""
from __future__ import annotations
import os
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json, write_json, run_capture  # noqa: E402

import argparse
import json
import shutil
import subprocess
import tempfile
from pathlib import Path

HERE = TOOL_REPO_ROOT
STEADY_WINDOW = 0.25   # 末 0.25s 视作稳态窗


def derive(run, warn_deg=10.0, min_clear=20.0, mesh_min=2.0):
    """从一张逐帧表派生判词字段。所有阈值都是入参，不藏常量。"""
    ang, clr, md = run["angle"], run["clear"], run["mesh_disp_mm"]
    frames = len(ang)
    per_joint = []
    for k, name in enumerate(run["joints"]):
        series = [row[k] for row in ang]
        peak = max(series)
        peak_f = series.index(peak)
        w = max(1, int(round(STEADY_WINDOW * run["fps"])))
        steady = max(series[-w:])
        cser = [row[k] for row in clr if row[k] is not None]
        per_joint.append({
            "joint": name, "peak_deg": round(peak, 2), "peak_frame": peak_f,
            "steady_deg": round(steady, 2),
            "converged": bool(steady < peak * 0.5 or peak < warn_deg),
            "flipped_gt90": bool(peak > 90.0),
            "min_clear_mm": round(min(cser), 1) if cser else None,
            "clear_frame": (cser.index(min(cser)) if cser else None),
            "penetrated": bool(cser and min(cser) < 0),
        })
    peak_all = max(j["peak_deg"] for j in per_joint)
    min_clear_all = min([j["min_clear_mm"] for j in per_joint if j["min_clear_mm"] is not None] or [None])
    bad = []
    if peak_all > warn_deg:
        bad.append("SWAY>%.0f°(%.2f)" % (warn_deg, peak_all))
    if any(j["flipped_gt90"] for j in per_joint):
        bad.append("FLIP>90°")
    if min_clear_all is not None and min_clear_all < min_clear:
        bad.append("CLEAR<%.0fmm(%.1f)" % (min_clear, min_clear_all))
    if max(md) < mesh_min:
        bad.append("MESH-NOT-FOLLOW(%.2fmm)" % max(md))
    return {
        "axis": run["axis"], "fps": run["fps"], "delta_sec": run["delta_sec"],
        "frames": frames, "peak_deg": round(peak_all, 2),
        "peak_frame": max(per_joint, key=lambda j: j["peak_deg"])["peak_frame"],
        "converged": all(j["converged"] for j in per_joint),
        "flipped_gt90": any(j["flipped_gt90"] for j in per_joint),
        "min_clear_mm": min_clear_all,
        "penetrated": any(j["penetrated"] for j in per_joint),
        "mesh_disp_mm": round(max(md), 2),
        "verdict": "OK" if not bad else "FAIL " + " | ".join(bad),
        "joints": per_joint,
    }


def run_one(vrm, fps, axis, out, node_dir, seconds=2.0,
            part_prefix="Torpedo", center="DEF-spine.002", cap="DEF-thigh", cap_r=0.085):
    node_dir = Path(node_dir)
    script = HERE / "runtime_swing.mjs"
    # ESM 的 import 解析跟着**脚本所在目录**走，不跟 cwd —— 必须把脚本放进有 node_modules 的目录
    staged = node_dir / "runtime_swing.mjs"
    shutil.copy(script, staged)
    # 路径一律转绝对：node 的 cwd 是 node_dir，相对路径会在那儿找而不是调用方目录
    cmd = ["node", str(staged), str(Path(vrm).resolve()), str(fps), axis, str(Path(out).resolve()),
           str(seconds), part_prefix, center, cap, str(cap_r)]
    r = run_capture(cmd, cwd=str(node_dir))
    if r.returncode != 0:
        raise SystemExit("RSWING-FAIL " + (r.stderr or r.stdout)[-400:])


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a1 = sub.add_parser("run")
    a1.add_argument("--vrm", required=True)
    a1.add_argument("--fps", type=int, required=True)
    a1.add_argument("--axis", required=True)
    a1.add_argument("--out", required=True)
    a1.add_argument("--node-dir", default=os.path.join(tempfile.gettempdir(), "vrmtest"))
    a1.add_argument("--seconds", type=float, default=2.0)
    a1.add_argument("--part-prefix", default="Torpedo", help="要跟踪的网格件骨名前缀（资产相关）")
    a1.add_argument("--center", default="DEF-spine.002")
    a1.add_argument("--capsule", default="DEF-thigh")
    a1.add_argument("--capsule-r", type=float, default=0.085)
    a2 = sub.add_parser("table")
    a2.add_argument("runs", nargs="+")
    a2.add_argument("--out", required=True)
    a2.add_argument("--warn-deg", type=float, default=10.0)
    a2.add_argument("--min-clear", type=float, default=20.0)
    a2.add_argument("--mesh-min", type=float, default=2.0)
    a = ap.parse_args(argv)
    if a.cmd == "run":
        run_one(a.vrm, a.fps, a.axis, a.out, a.node_dir, a.seconds,
                a.part_prefix, a.center, a.capsule, a.capsule_r)
        print("RSWING wrote", a.out)
        return 0
    rows, bad = [], []
    for p in a.runs:
        d = derive(read_json(Path(p)), a.warn_deg, a.min_clear, a.mesh_min)
        d["source"] = p
        rows.append(d)
        if not d["verdict"].startswith("OK"):
            bad.append("%s@%s %s" % (d["axis"], d["fps"], d["verdict"]))
    rep = {"rows": rows, "verdict": "OK" if not bad else "FAIL " + " | ".join(bad)}
    write_json(Path(a.out), rep, indent=2)
    print("RTABLE", rep["verdict"])
    for r in rows:
        print("RTABLE %s@%s peak=%.2f° (f%d) converged=%s clear=%.1fmm mesh=%.1fmm %s"
              % (r["axis"], r["fps"], r["peak_deg"], r["peak_frame"], r["converged"],
                 r["min_clear_mm"], r["mesh_disp_mm"], r["verdict"]))
    return 0 if not bad else 2


if __name__ == "__main__":
    raise SystemExit(main())
