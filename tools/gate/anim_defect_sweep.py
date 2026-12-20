# -*- coding: utf-8 -*-
"""anim_defect_sweep.py — 动画缺陷注入与检测灵敏度扫描执行器。

复用现有检测器（anim_probe / anim_defect_export）与独立物理 Oracle：
  1. 用 `anim/anim_defect_fixture.py` 生成参数化合成夹具（单帧边长尖峰）；
  2. 分别调用现有检测工具，校验报告新鲜度；
  3. 用 `anim/anim_defect_protocol.py` 的 Oracle 对照读数，统计召回、误报、
     定位准确率、幅度误差与最小可检出幅度；
  4. 输出扫描曲线；不自动改阈值、不自动覆盖历史基线。

用法：
  python3 tools/gate/anim_defect_sweep.py run \
      --blender /path/blender --out reports/anim_defect_sweep.json \
      --amplitudes 0,0.5,1,2,5,10,20
"""
from __future__ import annotations
import os as _path_boot_os, sys as _path_boot_sys  # noqa: E402
_path_boot_sys.path.insert(0, _path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.dirname(_path_boot_os.path.abspath(__file__)))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_ROOT = TOOL_REPO_ROOT
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from proc_io import run_capture, write_json  # noqa: E402
from anim.anim_defect_protocol import (  # noqa: E402
    DefectCase, evaluate_detection, evaluate_playback_report, run_protocol_matrix,
    single_frame_spike_case, single_frame_spike_truth, summarize_sweep,
)
from tools.gate.anim_regression import blender_version  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

SCHEMA = 1
DETECTORS = ["anim_probe", "anim_defect_export"]


def _write_json(path: Path, doc: Any):
    write_json(path, doc, indent=1, allow_nan=True)


def _run(cmd: list[str], timeout: int = 180) -> dict:
    started = time.time()
    try:
        p = run_capture(cmd, timeout=timeout)
        return {"cmd": [str(x) for x in cmd], "returncode": p.returncode,
                "elapsed_s": round(time.time() - started, 3),
                "stdout_tail": (p.stdout or "")[-1200:],
                "stderr_tail": (p.stderr or "")[-1200:]}
    except subprocess.TimeoutExpired:
        return {"cmd": [str(x) for x in cmd], "returncode": 124,
                "elapsed_s": round(time.time() - started, 3),
                "stdout_tail": "", "stderr_tail": "timeout"}


def _read_fresh(path: Path, started: float) -> tuple[dict | None, str | None]:
    if not path.exists():
        return None, "missing_artifact"
    if path.stat().st_mtime < started - 1.0:
        return None, "stale_artifact"
    try:
        return json.loads(path.read_text(encoding="utf-8")), None
    except Exception as e:  # noqa: BLE001
        return None, f"invalid_json:{e}"


def run_amplitude(case: DefectCase, workdir: Path, blender: str, timeout: int = 180) -> dict:
    """执行一个幅度的完整注入-求值-对照链；任何缺失/失败都记录证据而非静默通过。"""
    workdir.mkdir(parents=True, exist_ok=True)
    params = case.parameters
    amplitude_mm = float(params["amplitude_mm"])
    rest_mm = float(params["rest_mm"])
    spike_frame = int(params["spike_frame"])
    frame_count = int(params["frame_count"])
    name = "defect"
    runs: dict[str, dict] = {}
    errors: list[str] = []

    fixture_cmd = [
        blender, "-b", "--factory-startup", "--python-exit-code", "1",
        "-P", str(_ROOT / "anim" / "anim_defect_fixture.py"), "--", str(workdir),
        "--name", name, "--rest-mm", str(rest_mm), "--amplitude-mm", str(amplitude_mm),
        "--spike-frame", str(spike_frame), "--frames", str(frame_count),
    ]
    runs["fixture"] = _run(fixture_cmd, timeout)
    blend = workdir / f"{name}.blend"
    glb = workdir / f"{name}.glb"
    if runs["fixture"]["returncode"] != 0 or not blend.exists() or not glb.exists():
        errors.append("fixture_failed")

    probe_doc = defect_doc = None
    if not errors:
        probe_out = workdir / "probe.json"
        if probe_out.exists():
            probe_out.unlink()
        started = time.time()
        runs["anim_probe"] = _run([
            blender, "-b", "--python-exit-code", "1", str(blend),
            "-P", str(_ROOT / "anim" / "anim_probe.py"), "--",
            "--out", str(probe_out), "--step", "1",
        ], timeout)
        if runs["anim_probe"]["returncode"] == 0:
            probe_doc, err = _read_fresh(probe_out, started)
            if err:
                errors.append(f"probe:{err}")
        else:
            errors.append("probe_failed")

        defect_out = workdir / "defect.json"
        if defect_out.exists():
            defect_out.unlink()
        started = time.time()
        runs["anim_defect_export"] = _run([
            blender, "-b", "--factory-startup", "--python-exit-code", "1",
            "-P", str(_ROOT / "anim" / "anim_defect_export.py"), "--",
            "--glb", str(glb), "--out", str(defect_out), "--step", "1",
            "--actions", "spike", "--posed-frames", "0",
        ], timeout)
        if runs["anim_defect_export"]["returncode"] == 0:
            defect_doc, err = _read_fresh(defect_out, started)
            if err:
                errors.append(f"defect_export:{err}")
        else:
            errors.append("defect_export_failed")

    truth = single_frame_spike_truth(rest_mm, amplitude_mm, spike_frame, frame_count)
    detection = evaluate_detection(truth, probe_doc, defect_doc, action="spike")
    return {
        "case_id": case.id,
        "amplitude_mm": amplitude_mm,
        "status": "OK" if not errors else "ERROR",
        "errors": errors,
        "runs": runs,
        "detection": detection,
    }


def sweep_spike(blender: str, out: Path, amplitudes: list[float], *, rest_mm: float = 100.0,
                spike_frame: int = 3, frame_count: int = 5, timeout: int = 180,
                work_root: Path | None = None) -> dict:
    rows = []
    if work_root is None:
        tmp = tempfile.TemporaryDirectory(prefix="anim_defect_sweep_")
        root = Path(tmp.name)
    else:
        tmp = None
        root = Path(work_root)
    try:
        for amp in amplitudes:
            case = single_frame_spike_case(amp, rest_mm, spike_frame, frame_count)
            safe = ("%g" % amp).replace("-", "m").replace(".", "p")
            rows.append(run_amplitude(case, root / f"amp_{safe}", blender, timeout))
    finally:
        if tmp is not None:
            tmp.cleanup()
    summary = summarize_sweep(rows, DETECTORS)
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "blender_version": blender_version(blender),
        "injector": "single_frame_edge_spike",
        "parameters": {"rest_mm": rest_mm, "spike_frame": spike_frame,
                       "frame_count": frame_count},
        "amplitudes_mm": [float(a) for a in amplitudes],
        "rows": rows,
        "summary": summary,
        "status": "OK" if all(r["status"] == "OK" for r in rows) else "ERROR",
    }
    _write_json(out, report)
    return report


def run_protocol_defect_matrix(blender: str | None, out: Path, *, timeout: int = 180,
                               skip_blender: bool = False) -> dict:
    """执行判定层 + playback 合成夹具的缺陷注入矩阵（真实 Blender 可选）。"""
    pure = run_protocol_matrix()
    playback_blender = None
    errors: list[str] = []
    if not skip_blender and blender and (os.path.sep in str(blender) and os.path.exists(blender)
                                         or os.path.exists(str(blender))):
        with tempfile.TemporaryDirectory(prefix="anim_defect_matrix_") as td:
            root = Path(td)
            r = _run([
                blender, "-b", "--factory-startup", "--python-exit-code", "1",
                "-P", str(_ROOT / "anim" / "anim_playback_fixture.py"), "--", str(root),
            ], timeout)
            blend = root / "play_fixture.blend"
            if r["returncode"] != 0 or not blend.exists():
                errors.append("playback_fixture_failed")
                playback_blender = []
            else:
                out_json = root / "playback.json"
                started = time.time()
                r2 = _run([
                    blender, "-b", "--python-exit-code", "1", str(blend),
                    "-P", str(_ROOT / "anim" / "anim_playback.py"), "--",
                    "--out", str(out_json), "--step", "1",
                ], timeout)
                if r2["returncode"] != 0:
                    errors.append("playback_tool_failed")
                    playback_blender = []
                else:
                    doc, err = _read_fresh(out_json, started)
                    if err:
                        errors.append(f"playback:{err}")
                        playback_blender = []
                    else:
                        playback_blender = evaluate_playback_report(doc)
    rows = [x for x in pure["criteria"] + pure["playback_pure"] + (playback_blender or [])]
    tested = [x for x in rows if x.get("detected") is not None]
    summary = {
        "total": len(rows), "tested": len(tested),
        "detected": sum(1 for x in tested if x.get("detected")),
        "missed": [x["id"] for x in tested if not x.get("detected")],
        "untested": [x["id"] for x in rows if x.get("detected") is None],
    }
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "blender_version": blender_version(blender) if blender else "",
        "criteria": pure["criteria"],
        "playback_pure": pure["playback_pure"],
        "playback_blender": playback_blender,
        "errors": errors,
        "summary": summary,
        "status": "OK" if not errors and not summary["missed"] and not summary["untested"] else "ERROR",
    }
    _write_json(out, report)
    return report


def _parse_amplitudes(raw: str) -> list[float]:
    vals = []
    for part in str(raw).split(","):
        if part.strip():
            vals.append(float(part))
    if not vals:
        raise ValueError("amplitudes 不能为空")
    if any(v < 0 for v in vals):
        raise ValueError("amplitudes 必须 >= 0")
    return vals


def _default_blender() -> str:
    env = os.environ.get("BLENDER")
    if env:
        return env
    try:
        from infrastructure.registry.blender_path import find
        p = find()
        if p:
            return p
    except Exception:
        pass
    return "blender"


def main(argv=None) -> int:
    ensure_utf8_stdio()
    ap = argparse.ArgumentParser(description="动画缺陷注入与灵敏度扫描（复用现有检测器与独立 Oracle）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="执行单帧尖峰幅度扫描")
    r.add_argument("--blender", default=_default_blender())
    r.add_argument("--out", required=True)
    r.add_argument("--amplitudes", default="0,0.5,0.9,1,1.5,2,5,10,20")
    r.add_argument("--rest-mm", type=float, default=100.0)
    r.add_argument("--spike-frame", type=int, default=3)
    r.add_argument("--frames", type=int, default=5)
    r.add_argument("--timeout", type=int, default=180)
    r.add_argument("--work-dir", default="")
    m = sub.add_parser("matrix", help="执行判定层 + playback 合成夹具缺陷注入矩阵")
    m.add_argument("--blender", default=_default_blender())
    m.add_argument("--out", required=True)
    m.add_argument("--timeout", type=int, default=180)
    m.add_argument("--skip-blender", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "matrix":
        report = run_protocol_defect_matrix(a.blender, Path(a.out), timeout=a.timeout,
                                            skip_blender=a.skip_blender)
        s = report["summary"]
        print(f"ANIM_DEFECT_MATRIX {report['status']} detected={s['detected']}/{s['tested']} "
              f"untested={len(s['untested'])} missed={s['missed']} → {a.out}")
        return 0 if report["status"] == "OK" else 2
    if a.cmd == "run":
        try:
            amps = _parse_amplitudes(a.amplitudes)
        except ValueError as e:
            ap.error(str(e))
        report = sweep_spike(a.blender, Path(a.out), amps, rest_mm=a.rest_mm,
                             spike_frame=a.spike_frame, frame_count=a.frames,
                             timeout=a.timeout,
                             work_root=Path(a.work_dir) if a.work_dir else None)
        for name, s in report["summary"].items():
            print(f"DEFECT_SWEEP {name}: recall={s['recall']} "
                  f"min_detected_mm={s['min_detected_mm']} "
                  f"false_positive={s['false_positive_clean']} "
                  f"loc={s['localization_accuracy']} monotonic={s['monotonic']} "
                  f"max_err_mm={s['max_magnitude_error_mm']}")
        print(f"ANIM_DEFECT_SWEEP {report['status']} rows={len(report['rows'])} → {a.out}")
        return 0 if report["status"] == "OK" else 2
    return 2


if __name__ == "__main__":
    sys.exit(main())
