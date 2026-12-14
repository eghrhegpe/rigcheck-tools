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
from pathlib import Path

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
POSE_KEYS = ("angle_deg", "bone", "objs", "legs", "legbones", "mesh_fingerprint",
             "axis", "motion_family", "axis2", "angle2_deg")


class ProtocolError(ValueError):
    """协议字段缺失 / 类型不对 —— 不许拿半个协议当可追溯。"""


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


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


def build(parts):
    """→ {family_id, protocol_id, parts}。pose 参数缺一即报错（角度不同不是同一个协议）。"""
    fam = family_of(parts)
    missing = [k for k in POSE_KEYS if k not in parts]
    if missing:
        raise ProtocolError("协议 pose 缺字段 %s" % missing)
    pose = {k: parts[k] for k in POSE_KEYS}
    if not isinstance(pose["angle_deg"], (int, float)):
        raise ProtocolError("angle_deg 必须是数字")
    pid = _hash({"family": fam["parts"], "pose": pose})[:16]
    return {"family_id": fam["family_id"], "protocol_id": pid,
            "parts": dict(fam["parts"], **pose)}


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
        return json.loads(Path(block_or_path).read_text(encoding="utf-8"))
    return block_or_path
