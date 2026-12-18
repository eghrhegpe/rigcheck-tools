"""skirt_event_identity.py — 事件身份与算法 revision 的纯函数口（无 bpy，可单测）

事件身份必须能脱离 Blender 复算，否则「重复运行得到相同身份」只能靠肉眼比 JSON。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import json_sha16 as digest  # noqa: E402

ALGORITHM = "SKIRT_EDGE_BODY_TRIANGLE_INTERSECTION/v1"
EVENT_DEDUP_MM = 5.0


def event_id(mesh, edge, body, face, pos):
    return digest({"mesh": mesh, "edge": [int(edge[0]), int(edge[1])], "body": body,
                   "face": int(face), "pos": [round(float(x), 6) for x in pos]})


def algorithm_revision(scope_mm, assoc_mm, dedup_mm=EVENT_DEDUP_MM):
    return digest({"alg": ALGORITHM, "scope": scope_mm, "assoc": assoc_mm, "dedup": dedup_mm})
