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
GEOMETRY_DISTINCT = "GEOMETRY_DISTINCT"   # 几何指纹与既有资产都不同（不等于来源独立）
INDEPENDENT = "INDEPENDENT"               # 几何不同 + 来源已人工核验
SAME_FILE = "SAME_FILE"                   # 文件哈希相同
SAME_GEOMETRY = "SAME_GEOMETRY"           # 网格指纹相同（改名/重存）
SAME_DERIVATIVE = "SAME_DERIVATIVE"       # 声明同一 source_geometry_id
OTHER_SKELETON = "OTHER_SKELETON"
PROVENANCE_UNKNOWN = "PROVENANCE_UNKNOWN"
UNKNOWN = "UNKNOWN"
MISSING = "MISSING"

INSUFFICIENT = "INSUFFICIENT_EVIDENCE"
READY = "READY_FOR_REVIEW"
CALIBRATED = "CALIBRATED"
REVIEW_REQUIRED = "REVIEW_REQUIRED"

LABEL_VALUES = ("acceptable", "unacceptable", "needs_review")
CELL_LABEL_KEYS = ("initial_fit", "animation_result", "review_status", "reason")


def classify_asset_independence(asset, registry):
    """返回 (几何状态, 来源状态, 理由)。**只有来源核验过的 INDEPENDENT 计入五件。**

    2026-12-14 第三轮裁决：几何不同 ≠ 来源独立。
      GEOMETRY_DISTINCT —— 文件/网格指纹与既有资产都不同，但来源关系未知；
      PROVENANCE_UNKNOWN —— 来源缺证据（source_geometry_id 为 null 也算），须人判；
      INDEPENDENT —— 几何不同 + provenance_status=human_verified + 有 provenance_evidence。
    同文件 → SAME_FILE；同网格 → SAME_GEOMETRY；同 source_geometry_id → SAME_DERIVATIVE；
    骨架体系不符 → OTHER_SKELETON。禁止用顶点数/名字/生成时间推断来源独立。
    """
    if not asset.get("exists", True):
        return MISSING, MISSING, "文件不可访问"
    if not asset.get("skeleton_signature"):
        return UNKNOWN, PROVENANCE_UNKNOWN, "缺骨架指纹，无法判断是否同一体系"
    if asset["skeleton_signature"] != registry.get("target_skeleton"):
        return OTHER_SKELETON, OTHER_SKELETON, "骨架指纹 %s ≠ 目标 %s" % (
            asset["skeleton_signature"], registry.get("target_skeleton"))
    for known in registry.get("assets", []):
        if known.get("asset_id") == asset.get("asset_id"):
            continue
        if asset.get("file_sha256") and asset["file_sha256"] == known.get("file_sha256"):
            return SAME_FILE, SAME_FILE, "与 %s 文件哈希相同" % known.get("asset_id")
        if asset.get("mesh_fingerprint") and asset["mesh_fingerprint"] == known.get("mesh_fingerprint"):
            return SAME_GEOMETRY, SAME_GEOMETRY, "与 %s 网格指纹相同（改名/重存副本）" % known.get("asset_id")
        if asset.get("source_geometry_id") and asset["source_geometry_id"] == known.get("source_geometry_id"):
            return SAME_DERIVATIVE, SAME_DERIVATIVE, "与 %s 同一派生来源 %s" % (
                known.get("asset_id"), asset["source_geometry_id"])
    if not asset.get("mesh_fingerprint"):
        return UNKNOWN, PROVENANCE_UNKNOWN, "缺网格指纹：无法排除重复几何"
    geom = GEOMETRY_DISTINCT
    if asset.get("source_geometry_id") is None:
        return geom, PROVENANCE_UNKNOWN, "几何不同，但 source_geometry_id 未声明：来源关系无证据"
    if asset.get("provenance_status") != "human_verified":
        return geom, PROVENANCE_UNKNOWN, "几何不同，但来源未人工核验（provenance_status=%r）" % (
            asset.get("provenance_status"))
    if not asset.get("provenance_evidence"):
        return geom, PROVENANCE_UNKNOWN, "几何不同，但缺 provenance_evidence：不许凭坐标/时间推断独立来源"
    return geom, INDEPENDENT, "几何不同 + 来源已核验（%s）" % str(asset["provenance_evidence"])[:80]


def validate_pose_coverage(cells, pose_classes=("mild", "medium", "severe"),
                           directions=("left", "right"), motion_family=None):
    """覆盖检查：rest 由 reference 单独记；运动格按 (运动类别, 档位, 方向) 三键齐全。

    `motion_family` 给定时只查该类；不给就按 cells 里出现的类别逐个查（不合并统计）。
    """
    pool = [c for c in cells if motion_family is None or c.get("motion_family") == motion_family]
    fams = sorted({c.get("motion_family") for c in pool if c.get("motion_family")})
    if motion_family is None and len(fams) > 1:
        subs = [validate_pose_coverage(cells, pose_classes, directions, f) for f in fams]
        missing = [m for sub in subs for m in sub["missing"]]
        dup = sum(sub["duplicates"] for sub in subs)
        return {"expected": sum(sub["expected"] for sub in subs),
                "measured": sum(sub["measured"] for sub in subs),
                "missing": missing, "duplicates": dup, "families": fams,
                "ok": not missing and dup == 0}
    have = {(c.get("pose_class"), c.get("direction")) for c in pool}
    missing = ["%s/%s" % (p, d) for p in pose_classes for d in directions if (p, d) not in have]
    dup = len(pool) - len(have)
    return {"expected": len(pose_classes) * len(directions),
            "measured": len(have), "missing": missing,
            "duplicates": dup, "families": fams, "ok": not missing and dup == 0}


def validate_cell_label(label):
    """姿势单元标签：initial_fit / animation_result 分开，且必须人工审查过。"""
    if not isinstance(label, dict):
        return ["缺姿势单元标签"]
    status = label.get("review_status")
    if status == "pending" or status is None:
        return ["review_status=pending：未人工审查，不许进入标定"]
    if status != "human_reviewed":
        return ["review_status 必须是 human_reviewed 或 pending（数字不能代替人判）：%r" % status]
    errs = [k for k in CELL_LABEL_KEYS if not label.get(k)]
    for k in ("initial_fit", "animation_result"):
        v = label.get(k)
        if v is not None and v not in LABEL_VALUES:
            errs.append("%s 取值非法：%r" % (k, v))
    return errs


def analyze_direction_asymmetry(cells, motion_family=None):
    """左右不对称诊断：只报差异，不参与 PASS/FAIL，也不新增 asymmetry 阈值。

    `motion_family` 给定时只比同类运动的左右；屈曲与外展不许互相顶替。
    """
    if motion_family is not None:
        cells = [c for c in cells if c.get("motion_family") == motion_family]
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
    geom_distinct = []
    for a in matrix.get("assets", []):
        geom, prov, why = classify_asset_independence(a, reg)
        if geom == GEOMETRY_DISTINCT:
            geom_distinct.append(a["asset_id"])
        if prov == INDEPENDENT:
            indep.append(a["asset_id"])
        elif geom == GEOMETRY_DISTINCT:
            rejected.append({"asset_id": a["asset_id"], "class": prov, "geometry": geom, "reason": why})
        else:
            rejected.append({"asset_id": a["asset_id"], "class": geom, "reason": why})

    pose_cov, label_cov, ref_fail = {}, {}, []
    # 覆盖与标签审计对所有几何独立样本都做（它们仍是有效测量样本），
    # 但 READY 闸门只认来源核验过的资产。
    for aid in geom_distinct:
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

    fams = {(c.get("protocol") or {}).get("family_id") for a in matrix.get("assets", [])
            for c in a.get("cells", []) if c.get("protocol")}
    fams |= {((a.get("reference") or {}).get("protocol") or {}).get("family_id")
             for a in matrix.get("assets", []) if (a.get("reference") or {}).get("protocol")}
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
        "assets_geometry_distinct": len(geom_distinct),
        "assets_provenance_unknown": len(
            [r for r in rejected if r.get("class") == PROVENANCE_UNKNOWN]),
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


def eligible_for_calibration(asset, matrix):
    """五件资产的资格闸（示意 + 落地）：几何证据、来源、协议、参考、覆盖、标签逐项都真才 eligible。

    `protocol_compatible` 比较**完整协议字段**（family 的每一项 + 骨架 + 测量版本），
    不是只比 family 名字——名字相同但驱动脚本/阈值变了，读数不可比。
    """
    import skirt_protocol as P

    fam_ref = (asset.get("reference") or {}).get("protocol") or {}
    cells = asset.get("cells") or []
    fam_cells = {(c.get("protocol") or {}).get("family_id") for c in cells if c.get("protocol")}
    fams = ({fam_ref.get("family_id")} if fam_ref.get("family_id") else set()) | fam_cells
    compat = False
    if len(fams) == 1:
        ref_parts = fam_ref.get("parts")
        compat = all(P.classify_pair(fam_ref, c["protocol"]) != "INCOMPARABLE"
                     for c in cells if c.get("protocol") and ref_parts)
    checks = {
        "geometry_distinct": asset.get("geometry_status") == GEOMETRY_DISTINCT,
        "provenance_verified": (asset.get("provenance_status") == "human_verified"
                                and asset.get("independence") == INDEPENDENT),
        "protocol_compatible": compat,
        "reference_valid": bool((asset.get("reference") or {}).get("consistent")),
        "pose_coverage_complete": validate_pose_coverage(cells)["ok"] if cells else False,
        "quality_review_complete": all(
            not validate_cell_label(c.get("quality_label")) for c in cells) and bool(asset.get("quality_label")),
    }
    return {"eligible": all(checks.values()), "checks": checks}
