"""skirt_protocol.py — 采样协议指纹（纯 stdlib，可在 Blender 内外都跑）

为什么需要它：基线（固定 45°）与矩阵单元（20/35/50°）看起来都在「跑同一把尺」，
其实角度不同、峰值帧就不同（23.525@f26 vs 23.52@f30）。协议不写清楚，第二次采样会
把「角度差异」误读成「资产差异」，五件资产凑齐了也只是混杂样本。

两级指纹：
  family_id    —— 尺子 + 骨架体系：驱动脚本哈希、帧范围/步长、测量实现版本、阈值、坐标系、骨架指纹
  protocol_id  —— family + 本次姿势参数（角度、驱动骨、轴、运动类别、对象/腿/腿骨表）+ 资产网格指纹
                  `axis` 必须在 pose 里：同一 35° 绕 X 是屈曲、绕 Y 是外展，读数不可互换。

网格指纹刻意放在 protocol 而不是 family：同一骨架体系下比较「不同几何」正是矩阵的目的，
若把网格指纹并进 family，card1 与 card2 会被判成两个 family，五件资产永远拼不成一组。
同一 family、不同 protocol 的读数可以并列**逐格**比较；**禁止**摊平成同一条统计曲线。
"""
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from proc_io import read_json  # noqa: E402
from paths_hash import sha256_file as _sha256_file  # noqa: E402

# 测量实现版本：改 `skirt_pen_core.depths` 的口径（法线方向/符号/单位）必须改这里。
MEASUREMENT_VERSION = "skirt_pen_core.depths/vertex-normal/v1"
COORDINATE = "blender-scene-world/+Z-up/meters"
COUNT_SEMANTICS = ("skirt_vertex_over_thresh/per_object_sum/no_cross_object_dedupe"
                   "/thresh_mm=10.0")
COUNT_NOTE = ("n = 每件裙对象中「穿透深度 > 计数线」的候选裙顶点数，按对象求和；"
              "不跨对象去重、不是射线命中数、不是面数、不是穿模事件数。"
              "换计数对象/去重口径必须换 family。")

FAMILY_KEYS = ("drive_script_sha256", "frame_range", "frame_step", "measurement_version",
               "thresh_mm", "coordinate", "skeleton_fingerprint", "count_semantics")

# v1 口径（历史）：只看姿势与几何。2026-12-14 之前的所有证据都是这个口径。
POSE_KEYS_V1 = ("angle_deg", "bone", "objs", "legs", "legbones", "mesh_fingerprint",
                "axis", "motion_family", "axis2", "angle2_deg")

# v2 口径（SKIRT-FOLLOW-GATE-V1 裁决）：把「工况身份」并进协议。
# 同一姿势、static 与 bone_follow 的读数不是同一种东西，必须换 protocol_id。
FOLLOW_MODES = ("static", "bone_follow", "physbones", "kawaiiphysics", "manual_key")
COLLISION_MODES = ("none", "bone_follow_columns", "capsule", "full")
BASELINE_CLASSES = ("static_diagnostic", "runtime")
FOLLOW_KEYS = ("follow_mode", "follow_config_id", "collision_mode", "driver_revision",
               "baseline_class")
POSE_KEYS = POSE_KEYS_V1 + FOLLOW_KEYS
SCHEMA_V1 = "skirt_pen_protocol/1"
SCHEMA_V2 = "skirt_pen_protocol/2"


class ProtocolError(ValueError):
    """协议字段缺失 / 类型不对 —— 不许拿半个协议当可追溯。"""


def sha256_file(path):
    return _sha256_file(path)


def _canon(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _hash(obj):
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()


def family_of(parts):
    missing = [k for k in FAMILY_KEYS if k not in parts]
    if missing:
        raise ProtocolError("协议 family 缺字段 %s" % missing)
    fam = {k: parts[k] for k in FAMILY_KEYS}
    if not isinstance(fam["frame_range"], (list, tuple)) or len(fam["frame_range"]) != 2:
        raise ProtocolError("frame_range 必须是 [start, end]")
    if not isinstance(fam["frame_step"], (int, float)) or fam["frame_step"] <= 0:
        raise ProtocolError("frame_step 必须 > 0")
    if not isinstance(fam["thresh_mm"], (int, float)):
        raise ProtocolError("thresh_mm 必须是数字（来自 PenGate 的 legacy 单点线，不是新阈值）")
    return {"family_id": _hash(fam)[:16], "parts": fam}


def _check_follow(pose):
    """v2 工况字段的类型/取值校验：名字对不上就不许当同一个协议。"""
    if pose["follow_mode"] not in FOLLOW_MODES:
        raise ProtocolError("follow_mode 只收 %s" % (FOLLOW_MODES,))
    if pose["collision_mode"] not in COLLISION_MODES:
        raise ProtocolError("collision_mode 只收 %s" % (COLLISION_MODES,))
    if pose["baseline_class"] not in BASELINE_CLASSES:
        raise ProtocolError("baseline_class 只收 %s" % (BASELINE_CLASSES,))
    fcid = pose["follow_config_id"]
    if pose["follow_mode"] == "static":
        if fcid is not None:
            raise ProtocolError("static 工况的 follow_config_id 必须是 null（没驱动就没有配置）")
        if pose["baseline_class"] != "static_diagnostic":
            raise ProtocolError("static 工况只能是 static_diagnostic，不许冒充 runtime 基线")
    else:
        if not isinstance(fcid, str) or len(fcid) != 16:
            raise ProtocolError("非 static 工况必须给 16 位 follow_config_id（参数不同 = 身份不同）")
        if pose["baseline_class"] != "runtime":
            raise ProtocolError("非 static 工况必须是 runtime 基线")


def build(parts, schema=None):
    """→ {family_id, protocol_id, parts, schema}。

    `schema=SCHEMA_V1` 只给历史证据复核用：不含 follow 字段，哈希与当年一致。
    新测量一律 v2：缺 follow 字段直接报错，不许拿半个工况当可追溯。
    """
    fam = family_of(parts)
    if schema is None:                      # 没声明就按字段判：v1 证据缺 follow 字段
        schema = SCHEMA_V2 if any(k in parts for k in FOLLOW_KEYS) else SCHEMA_V1
    keys = POSE_KEYS_V1 if schema == SCHEMA_V1 else POSE_KEYS
    missing = [k for k in keys if k not in parts]
    if missing:
        raise ProtocolError("协议 pose 缺字段 %s" % missing)
    pose = {k: parts[k] for k in keys}
    if not isinstance(pose["angle_deg"], (int, float)):
        raise ProtocolError("angle_deg 必须是数字")
    if schema != SCHEMA_V1:
        _check_follow(pose)
    payload = {"schema": schema, "family": fam["parts"], "pose": pose}
    pid = _hash(payload)[:16]
    return {"family_id": fam["family_id"], "protocol_id": pid, "schema": schema,
            "parts": dict(fam["parts"], **pose)}


def schema_of(block):
    """一份已存证据走哪套口径：显式 schema 优先，否则按有无 follow 字段判。"""
    if block.get("schema") in (SCHEMA_V1, SCHEMA_V2):
        return block["schema"]
    parts = block.get("parts") or {}
    return SCHEMA_V2 if any(k in parts for k in FOLLOW_KEYS) else SCHEMA_V1


def verify(block):
    """重算一份已存协议的 family/protocol，返回差异列表（空 = 自洽）。"""
    schema = schema_of(block)
    rebuilt = build(block["parts"], schema=schema)
    out = []
    if rebuilt["family_id"] != block.get("family_id"):
        out.append(("family_id", block.get("family_id"), rebuilt["family_id"]))
    if rebuilt["protocol_id"] != block.get("protocol_id"):
        out.append(("protocol_id", block.get("protocol_id"), rebuilt["protocol_id"]))
    return out


def identity(payload):
    """基线强制身份块（裁决 §6）：换骨架/换物理/换轴都不会混在一起。

    `payload` 至少要给 asset_identity / geometry_revision / skeleton_revision /
    weight_revision / pose_protocol / motion_family / coordinate_axis / follow_mode /
    follow_config_id / collision_mode / measurement_revision。
    """
    keys = ("asset_identity", "geometry_revision", "skeleton_revision", "weight_revision",
            "pose_protocol", "motion_family", "coordinate_axis", "follow_mode",
            "follow_config_id", "collision_mode", "measurement_revision")
    missing = [k for k in keys if k not in payload]
    if missing:
        raise ProtocolError("基线身份缺字段 %s" % missing)
    blk = {k: payload[k] for k in keys}
    blk["identity_id"] = _hash(blk)[:16]
    return blk


def diff(a, b):
    """两份协议逐字段差异 → [(字段, a 值, b 值)]；空列表 = 完全同一协议。"""
    keys = sorted(set(a["parts"]) | set(b["parts"]))
    return [(k, a["parts"].get(k), b["parts"].get(k)) for k in keys
            if a["parts"].get(k) != b["parts"].get(k)]


def classify_pair(a, b):
    """同 family 不同姿势 → SAME_FAMILY_DIFFERENT_POSE；family 不同 → INCOMPARABLE。"""
    if a["family_id"] != b["family_id"]:
        return "INCOMPARABLE"
    if a["protocol_id"] == b["protocol_id"]:
        return "IDENTICAL"
    return "SAME_FAMILY_DIFFERENT_POSE"


def load_protocol(block_or_path):
    """接受证据文件里的 protocol 块，或一个 json 文件路径。"""
    if isinstance(block_or_path, (str, Path)):
        return read_json(Path(block_or_path))
    return block_or_path
