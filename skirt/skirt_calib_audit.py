"""skirt_calib_audit.py — 标定证据的资格审计（纯 python，不 import bpy）

分工刻意写死：
  `PenGate.judge()` 判「这档读数超没超线」；
  本模块判「这批证据够不够格去谈线」。
两者不许互相顶替——`judge()` 返回 UNVERIFIED 的原因可能是阈值未标定，也可能是样本不足；
反过来，样本凑够也不代表某个资产就该判通过。

四层结构（对标 2026-12-14 裁决）：
  L1 资产身份/独立性  → classify_asset_independence
  L2 采样协议        → skirt_protocol（family / protocol 两级指纹）
  L3 测量            → 由 skirt_calib_matrix 调同一个 measurements 实现
  L4 证据与评审      → assess_readiness / analyze_direction_asymmetry / 标签校验

状态机（不是 PASS/FAIL）：
  INSUFFICIENT_EVIDENCE → READY_FOR_REVIEW → CALIBRATED（阈值才有数字）
  出现新资产分布或协议变化 → REVIEW_REQUIRED（原标定保留，只是要重评适用范围）
"""
INDEPENDENT = "INDEPENDENT"
SAME_GEOMETRY = "SAME_GEOMETRY"
SAME_DERIVATIVE = "SAME_DERIVATIVE"
OTHER_SKELETON = "OTHER_SKELETON"
UNKNOWN = "UNKNOWN"
MISSING = "MISSING"

INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
READY = "READY_FOR_REVIEW"
CALIBRATED = "CALIBRATED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"

LABEL_VALUES = ("acceptable", "unacceptable", "needs_review")
CELL_LABEL_KEYS = ("initial_fit", "animation_result", "review_status", "reason")


def classify_asset_independence(asset, registry):
    """返回 (状态, 理由)。只有 INDEPENDENT 才计入覆盖率。

    判据是**指纹**，不是名字/顶点数：同文件哈希、同网格指纹 → SAME_GEOMETRY；
    声明了同一 source_geometry_id → SAME_DERIVATIVE；骨架体系不符 → OTHER_SKELETON；
    指纹缺失或无法判断派生关系 → UNKNOWN（人工复核后才可计入）。
    """
    if not asset.get("exists", True):
        return MISSING, "文件不可访问"
    if not asset.get("skeleton_signature"):
        return UNKNOWN, "缺骨架指纹，无法判断是否同一体系"
    if asset["skeleton_signature"] != registry.get("target_skeleton"):
        return OTHER_SKELETON, "骨架指纹 %s ≠ 目标 %s" % (
            asset["skeleton_signature"], registry.get("target_skeleton"))
    for known in registry.get("assets", []):
        if known.get("asset_id") == asset.get("asset_id"):
            known = {}
        if asset.get("file_sha256") and asset["file_sha256"] == known.get("file_sha256") \
                and asset.get("asset_id") != known.get("asset_id"):
            return SAME_GEOMETRY, "与 %s 文件哈希相同" % known.get("asset_id")
        if asset.get("mesh_fingerprint") and asset["mesh_fingerprint"] == known.get("mesh_fingerprint") \
                and asset.get("asset_id") != known.get("asset_id"):
            return SAME_GEOMETRY, "与 %s 网格指纹相同（改名/重存副本）" % known.get("asset_id")
        if asset.get("source_geometry_id") and asset["source_geometry_id"] == known.get("source_geometry_id"):
            return SAME_DERIVATIVE, "与 %s 同一派生来源 %s" % (
                known.get("asset_id"), asset["source_geometry_id"])
    if not asset.get("mesh_fingerprint"):
        return UNKNOWN, "缺网格指纹：无法排除重复几何"
    return INDEPENDENT, "指纹与既有资产均不重复"


def validate_pose_coverage(cells, pose_classes=("mild", "medium", "severe"),
                           directions=("left", "right")):
    """四档覆盖：rest 由 reference 单独记，运动格必须 3 档 × 双侧齐全。"""
    have = {(c.get("pose_class"), c.get("direction")) for c in cells}
    missing = ["%s/%s" % (p, d) for p in pose_classes for d in directions if (p, d) not in have]
    dup = len(cells) - len(have)
    return {"expected": len(pose_classes) * len(directions),
            "measured": len(have), "missing": missing,
            "duplicates": dup, "ok": not missing and dup == 0}


def validate_cell_label(label):
    """姿势单元标签：initial_fit / animation_result 分开，且必须人工审查过。"""
    if not isinstance(label, dict):
        return ["缺姿势单元标签"]
    errs = [k for k in CELL_LABEL_KEYS if not label.get(k)]
    for k in ("initial_fit", "animation_result"):
        if label.get(k) and label[k] not in LABEL_VALUES:
            errs.append("%s 取值非法：%r" % (k, label[k]))
    if label.get("review_status") and label["review_status"] != "human_reviewed":
        errs.append("review_status 必须是 human_reviewed（数字不能代替人判）")
    return errs


def analyze_direction_asymmetry(cells):
    """左右不对称诊断：只报差异，不参与 PASS/FAIL，也不新增 asymmetry 阈值。"""
    out = []
    for pose in ("mild", "medium", "severe"):
        left = next((c for c in cells if c.get("pose_class") == pose and c.get("direction") == "left"), None)
        right = next((c for c in cells if c.get("pose_class") == pose and c.get("direction") == "right"), None)
        if not left or not right:
            out.append({"pose_class": pose, "status": "INCOMPLETE"})
            continue
        out.append({
            "pose_class": pose,
            "left_delta_mm": left.get("delta_mm"), "right_delta_mm": right.get("delta_mm"),
            "delta_difference_mm": round((right.get("delta_mm") or 0) - (left.get("delta_mm") or 0), 3),
            "left_peak_frame": left.get("peak_frame"), "right_peak_frame": right.get("peak_frame"),
            "left_max_points": left.get("max_point_count", left.get("max_points")),
            "right_max_points": right.get("max_point_count", right.get("max_points")),
            "status": "DIAGNOSTIC_ONLY",
        })
    return out


def assess_readiness(matrix, config, gate_status=None):
    """资格审计 → 报告。阈值状态由 PenGate 另给，这里只判「证据够不够」。"""
    reg = matrix.get("registry", {})
    minimum = int(config.get("min_assets_for_calibration", 5))
    indep, rejected = [], []
    for a in matrix.get("assets", []):
        cls, why = classify_asset_independence(a, reg)
        (indep if cls == INDEPENDENT else rejected).append(
            a["asset_id"] if cls == INDEPENDENT else {"asset_id": a["asset_id"], "reason": why, "class": cls})

    pose_cov, label_cov, ref_fail = {}, {}, []
    for aid in indep:
        asset = next(a for a in matrix["assets"] if a["asset_id"] == aid)
        pose_cov[aid] = validate_pose_coverage(asset.get("cells", []))
        missing_labels = []
        for c in asset.get("cells", []):
            errs = validate_cell_label(c.get("quality_label"))
            if errs:
                missing_labels.append("%s/%s: %s" % (c.get("pose_class"), c.get("direction"), "; ".join(errs)))
        if not asset.get("quality_label"):
            missing_labels.insert(0, "资产级标签缺失")
        label_cov[aid] = {"ok": not missing_labels, "issues": missing_labels}
        ref = asset.get("reference") or {}
        if not ref.get("consistent"):
            ref_fail.append({"asset_id": aid, "reason": ref.get("note") or "reference 未通过校验"})

    fams = {c.get("protocol", {}).get("family_id") for a in matrix.get("assets", [])
            for c in a.get("cells", []) if c.get("protocol")}
    fams |= {a.get("reference", {}).get("protocol", {}).get("family_id")
             for a in matrix.get("assets", []) if a.get("reference", {}).get("protocol")}
    fams.discard(None)
    protocol_mismatches = [] if len(fams) <= 1 else [{"families": sorted(fams)}]

    ok = (len(indep) >= minimum
          and all(v["ok"] for v in pose_cov.values())
          and all(v["ok"] for v in label_cov.values())
          and not protocol_mismatches and not ref_fail)
    if gate_status == CALIBRATED and not ok:
        status = REVIEW_REQUIRED
    elif gate_status == CALIBRATED and ok:
        status = CALIBRATED
    else:
        status = READY if ok else INSUFFICIENT
    return {
        "assets_sampled": len(indep),
        "assets_required": minimum,
        "independent_assets": indep,
        "rejected_assets": rejected,
        "pose_coverage": pose_cov,
        "quality_label_coverage": label_cov,
        "protocol_families": sorted(fams),
        "protocol_mismatches": protocol_mismatches,
        "reference_failures": ref_fail,
        "calibration_status": status,
        "status_note": {
            INSUFFICIENT: "证据不足：资产/姿势/标签/协议任一不齐，保持 UNVERIFIED。",
            READY: "采样覆盖与标签齐备，可进入人工质量评审；阈值仍未标定。",
            CALIBRATED: "阈值已标定且有标签支撑。",
            REVIEW_REQUIRED: "原标定保留，但出现新资产分布或协议变化，需重评适用范围。",
        }[status],
    }
