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

绑定口径复用 bind.bind_scope：只有 Armature modifier 明确指向非空骨架的网格才算绑定，
WGT-/VIS-/SECTION_* 辅助体不参与资产统计；顺序一律按网格名排序，消除对象列表顺序影响。
"""
from __future__ import annotations

import hashlib
import re
from collections import Counter

from bind.bind_scope import (
    armature_target,
    bound_pairs,
    is_helper_mesh,
    other_arm_meshes,
    pick_targets,
    unbound_meshes,
)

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
    h = hashlib.sha256()
    h.update(name.encode("utf-8"))
    h.update(("|%d|%s|" % (len(points), profile["primary"])).encode("utf-8"))
    for p in points:
        h.update(("%.6f,%.6f,%.6f;" % (p[0], p[1], p[2])).encode("ascii"))
    return h.hexdigest()


class MeshScope:
    """角色级统一采样上下文；保留网格/部件/角色三级证据。"""

    def __init__(self, armature, mode, meshes, all_meshes, profiles, mesh_groups,
                 dominant_bones, vertex_counts, material_regions, bounds, source_hash,
                 unbound=None, other_arm=None):
        self.armature = armature
        self.mode = mode
        self.meshes = list(meshes)
        self.all_meshes = list(all_meshes)
        self.mesh_groups = dict(mesh_groups)
        self.dominant_bones = dict(dominant_bones)
        self.vertex_counts = dict(vertex_counts)
        self.material_regions = dict(material_regions)
        self.bounds = bounds
        self.source_hash = source_hash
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
            "dominant_bones": {k: dict(v) for k, v in sorted(self.dominant_bones.items())},
            "material_regions": {k: list(v) for k, v in sorted(self.material_regions.items())},
            "bounds": self.bounds,
            "source_hash": self.source_hash,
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
    hashes = []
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

    for k in mesh_groups:
        mesh_groups[k].sort()
    mesh_groups = dict(sorted(mesh_groups.items()))
    selected_bounds = _union_bounds([profiles[_name(m)]["bounds"] for m in selected_meshes])
    if hashes:
        h = hashlib.sha256()
        for name, digest in sorted(hashes):
            h.update(name.encode("utf-8") + b":" + digest.encode("ascii") + b";")
        source_hash = h.hexdigest()
    else:
        source_hash = ""

    return MeshScope(
        armature=arm, mode=mode, meshes=selected_meshes, all_meshes=all_meshes,
        profiles=profiles, mesh_groups=mesh_groups, dominant_bones=dominant_bones,
        vertex_counts=vertex_counts, material_regions=material_regions,
        bounds=selected_bounds, source_hash=source_hash,
        unbound=unbound_meshes(objs),
        other_arm=other_arm_meshes(objs, arm) if arm is not None else {},
    )
