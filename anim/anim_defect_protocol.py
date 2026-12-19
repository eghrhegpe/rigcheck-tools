# -*- coding: utf-8 -*-
"""anim_defect_protocol.py — 缺陷注入协议、独立物理 Oracle 与检测灵敏度分析（纯 Python）。

本模块故意不导入 bpy / anim_action_eval / measure_edge_metrics：
  - Oracle 只根据夹具的物理定义（rest 长度 + 每帧实际长度）计算真值；
  - 检测判定只比较现有工具落盘的 JSON 与 Oracle，不调用任何被测试算法；
  - 故障注入实验的统计（召回、误报、定位、最小检出幅度、单调性）集中在此处，
    供 `tools/gate/anim_defect_sweep.py` 与纯逻辑测试复用。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass
class DefectCase:
    """一条声明式缺陷注入用例（字段与设计评审协议一致）。"""

    id: str
    fixture: str
    injector: str
    parameters: dict = field(default_factory=dict)
    expected_detectors: list[str] = field(default_factory=lambda: ["anim_probe", "anim_defect_export"])
    expected_codes: list[str] = field(default_factory=lambda: ["EDGE_OVER_GATE"])
    affected_region: str = "edge:Bone"
    affected_frames: list[int] = field(default_factory=list)
    invariant_metrics: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def oracle_edge_facts(rest_mm: float, posed_by_frame: dict[int, float]) -> dict:
    """独立物理真值：只用长度差与比值本身，不依赖项目检测实现。"""
    rows = []
    for frame, posed_mm in sorted(posed_by_frame.items()):
        delta = abs(float(posed_mm) - float(rest_mm))
        rows.append({
            "frame": int(frame),
            "delta_mm": delta,
            "signed_delta_mm": float(posed_mm) - float(rest_mm),
            "ratio": float(posed_mm) / float(rest_mm) if rest_mm else 1.0,
        })
    worst = max(rows, key=lambda r: r["delta_mm"]) if rows else None
    has_defect = bool(worst and worst["delta_mm"] > 0.0)
    return {
        "defect_present": has_defect,
        "worst_action_frame": worst["frame"] if has_defect else None,
        "max_delta_mm": worst["delta_mm"] if worst else 0.0,
        "max_ratio": max((r["ratio"] for r in rows), default=1.0),
        "per_frame": rows,
    }


def single_frame_spike_truth(rest_mm: float = 100.0, amplitude_mm: float = 20.0,
                             spike_frame: int = 3, frame_count: int = 5) -> dict:
    posed = {f: float(rest_mm) + (float(amplitude_mm) if f == spike_frame else 0.0)
             for f in range(1, frame_count + 1)}
    return oracle_edge_facts(rest_mm, posed)


def single_frame_spike_case(amplitude_mm: float = 20.0, rest_mm: float = 100.0,
                            spike_frame: int = 3, frame_count: int = 5) -> DefectCase:
    """构造单帧尖峰缺陷声明；id 带有幅度以便一条扫描里逐条追溯。"""
    amp_tag = ("%g" % float(amplitude_mm)).replace("-", "m").replace(".", "p")
    return DefectCase(
        id=f"anim.single_frame_spike.{amp_tag}mm",
        fixture="synthetic_single_bone",
        injector="single_frame_edge_spike",
        parameters={
            "rest_mm": float(rest_mm),
            "amplitude_mm": float(amplitude_mm),
            "spike_frame": int(spike_frame),
            "frame_count": int(frame_count),
        },
        expected_detectors=["anim_probe", "anim_defect_export"],
        expected_codes=["EDGE_OVER_GATE"],
        affected_region="edge:Bone",
        affected_frames=[int(spike_frame)] if amplitude_mm > 0 else [],
        invariant_metrics=["non_spike_frames_zero_deform", "only_single_frame_over_gate"],
    )


def _probe_reading(probe_doc: dict, action: str) -> dict:
    frames = [f for f in (probe_doc.get("frames") or []) if f.get("action") == action]
    summaries = [s for s in (probe_doc.get("edge_summary") or []) if s.get("action") == action]
    if not frames or not summaries:
        return {"status": "UNTESTED", "reason": "probe_action_missing"}
    worst = max(frames, key=lambda f: float(f.get("max_mm", 0.0)))
    over = int(summaries[0].get("edges_over_gate", 0) or 0)
    over_frames = [int(f["frame"]) for f in frames if int(f.get("over", 0) or 0) > 0]
    return {
        "status": "OK",
        "detected": over > 0,
        "worst_frame": int(worst["frame"]),
        "worst_mm": float(worst.get("max_mm", 0.0)),
        "edges_over_gate": over,
        "over_frames": over_frames,
        "gate_mm": float(probe_doc.get("gate_mm", 0.0) or 0.0),
    }


def _defect_reading(defect_doc: dict, action: str) -> dict:
    summary = (defect_doc.get("action_summary") or {}).get(action)
    if not isinstance(summary, dict):
        return {"status": "UNTESTED", "reason": "defect_action_missing"}
    poses = [p for p in (defect_doc.get("poses") or []) if p.get("action") == action]
    return {
        "status": "OK",
        "detected": int(summary.get("over_frames", 0) or 0) > 0,
        "worst_frame": summary.get("worst_frame"),
        "worst_mm": float(summary.get("worst_mm", 0.0) or 0.0),
        "over_frames": int(summary.get("over_frames", 0) or 0),
        "over_pose_frames": sorted(int(p["frame"]) for p in poses if int(p.get("over", 0) or 0) > 0),
        "gate_mm": float(defect_doc.get("gate_mm", 0.0) or 0.0),
    }


def evaluate_detection(truth: dict, probe_doc: dict | None, defect_doc: dict | None,
                       action: str = "spike", tol_mm: float = 0.05) -> dict:
    """把两个现有检测器的读数对照独立 Oracle，输出召回/定位/幅度误差证据。"""
    detectors = {}
    dets = {"anim_probe": (probe_doc, _probe_reading),
            "anim_defect_export": (defect_doc, _defect_reading)}
    defect_present = bool(truth.get("defect_present"))
    truth_frame = truth.get("worst_action_frame")
    truth_mm = float(truth.get("max_delta_mm", 0.0) or 0.0)
    for name, (doc, reader) in dets.items():
        if not isinstance(doc, dict):
            detectors[name] = {"status": "ERROR", "reason": "document_missing", "detected": None}
            continue
        rd = reader(doc, action)
        if rd.get("status") != "OK":
            detectors[name] = rd
            continue
        detected = bool(rd["detected"])
        out = {**rd, "truth_defect_present": defect_present,
               "truth_worst_frame": truth_frame, "truth_max_delta_mm": truth_mm}
        if not defect_present:
            out["correct"] = not detected
            out["false_positive"] = detected
            out["localization_ok"] = None if not detected else False
            out["magnitude_error_mm"] = None
        else:
            out["false_positive"] = False
            out["localization_ok"] = bool(detected and rd["worst_frame"] == truth_frame)
            out["magnitude_error_mm"] = abs(float(rd["worst_mm"]) - truth_mm)
            out["magnitude_ok"] = out["magnitude_error_mm"] <= tol_mm
            out["correct"] = bool(detected and out["localization_ok"] and out["magnitude_ok"])
        detectors[name] = out
    return {"action": action, "truth": truth, "detectors": detectors}


def analyze_detection_curve(rows: list[dict], detector: str) -> dict:
    """对幅度扫描做统计；不强制假设检测结果随幅度单调。"""
    ordered = sorted(rows, key=lambda r: float(r.get("amplitude_mm", 0.0)))
    positive, clean = [], []
    for r in ordered:
        amp = float(r.get("amplitude_mm", 0.0))
        rd = ((r.get("detection") or {}).get("detectors") or {}).get(detector) or {}
        rec = {"amplitude_mm": amp, "detected": bool(rd.get("detected")),
               "status": rd.get("status"),
               "correct": rd.get("correct"), "localization_ok": rd.get("localization_ok"),
               "magnitude_error_mm": rd.get("magnitude_error_mm")}
        (positive if amp > 0 else clean).append(rec)
    detected_pos = [x for x in positive if x["detected"] and x["status"] == "OK"]
    untested = 0
    for x in ordered:
        rd = ((x.get("detection") or {}).get("detectors") or {}).get(detector) or {}
        if rd.get("status") in ("UNTESTED", "ERROR"):
            untested += 1
    sequence = [x["detected"] for x in positive]
    monotonic = all(not sequence[i] or sequence[i + 1] for i in range(len(sequence) - 1))
    correct_pos = [x for x in positive if x["correct"] is True]
    loc_pos = [x for x in detected_pos if x["localization_ok"] is True]
    mag_errs = [x["magnitude_error_mm"] for x in detected_pos if x["magnitude_error_mm"] is not None]
    return {
        "detector": detector,
        "clean_amplitudes": len(clean),
        "false_positive_clean": any(x["detected"] for x in clean),
        "positive_amplitudes": len(positive),
        "detected_positive": len(detected_pos),
        "recall": round(len(detected_pos) / len(positive), 4) if positive else None,
        "correct_positive": len(correct_pos),
        "exact_match_rate": round(len(correct_pos) / len(positive), 4) if positive else None,
        "localization_accuracy": round(len(loc_pos) / len(detected_pos), 4) if detected_pos else None,
        "max_magnitude_error_mm": round(max(mag_errs), 4) if mag_errs else None,
        "min_detected_mm": min((x["amplitude_mm"] for x in detected_pos), default=None),
        "monotonic": monotonic,
        "untested": untested,
        "detection_sequence": [
            {"amplitude_mm": x["amplitude_mm"], "detected": x["detected"]} for x in positive
        ],
    }


def summarize_sweep(rows: list[dict], detectors: list[str]) -> dict:
    return {name: analyze_detection_curve(rows, name) for name in detectors}


# ---------------------------------------------------------------------------
# 判定层缺陷注入：不改动资产，直接把“缺陷后的指标”喂给现有纯函数判据，
# 验证每条已知缺陷都会命中预期代码、且不误伤其他规则。
# ---------------------------------------------------------------------------
CLIP_BASE_METRICS = {
    "rom": {"L": 42.0, "R": 42.0},
    "bob": 0.014,
    "head_disp": 0.017,
    "stride": 0.26,
    "phase_corr": -0.9,
    "knee_fwd": 0.045,
    "stance_knee": {"L": 30.0, "R": 30.0},
    "slip": {"L": 0.0, "R": 0.0},
    "foot_minz": {"L": 0.0, "R": 0.0},
    "jerk": 8.0,
    "p99": 1.10,
}

CLIP_DEFECT_CASES = [
    {"id": "anim.clip.frozen", "injector": "metrics.freeze_character",
     "mutate": {"rom": {"L": 0.0, "R": 0.0}, "bob": 0.0, "head_disp": 0.0},
     "expected_code": "FROZEN", "expected_rule": "frozen"},
    {"id": "anim.clip.wrong_phase", "injector": "metrics.inphase_legs",
     "mutate": {"phase_corr": 0.8}, "expected_code": "WRONG_PHASE", "expected_rule": "wrong_phase"},
    {"id": "anim.clip.knee_behind", "injector": "metrics.flip_knee",
     "mutate": {"knee_fwd": -0.02}, "expected_code": "KNEE_BEHIND", "expected_rule": "knee_behind"},
    {"id": "anim.clip.foot_slip", "injector": "metrics.slide_support_foot",
     "mutate": {"slip": {"L": 10.0, "R": 0.0}},
     "expected_code": "FOOT_SLIP", "expected_rule": "foot_slip"},
    {"id": "anim.clip.float", "injector": "metrics.lift_support_foot",
     "mutate": {"foot_minz": {"L": 0.010, "R": 0.010}},
     "expected_code": "FLOAT", "expected_rule": "float"},
    {"id": "anim.clip.jerk", "injector": "metrics.single_frame_knee_spike",
     "mutate": {"jerk": 20.0}, "expected_code": "JERK", "expected_rule": "jerk"},
    {"id": "anim.clip.mesh_gate", "injector": "metrics.over_stretch_mesh",
     "mutate": {"p99": 1.30}, "expected_code": "GATE", "expected_rule": "mesh_gate"},
]

PLAYBACK_BASE = {"leg_mm": 50.0, "arm_mm": 30.0, "has_leg_channels": True, "foot_swing": 50.0}
PLAYBACK_DEFECT_CASES = [
    {"id": "anim.playback.dead", "injector": "playback.freeze_all",
     "mutate": {"leg_mm": 0.0, "arm_mm": 0.0, "foot_swing": 0.0}, "expected_code": "DEAD"},
    {"id": "anim.playback.arms_only", "injector": "playback.freeze_legs",
     "mutate": {"leg_mm": 0.0, "foot_swing": 0.0}, "expected_code": "ARMS_ONLY"},
    {"id": "anim.playback.no_lift", "injector": "playback.slide_legs",
     "mutate": {"leg_mm": 20.0, "foot_swing": 0.0}, "expected_code": "NO_LIFT"},
    {"id": "anim.playback.idle_no_leg", "injector": "playback.arm_only_no_leg_channels",
     "mutate": {"leg_mm": 0.0, "has_leg_channels": False, "foot_swing": 0.0},
     "expected_code": "PLAYS"},
]

PLAYBACK_FIXTURE_EXPECTED = {
    "clean_play": "PLAYS",
    "dead": "DEAD",
    "arms_only": "ARMS_ONLY",
    "no_lift": "NO_LIFT",
    "no_bind": "NO_BIND",
}


def _mutate(base: dict, patch: dict) -> dict:
    out = {}
    for k, v in base.items():
        out[k] = dict(v) if isinstance(v, dict) else v
    for k, v in patch.items():
        out[k] = dict(v) if isinstance(v, dict) else v
    return out


def run_protocol_matrix() -> dict:
    """跑 criteria 判定层与 playback 判定层的缺陷注入矩阵（纯逻辑）。"""
    from anim import anim_verdict
    from anim import anim_playback

    clean = anim_verdict.decide(**{**_mutate(CLIP_BASE_METRICS, {}), "rom": dict(CLIP_BASE_METRICS["rom"]),
                                    "stance_knee": dict(CLIP_BASE_METRICS["stance_knee"]),
                                    "slip": dict(CLIP_BASE_METRICS["slip"]),
                                    "foot_minz": dict(CLIP_BASE_METRICS["foot_minz"])})
    criteria_rows = [{
        "id": "anim.clip.clean", "detector": "anim_verdict", "injector": "none",
        "expected_code": "OK", "observed_code": clean["verdict"],
        "detected": clean["verdict"] == "OK",
        "violated_rules": [r["id"] for r in clean["rows"] if r.get("violated")],
        "clean_passed": clean["verdict"] == "OK",
    }]
    for case in CLIP_DEFECT_CASES:
        m = _mutate(CLIP_BASE_METRICS, case["mutate"])
        ev = anim_verdict.decide(**m)
        violated = [r["id"] for r in ev["rows"] if r.get("violated")]
        criteria_rows.append({
            "id": case["id"], "detector": "anim_verdict", "injector": case["injector"],
            "params": case["mutate"], "expected_code": case["expected_code"],
            "observed_code": ev["verdict"], "violated_rules": violated,
            "detected": ev["verdict"] == case["expected_code"],
            "unrelated_rules_stable": violated == [case["expected_rule"]],
        })

    base_v = anim_playback.verdict(**PLAYBACK_BASE)
    playback_rows = [{
        "id": "anim.playback.clean", "detector": "anim_playback.verdict",
        "injector": "none", "expected_code": "PLAYS", "observed_code": base_v,
        "detected": base_v == "PLAYS",
    }]
    for case in PLAYBACK_DEFECT_CASES:
        p = _mutate(PLAYBACK_BASE, case["mutate"])
        v = anim_playback.verdict(**p)
        playback_rows.append({
            "id": case["id"], "detector": "anim_playback.verdict", "injector": case["injector"],
            "params": case["mutate"], "expected_code": case["expected_code"],
            "observed_code": v, "detected": v == case["expected_code"],
        })
    return {"criteria": criteria_rows, "playback_pure": playback_rows}


def evaluate_playback_report(doc: dict) -> list[dict]:
    """对照合成 playback 夹具的 Blender 实测报告，验证注入动作被正确判出。"""
    clips = {c.get("name"): c for c in (doc.get("clips") or []) if isinstance(c, dict)}
    rows = []
    for name, expected in PLAYBACK_FIXTURE_EXPECTED.items():
        rec = clips.get(name)
        if rec is None:
            rows.append({"id": f"anim.playback_fixture.{name}", "expected_code": expected,
                         "observed_code": None, "status": "UNTESTED",
                         "detected": None, "evidence": None})
            continue
        observed = rec.get("verdict")
        row = {
            "id": f"anim.playback_fixture.{name}", "expected_code": expected,
            "observed_code": observed, "status": "OK", "detected": observed == expected,
            "evidence": {k: rec.get(k) for k in ("leg_mm", "arm_mm", "foot_swing_mm",
                                                  "leg_channels", "frames")},
        }
        if name == "clean_play":
            row["unrelated_metrics_stable"] = (rec.get("leg_mm", 0) > 1.0
                                               and rec.get("arm_mm", 0) > 1.0
                                               and (rec.get("foot_swing_mm") or 0) >= 5.0)
        rows.append(row)
    return rows
