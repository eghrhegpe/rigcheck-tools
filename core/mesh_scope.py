# -*- coding: utf-8 -*-
"""核心角色级 MeshScope：绑定发现 → 选择模式 → 语义分组 → 稳定指纹（纯逻辑，不 import bpy）。

为什么需要：`bpy.data.objects` 里取第一个 MESH 的写法默认了「一个角色只有一个主要网格」。
按材质拆分的资产（lena 的 arm_L_material / leg_L_material / cloth_skirt_material / hair...）
会让动画步态在第一个网格里找不到脚骨顶点，或让统计只看局部。这里不把所有网格「糊成一个数组」
当作唯一口径，而是保留三种粒度：
  - 网格级：每个 mesh 的顶点数、主导骨、包围盒、材质区；
  - 部件级：body / hair / clothing / accessories 聚合计数；
  - 角色级：MeshScope 摘要、稳定 source_hash、未绑定/其他骨架清单。

选择模式：
  - largest        兼容旧单网格资产（按顶点数最大，并列按名）；
  - all_bound      全部绑定到目标骨架的资产网格（walk/run 默认）；
  - semantic_group 在 all_bound 基础上按（部件, 主导骨族, 空间区域）分组；
                   材质只作辅助记录，不参与分组，避免「同一身体区域因材质拆件」被误拆。

绑定口径复用 core.bind_scope（唯一实现；旧路径 bind.bind_scope 兼容转发）：只有 Armature modifier 明确指向非空骨架的网格才算绑定，
WGT-/VIS-/SECTION_* 辅助体不参与资产统计；顺序一律按网格名排序，消除对象列表顺序影响。
"""
from __future__ import annotations

import re
from collections import Counter

from core.bind_scope import (
    armature_target,
    bound_pairs,
    is_helper_mesh,
    other_arm_meshes,
    pick_targets,
    unbound_meshes,
)
from paths_hash import bytes_digest

MODE_LARGEST = "largest"
MODE_ALL_BOUND = "all_bound"
MODE_SEMANTIC_GROUP = "semantic_group"
MODES = (MODE_LARGEST, MODE_ALL_BOUND, MODE_SEMANTIC_GROUP)

HAIR_KEYS = ("hair", "髪", "发", "发型", "bangs", "ponytail", "braid", "ahoge", "sidelock")
CLOTH_KEYS = ("cloth", "skirt", "dress", "shirt", "pants", "trouser", "coat",
              "jacket", "sleeve", "collar", "belt", "shoe", "boot", "sock", "glove")
ACCESSORY_KEYS = ("glass", "earring", "necklace", "ring", "bracelet", "hat", "cap",
                  "crown", "ribbon", "bow", "pin", "accessor", "bag", "watch", "mask")


def _name(obj):
    return getattr(obj, "name", "") or ""


def _object_list(scene_or_objs):
    if scene_or_objs is None:
        return []
    objs = getattr(scene_or_objs, "objects", None)
    return list(objs) if objs is not None else list(scene_or_objs)


def discover_meshes(scene_or_objs, rig):
    """绑定到指定 rig 的资产网格（按名排序，忽略辅助体与未绑定件）。"""
    if rig is None:
        return []
    return sorted((m for m in _object_list(scene_or_objs)
                   if getattr(m, "type", None) == "MESH" and not is_helper_mesh(m)
                   and armature_target(m) is rig),
                  key=_name)


def _materials(mesh):
    mats = getattr(getattr(mesh, "data", None), "materials", None) or ()
    return sorted({_name(m) for m in mats if m is not None and _name(m)})


def _vertex_groups(mesh):
    return {getattr(g, "index", i): _name(g) for i, g in enumerate(getattr(mesh, "vertex_groups", ()) or ())}


def dominant_names(mesh):
    """逐顶点主导骨名（纯逻辑版本；core.rig.dominants 也委托到这里）。"""
    gi = _vertex_groups(mesh)
    out = []
    verts = getattr(getattr(mesh, "data", None), "vertices", None) or ()
    for v in verts:
        best, w, name = "", -1.0, ""
        for g in getattr(v, "groups", ()) or ():
            wt = getattr(g, "weight", 0.0)
            if wt > w:
                w, name = wt, gi.get(getattr(g, "group", None), "")
        out.append(name if name else "")
    return out


def _dominant_profile(mesh):
    dom = dominant_names(mesh)
    counts = Counter(n for n in dom if n)
    primary = ""
    if counts:
        # 次数最多；并列按骨名排序，保证与顶点遍历顺序无关
        primary = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[0][0]
    return {"primary": primary, "counts": dict(sorted(counts.items()))}, dom


def _matrix_xyzw(mw):
    """把 matrix_world 统一成 4x4 行列表；拿不到就返回 None。"""
    if mw is None:
        return None
    try:
        rows = [[float(mw[r][c]) for c in range(4)] for r in range(4)]
        return rows
    except Exception:
        return None


def _coords3(co):
    if hasattr(co, "x") and hasattr(co, "y") and hasattr(co, "z"):
        return float(co.x), float(co.y), float(co.z)
    return float(co[0]), float(co[1]), float(co[2])


def _apply_mw(mw_rows, co):
    x, y, z = _coords3(co)
    if mw_rows is None:
        return (x, y, z)
    return (mw_rows[0][0] * x + mw_rows[0][1] * y + mw_rows[0][2] * z + mw_rows[0][3],
            mw_rows[1][0] * x + mw_rows[1][1] * y + mw_rows[1][2] * z + mw_rows[1][3],
            mw_rows[2][0] * x + mw_rows[2][1] * y + mw_rows[2][2] * z + mw_rows[2][3])


def _mesh_points(mesh):
    verts = getattr(getattr(mesh, "data", None), "vertices", None) or ()
    mw = _matrix_xyzw(getattr(mesh, "matrix_world", None))
    out = []
    for v in verts:
        co = getattr(v, "co", None)
        if co is None:
            continue
        out.append(_apply_mw(mw, co))
    return out


def _bounds(points):
    if not points:
        return {"min": [0.0, 0.0, 0.0], "max": [0.0, 0.0, 0.0],
                "center": [0.0, 0.0, 0.0], "size": [0.0, 0.0, 0.0]}
    xs = [p[0] for p in points]; ys = [p[1] for p in points]; zs = [p[2] for p in points]
    lo = [min(xs), min(ys), min(zs)]; hi = [max(xs), max(ys), max(zs)]
    return {"min": lo, "max": hi,
            "center": [(lo[i] + hi[i]) * 0.5 for i in range(3)],
            "size": [hi[i] - lo[i] for i in range(3)]}


def _union_bounds(all_bounds):
    if not all_bounds:
        return _bounds([])
    lo = [min(b["min"][i] for b in all_bounds) for i in range(3)]
    hi = [max(b["max"][i] for b in all_bounds) for i in range(3)]
    return {"min": lo, "max": hi,
            "center": [(lo[i] + hi[i]) * 0.5 for i in range(3)],
            "size": [hi[i] - lo[i] for i in range(3)]}


def _bone_family(bone):
    """主导骨族（去掉左右后缀，保留语义：arm/leg/torso/head/hair/skirt/...）。"""
    b = (bone or "").lower()
    if not b:
        return "none"
    for pre in ("def-", "org-", "mmd_", "rig-"):  # 常见前缀
        if b.startswith(pre):
            b = b[len(pre):]
            break
    base = re.sub(r"(?:[._-][lr]|[._-]\d+)$", "", b)
    if any(k in base for k in ("hand", "finger", "thumb", "palm", "wrist")) or base.startswith("f_"):
        return "arm"
    if any(k in base for k in ("upper_arm", "forearm", "shoulder", "arm", "clavicle")):
        return "arm"
    if any(k in base for k in ("thigh", "shin", "foot", "toe", "leg", "ankle", "heel")):
        return "leg"
    if "head" in base or "neck" in base:
        return "head"
    if "hair" in base:
        return "hair"
    if "skirt" in base:
        return "skirt"
    if any(k in base for k in ("pelvis", "hip", "spine", "chest", "waist", "root")):
        return "torso"
    return base or "none"


def _keyword_hit(text, keys):
    """短关键词要求字母边界，避免 spine 命中 pin 这类骨名误分类。"""
    for k in keys:
        if len(k) <= 3:
            if re.search(r"(?<![a-z])" + re.escape(k) + r"(?![a-z])", text):
                return True
        elif k in text:
            return True
    return False


def _classify_part(mesh, dom_profile):
    names = " ".join([_name(mesh)] + _materials(mesh) + list(_vertex_groups(mesh).values())).lower()
    bone = (dom_profile.get("primary") or "").lower()
    hay = names + " " + bone
    if _keyword_hit(hay, HAIR_KEYS):
        return "hair"
    if _keyword_hit(hay, CLOTH_KEYS):
        return "clothing"
    if _keyword_hit(hay, ACCESSORY_KEYS):
        return "accessories"
    return "body"


def _spatial_region(center_z, scope_bounds):
    lo, hi = scope_bounds["min"][2], scope_bounds["max"][2]
    span = hi - lo
    if span <= 1e-9:
        return "z:mid"
    r = (center_z - lo) / span
    if r < 1.0 / 3.0:
        return "z:low"
    if r < 2.0 / 3.0:
        return "z:mid"
    return "z:high"


def _mesh_fingerprint(name, points, profile):
    """几何指纹：名称 + 顶点数 + 世界坐标序列（不含权重/主导骨，分项正交）。"""
    # 口径统一走 paths_hash.bytes_digest（哈希只有一份实现，见 tests/test_sha256_unified.py）
    parts = [name, "|%d|" % len(points)]
    for p in points:
        parts.append("%.6f,%.6f,%.6f;" % (p[0], p[1], p[2]))
    return bytes_digest("".join(parts).encode("utf-8"))


def _topology_digest(mesh):
    """拓扑指纹：边与面顶点索引（与面/边列出顺序无关，只看实际连接）。"""
    data = getattr(mesh, "data", None)
    edges = []
    for e in getattr(data, "edges", ()) or ():
        try:
            a, b = int(e.vertices[0]), int(e.vertices[1])
        except Exception:
            try:
                a, b = int(e[0]), int(e[1])
            except Exception:
                continue
        edges.append((min(a, b), max(a, b)))
    edges = sorted(set(edges))
    faces = []
    for poly in getattr(data, "polygons", ()) or ():
        vs = getattr(poly, "vertices", None)
        if vs is None:
            continue
        try:
            faces.append(tuple(int(i) for i in vs))
        except Exception:
            continue
    faces = sorted(set(faces))
    parts = ["E%d;" % len(edges)]
    for a, b in edges:
        parts.append("%d-%d;" % (a, b))
    parts.append("F%d;" % len(faces))
    for f in faces:
        parts.append(",".join(str(i) for i in f) + ";")
    return bytes_digest("".join(parts).encode("utf-8"))


def _weights_digest(mesh):
    """权重指纹：逐顶点归一化后的 (骨名, 权重) 列表；忽略组/顶点列出顺序。"""
    gi = _vertex_groups(mesh)
    verts = getattr(getattr(mesh, "data", None), "vertices", None) or ()
    parts = ["V%d|" % len(verts)]
    for v in verts:
        rows = []
        for g in getattr(v, "groups", ()) or ():
            try:
                wt = float(getattr(g, "weight", 0.0))
            except Exception:
                wt = 0.0
            if wt <= 0.0:
                continue
            nm = gi.get(getattr(g, "group", None), str(getattr(g, "group", "")))
            rows.append((nm, round(wt, 6)))
        rows.sort(key=lambda kv: (kv[0], -kv[1]))
        parts.append("|".join("%s:%.6f" % kv for kv in rows) + ";")
    return bytes_digest("".join(parts).encode("utf-8"))


def _skeleton_digest(arm):
    """骨架指纹：骨名、父骨名与 rest head/tail（按骨名排序，顺序无关）。"""
    bones = getattr(getattr(arm, "data", None), "bones", None) if arm is not None else None
    rows = []
    for b in bones or ():
        if b is None:
            continue
        nm = _name(b)
        if not nm:
            continue
        parent = getattr(b, "parent", None)
        pnm = _name(parent) if parent is not None else ""
        head = getattr(b, "head_local", None) or getattr(b, "head", None)
        tail = getattr(b, "tail_local", None) or getattr(b, "tail", None)
        def _xyz(v):
            if v is None:
                return (0.0, 0.0, 0.0)
            return _coords3(v)
        hx, hy, hz = _xyz(head); tx, ty, tz = _xyz(tail)
        rows.append("%s|%s|%.6f,%.6f,%.6f|%.6f,%.6f,%.6f;" % (
            nm, pnm, hx, hy, hz, tx, ty, tz))
    parts = ["B%d|" % len(rows)]
    parts.extend(sorted(rows))
    return bytes_digest("".join(parts).encode("utf-8"))


def _action_fcurves(act):
    """Blender 5.2 分层 Action（layers/strips/channelbags）兼容；旧版 action.fcurves 也支持。

    返回 [(slot_tag, fcurve)]；无法读取 fcurves 时仍保留 action 名称/范围，避免指纹缺失。
    """
    out = []
    direct = getattr(act, "fcurves", None)
    if direct:
        for fcu in direct:
            out.append(("", fcu))
        return out
    for li, layer in enumerate(getattr(act, "layers", ()) or ()):
        for si, strip in enumerate(getattr(layer, "strips", ()) or ()):
            for cb in getattr(strip, "channelbags", ()) or ():
                tag = "L%d.S%d.H%s" % (li, si, getattr(cb, "slot_handle", ""))
                for fcu in getattr(cb, "fcurves", ()) or ():
                    out.append((tag, fcu))
    return out


def _actions_digest():
    """动作指纹：仅在 Blender 运行时且有 action 时计算；纯逻辑测试无 bpy 返回空串。"""
    import sys as _sys
    bpy = _sys.modules.get("bpy")
    if bpy is None:
        return ""
    acts = list(getattr(getattr(bpy, "data", None), "actions", None) or [])
    if not acts:
        return ""
    parts = []
    for act in sorted(acts, key=_name):
        parts.append("ACT:%s;" % _name(act))
        try:
            fr = act.frame_range
            parts.append("range:%.4f,%.4f;" % (float(fr[0]), float(fr[1])))
        except Exception:
            pass
        fcus = _action_fcurves(act)
        for slot_tag, fcu in sorted(fcus, key=lambda tf: (tf[0],
                                                           getattr(tf[1], "data_path", ""),
                                                           getattr(tf[1], "array_index", 0))):
            if slot_tag:
                parts.append("slot:%s;" % slot_tag)
            parts.append("%s[%s]:" % (getattr(fcu, "data_path", ""), getattr(fcu, "array_index", 0)))
            for kp in getattr(fcu, "keyframe_points", ()) or ():
                try:
                    co = kp.co
                    parts.append("%.4f,%.5f;" % (float(co[0]), float(co[1])))
                except Exception:
                    continue
            parts.append(";")
    return bytes_digest("".join(parts).encode("utf-8"))


def _agg_digest(items):
    parts = ["%s:%s;" % (name, digest) for name, digest in sorted(items)]
    return bytes_digest("".join(parts).encode("utf-8"))


class RigScopeError(RuntimeError):
    """严格作用域加载失败：携带机器可读判词（NO_BOUND_MESH/AMBIGUOUS_RIG/EMPTY_SCOPE/LEGACY_FALLBACK）。"""

    def __init__(self, code, issues):
        self.code = code
        self.issues = list(issues or [])
        msg = "; ".join("%s: %s" % (i.get("code"), i.get("message")) for i in self.issues) or str(code)
        super().__init__("[%s] %s" % (code, msg))


def diagnose_scope(scope, scene_or_objs=None):
    """显式列出作用域退化原因，不静默落回旧「首个网格/骨架」假设。

    返回 [{"code": ..., "message": ...}]；正常单骨架全绑定返回 []。
    """
    if scene_or_objs is None:
        objs = list(getattr(scope, "all_meshes", ()) or ())
        if getattr(scope, "armature", None) is not None:
            objs.append(scope.armature)
    else:
        objs = _object_list(scene_or_objs)
    meshes = sorted((o for o in objs if getattr(o, "type", None) == "MESH" and not is_helper_mesh(o)), key=_name)
    arms = sorted((o for o in objs if getattr(o, "type", None) == "ARMATURE"), key=_name)
    issues = []
    if not meshes:
        issues.append({"code": "EMPTY_SCOPE", "message": "场景中没有可评估的 MESH"})
        return issues
    if not arms:
        issues.append({"code": "NO_BOUND_MESH", "message": "有 MESH 但没有 ARMATURE，无法建立绑定作用域"})
        return issues
    bound_targets = {}
    for m in meshes:
        target = armature_target(m)
        if target is not None:
            bound_targets.setdefault(_name(target), []).append(_name(m))
    if not scope.meshes:
        if bound_targets:
            issues.append({"code": "EMPTY_SCOPE", "message": "检测到绑定网格但当前选择模式未纳入任何网格"})
        elif len(arms) > 1:
            issues.append({"code": "AMBIGUOUS_RIG", "message": "存在多个骨架且没有绑定网格，无法唯一确定主骨架"})
        else:
            issues.append({"code": "LEGACY_FALLBACK",
                           "message": "有 MESH 与 ARMATURE 但无 Armature modifier 绑定；旧 load_rig 将回退首个网格"})
        return issues
    if len(bound_targets) > 1:
        issues.append({"code": "AMBIGUOUS_RIG",
                       "message": "多个骨架各自绑定网格: %s" % ", ".join(sorted(bound_targets))})
    return issues


class MeshScope:
    """角色级统一采样上下文；保留网格/部件/角色三级证据。"""

    def __init__(self, armature, mode, meshes, all_meshes, profiles, mesh_groups,
                 dominant_bones, vertex_counts, material_regions, bounds, source_hash,
                 unbound=None, other_arm=None, fingerprint=None, mesh_source_hashes=None):
        self.armature = armature
        self.mode = mode
        self.meshes = list(meshes)
        self.all_meshes = list(all_meshes)
        self.mesh_groups = dict(mesh_groups)
        self.dominant_bones = dict(dominant_bones)
        self.vertex_counts = dict(vertex_counts)
        self.mesh_source_hashes = dict(mesh_source_hashes or {})
        self.material_regions = dict(material_regions)
        self.bounds = bounds
        self.source_hash = source_hash
        self.fingerprint = dict(fingerprint or {})
        self.diagnostics = []
        self.unbound = list(unbound or [])
        self.other_arm = dict(other_arm or {})
        self._profiles = dict(profiles)

    @property
    def mesh_names(self):
        return [_name(m) for m in self.meshes]

    def profile(self, mesh_or_name):
        name = mesh_or_name if isinstance(mesh_or_name, str) else _name(mesh_or_name)
        return self._profiles.get(name)

    def part_of(self, mesh_or_name):
        p = self.profile(mesh_or_name)
        return p["part"] if p else "body"

    def part_map(self):
        return {n: p["part"] for n, p in self._profiles.items()}

    def parts_summary(self):
        out = {}
        for name, p in self._profiles.items():
            part = p["part"]
            slot = out.setdefault(part, {"meshes": [], "vertex_count": 0, "groups": []})
            slot["meshes"].append(name)
            slot["vertex_count"] += p["vertex_count"]
        for name, p in self._profiles.items():
            part = p["part"]
            g = p["group"]
            if g not in out[part]["groups"]:
                out[part]["groups"].append(g)
        for slot in out.values():
            slot["meshes"].sort()
            slot["vertex_count"] = int(slot["vertex_count"])
            slot["groups"].sort()
        return dict(sorted(out.items()))

    def to_dict(self):
        """JSON 友好的完整作用域摘要（对象名/计数/哈希，不包含 bpy 对象）。"""
        return {
            "scope": self.mode,
            "armature": _name(self.armature) if self.armature is not None else None,
            "meshes": len(self.meshes),
            "all_bound": len(self.all_meshes),
            "groups": len(self.mesh_groups),
            "mesh_groups": {k: list(v) for k, v in self.mesh_groups.items()},
            "parts": self.parts_summary(),
            "vertex_counts": dict(sorted(self.vertex_counts.items())),
            "mesh_source_hashes": dict(sorted(self.mesh_source_hashes.items())),
            "dominant_bones": {k: dict(v) for k, v in sorted(self.dominant_bones.items())},
            "material_regions": {k: list(v) for k, v in sorted(self.material_regions.items())},
            "bounds": self.bounds,
            "source_hash": self.source_hash,
            "fingerprint": dict(self.fingerprint),
            "diagnostics": list(self.diagnostics),
            "unbound": list(self.unbound),
            "other_arm": {k: list(v) for k, v in self.other_arm.items()},
        }

    def summary(self):
        """轻量摘要：报告里默认落盘的 scope 块。"""
        d = self.to_dict()
        return {k: d[k] for k in ("scope", "armature", "meshes", "all_bound", "groups",
                                  "parts", "source_hash", "bounds")}


def build_mesh_scope(scene_or_objs, arm=None, mode=MODE_ALL_BOUND, tie_break=None):
    """从场景对象构建 MeshScope；arm 为 None 时按绑定顶点总数选主骨架。"""
    if mode not in MODES:
        raise ValueError("unknown mesh scope mode: %r" % (mode,))
    objs = sorted(_object_list(scene_or_objs), key=_name)
    if arm is None:
        arm, _ = pick_targets(objs, tie_break=tie_break)
    all_meshes = discover_meshes(objs, arm) if arm is not None else []

    mesh_profiles, points_by_name = {}, {}
    for m in all_meshes:
        name = _name(m)
        dom_profile, _ = _dominant_profile(m)
        pts = _mesh_points(m)
        points_by_name[name] = pts
        mesh_profiles[name] = {"mesh": m, "vertex_count": len(pts) or len(
            getattr(getattr(m, "data", None), "vertices", ()) or ()),
            "bounds": _bounds(pts), "materials": _materials(m),
            "dom": dom_profile, "family": _bone_family(dom_profile["primary"])}
    scope_bounds = _union_bounds([p["bounds"] for p in mesh_profiles.values()])

    # 选择模式：先得到 selected_meshes；semantic_group 与 all_bound 都是全绑定网格
    if mode == MODE_LARGEST and all_meshes:
        biggest = sorted(all_meshes, key=lambda m: (mesh_profiles[_name(m)]["vertex_count"], _name(m)))[-1]
        selected_meshes = [biggest]
    else:
        selected_meshes = list(all_meshes)
    selected_names = {_name(m) for m in selected_meshes}

    # 只给 selected 生成部件/分组；all_bound 下小网格也一定保留
    profiles, mesh_groups, dominant_bones = {}, {}, {}
    material_regions, vertex_counts = {}, {}
    hashes, topo_rows, weight_rows = [], [], []
    for m in selected_meshes:
        name = _name(m)
        p = mesh_profiles[name]
        part = _classify_part(m, p["dom"])
        family = p["family"]
        region = _spatial_region(p["bounds"]["center"][2], scope_bounds)
        group_key = "%s|%s|%s" % (part, family, region)
        profiles[name] = {"part": part, "group": group_key, "vertex_count": p["vertex_count"],
                          "bounds": p["bounds"], "materials": p["materials"],
                          "dominant": p["dom"], "family": family, "region": region}
        mesh_groups.setdefault(group_key, []).append(name)
        dominant_bones[name] = {"primary": p["dom"]["primary"], "family": family,
                                "counts": dict(p["dom"]["counts"])}
        vertex_counts[name] = int(p["vertex_count"])
        material_regions[name] = list(p["materials"])
        hashes.append((name, _mesh_fingerprint(name, points_by_name[name], p["dom"])))
        topo_rows.append((name, _topology_digest(m)))
        weight_rows.append((name, _weights_digest(m)))

    for k in mesh_groups:
        mesh_groups[k].sort()
    mesh_groups = dict(sorted(mesh_groups.items()))
    selected_bounds = _union_bounds([profiles[_name(m)]["bounds"] for m in selected_meshes])
    if hashes:
        geometry_hash = _agg_digest(hashes)
        topology_hash = _agg_digest(topo_rows)
        weights_hash = _agg_digest(weight_rows)
        skeleton_hash = _skeleton_digest(arm)
        action_hash = _actions_digest()
        fingerprint = {
            "scope_hash": "",
            "topology_hash": topology_hash,
            "geometry_hash": geometry_hash,
            "skeleton_hash": skeleton_hash,
            "weights_hash": weights_hash,
            "action_hash": action_hash,
        }
        parts = ["mode=%s|arm=%s|" % (mode, _name(arm) if arm is not None else "")]
        for k in ("topology_hash", "geometry_hash", "skeleton_hash", "weights_hash", "action_hash"):
            parts.append(k + "=" + fingerprint[k] + "|")
        source_hash = bytes_digest("".join(parts).encode("utf-8"))
        fingerprint["scope_hash"] = source_hash
    else:
        source_hash = ""
        fingerprint = {"scope_hash": "", "topology_hash": "", "geometry_hash": "",
                       "skeleton_hash": "", "weights_hash": "", "action_hash": ""}

    return MeshScope(
        armature=arm, mode=mode, meshes=selected_meshes, all_meshes=all_meshes,
        profiles=profiles, mesh_groups=mesh_groups, dominant_bones=dominant_bones,
        vertex_counts=vertex_counts, material_regions=material_regions,
        bounds=selected_bounds, source_hash=source_hash,
        unbound=unbound_meshes(objs),
        other_arm=other_arm_meshes(objs, arm) if arm is not None else {},
        fingerprint=fingerprint,
        mesh_source_hashes=dict(hashes),
    )
