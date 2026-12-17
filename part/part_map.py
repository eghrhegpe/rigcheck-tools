# -*- coding: utf-8 -*-
"""part_map.py — `_PART` 部件选择键 ↔ 角色映射表的校验器（纯 stdlib，无 bpy）

    python3 _rigcheck/part/part_map.py check <x.glb> <x.partmap.json> [--json out.json]

为什么要有这层（2026-12-17）：
  `riglib.export_glb` 已把源 mesh 的 `part` 顶点分区写成 GLB 自定义属性 `_PART`
  （103 个 Tripo 原碎片 ID，0/132,833 跨 part 边）。但离散 ID 本身没有语义；
  下游要按「头发 / 裙摆 / 鞋 / 腿」选部件，必须有一张 part id → role 的映射表。
  映射表一旦和当前 GLB 的顶点序/ID 集漂移，就会静默选错件，所以这里把它钉死：
    - 绑定 `glb_sha256`：重新导出后顶点分区变了但没更新映射 → 硬失败；
    - `declared_ids` 必须与 GLB 里 `_PART` 实际 ID 集完全一致：
      新 ID（未知）/ 消失 ID（缺失）都会报出，不靠「没查到就跳过」；
    - `roles` 只允许 `part_roles._ROLE_FAMILIES` 里的机器角色名（单一真源），
      人类可读描述放 `label`，不再造第二套角色表；
    - 只映射 top-N 也允许（PASS 同时给出顶点覆盖率），但哪些 ID 没映射是可数的。

映射文件格式（schema 1）：
  {
    "schema": 1, "asset": "ch_lian", "attr": "_PART", "map_rev": 1,
    "updated": "2026-12-17",
    "glb_sha256": "<导出 glb 的 sha256>",
    "source_blend_sha256": "<可选：源 blend sha256，留档>",
    "declared_ids": [0, 1, ...],           # 必须 = GLB `_PART` 实际 ID 集
    "roles": {
      "7": {"role": "cloth_skirt", "label": "裙摆荷叶边", "side": "M", "conf": "high"},
      "1": "skin_leg"                       # 字符串简写也接受（等价 {"role": ...}）
    }
  }
"""
from __future__ import annotations

import hashlib
import json
import struct
import sys

ATTR = "_PART"
SCHEMA = 1
PART_MAP_REV = 1   # 校验判据版本（status_scan RULE_SOURCES 读它）

# 机器角色名与 part_roles._ROLE_FAMILIES 保持同一集合（tests/test_part_map.py 钉住）。
# 这里不 import part_roles：那会拉起 rig.rig_bind_semantics，校验器保持纯 stdlib。
ALLOWED_ROLES = (
    "skin_shell", "skin_head", "hair", "cloth_upper", "cloth_coat", "cloth_skirt",
    "accessory_waist", "accessory_sleeve", "shoe", "skin_arm", "skin_leg",
    "control", "unknown",
)
ALLOWED_SIDES = ("L", "R", "M", "")
ALLOWED_CONF = ("high", "mid", "low")

_COMPONENT = {
    5120: ("b", 1),  # BYTE
    5121: ("B", 1),  # UNSIGNED_BYTE
    5122: ("h", 2),  # SHORT
    5123: ("H", 2),  # UNSIGNED_SHORT
    5125: ("I", 4),  # UNSIGNED_INT
    5126: ("f", 4),  # FLOAT
}


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def read_glb(path: str) -> tuple[dict, bytes]:
    """读 GLB 的 JSON 块与 BIN 块；结构不合法抛 ValueError。"""
    with open(path, "rb") as fh:
        data = fh.read()
    if len(data) < 20:
        raise ValueError("GLB too short")
    magic, ver, total = struct.unpack_from("<4sII", data, 0)
    if magic != b"glTF" or ver != 2:
        raise ValueError("not glTF 2.0 binary")
    if total > len(data):
        raise ValueError("GLB length field exceeds file size")
    off = 12
    doc = None
    bin_chunk = b""
    while off + 8 <= len(data):
        clen, ctype = struct.unpack_from("<II", data, off)
        body = data[off + 8: off + 8 + clen]
        off += 8 + clen
        if ctype == 0x4E4F534A:      # JSON
            doc = json.loads(body.decode("utf-8"))
        elif ctype == 0x004E4942:    # BIN
            bin_chunk = body
    if doc is None:
        raise ValueError("GLB has no JSON chunk")
    return doc, bin_chunk


def _read_accessor(doc: dict, bin_chunk: bytes, idx: int) -> list:
    acc = (doc.get("accessors") or [])[idx]
    if acc.get("type") != "SCALAR":
        raise ValueError("accessor %d is not SCALAR" % idx)
    ct = acc.get("componentType")
    if ct not in _COMPONENT:
        raise ValueError("unsupported componentType %r" % ct)
    fmt, csize = _COMPONENT[ct]
    n = int(acc.get("count") or 0)
    if "bufferView" not in acc:
        raise ValueError("accessor %d has no bufferView" % idx)
    bv = (doc.get("bufferViews") or [])[acc["bufferView"]]
    start = int(bv.get("byteOffset") or 0) + int(acc.get("byteOffset") or 0)
    stride = int(bv.get("byteStride") or csize)
    if n == 0:
        return []
    if start < 0 or start + (n - 1) * stride + csize > len(bin_chunk):
        raise ValueError("accessor %d out of BIN bounds" % idx)
    if stride == csize:
        return list(struct.unpack_from("<%d%s" % (n, fmt), bin_chunk, start))
    vals = []
    for i in range(n):
        vals.append(struct.unpack_from("<" + fmt, bin_chunk, start + i * stride)[0])
    return vals


def read_part_attr(path: str, attr: str = ATTR) -> dict:
    """从 GLB 读 `_PART` 与 POSITION 计数（全部 primitive 必须都有）。

    返回 {"values": [...], "positions": n, "primitives": k, "codes": [...]}
    values 按 primitive 顺序拼接；任何结构问题放进 codes，调用方决定判词。
    """
    out = {"values": [], "positions": 0, "primitives": 0, "codes": []}
    try:
        doc, bin_chunk = read_glb(path)
    except (OSError, ValueError) as e:
        out["codes"].append({"code": "GLB_UNREADABLE", "msg": str(e)})
        return out
    meshes = doc.get("meshes") or []
    if not meshes:
        out["codes"].append({"code": "PART_ATTR_MISSING", "msg": "GLB 无 meshes"})
        return out
    for mi, mesh in enumerate(meshes):
        for pi, prim in enumerate(mesh.get("primitives") or []):
            out["primitives"] += 1
            attrs = prim.get("attributes") or {}
            if attr not in attrs:
                out["codes"].append({
                    "code": "PART_ATTR_MISSING",
                    "msg": "mesh[%d].primitive[%d] 无 %s（attrs=%s）"
                           % (mi, pi, attr, sorted(attrs)),
                })
                continue
            if "POSITION" not in attrs:
                out["codes"].append({
                    "code": "PART_ATTR_MISSING",
                    "msg": "mesh[%d].primitive[%d] 无 POSITION" % (mi, pi),
                })
                continue
            try:
                pcount = int((doc["accessors"][attrs["POSITION"]]).get("count") or 0)
                acount = int((doc["accessors"][attrs[attr]]).get("count") or 0)
            except (KeyError, IndexError, TypeError) as e:
                out["codes"].append({"code": "GLB_UNREADABLE", "msg": "accessor 索引坏: %r" % e})
                continue
            out["positions"] += pcount
            if acount != pcount:
                out["codes"].append({
                    "code": "PART_COUNT_MISMATCH",
                    "msg": "mesh[%d].primitive[%d] %s count=%d != POSITION count=%d"
                           % (mi, pi, attr, acount, pcount),
                })
            try:
                vals = _read_accessor(doc, bin_chunk, attrs[attr])
            except (KeyError, IndexError, ValueError) as e:
                out["codes"].append({"code": "GLB_UNREADABLE", "msg": str(e)})
                continue
            if any(abs(float(v) - round(float(v))) > 1e-6 for v in vals):
                out["codes"].append({
                    "code": "PART_NON_INTEGER",
                    "msg": "mesh[%d].primitive[%d] %s 含非整数值" % (mi, pi, attr),
                })
            out["values"].extend(int(round(float(v))) for v in vals)
    return out


def _fail(codes, code: str, msg: str):
    codes.append({"code": code, "msg": msg})


def parse_map(map_doc: dict) -> dict:
    """解析映射表本体（不含 GLB）：schema / declared_ids / roles 合法性。

    返回 {"attr", "declared_set", "roles": {pid: entry}, "codes"}；
    `validate` 与 Blender 应用脚本共用这一份判据，避免两边各写一套。
    """
    codes = []
    out = {"attr": ATTR, "declared_set": set(), "roles": {}, "codes": codes}
    if not isinstance(map_doc, dict):
        _fail(codes, "MAP_SHAPE_BAD", "映射表不是 JSON 对象")
        return out
    if map_doc.get("schema") != SCHEMA:
        _fail(codes, "MAP_SHAPE_BAD", "schema=%r，期望 %d" % (map_doc.get("schema"), SCHEMA))
    attr = map_doc.get("attr") or ATTR
    if not isinstance(attr, str) or not attr.startswith("_"):
        _fail(codes, "MAP_SHAPE_BAD", "attr=%r 必须是以 _ 开头的 custom attribute" % (attr,))
        attr = ATTR
    declared = map_doc.get("declared_ids")
    if not isinstance(declared, list) or any(
            not isinstance(x, int) or isinstance(x, bool) or x < 0 for x in declared):
        _fail(codes, "MAP_SHAPE_BAD", "declared_ids 必须是非负整数列表")
        declared = []
    declared_set = set(declared)
    if len(declared_set) != len(declared):
        _fail(codes, "MAP_SHAPE_BAD", "declared_ids 含重复项")

    roles_raw = map_doc.get("roles")
    if not isinstance(roles_raw, dict):
        _fail(codes, "MAP_SHAPE_BAD", "roles 必须是对象")
        roles_raw = {}
    roles = {}
    for k, v in roles_raw.items():
        try:
            pid = int(k)
        except (TypeError, ValueError):
            _fail(codes, "MAP_ROLE_BAD", "role 键 %r 不是整数 ID" % (k,))
            continue
        if pid < 0 or str(pid) != str(k).strip():
            _fail(codes, "MAP_ROLE_BAD", "role 键 %r 必须规范为非负十进制" % (k,))
            continue
        if pid not in declared_set:
            _fail(codes, "MAP_ROLE_UNKNOWN", "roles 含未声明 ID %d" % pid)
            continue
        if isinstance(v, str):
            entry = {"role": v}
        elif isinstance(v, dict):
            entry = dict(v)
        else:
            _fail(codes, "MAP_ROLE_BAD", "ID %d 的 role 条目必须是字符串或对象" % pid)
            continue
        role = entry.get("role")
        if role not in ALLOWED_ROLES:
            _fail(codes, "MAP_ROLE_BAD", "ID %d role=%r 不在角色表内" % (pid, role))
            continue
        if "side" in entry and entry["side"] not in ALLOWED_SIDES:
            _fail(codes, "MAP_ROLE_BAD", "ID %d side=%r 非法" % (pid, entry["side"]))
        if "conf" in entry and entry["conf"] not in ALLOWED_CONF:
            _fail(codes, "MAP_ROLE_BAD", "ID %d conf=%r 非法" % (pid, entry["conf"]))
        roles[pid] = entry
    out["attr"] = attr
    out["declared_set"] = declared_set
    out["roles"] = roles
    return out


def resolve_selection(map_doc: dict, roles=None, parts=None) -> dict:
    """把 --role / --part 解析成选中 part ID 集合（纯映射表逻辑，无 GLB/bpy）。

    与 `select` / Blender 应用脚本共用：roles=None 且 parts=None 选全部已映射；
    只给 roles 按角色；只给 parts 按原始 ID；未知角色/未声明 ID 如实列出由调用方裁决。
    """
    parsed = parse_map(map_doc)
    if parsed["codes"]:
        return {"verdict": "FAIL", "codes": parsed["codes"], "attr": parsed["attr"],
                "role_map": {}, "roles": [], "parts": [], "role_parts": [],
                "selected_parts": [], "unknown_roles": [], "unknown_parts": []}
    role_map = {pid: e.get("role") for pid, e in parsed["roles"].items()}
    roles_req = list(roles) if roles is not None else []
    parts_req = set(int(x) for x in (parts or []))
    if roles is not None:
        role_parts = sorted(pid for pid, r in role_map.items() if r in set(roles_req))
    elif parts is None:
        role_parts = sorted(role_map)
    else:
        role_parts = []
    selected_parts = sorted(set(role_parts) | parts_req)
    unknown_roles = sorted({r for r in roles_req if r not in set(role_map.values())})
    unknown_parts = sorted(parts_req - parsed["declared_set"])
    return {"verdict": "PASS", "codes": [], "attr": parsed["attr"],
            "role_map": role_map, "roles": roles_req, "parts": sorted(parts_req),
            "role_parts": role_parts, "selected_parts": selected_parts,
            "unknown_roles": unknown_roles, "unknown_parts": unknown_parts}


def validate(glb_path: str, map_doc: dict) -> dict:
    """校验映射表与 GLB `_PART` 是否一致；返回可机读结果（verdict PASS/FAIL）。"""
    res = {
        "verdict": "FAIL", "codes": [], "glb": glb_path,
        "glb_sha256": None, "sha_match": False,
        "total_parts": 0, "declared_parts": 0, "mapped_parts": 0,
        "total_vertices": 0, "mapped_vertices": 0, "coverage": 0.0,
        "unknown_ids": [], "missing_ids": [], "roles": {},
    }
    codes = res["codes"]
    parsed = parse_map(map_doc)
    codes.extend(parsed["codes"])
    attr = parsed["attr"]
    declared_set = parsed["declared_set"]
    roles = parsed["roles"]
    res["declared_parts"] = len(declared_set)
    res["roles"] = {str(k): roles[k] for k in sorted(roles)}
    if not isinstance(map_doc, dict):
        res["verdict"] = "FAIL"
        return res

    glb_sha = _sha256_file(glb_path)
    res["glb_sha256"] = glb_sha
    want_sha = map_doc.get("glb_sha256")
    if not isinstance(want_sha, str) or len(want_sha) != 64:
        _fail(codes, "MAP_SHAPE_BAD", "glb_sha256 缺失或不是 64 位十六进制")
    elif want_sha.lower() != glb_sha:
        _fail(codes, "GLB_SHA_MISMATCH",
              "映射表绑定 glb=%s，当前文件=%s（重导后需重新核对并升级 map_rev）"
              % (want_sha[:12], glb_sha[:12]))
    else:
        res["sha_match"] = True

    rd = read_part_attr(glb_path, attr)
    for c in rd["codes"]:
        if c["code"] not in ({x["code"] for x in codes} | {"PART_NON_INTEGER"}):
            codes.append(c)
    if any(c["code"] == "PART_NON_INTEGER" for c in rd["codes"]) and not any(
            c["code"] == "PART_NON_INTEGER" for c in codes):
        codes.extend(c for c in rd["codes"] if c["code"] == "PART_NON_INTEGER")
    vals = rd["values"]
    res["total_vertices"] = len(vals)
    if vals:
        if any(v < 0 for v in vals):
            _fail(codes, "PART_NEGATIVE", "_PART 含负值")
        if any(c["code"] == "PART_COUNT_MISMATCH" for c in rd["codes"]) and not any(
                c["code"] == "PART_COUNT_MISMATCH" for c in codes):
            codes.extend(c for c in rd["codes"] if c["code"] == "PART_COUNT_MISMATCH")
        ids = sorted(set(vals))
        res["total_parts"] = len(ids)
        unknown = sorted(set(ids) - declared_set)
        missing = sorted(declared_set - set(ids))
        res["unknown_ids"] = unknown
        res["missing_ids"] = missing
        if unknown:
            _fail(codes, "IDS_UNKNOWN", "GLB 出现未声明 ID: %s" % unknown[:20])
        if missing:
            _fail(codes, "IDS_MISSING", "映射表声明了 GLB 里不存在的 ID: %s" % missing[:20])
        present_roles = {pid: e for pid, e in roles.items() if pid in set(ids)}
        res["mapped_parts"] = len(present_roles)
        res["mapped_vertices"] = sum(1 for v in vals if v in present_roles)
        res["coverage"] = round(res["mapped_vertices"] / len(vals), 4)

    # 去重完全相同的 (code,msg)（多 primitive 刷屏），不同 msg 保留
    seen = set()
    uniq = []
    for c in res["codes"]:
        key = (c["code"], c["msg"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(c)
    res["codes"] = uniq
    res["verdict"] = "PASS" if not uniq else "FAIL"
    return res


def check(glb_path: str, map_path: str) -> dict:
    try:
        with open(map_path, encoding="utf-8") as fh:
            doc = json.load(fh)
    except (OSError, ValueError) as e:
        return {"verdict": "FAIL", "codes": [{"code": "MAP_UNREADABLE", "msg": str(e)}],
                "glb": glb_path}
    return validate(glb_path, doc)




def _runs(ids):
    """有序整数 ID 列表 → 半开区间 [[a,b), ...]（压缩 selection 输出体积）。"""
    out = []
    for v in sorted(set(ids)):
        if out and out[-1][1] == v:
            out[-1][1] = v + 1
        else:
            out.append([v, v + 1])
    return out


def select(glb_path: str, map_doc: dict, roles=None, parts=None) -> dict:
    """按角色/原始 part ID 选顶点与三角（消费 `_PART` + partmap，不改 GLB）。

    roles=None 且 parts=None：选全部已映射 part；只给 roles：按角色选；
    只给 parts：按原始 ID 选（未映射的小件也可选）。返回每个 primitive 的
    顶点/三角计数与半开区间 runs（顶点序/三角序不变，下游可直接建 mask）。
    """
    val = validate(glb_path, map_doc)
    if val["verdict"] != "PASS":
        return {"verdict": "FAIL", "codes": val["codes"], "glb_sha256": val.get("glb_sha256")}
    attr = map_doc.get("attr") or ATTR
    sel = resolve_selection(map_doc, roles=roles, parts=parts)
    if sel["verdict"] != "PASS":
        return {"verdict": "FAIL", "codes": sel["codes"], "glb_sha256": val.get("glb_sha256")}
    req_codes = []
    if sel["unknown_roles"]:
        req_codes.append({"code": "ROLE_UNKNOWN",
                          "msg": "未知角色: %s" % sel["unknown_roles"]})
    if sel["unknown_parts"]:
        req_codes.append({"code": "PART_REQUEST_UNKNOWN",
                          "msg": "请求了未声明 part ID: %s" % sel["unknown_parts"]})
    if not sel["selected_parts"]:
        req_codes.append({"code": "SELECT_EMPTY", "msg": "选择解析为空"})
    if req_codes:
        return {
            "verdict": "FAIL", "codes": req_codes, "glb_path": glb_path,
            "glb_sha256": val["glb_sha256"], "map_rev": map_doc.get("map_rev"),
            "requested": {"roles": sel["roles"], "parts": sel["parts"]},
            "unknown_roles": sel["unknown_roles"],
            "unknown_parts": sel["unknown_parts"],
            "selected_parts": [], "total_selected_vertices": 0,
            "total_selected_triangles": 0, "primitives": [],
        }
    role_map = sel["role_map"]
    roles_req = sel["roles"]
    parts_req = set(sel["parts"])
    selected_parts = sel["selected_parts"]
    unknown_roles = sel["unknown_roles"]
    doc, bin_chunk = read_glb(glb_path)
    per_part = {str(pid): {"role": role_map.get(pid), "vertices": 0, "triangles": 0}
                for pid in selected_parts}
    prims = []
    tot_v = tot_t = 0
    for mi, mesh in enumerate(doc.get("meshes") or []):
        for pi, prim in enumerate(mesh.get("primitives") or []):
            attrs = prim.get("attributes") or {}
            n = int(doc["accessors"][attrs["POSITION"]]["count"])
            vals = [int(round(float(x))) for x in _read_accessor(doc, bin_chunk, attrs[attr])]
            if "indices" in prim:
                idx = [int(x) for x in _read_accessor(doc, bin_chunk, prim["indices"])]
            else:
                idx = list(range(n))
            sel_v = [i for i, v in enumerate(vals) if v in selected_parts]
            sel_set = set(sel_v)
            sel_t = []
            mode = int(prim.get("mode", 4))
            if mode == 4:
                for t in range(len(idx) // 3):
                    a, b, c = idx[3 * t], idx[3 * t + 1], idx[3 * t + 2]
                    if a in sel_set and b in sel_set and c in sel_set:
                        sel_t.append(t)
            for pid_s in per_part:
                pid = int(pid_s)
                per_part[pid_s]["vertices"] += sum(1 for i in sel_v if vals[i] == pid)
            # 按 part 统计三角（取三角首顶点所属 part；零件 0 混合面时等价）
            for t in sel_t:
                pid = str(vals[idx[3 * t]])
                if pid in per_part:
                    per_part[pid]["triangles"] += 1
            prims.append({
                "mesh": mi, "primitive": pi, "vertices_total": n,
                "triangles_total": len(idx) // 3 if mode == 4 else 0,
                "selected_vertices": len(sel_v), "selected_triangles": len(sel_t),
                "vertex_runs": _runs(sel_v), "triangle_runs": _runs(sel_t),
            })
            tot_v += len(sel_v)
            tot_t += len(sel_t)
    return {
        "verdict": "PASS", "glb_path": glb_path,
        "glb_sha256": val["glb_sha256"], "map_rev": map_doc.get("map_rev"),
        "requested": {"roles": roles_req, "parts": sorted(parts_req)},
        "unknown_roles": unknown_roles,
        "unknown_parts": sel["unknown_parts"],
        "selected_parts": selected_parts,
        "per_part": per_part,
        "total_selected_vertices": tot_v, "total_selected_triangles": tot_t,
        "total_vertices": val["total_vertices"],
        "primitives": prims,
    }


def _opt(argv, flag):
    if flag in argv:
        try:
            return argv[argv.index(flag) + 1]
        except IndexError:
            return None
    return None


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3 or argv[0] not in ("check", "select"):
        print("用法: python3 part_map.py check <x.glb> <x.partmap.json> [--json out.json]\n"
              "      python3 part_map.py select <x.glb> <x.partmap.json> "
              "[--role a,b] [--part 7,4] [--json out.json]")
        return 2
    glb, mp = argv[1], argv[2]
    out = _opt(argv, "--json")
    if "--json" in argv and not out:
        print("--json 缺少输出路径")
        return 2
    if argv[0] == "select":
        try:
            with open(mp, encoding="utf-8") as fh:
                doc = json.load(fh)
        except (OSError, ValueError) as e:
            print("PART_SELECT FAIL  MAP_UNREADABLE: %s" % e)
            return 1
        r_arg, p_arg = _opt(argv, "--role"), _opt(argv, "--part")
        roles = [x for x in r_arg.split(",") if x] if r_arg is not None else None
        parts = [int(x) for x in p_arg.split(",") if x] if p_arg is not None else None
        res = select(glb, doc, roles=roles, parts=parts)
        if out:
            with open(out, "w", encoding="utf-8") as fh:
                json.dump(res, fh, ensure_ascii=False, indent=2)
                fh.write("\n")
        print("PART_SELECT %s  parts=%s verts=%s tris=%s" % (
            res.get("verdict"), res.get("selected_parts"),
            res.get("total_selected_vertices", 0), res.get("total_selected_triangles", 0)))
        for c in res.get("codes", []):
            print("  [%s] %s" % (c["code"], c["msg"]))
        return 0 if res.get("verdict") == "PASS" else 1
    res = check(glb, mp)
    if out:
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
    print("PART_MAP %s  parts=%d mapped=%d verts=%d/%d coverage=%.1f%% sha=%s" % (
        res.get("verdict"), res.get("total_parts", 0), res.get("mapped_parts", 0),
        res.get("mapped_vertices", 0), res.get("total_vertices", 0),
        100.0 * float(res.get("coverage") or 0.0),
        (res.get("glb_sha256") or "-")[:12]))
    for c in res.get("codes", []):
        print("  [%s] %s" % (c["code"], c["msg"]))
    return 0 if res.get("verdict") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
