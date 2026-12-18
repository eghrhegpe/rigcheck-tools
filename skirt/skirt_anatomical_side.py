"""skirt_anatomical_side.py — 解剖侧身份协议（第十二轮 P0）

背景：`direction_id` 是实验标签，不是解剖侧。本资产 `left → DEF-thigh.L`，而 `DEF-thigh.L` 在 x=+0.031，
**解剖上是右侧**（B08 已查实）。第十一轮的覆盖表因此出现"对应侧看起来跨了边"的读法。

规则（冻结）：
  · `direction_id` 只表示驱动方向/实验标签，不暗示解剖侧；
  · `anatomical_side` 由**静置姿态几何审计**（骨 head 与网格质心的 x 符号）给出，来源与修订号一并记录；
  · `driver_bone` 与 `anatomical_side` 必须交叉校验，不一致即 `SIDE_DRIVER_CONFLICT`；
  · 证据不足时允许 `UNKNOWN`，不得强判 LEFT/RIGHT；
  · 历史 36 格不改名、不覆盖：旧记录只通过 `supersedes` 指向新身份。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from proc_io import read_json  # noqa: E402
import hashlib
import json

LEFT, RIGHT, UNKNOWN, MIDLINE = "LEFT", "RIGHT", "UNKNOWN", "MIDLINE"
SIDES = (LEFT, RIGHT, UNKNOWN, MIDLINE)

SCHEMA = "skirt_anatomical_side/1"
DEFAULT_EPS_X = 0.005   # 静置姿态下 |x| 小于该值视为中线，不判左右


class SideError(Exception):
    def __init__(self, code, detail=""):
        self.code = code
        super().__init__(code + ((" " + detail) if detail else ""))


def side_from_x(x, eps=DEFAULT_EPS_X):
    """由静置姿态 x 判侧。中线返回 MIDLINE，不返回 LEFT/RIGHT。"""
    if abs(float(x)) < eps:
        return MIDLINE
    return LEFT if float(x) < 0 else RIGHT


def bone_name_side(bone):
    """骨名自带的侧别（只作交叉校验用，不作为解剖侧结论）。"""
    if bone.endswith(".L"):
        return LEFT
    if bone.endswith(".R"):
        return RIGHT
    return UNKNOWN


def build(audit, revision=None):
    """从静置姿态审计结果构造侧别表。

    audit 形状：
      {"rest_pose": {"frame": 1},
       "bones": {"DEF-thigh.L": {"head_x": 0.031}, ...},
       "meshes": {"leg_L": {"centroid_x": -0.048}, ...},
       "directions": [{"direction_id": "left", "driver_bone": "DEF-thigh.L"}, ...]}
    """
    bones = audit.get("bones") or {}
    meshes = audit.get("meshes") or {}
    table = {"schema": SCHEMA,
             "side_rule": "sign(x) at rest pose；|x|<%.3f 判 MIDLINE" % DEFAULT_EPS_X,
             "rest_frame": (audit.get("rest_pose") or {}).get("frame"),
             "bones": {}, "meshes": {}, "directions": {}}
    for name, b in bones.items():
        table["bones"][name] = {"head_x": b["head_x"],
                                "anatomical_side": side_from_x(b["head_x"]),
                                "bone_name_side": bone_name_side(name)}
    for name, m in meshes.items():
        table["meshes"][name] = {"centroid_x": m["centroid_x"],
                                 "anatomical_side": side_from_x(m["centroid_x"])}
    for d in audit.get("directions", []):
        bone = d.get("driver_bone")
        bside = table["bones"].get(bone, {}).get("anatomical_side", UNKNOWN)
        table["directions"][d["direction_id"]] = {
            "direction_id": d["direction_id"],
            "driver_bone": bone,
            "anatomical_side": bside,
            "bone_name_side": bone_name_side(bone),
            "source": "REST_GEOMETRY_AUDIT",
            "note": "direction_id 只是实验标签；解剖侧来自静置几何 x 符号",
        }
    table["revision"] = revision or digest(table)
    _validate(table)
    return table


def _validate(table):
    for did, rec in table["directions"].items():
        if rec["anatomical_side"] not in SIDES:
            raise SideError("BAD_SIDE_VALUE", "%s=%s" % (did, rec["anatomical_side"]))
        bone = rec["driver_bone"]
        if bone in table["bones"]:
            real = table["bones"][bone]["anatomical_side"]
            if real in (LEFT, RIGHT) and rec["anatomical_side"] in (LEFT, RIGHT) and real != rec["anatomical_side"]:
                raise SideError("SIDE_DRIVER_CONFLICT", "%s: 表里 %s ≠ 骨 %s 实测 %s"
                                % (did, rec["anatomical_side"], bone, real))


def digest(obj):
    payload = {k: v for k, v in obj.items() if k != "revision"}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True)
                          .encode("utf-8")).hexdigest()[:16]


def identity_side_fields(table, direction_id):
    """实验身份块里该带的字段（两只键都进，缺一不可）。"""
    rec = table["directions"].get(direction_id)
    if not rec:
        raise SideError("UNKNOWN_DIRECTION", direction_id)
    return {"direction_id": rec["direction_id"],
            "anatomical_side": rec["anatomical_side"],
            "driver_bone": rec["driver_bone"],
            "anatomical_side_source": rec["source"],
            "anatomical_side_revision": table["revision"]}


def check_identity(expected, actual):
    """换掉 anatomical_side（或方向标签与骨不配套）必须被拒。"""
    if actual.get("anatomical_side") == UNKNOWN:
        raise SideError("SIDE_UNKNOWN_NOT_ACCEPTED", "证据不足时不得进正式身份块")
    for k in ("direction_id", "anatomical_side", "driver_bone",
              "anatomical_side_source", "anatomical_side_revision"):
        if k not in actual:
            raise SideError("MISSING_SIDE_FIELD", k)
        if k not in expected:
            raise SideError("MISSING_EXPECTED_SIDE_FIELD", k)
        if actual[k] != expected[k]:
            raise SideError("SIDE_IDENTITY_MISMATCH", "%s: %r != %r" % (k, actual[k], expected[k]))
    return None


def proxy_anatomical_side(table, mesh_name):
    return (table.get("meshes", {}).get(mesh_name) or {}).get("anatomical_side", UNKNOWN)


def load(path):
    d = read_json(path)
    if d.get("schema") != SCHEMA:
        raise SideError("BAD_SCHEMA", str(d.get("schema")))
    _validate(d)
    return d