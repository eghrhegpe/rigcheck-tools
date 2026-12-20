# -*- coding: utf-8 -*-
"""anim_regression.py — 动画工具有声明式回归运行器（固定基线，不自动覆盖历史金样）。

设计边界：
  - 只编排现有工具，不重写任何检测逻辑；
  - 比较前校验环境指纹（资产 sha256 / Blender 版本 / criteria hash / 采样参数），
    环境不一致判 INCOMPARABLE，而不是拿不可比数据判 PASS/FAIL；
  - 每次执行使用独立 workspace，并校验报告文件是本次新写出的（缺失/旧文件记 ERROR）；
  - 缺少基线或指标记 UNTESTED，不得记为 UNCHANGED；
  - 金样写入只由 `record` 子命令显式执行，且覆盖已有金样需要 `--force` + `--note`。

用例来自 JSON 声明：
  {
    "schema": 1, "name": "anim_v24",
    "cases": [{
      "id": "clip.walk_run_idle", "tool": "clip_suite",
      "asset": "莲-常服-绑定基线v24.blend", "args": {"clips": ["walk", "run", "idle"]},
      "compare": [
        {"path": "clips.walk.parts.clothing.p99", "direction": "lower", "tolerance": 1e-4},
        {"path": "clips.walk.verdict", "direction": "equal"}
      ]
    }]
  }

用法：
  python3 tools/gate/anim_regression.py record --suite configs/anim_regression.json \
      --baseline-dir baselines/anim/v24 --asset-root DIR --blender /path/blender --note "首批金样"
  python3 tools/gate/anim_regression.py run --suite configs/anim_regression.json \
      --baseline-dir baselines/anim/v24 --asset-root DIR --out reports/anim_regression_v24.json
"""
from __future__ import annotations
import os as _boot_os, sys as _boot_sys  # noqa: E402  path bootstrap
_boot_ROOT = _boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.dirname(_boot_os.path.abspath(__file__))))
if _boot_ROOT not in _boot_sys.path:
    _boot_sys.path.insert(0, _boot_ROOT)
from paths_hash import TOOL_REPO_ROOT  # noqa: E402

import argparse
import html
import json
import os
import re
import shlex
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

_ROOT = TOOL_REPO_ROOT

from paths_hash import bytes_digest, chunks_digest, file_digest, text_digest  # noqa: E402
from proc_io import run_capture, write_json  # noqa: E402

SCHEMA = 1
STATUSES = ("IMPROVED", "UNCHANGED", "REGRESSED", "INCOMPARABLE", "UNTESTED", "ERROR")
_BAD = {"ERROR": 5, "INCOMPARABLE": 4, "UNTESTED": 3, "REGRESSED": 2, "IMPROVED": 1, "UNCHANGED": 0}
_HEAVY_KEYS = {"positions", "triangles", "edges", "severity", "components", "uvs", "textures"}


def sha256_json(doc: Any, short: int = 0) -> str:
    return text_digest(json.dumps(doc, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                       short=short or None)


def _named_files_digest(files) -> str:
    # Keep the persisted name + NUL + content + NUL framing byte-for-byte.
    def chunks():
        for name, path in files:
            yield name.encode("utf-8") + b"\0"
            yield path.read_bytes()
            yield b"\0"
    return chunks_digest(chunks())


def criteria_hash(repo: Path = _ROOT) -> str:
    """criteria/ 下所有判定文件的稳定 hash（顺序、内容任一变化都不可比）。"""
    root = Path(repo) / "criteria"
    if not root.exists():
        return ""
    return _named_files_digest((p.relative_to(root).as_posix(), p)
                               for p in sorted(root.rglob("*.json")))


def blender_version(blender: str) -> str:
    try:
        p = run_capture([blender, "--version"], timeout=30)
        for line in (p.stdout or "").splitlines():
            if line.strip().lower().startswith("blender "):
                return line.strip()
    except Exception:
        pass
    return ""


def _slug(case_id: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", case_id).strip("_") or "case"


@dataclass
class RegressionCase:
    id: str
    tool: str
    asset: str
    args: dict = field(default_factory=dict)
    compare: list = field(default_factory=list)
    prepare: list = field(default_factory=list)
    run_asset: str | None = None
    timeout: int = 300
    artifacts: list = field(default_factory=list)
    quality: dict = field(default_factory=dict)

    @classmethod
    def from_dict(cls, d: dict) -> "RegressionCase":
        return cls(id=str(d["id"]), tool=str(d["tool"]), asset=str(d["asset"]),
                   args=dict(d.get("args") or {}), compare=list(d.get("compare") or []),
                   prepare=list(d.get("prepare") or []), run_asset=d.get("run_asset"),
                   timeout=int(d.get("timeout", 300)), artifacts=list(d.get("artifacts") or []),
                   quality=dict(d.get("quality") or {}))


def load_suite(path: Path | str) -> list[RegressionCase]:
    doc = json.loads(Path(path).read_text(encoding="utf-8"))
    if doc.get("schema", 1) != SCHEMA:
        raise ValueError(f"不支持的 suite schema: {doc.get('schema')}")
    cases = [RegressionCase.from_dict(x) for x in doc.get("cases", [])]
    ids = [c.id for c in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("suite case id 重复")
    return cases


def resolve_asset(name: str, asset_root: Path | None, repo: Path = _ROOT) -> Path:
    p = Path(name)
    if p.is_absolute():
        return p
    if asset_root is not None:
        return Path(asset_root) / p
    return Path(repo) / p


def _rel_or_abs(path: Path, base: Path | None = None) -> str:
    p = Path(path)
    try:
        return str(p.resolve().relative_to((base or _ROOT).resolve()))
    except Exception:
        pass
    # 资产在主仓（如 rigcheck-dist/）时不在工具仓根下：再按工具仓/资产仓逻辑根相对化
    try:
        from rigcheck_util import repo_rel
        rel = str(repo_rel(str(p))).replace("\\", "/")
        if rel and rel != str(p):
            return rel
    except Exception:
        return str(p)
    return str(p)


def _tool_scripts(case: RegressionCase) -> list[Path]:
    repo = _ROOT
    if case.tool == "clip_suite":
        return [repo / "anim/anim_clip_suite.py", repo / "anim/anim_action_eval.py"]
    if case.tool == "anim_probe":
        return [repo / "anim/anim_probe.py", repo / "anim/anim_action_eval.py"]
    if case.tool == "anim_defect_export":
        return [repo / "anim/anim_defect_export.py", repo / "anim/anim_action_eval.py"]
    return []


def _tool_hash(case: RegressionCase) -> str:
    return _named_files_digest((p.name, p) for p in _tool_scripts(case) if p.exists())


def _default_executor(cmd, cwd, timeout, out_json):
    return run_capture(cmd, cwd=cwd, timeout=timeout)


def _write(path: Path, doc: Any):
    write_json(path, doc, indent=1, allow_nan=True)


def _run_cmd(cmd, repo, timeout, executor, out_json):
    started = time.time()
    proc = executor(cmd, repo, timeout, out_json)
    elapsed = round(time.time() - started, 3)
    rc = int(getattr(proc, "returncode", 1))
    out = getattr(proc, "stdout", "") or ""
    err = getattr(proc, "stderr", "") or ""
    return {"cmd": [str(x) for x in cmd], "returncode": rc, "elapsed_s": elapsed,
            "stdout_tail": out[-2000:], "stderr_tail": err[-2000:]}


def _prepare_case(case: RegressionCase, workdir: Path, asset_root: Path | None,
                  blender: str, repo: Path, executor, timeout: int):
    """执行 prepare 链（如 ik_walk / glb_to_blend），返回最终运行资产路径。"""
    current = resolve_asset(case.asset, asset_root, repo)
    if not current.exists():
        return None, {"error": f"asset_missing: {current}"}
    steps = []
    prepare_dir = workdir / "prep"
    prepare_dir.mkdir(parents=True, exist_ok=True)
    for step in case.prepare:
        tool = str(step.get("tool", ""))
        src = resolve_asset(step.get("src", case.asset), asset_root, repo) if step.get("src") else current
        dst = Path(step.get("dst", ""))
        if not dst.is_absolute():
            dst = prepare_dir / dst
        dst.parent.mkdir(parents=True, exist_ok=True)
        if not src.exists():
            return None, {"error": f"prepare_asset_missing: {src}"}
        if tool == "ik_walk" or tool == "ik_run":
            script = repo / ("anim/anim_ik_walk.py" if tool == "ik_walk" else "anim/anim_ik_run.py")
            outdir = Path(step.get("outdir") or "out")
            if not outdir.is_absolute():
                outdir = prepare_dir / outdir
            outdir.mkdir(parents=True, exist_ok=True)
            cmd = [blender, "-b", "--factory-startup", "-P", str(script), "--",
                   str(src), str(dst), "--out", str(outdir)]
            rec = _run_cmd(cmd, repo, timeout, executor, dst)
            steps.append({"tool": tool, **rec})
            if rec["returncode"] != 0 or not dst.exists():
                return None, {"error": f"prepare_failed:{tool}", "steps": steps}
        elif tool == "glb_to_blend":
            script = prepare_dir / "_glb_to_blend.py"
            script.write_text(
                "import bpy, sys\n"
                "src, dst = sys.argv[sys.argv.index('--')+1:][:2]\n"
                "bpy.ops.wm.read_factory_settings(use_empty=True)\n"
                "bpy.ops.import_scene.gltf(filepath=src)\n"
                "bpy.ops.wm.save_as_mainfile(filepath=dst)\n", encoding="utf-8")
            cmd = [blender, "-b", "--factory-startup", "-P", str(script), "--", str(src), str(dst)]
            rec = _run_cmd(cmd, repo, timeout, executor, dst)
            steps.append({"tool": tool, **rec})
            if rec["returncode"] != 0 or not dst.exists():
                return None, {"error": f"prepare_failed:{tool}", "steps": steps}
        else:
            return None, {"error": f"unknown_prepare_tool:{tool}", "steps": steps}
        current = dst
    return current, {"steps": steps}


def build_tool_command(case: RegressionCase, asset: Path, out_json: Path, blender: str,
                       repo: Path = _ROOT) -> list[str]:
    a = case.args or {}
    if case.tool == "clip_suite":
        clips = a.get("clips", ["walk"])
        if not isinstance(clips, (list, tuple)):
            clips = str(clips).split(",")
        cmd = [blender, "-b", str(asset), "-P", str(repo / "anim/anim_clip_suite.py"),
               "--", str(out_json), "--clips", ",".join(str(x) for x in clips)]
        if a.get("criteria"):
            cmd += ["--criteria", str(a["criteria"])]
        return cmd
    if case.tool == "anim_probe":
        cmd = [blender, "-b", str(asset), "-P", str(repo / "anim/anim_probe.py"),
               "--", "--out", str(out_json), "--step", str(int(a.get("step", 6)))]
        return cmd
    if case.tool == "anim_defect_export":
        cmd = [blender, "-b", "--factory-startup", "-P",
               str(repo / "anim/anim_defect_export.py"), "--",
               "--glb", str(asset), "--out", str(out_json),
               "--step", str(int(a.get("step", 6)))]
        acts = a.get("actions")
        if acts:
            if isinstance(acts, (list, tuple)):
                acts = ",".join(str(x) for x in acts)
            cmd += ["--actions", str(acts)]
        if "posed_frames" in a:
            cmd += ["--posed-frames", str(int(a["posed_frames"]))]
        return cmd
    raise ValueError(f"unknown tool: {case.tool}")


def _get_path(doc: Any, path: str):
    cur = doc
    for part in str(path).split("."):
        if isinstance(cur, dict):
            if part not in cur:
                return False, None
            cur = cur[part]
        elif isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return False, None
        else:
            return False, None
    return True, cur


def _values_equal(old: Any, new: Any, tol: float) -> bool:
    if isinstance(old, (int, float)) and not isinstance(old, bool) and isinstance(new, (int, float)) and not isinstance(new, bool):
        return abs(float(new) - float(old)) <= tol
    if type(old) is not type(new):
        return False
    if isinstance(old, dict):
        return old.keys() == new.keys() and all(_values_equal(old[k], new[k], tol) for k in old)
    if isinstance(old, list):
        return len(old) == len(new) and all(_values_equal(a, b, tol) for a, b in zip(old, new))
    return old == new


def _detector_found_no_violations(count: Any) -> bool:
    """Consume an already classified count, not a second geometry threshold."""
    return isinstance(count, (int, float)) and count <= 0


def evaluate_quality(case: RegressionCase, doc: dict) -> dict:
    """质量维度：与「回归是否变化」正交，UNCHANGED 不等于合格。

    输出 {"status": PASS|FAIL|UNKNOWN, "codes": [...], "checks": [...]}。
    可用 case.quality.checks 显式声明；未声明时按已知工具的输出契约推导。
    """
    if not isinstance(doc, dict):
        return {"status": "UNKNOWN", "codes": [], "checks": []}
    manual = (case.quality or {}).get("checks")
    if manual:
        checks, failed = [], []
        for item in manual:
            path = str(item.get("path", ""))
            ok, val = _get_path(doc, path)
            if not ok:
                checks.append({"path": path, "value": None, "status": "MISSING"})
                failed.append(str(item.get("code") or f"{path}:MISSING"))
                continue
            passed = val in item.get("pass", [])
            code = item.get("code")
            if not passed and not code:
                code = str(val)
            checks.append({"path": path, "value": val,
                           "status": "PASS" if passed else "FAIL",
                           "code": None if passed else code})
            if not passed:
                failed.append(str(code))
        return {"status": "PASS" if not failed else "FAIL",
                "codes": sorted(set(failed)), "checks": checks}
    if case.tool == "clip_suite":
        clips = doc.get("clips")
        if not isinstance(clips, dict) or not clips:
            return {"status": "UNKNOWN", "codes": [], "checks": []}
        checks, failed = [], []
        for name in sorted(clips):
            c = clips.get(name)
            if not isinstance(c, dict) or "verdict" not in c:
                checks.append({"path": f"clips.{name}.verdict", "value": None, "status": "MISSING"})
                failed.append(f"{name}:MISSING")
                continue
            verdict = c.get("verdict")
            passed = str(verdict).upper() in ("OK", "PASS")
            checks.append({"path": f"clips.{name}.verdict", "value": verdict,
                           "status": "PASS" if passed else "FAIL",
                           "code": None if passed else str(verdict)})
            if not passed:
                failed.append(str(verdict))
        return {"status": "PASS" if not failed else "FAIL",
                "codes": sorted(set(failed)), "checks": checks}
    if case.tool == "anim_probe":
        summary = doc.get("edge_summary")
        if not isinstance(summary, list):
            return {"status": "UNKNOWN", "codes": [], "checks": []}
        checks, failed = [], []
        for i, item in enumerate(summary):
            action = item.get("action", str(i)) if isinstance(item, dict) else str(i)
            over = item.get("edges_over_gate", 0) if isinstance(item, dict) else 0
            passed = _detector_found_no_violations(over)
            checks.append({"path": f"edge_summary.{action}.edges_over_gate",
                           "value": over, "status": "PASS" if passed else "FAIL",
                           "code": None if passed else "EDGE_OVER_GATE"})
            if not passed:
                failed.append("EDGE_OVER_GATE")
        return {"status": "PASS" if not failed else "FAIL",
                "codes": sorted(set(failed)), "checks": checks}
    if case.tool == "anim_defect_export":
        codes, checks = [], []
        summary = doc.get("action_summary")
        if isinstance(summary, dict) and summary:
            for name in sorted(summary):
                item = summary[name] or {}
                over = item.get("over_frames", 0)
                passed = _detector_found_no_violations(over)
                checks.append({"path": f"action_summary.{name}.over_frames",
                               "value": over, "status": "PASS" if passed else "FAIL",
                               "code": None if passed else "EDGE_OVER_GATE"})
                if not passed:
                    codes.append("EDGE_OVER_GATE")
        seam_over = doc.get("seam_over_total")
        if isinstance(seam_over, (int, float)):
            passed = _detector_found_no_violations(seam_over)
            checks.append({"path": "seam_over_total", "value": seam_over,
                           "status": "PASS" if passed else "FAIL",
                           "code": None if passed else "SEAM_OVER_GATE"})
            if not passed:
                codes.append("SEAM_OVER_GATE")
        if not checks:
            return {"status": "UNKNOWN", "codes": [], "checks": []}
        return {"status": "PASS" if not codes else "FAIL",
                "codes": sorted(set(codes)), "checks": checks}
    return {"status": "UNKNOWN", "codes": [], "checks": []}


def compare_metric(old: Any, new: Any, *, direction: str = "equal",
                   tolerance: float = 1e-6) -> str:
    """比较单个指标，返回 UNCHANGED / IMPROVED / REGRESSED。"""
    direction = str(direction or "equal").lower()
    if isinstance(old, (int, float)) and not isinstance(old, bool) and \
            isinstance(new, (int, float)) and not isinstance(new, bool):
        delta = float(new) - float(old)
        if abs(delta) <= tolerance:
            return "UNCHANGED"
        if direction == "lower":
            return "IMPROVED" if new < old else "REGRESSED"
        if direction == "higher":
            return "IMPROVED" if new > old else "REGRESSED"
        return "REGRESSED"
    if _values_equal(old, new, tolerance):
        return "UNCHANGED"
    return "REGRESSED"


def _env_manifest(case: RegressionCase, asset: Path, blender_ver: str,
                  crit_hash: str, asset_root: Path | None,
                  source_asset: Path | None = None) -> dict:
    src = source_asset or asset
    return {
        "asset": _rel_or_abs(asset, _ROOT),
        "asset_sha256": file_digest(asset) if asset.exists() else "",
        "source_asset": _rel_or_abs(src, _ROOT),
        "source_asset_sha256": file_digest(src) if src.exists() else "",
        "prepare_signature": sha256_json(case.prepare or [], short=16),
        "blender_version": blender_ver,
        "criteria_sha256": crit_hash,
        "sampling": json.dumps(case.args or {}, ensure_ascii=False, sort_keys=True),
        "tool_sha256": _tool_hash(case),
    }


def _env_mismatches(base_env: dict, cur_env: dict) -> list[str]:
    out = []
    for key in ("source_asset_sha256", "prepare_signature", "blender_version",
                "criteria_sha256", "sampling"):
        if base_env.get(key) != cur_env.get(key):
            out.append(f"{key}: baseline={base_env.get(key)!r} current={cur_env.get(key)!r}")
    return out


def _strip_heavy(doc: Any) -> Any:
    """Defect JSON 的空间数组很大；金样保留全部标量/摘要并记录原始 artifact hash。"""
    if not isinstance(doc, dict):
        return doc
    out = {}
    for k, v in doc.items():
        if k in _HEAVY_KEYS:
            continue
        if k == "poses" and isinstance(v, list):
            poses = []
            for p in v:
                if isinstance(p, dict):
                    q = {pk: pv for pk, pv in p.items() if pk != "posed_positions"}
                    poses.append(q)
                else:
                    poses.append(p)
            out[k] = poses
        else:
            out[k] = v
    return out


def _baseline_payload(doc: dict, raw_bytes: int, max_raw_bytes: int = 2_000_000) -> dict:
    if raw_bytes <= max_raw_bytes:
        return {"raw": doc, "raw_bytes": raw_bytes, "raw_sha256": bytes_digest(
            json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))}
    stripped = _strip_heavy(doc)
    return {"raw": stripped, "raw_stripped": True, "raw_bytes": raw_bytes,
            "raw_sha256": bytes_digest(
                json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))}


def _extract_metrics(doc: dict, compare: list, base_doc: dict | None = None) -> tuple[dict, list[str]]:
    out, missing = {}, []
    for spec in compare:
        if isinstance(spec, str):
            spec = {"path": spec}
        path = str(spec.get("path", ""))
        ok, val = _get_path(doc, path)
        if ok:
            out[path] = val
        else:
            missing.append(path)
    return out, missing


def compare_documents(baseline_doc: dict, current_doc: dict, compare: list) -> tuple[str, list[dict]]:
    rows = []
    worst = 0
    for spec in compare:
        if isinstance(spec, str):
            spec = {"path": spec}
        path = str(spec.get("path", ""))
        direction = str(spec.get("direction", "equal"))
        tolerance = float(spec.get("tolerance", 1e-6))
        ok_b, old = _get_path(baseline_doc, path)
        ok_c, new = _get_path(current_doc, path)
        if not ok_b or not ok_c:
            rows.append({"path": path, "status": "UNTESTED",
                         "reason": "metric_missing", "baseline": ok_b, "current": ok_c})
            worst = max(worst, _BAD["UNTESTED"]); continue
        st = compare_metric(old, new, direction=direction, tolerance=tolerance)
        rows.append({"path": path, "status": st, "direction": direction,
                     "tolerance": tolerance, "baseline": old, "current": new})
        worst = max(worst, _BAD[st])
    return _status_from_rank(worst), rows


def _status_from_rank(rank: int) -> str:
    for name in ("ERROR", "INCOMPARABLE", "UNTESTED", "REGRESSED", "IMPROVED", "UNCHANGED"):
        if _BAD[name] == rank:
            return name
    return "UNCHANGED"


def execute_case(case: RegressionCase, workdir: Path, asset_root: Path | None,
                 blender: str, repo: Path, executor, blender_ver: str | None = None) -> dict:
    """执行单个 case，返回原始当前文档 + 运行元数据；不比较基线。"""
    workdir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    source_asset = resolve_asset(case.asset, asset_root, repo)
    asset, prep = _prepare_case(case, workdir, asset_root, blender, repo, executor, case.timeout)
    if asset is None:
        return {"status": "ERROR", "error": prep.get("error"), "prepare": prep, "workspace": str(workdir)}
    out_json = workdir / "out.json"
    if out_json.exists():
        out_json.unlink()
    try:
        cmd = build_tool_command(case, asset, out_json, blender, repo)
    except Exception as e:
        return {"status": "ERROR", "error": f"command_error: {e}", "prepare": prep, "workspace": str(workdir)}
    rec = _run_cmd(cmd, repo, case.timeout, executor, out_json)
    if rec["returncode"] != 0:
        return {"status": "ERROR", "error": f"tool_rc={rec['returncode']}", "run": rec,
                "prepare": prep, "workspace": str(workdir), "asset": _rel_or_abs(asset, repo)}
    if not out_json.exists():
        return {"status": "ERROR", "error": "missing_artifact", "run": rec,
                "prepare": prep, "workspace": str(workdir), "asset": _rel_or_abs(asset, repo)}
    mtime = out_json.stat().st_mtime
    if mtime < started - 1.0:
        return {"status": "ERROR", "error": "stale_artifact", "run": rec,
                "prepare": prep, "workspace": str(workdir), "asset": _rel_or_abs(asset, repo)}
    try:
        doc = json.loads(out_json.read_text(encoding="utf-8"))
    except Exception as e:
        return {"status": "ERROR", "error": f"invalid_json: {e}", "run": rec,
                "prepare": prep, "workspace": str(workdir), "asset": _rel_or_abs(asset, repo)}
    raw_bytes = out_json.stat().st_size
    env = _env_manifest(case, asset, blender_ver or "", criteria_hash(repo), asset_root,
                        source_asset=source_asset)
    return {"status": "OK", "doc": doc, "run": rec, "prepare": prep,
            "workspace": str(workdir), "asset": _rel_or_abs(asset, repo),
            "out_json": str(out_json), "raw_bytes": raw_bytes, "raw_sha256": file_digest(out_json),
            "env": env}


def _record_baseline_for_case(case: RegressionCase, executed: dict, baseline_dir: Path,
                              note: str, max_raw_bytes: int) -> dict:
    doc = executed["doc"]
    payload = _baseline_payload(doc, executed["raw_bytes"], max_raw_bytes)
    entry = {
        "schema": SCHEMA, "case_id": case.id, "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "note": note, "environment": executed["env"], "compare": case.compare,
        "artifact": {"sha256": executed["raw_sha256"], "bytes": executed["raw_bytes"]},
        "metrics": {},
        "evidence": payload,
    }
    for spec in case.compare:
        if isinstance(spec, str):
            spec = {"path": spec}
        path = str(spec.get("path", ""))
        ok, val = _get_path(doc, path)
        if ok:
            entry["metrics"][path] = val
    fp = baseline_dir / f"{_slug(case.id)}.json"
    _write(fp, entry)
    return {"baseline": fp.name, "environment": executed["env"], "compare": case.compare,
            "artifact": entry["artifact"], "baseline_sha256": file_digest(fp)}


def record_suite(suite: list[RegressionCase], baseline_dir: Path, asset_root: Path | None,
                 blender: str, note: str, *, repo: Path = _ROOT, executor=_default_executor,
                 force: bool = False, max_raw_bytes: int = 2_000_000) -> dict:
    if not str(note or "").strip():
        raise ValueError("record 必须提供 --note（金样变更说明），拒绝无说明覆盖基线")
    baseline_dir = Path(baseline_dir)
    manifest_path = baseline_dir / "manifest.json"
    if manifest_path.exists() and not force:
        raise FileExistsError(f"基线已存在：{manifest_path}；需 --force 显式覆盖")
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    bver = blender_version(blender) if blender else ""
    ch = criteria_hash(repo)
    entries, failed = {}, []
    for case in suite:
        wd = baseline_dir / "_work" / run_id / _slug(case.id)
        ex = execute_case(case, wd, asset_root, blender, repo, executor, blender_ver=bver)
        if ex["status"] != "OK":
            failed.append({"id": case.id, "error": ex.get("error"), "run": ex.get("run")})
            continue
        entries[case.id] = _record_baseline_for_case(case, ex, baseline_dir, note, max_raw_bytes)
    if failed:
        raise RuntimeError(f"record 存在失败用例，拒绝写基线：{failed}")
    manifest = {"schema": SCHEMA, "name": baseline_dir.name, "recorded_at":
                datetime.now(timezone.utc).isoformat(timespec="seconds"), "note": note,
                "blender_version": bver, "criteria_sha256": ch,
                "cases": entries}
    _write(manifest_path, manifest)
    return manifest


def compare_case(case: RegressionCase, current: dict, baseline_dir: Path,
                 blender_ver: str, ch: str, asset_root: Path | None = None) -> dict:
    """把当前执行结果与已存金样比较；环境不可比或证据缺失时绝不判 UNCHANGED。"""
    if current.get("status") == "ERROR":
        return {"id": case.id, "status": "ERROR", "reason": current.get("error"),
                "run": current.get("run"), "prepare": current.get("prepare")}
    bp = baseline_dir / f"{_slug(case.id)}.json"
    if not bp.exists():
        return {"id": case.id, "status": "UNTESTED", "reason": "baseline_missing",
                "baseline": str(bp), "env": current.get("env")}
    try:
        base = json.loads(bp.read_text(encoding="utf-8"))
    except Exception as e:
        return {"id": case.id, "status": "ERROR", "reason": f"baseline_invalid: {e}"}
    mismatches = _env_mismatches(base.get("environment") or {}, current.get("env") or {})
    if mismatches:
        return {"id": case.id, "status": "INCOMPARABLE", "reasons": mismatches,
                "baseline_environment": base.get("environment"),
                "current_environment": current.get("env")}
    raw = (base.get("evidence") or {}).get("raw")
    if raw is None:
        return {"id": case.id, "status": "UNTESTED", "reason": "baseline_evidence_missing"}
    status, rows = compare_documents(raw, current["doc"], case.compare)
    return {"id": case.id, "status": status, "metrics": rows,
            "artifact_sha256": current.get("raw_sha256"), "workspace": current.get("workspace"),
            "asset": current.get("asset")}


def aggregate(results: list[dict]) -> dict:
    counts = {s: 0 for s in STATUSES}
    qcounts = {"PASS": 0, "FAIL": 0, "UNKNOWN": 0}
    worst = 0
    for r in results:
        st = r.get("status")
        counts[st] = counts.get(st, 0) + 1
        worst = max(worst, _BAD.get(st, 5))
        qs = r.get("quality_status", "UNKNOWN")
        qcounts[qs] = qcounts.get(qs, 0) + 1
    return {"status": _status_from_rank(worst), "counts": counts,
            "quality_counts": qcounts,
            "total": len(results), "ok": worst <= _BAD["IMPROVED"]}


def run_suite(suite: list[RegressionCase], baseline_dir: Path, out_dir: Path,
              asset_root: Path | None, blender: str, *, repo: Path = _ROOT,
              executor=_default_executor, only: Iterable[str] | None = None) -> dict:
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    bver = blender_version(blender) if blender else ""
    ch = criteria_hash(repo)
    selected = [c for c in suite if not only or c.id in set(only)]
    results = []
    for case in selected:
        wd = Path(out_dir) / "_work" / run_id / _slug(case.id)
        ex = execute_case(case, wd, asset_root, blender, repo, executor, blender_ver=bver)
        res = compare_case(case, ex, Path(baseline_dir), bver, ch, asset_root)
        if ex.get("status") == "OK":
            q = evaluate_quality(case, ex["doc"])
        else:
            q = {"status": "UNKNOWN", "codes": [], "checks": []}
        res["regression_status"] = res.get("status")
        res["quality_status"] = q["status"]
        res["quality_codes"] = q["codes"]
        res["quality_checks"] = q["checks"]
        if "env" in ex and "env" not in res:
            res["env"] = ex["env"]
        results.append(res)
    report = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "run_id": run_id,
        "blender_version": bver,
        "criteria_sha256": ch,
        "baseline_dir": str(baseline_dir),
        "results": results,
        **aggregate(results),
    }
    return report


def export_visual_comparison(report: dict, path: Path):
    colors = {"IMPROVED": "#1b7f3a", "UNCHANGED": "#555", "REGRESSED": "#b00020",
              "INCOMPARABLE": "#8a5a00", "UNTESTED": "#6b6b6b", "ERROR": "#b00020"}
    rows = []
    for r in report.get("results", []):
        metrics = r.get("metrics") or []
        details = "<br>".join(
            f"{html.escape(str(m.get('path')))}: {html.escape(str(m.get('status')))} "
            f"({html.escape(str(m.get('baseline')))} → {html.escape(str(m.get('current')))})"
            for m in metrics)
        if not details:
            details = html.escape(str(r.get("reason") or r.get("reasons") or ""))
        st = r.get("status", "ERROR")
        qs = r.get("quality_status", "UNKNOWN")
        qcolors = {"PASS": "#1b7f3a", "FAIL": "#b00020", "UNKNOWN": "#6b6b6b"}
        qtext = qs + ((" · " + ",".join(r.get("quality_codes") or [])) if r.get("quality_codes") else "")
        rows.append(f"<tr><td>{html.escape(str(r.get('id')))}</td>"
                    f"<td style='color:{colors.get(st, '#000')};font-weight:700'>{html.escape(st)}</td>"
                    f"<td style='color:{qcolors.get(qs, '#000')};font-weight:700'>{html.escape(qtext)}</td>"
                    f"<td>{details}</td></tr>")
    doc = ("<!doctype html><meta charset='utf-8'><title>Animation Regression</title>"
           "<style>body{font-family:system-ui,sans-serif;margin:24px}table{border-collapse:collapse;width:100%}"
           "td,th{border:1px solid #ddd;padding:8px;vertical-align:top;text-align:left}</style>"
           f"<h1>Animation Regression — {html.escape(str(report.get('status')))}</h1>"
           f"<p>run_id={html.escape(str(report.get('run_id')))} · {html.escape(str(report.get('blender_version')))}"
           f" · quality={html.escape(str(report.get('quality_counts')))}</p>"
           "<table><thead><tr><th>Case</th><th>Regression</th><th>Quality</th><th>Details</th></tr></thead><tbody>"
           + "".join(rows) + "</tbody></table>")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(doc, encoding="utf-8")


def _cmd_run(a):
    suite = load_suite(a.suite)
    report = run_suite(suite, Path(a.baseline_dir), Path(a.out).parent,
                       Path(a.asset_root) if a.asset_root else None, a.blender,
                       only=a.only.split(",") if a.only else None)
    _write(Path(a.out), report)
    export_visual_comparison(report, Path(a.out).with_suffix(".html"))
    for r in report["results"]:
        print(f"{r.get('status'):12s} {r.get('id')}"
              + (f" — {r.get('reason') or r.get('reasons') or ''}" if r.get('status') not in ('UNCHANGED', 'IMPROVED') else ""))
    print(f"ANIM_REGRESSION {report['status']} total={report['total']} counts={report['counts']} "
          f"quality={report.get('quality_counts')}")
    return 0 if report["ok"] else 2


def _cmd_record(a):
    suite = load_suite(a.suite)
    manifest = record_suite(suite, Path(a.baseline_dir),
                            Path(a.asset_root) if a.asset_root else None,
                            a.blender, a.note, force=a.force)
    print(f"BASELINE_RECORDED cases={len(manifest['cases'])} dir={a.baseline_dir}")
    return 0


def build_parser():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for name in ("run", "record"):
        q = sub.add_parser(name)
        q.add_argument("--suite", required=True)
        q.add_argument("--baseline-dir", required=True)
        q.add_argument("--asset-root", default="")
        q.add_argument("--blender", default=os.environ.get("BLENDER", "blender"))
        if name == "run":
            q.add_argument("--out", required=True)
            q.add_argument("--only", default="")
        else:
            q.add_argument("--note", required=True)
            q.add_argument("--force", action="store_true")
    return p


def main(argv=None):
    a = build_parser().parse_args(argv)
    if a.cmd == "run":
        return _cmd_run(a)
    return _cmd_record(a)


if __name__ == "__main__":
    raise SystemExit(main())
