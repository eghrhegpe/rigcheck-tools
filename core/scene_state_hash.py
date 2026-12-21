# -*- coding: utf-8 -*-
"""scene_state_hash.py — 场景状态快照的统一规范化摘要与容差对比。

Blender 探针只负责采集快照 dict；摘要、语义状态切分与姿态容差判定统一在这里：
- `full_digest`：全字段规范化 JSON 的 SHA256（状态指纹 / 完全一致）；
- `split_state`：剥离姿态数值字段（basis / world 矩阵及 euler / location / scale /
  quaternion / axis_angle 等通道），其余字段作为语义/控制状态；
- `compare_states`：语义状态按量化精度严格一致 + 姿态矩阵 max abs ≤ pose_tol，
  统一返回摘要与 diff 证据，供 NLA/绑定审计在检测前后调用。
"""
from __future__ import annotations

import json
import math

from paths_hash import text_digest

POSE_NUMERIC_KEYS = frozenset({
    "basis", "world", "matrix_basis", "matrix_world",
    "euler", "location", "scale",
    "rotation_euler", "rotation_quaternion", "rotation_axis_angle",
    "quaternion", "axis_angle",
})


def _canonical(value, precision):
    if value is None or isinstance(value, (bool, str, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return repr(value)
        out = round(float(value), precision)
        return 0.0 if out == 0 else out
    if isinstance(value, dict):
        return {str(k): _canonical(v, precision)
                for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical(v, precision) for v in value]
    raise TypeError("unsupported snapshot value type: %s" % type(value).__name__)


def canonical_json(snapshot, precision=5):
    """规范化 JSON：键排序、固定量化精度、-0.0 归一为 0.0。"""
    return json.dumps(_canonical(snapshot, precision), sort_keys=True,
                      ensure_ascii=False, separators=(",", ":"))


def full_digest(snapshot, precision=5, short=None):
    """全字段规范化快照摘要；`short=N` 返回前 N 位。"""
    return text_digest(canonical_json(snapshot, precision=precision), short=short)


def _split(node, path, pose):
    if isinstance(node, dict):
        out = {}
        for k, v in node.items():
            key = str(k)
            child = "%s.%s" % (path, key) if path else key
            if key in POSE_NUMERIC_KEYS and isinstance(v, dict):
                pose[child] = v
            else:
                out[k] = _split(v, child, pose)
        return out
    if isinstance(node, (list, tuple)):
        return [_split(v, "%s[%d]" % (path, i), pose) for i, v in enumerate(node)]
    return node


def split_state(snapshot):
    """返回 (semantic_state, pose_numeric_by_path)。"""
    pose = {}
    semantic = _split(snapshot, "$", pose)
    return semantic, pose


def _strict_diff(a, b, path, out):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            child = "%s.%s" % (path, k)
            if k not in a or k not in b:
                out.append(child)
            else:
                _strict_diff(a[k], b[k], child, out)
    elif isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(path)
            return
        for i, (x, y) in enumerate(zip(a, b)):
            _strict_diff(x, y, "%s[%d]" % (path, i), out)
    elif isinstance(a, bool) or isinstance(b, bool) or a is None or b is None \
            or isinstance(a, str) or isinstance(b, str):
        if a != b:
            out.append(path)
    elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
        if float(a) != float(b):
            out.append(path)
    elif a != b:
        out.append(path)


def _pose_diff(a, b, path, tol, out):
    if isinstance(a, dict) and isinstance(b, dict):
        mx = 0.0
        for k in sorted(set(a) | set(b), key=str):
            child = "%s.%s" % (path, k)
            if k not in a or k not in b:
                out.append(child)
            else:
                mx = max(mx, _pose_diff(a[k], b[k], child, tol, out))
        return mx
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        if len(a) != len(b):
            out.append(path)
            return 0.0
        mx = 0.0
        for i, (x, y) in enumerate(zip(a, b)):
            mx = max(mx, _pose_diff(x, y, "%s[%d]" % (path, i), tol, out))
        return mx
    if isinstance(a, bool) or isinstance(b, bool) or a is None or b is None \
            or isinstance(a, str) or isinstance(b, str):
        if a != b:
            out.append(path)
        return 0.0
    try:
        delta = abs(float(a) - float(b))
    except (TypeError, ValueError):
        if a != b:
            out.append(path)
        return 0.0
    if not math.isfinite(delta) or delta > tol:
        out.append(path)
    return delta if math.isfinite(delta) else 0.0


def compare_states(before, after, *, pose_tol=5e-4, precision=5, max_diff=24):
    """语义状态严格一致 + 姿态矩阵容差一致的统一比较结果。"""
    sem_b, pose_b = split_state(before)
    sem_a, pose_a = split_state(after)
    canon_b = _canonical(sem_b, precision)
    canon_a = _canonical(sem_a, precision)
    semantic_diff = []
    _strict_diff(canon_b, canon_a, "$", semantic_diff)
    semantic_equal = not semantic_diff
    semantic_digest_before = text_digest(json.dumps(
        canon_b, sort_keys=True, ensure_ascii=False, separators=(",", ":")))
    semantic_digest_after = text_digest(json.dumps(
        canon_a, sort_keys=True, ensure_ascii=False, separators=(",", ":")))

    pose_diff = []
    pose_max = {}
    for path in sorted(set(pose_b) | set(pose_a)):
        leaf = path.rsplit(".", 1)[-1]
        if path not in pose_b or path not in pose_a:
            pose_diff.append(path)
            continue
        mx = _pose_diff(pose_b[path], pose_a[path], path, float(pose_tol), pose_diff)
        pose_max[leaf] = max(pose_max.get(leaf, 0.0), mx)
    pose_equal = not pose_diff
    full_equal = full_digest(before, precision=precision) == full_digest(
        after, precision=precision)
    return {
        "equal": bool(semantic_equal and pose_equal),
        "full_equal": bool(full_equal),
        "semantic_equal": bool(semantic_equal),
        "semantic_digest_before": semantic_digest_before,
        "semantic_digest_after": semantic_digest_after,
        "semantic_diff": semantic_diff[:max_diff],
        "semantic_diff_count": len(semantic_diff),
        "pose_equal": bool(pose_equal),
        "pose_tol": float(pose_tol),
        "pose_max_abs": pose_max,
        "pose_diff": pose_diff[:max_diff],
        "pose_diff_count": len(pose_diff),
    }