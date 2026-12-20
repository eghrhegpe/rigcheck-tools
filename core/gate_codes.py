# -*- coding: utf-8 -*-
"""gate_codes.py — Gate 结构层行规格与阻断代码单源（g1gate / variant_select 共用）。"""

# 结构层三行：顺序即输出顺序；STRUCT_CODES 从这张表派生（严格模式/签收共用一份名单）。
# (code, detail, action, exec)
STRUCTURE_ROW_SPECS = (
    ("STRUCT_PARTS_PRESENT",
     "部件齐全（五官/耳/发饰/服饰）：无机器判据——读数只能证明「测到了什么」，"
     "证明不了「该有的件没生成」",
     "灰模正/背与参考图逐件对照（g1-white-model-check 清单 #1–#3 + viewcompare），"
     "缺肢缺件才回生成端（docs/704 §八）", "UNVERIFIED"),
    ("STRUCT_HAND_COUNT",
     "手指数：白模无 DEF-hand.* 权重，finger_count/hand_views 两件都 SKIP → 本项不可测"
     "（SKIP ≠ PASS，别当已验过）",
     "U2 绑骨后 python _rigcheck/run.py raw finger_count -- <绑定.blend> --side both；"
     "G1 出口体检阶段只能出证据不能出结论", "SKIPPED"),
    ("STRUCT_HAND_SPLIT",
     "指间分离：无机器判据（截面连通块/目视都只是旁证，判不了长短与关节）",
     "blender -b --factory-startup -P _rigcheck/hand/hand_closeup.py -- --src <件> "
     "--outdir <dir> --tag <版本> --json <dir>/hand.json；按清单 #2 记 完整/有嫌疑/不确定",
     "UNVERIFIED"),
)
STRUCT_CODES = tuple(spec[0] for spec in STRUCTURE_ROW_SPECS)


def g1_source_ref(path):
    """Recognize repository-relative G1 asset identity, never a filesystem path from a URL."""
    from pathlib import PurePosixPath
    from paths_hash import VOLUME_ASSETS

    if not isinstance(path, str) or "\\" in path or "\x00" in path:
        return None
    parts = path.split("/")
    if len(parts) < 3 or parts[0] != VOLUME_ASSETS or any(p in ("", ".", "..") for p in parts):
        return None
    if PurePosixPath(path).suffix.lower() not in (".obj", ".glb"):
        return None
    return {"asset": parts[1], "model": "/".join(parts[2:])}


def g1_finding_ref(source_ref, source_tag, tool_rev, verdict, checks):
    """Identity of the checked evidence content, not an authorization or a face index."""
    import json
    import re
    from paths_hash import text_digest
    from core.mesh_io import MESH_SNAPSHOT_VERSION

    rows = [r for r in checks if isinstance(r, dict) and r.get("code") == "SELF_INTERSECT"]
    if not source_ref or len(rows) != 1 or type(tool_rev) is not int or tool_rev < 1:
        return None
    row = rows[0]
    proof = row.get("face_order")
    if (row.get("exec") != "OK" or row.get("level") not in ("BLOCKED","PASS_WITH_LIMITS")
            or not isinstance(row.get("evidence"), list) or not row["evidence"]
            or not isinstance(proof, dict) or proof.get("source_snapshot") != MESH_SNAPSHOT_VERSION
            or proof.get("encoding") != "u32le-v1"):
        return None
    if any(not isinstance(proof.get(k), str) or not re.fullmatch(r"[a-f0-9]{64}", proof[k])
           for k in ("source_sha256", "indices_sha256")):
        return None
    if source_tag != proof["source_sha256"][:16]:
        return None
    try:
        data = json.dumps([1, source_ref, source_tag, tool_rev, verdict, row],
                          sort_keys=True, separators=(",",":"), ensure_ascii=False, allow_nan=False)
    except (ValueError, TypeError):
        return None
    return {"v":1, **source_ref, "id":text_digest(data, algo="sha256")}
