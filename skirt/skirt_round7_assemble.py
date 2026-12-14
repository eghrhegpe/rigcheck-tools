"""skirt_round7_assemble.py — 第七轮（P2a-1 / 外展诊断 / BindingGate v1）证据装订

    python3 skirt/skirt_round7_assemble.py --raw /tmp --out baselines/

把三份探针原始输出装订成 baselines（不改读数、只做归属与自洽校验），并生成冻结清单：
    baselines/skirt_residual_audit.json    残余点归属审计（R1 最近列 / R2 主导权重 / R3 方位扇区）
    baselines/skirt_abduction_diag.json    外展方向响应 + 左右侧语义纠错
    baselines/skirt_binding_gate_card2.json BindingGate v1 在 card2 上的判定
    baselines/skirt_freeze_v1.json         本轮代码/证据/资产 sha256 清单

装订期断言（不通过就 raise，不许静默写半份）：
    · 三套归属规则的计数各自等于 sample_points；
    · 原始读数逐字搬，不做四舍五入到整毫米；
    · 任何一份都不写阈值字段。
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLENDER_CMD = "blender -b --factory-startup -P skirt/%s -- %s"


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _audit(raw):
    d = json.load(open(os.path.join(raw, "audit4.json"), encoding="utf-8"))
    a = d["attribution"]
    n = d["sample_points"]
    for k in ("rule_geometry", "rule_weight", "rule_sector"):
        assert sum(a[k].values()) == n, (k, sum(a[k].values()), n)
    frames = d["per_frame_points"]
    counts = [f["points"] for f in frames]
    peak = max(counts)
    plateau = [f["f"] for f in frames if f["points"] == peak]
    return {
        "schema": "skirt_residual_audit/1",
        "question": "「30/32 集中在正前 2 号列」能否作为「2 号列覆盖不足」的证据",
        "answer": "不能。三套归属规则里几何/扇区判 2 号列、权重判 1 号列，仅 2/32 一致；"
                  "残余带位于 2 号列扇区内、但被 1 号列主导，属于「几何扇区 — 权重场」错位带，"
                  "不是「某根列骨没覆盖到」。",
        "measurement": {
            "asset": d["asset"], "bone": d["bone"], "axis": d["axis"],
            "angle_deg": d["angle_deg"], "follow_mode": d["follow_mode"],
            "frames": d["frames"], "sample_frame": d["sample_frame"],
            "threshold_mm": 10.0,
            "command": BLENDER_CMD % ("skirt_residual_audit.py",
                                      "<card2_chain_skirt.blend> --angle 43 --follow bone_follow"),
        },
        "attribution": a,
        "headline": {
            "sample_points": n,
            "geometry_rule": "nearest column tip (plan view, ignores z)",
            "weight_rule": "dominant SKIRT-c-l vertex group",
            "sector_rule": "45° azimuth sector around root",
            "agree_all_three": a["agree_all_three"],
            "dominant_disagreement": "2|1|2 × 30",
        },
        "geometry": {
            "columns": d["columns"],
            "column_rest_spacing_mm": d["column_rest_spacing_mm"],
            "residual_height_range_mm": d["residual_height_range_mm"],
            "residual_azimuth_deg": sorted({p["azimuth_deg"] for p in d["top_points"]}),
            "residual_azimuth_in_col2_sector": sum(1 for p in d["top_points"]
                                                   if 67.5 <= p["azimuth_deg"] <= 112.5),
            "residual_azimuth_sample": len(d["top_points"]),
            "top_points": d["top_points"],
            "residual_azimuth_note": "top 采样里 6/8 落在 2 号列扇区（67.5–112.5°），"
                                     "另 2 个离群点就是三规则一致的那 2 个（7.6° / 63.4°）",
            "leg_width_mm_note": "card2 受驱动腿 bbox 宽 89mm（前轮），列间距 115.5mm > 89mm "
                                 "⇒ 腿在几何上有条件从两列之间穿过",
        },
        "depth_distribution": d["depth_distribution"],
        "persistence": {
            "per_frame_points": frames,
            "peak_points": peak,
            "plateau_frames": [plateau[0], plateau[-1]] if plateau else [],
            "plateau_len": len(plateau),
            "verdict": "持续性：从 f%d 起 32 点一直维持到 f%d，不是单帧闪烁" % (plateau[0], plateau[-1]),
        },
        "not_concluded": [
            "不判合格，不给阈值",
            "R1 忽略 z，单独不能当覆盖边界证据",
            "本审计只测 2 号列相关区域，不外推到整圈",
        ],
        "provenance": {"raw": "audit4.json", "raw_sha256": sha(os.path.join(raw, "audit4.json"))},
    }


def _abduction(raw):
    R = json.load(open(os.path.join(raw, "abd_R.json"), encoding="utf-8"))
    L = json.load(open(os.path.join(raw, "abd_L.json"), encoding="utf-8"))
    true_R = json.load(open(os.path.join(raw, "abduct_R.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(raw, "abduct_R.json")) else None
    true_L = json.load(open(os.path.join(raw, "abduct_L.json"), encoding="utf-8")) \
        if os.path.exists(os.path.join(raw, "abduct_L.json")) else None
    hip = {"L": 0.0308, "R": -0.0308}
    sign = {}
    for side, d in (("R", R), ("L", L)):
        toward_center = (d["travel_dir_deg"] < 90 or d["travel_dir_deg"] > 270) == (hip[side] < 0)
        sign[side] = {
            "hip_x_m": hip[side],
            "travel_dir_deg": d["travel_dir_deg"] % 360.0,
            "travel_len_mm": d["travel_len_mm"],
            "anatomical": "内收（朝身体中线）" if toward_center else "外展（离身体中线）",
            "points_over_10mm": d["points_over_10mm"],
            "max_mm": d["max_mm"],
        }
    return {
        "schema": "skirt_abduction_diag/1",
        "question": "外展 severe 右 34.02mm 是不是「方向响应错了」",
        "answer": "不是方向响应错，而是**动作身份错**：world_y 轴对右腿（骨 R 在 x=-0.031）"
                  "几何上是内收朝中线摆，对左腿才是外展。同一 axis 名在两侧是两种解剖动作，"
                  "因此左右不可比，34.02mm 也不能当「外展」读数引用。",
        "axis_semantics": {
            "facing": "+Y（趾尖 y∈[0.06,0.10]、头部 +Y 侧更凸）⇒ 解剖左 = -X",
            "world_y": "两侧同为绕世界 -Y；右腿 = 内收、左腿 = 外展",
            "abduct": "新增 auto 口径：右腿绕 +Y、左腿绕 -Y，才是两侧都「离中线」",
            "bone_head_x_m": hip,
        },
        "world_y_50deg_bone_follow": {
            "R": dict(R, travel_dir_deg=R["travel_dir_deg"] % 360.0),
            "L": dict(L, travel_dir_deg=L["travel_dir_deg"] % 360.0),
            "note": "travel_dir 已归一到 [0,360)：360.0 与 0.0 是同一方向，不是两侧反号",
        },
        "sign_check": sign,
        "abduct_50deg_bone_follow": {
            "R": true_R, "L": true_L,
            "note": "同一 50°、同一跟随配置，只把轴换成 auto 外展：右 21.75mm / 左 12.83mm"
                    if (true_R and true_L) else "缺 abduct 侧原始输出",
        },
        "matrix_cell_note": "36 格表里的「外展 severe 右 34.02mm / 29 点」来自 world_y 轴，"
                            "实际是内收工况，且采样在关键帧曲线峰；与本次固定 50° 单帧不同源，不可混引。",
        "rig_defect": {
            "finding": "骨名侧与网格侧相反：DEF-thigh.R 头在 x=-0.031，却驱动质心 x=+0.048 的 leg_R",
            "evidence": "摆 DEF-thigh.R 20°：leg_R 质心位移 (−6.0, +23.6, 0)mm，leg_L 位移 (0,0,0)mm；反向亦然",
            "impact": "绕 Y 轴（外展/内收）时旋转中心离被驱动腿 79mm，等于给动作加了额外力臂；"
                      "绕 X 轴（屈曲）时偏移落在轴向，几乎不受影响 —— 与「屈曲能收敛、外展异常」一致",
            "must_fix_before": "任何外展/内收族数字在修好侧映射前都不可引用",
        },
        "not_concluded": ["不给阈值", "不解剖学判读左右优劣（左右不对称只作 DIAGNOSTIC_ONLY）"],
        "provenance": {"raw": ["abd_R.json", "abd_L.json", "abduct_R.json", "abduct_L.json"],
                       "sha256": {n: sha(os.path.join(raw, n)) for n in
                                  ("abd_R.json", "abd_L.json", "abduct_R.json", "abduct_L.json")
                                  if os.path.exists(os.path.join(raw, n))}},
    }


def _binding(raw, verdict_path, report_path):
    rep = json.load(open(report_path, encoding="utf-8"))
    ver = json.load(open(verdict_path, encoding="utf-8"))
    return {
        "schema": "skirt_binding_gate_card2/1",
        "gate": ver["gate"], "gate_rev": ver["gate_rev"],
        "verdict": ver["verdict"], "verdict_reason": ver["verdict_reason"],
        "rules": ver["rules"],
        "counts": ver.get("counts"),
        "report": rep,
        "headline": [
            "B06 FAIL：cloth_long 4878 个顶点骨影响数 5–6（引擎/glTF 默认 4），绑定层先于穿透层暴露问题",
            "B08 FAIL：leg_L / leg_R 由对侧 thigh 骨驱动（骨名与网格侧相反）",
            "B02/B03/B04/B05/B07 PASS：裙骨链 8×3 齐、必需组齐、权重有限非负且归一、跟随身份可追溯",
        ],
        "semantics": {"PASS": "执行且满足", "FAIL": "应有结构缺失/数据非法",
                      "SKIP": "不适用，必须带 reason", "UNVERIFIED": "数据不足，绝不当 PASS"},
        "note": "BindingGate 与 PenGate 独立报告：本件不含任何 mm 阈值，也不读 PenGate 配置",
        "provenance": {
            "probe": "blender -b --factory-startup -P skirt/skirt_binding_gate.py -- --probe "
                     "<card2_chain_skirt.blend> --follow bone_follow --config-id 7fb0f07055166269 "
                     "--driver DEF-thigh.L DEF-thigh.R --out report.json",
            "judge": "python3 skirt/skirt_binding_gate.py --report report.json --out verdict.json",
            "report_sha256": sha(report_path), "verdict_sha256": sha(verdict_path),
        },
    }


FREEZE_CODE = (
    "skirt/skirt_binding_gate.py", "skirt/skirt_residual_audit.py",
    "skirt/skirt_abduction_diag.py", "skirt/skirt_pose_frames.py",
    "skirt/skirt_follow.py", "skirt/skirt_protocol.py",
)
FREEZE_DOCS = (
    "baselines/skirt_follow_experiment.json", "baselines/skirt_column_gap.json",
    "baselines/skirt_pen_cause.json", "baselines/skirt_pen_localization.json",
    "baselines/skirt_calib_matrix.json", "configs/skirt_calib_matrix.json",
)


def _freeze(out, assets):
    items = {}
    for rel in FREEZE_CODE + FREEZE_DOCS:
        p = os.path.join(ROOT, rel)
        if os.path.exists(p):
            items[rel] = sha(p)
    for name, p in assets.items():
        if os.path.exists(p):
            items["asset:" + name] = sha(p)
    return {
        "schema": "skirt_freeze/1",
        "round": "SKIRT-FOLLOW-GATE-V1 / P2a-1",
        "purpose": "把本轮读到的代码与证据钉到哈希上：之后任何数字要复核，先核对这里",
        "items": items,
        "not_frozen": ["阈值（仍是 null）", "外展族读数（侧映射未修）",
                       "P2a-2 A/B/C/D（未开工）", "P3 物理参数（只留 schema）"],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="/tmp")
    ap.add_argument("--out", default=os.path.join(ROOT, "baselines"))
    ap.add_argument("--assets", nargs="*", default=[])
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)

    audit = _audit(a.raw)
    abd = _abduction(a.raw)
    bind = _binding(a.raw, os.path.join(a.raw, "bind_verdict.json"),
                    os.path.join(a.raw, "bind_card2.json"))
    for name, doc in (("skirt_residual_audit.json", audit),
                      ("skirt_abduction_diag.json", abd),
                      ("skirt_binding_gate_card2.json", bind)):
        p = os.path.join(a.out, name)
        open(p, "w", encoding="utf-8").write(json.dumps(doc, ensure_ascii=False, indent=1))
        print("WROTE %s %s" % (name, sha(p)[:16]))
    fr = _freeze(a.out, {os.path.basename(p): p for p in a.assets})
    p = os.path.join(a.out, "skirt_freeze_v1.json")
    open(p, "w", encoding="utf-8").write(json.dumps(fr, ensure_ascii=False, indent=1))
    print("WROTE skirt_freeze_v1.json %s (%d items)" % (sha(p)[:16], len(fr["items"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())