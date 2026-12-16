"""skirt_event_identity.py — 事件身份与算法 revision 的纯函数口（无 bpy，可单测）

事件身份必须能脱离 Blender 复算，否则「重复运行得到相同身份」只能靠肉眼比 JSON。
"""
import hashlib
import json

ALGORITHM = "SKIRT_EDGE_BODY_TRIANGLE_INTERSECTION/v1"
EVENT_DEDUP_MM = 5.0


def digest(obj):
    s = json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(s.encode("utf-8")).hexdigest()[:16]


def event_id(mesh, edge, body, face, pos):
    return digest({"mesh": mesh, "edge": [int(edge[0]), int(edge[1])], "body": body,
                   "face": int(face), "pos": [round(float(x), 6) for x in pos]})


def algorithm_revision(scope_mm, assoc_mm, dedup_mm=EVENT_DEDUP_MM):
    return digest({"alg": ALGORITHM, "scope": scope_mm, "assoc": assoc_mm, "dedup": dedup_mm})
