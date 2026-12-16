"""Read-only biped rig capabilities. Names are hints; no bone or part is renamed."""
from __future__ import annotations

from dataclasses import dataclass
import re

import numpy as np

from core.side import geo_side_2d, side_axis, side_of_english, side_of_name


@dataclass(frozen=True)
class Bone:
    name: str
    parent: str | None
    head: tuple[float, float, float]
    deform: bool = True


# Original numbered-profile vocabulary (also used by the legacy role policy).
_FAMILY = (
    ("head", ("DEF-spine.005", "DEF-spine.006")),
    ("spine", ("DEF-spine", "DEF-spine.001", "DEF-spine.002",
               "DEF-spine.003", "DEF-spine.004")),
    ("pelvis", ("DEF-pelvis",)),
    ("thigh", ("DEF-thigh",)),
    ("shin", ("DEF-shin",)),
    ("foot", ("DEF-foot", "DEF-toe")),
    ("breast", ("DEF-breast",)),
    ("shoulder", ("DEF-shoulder",)),
    ("upper_arm", ("DEF-upper_arm",)),
    ("forearm", ("DEF-forearm",)),
    ("hand", ("DEF-hand", "DEF-palm")),
    ("finger", ("DEF-thumb", "DEF-f_index", "DEF-f_middle", "DEF-f_ring", "DEF-f_pinky")),
    ("hair", ("DEF-hair_",)),
)


def legacy_family(bone: str) -> str:
    for fam, prefixes in _FAMILY:
        for p in prefixes:
            if bone == p or bone.startswith(p):     # DEF-hair_ 这类前缀本身带下划线，别再补
                return fam
    return "other"


_ALIASES = {
    "hips": "pelvis", "hip": "pelvis", "pelvis": "pelvis", "root": "root",
    "spine": "spine", "chest": "spine", "upperchest": "spine", "neck": "neck",
    "head": "head", "shoulder": "shoulder", "clavicle": "shoulder",
    "arm": "upper_arm", "upperarm": "upper_arm", "forearm": "forearm",
    "lowerarm": "forearm", "hand": "hand", "thigh": "thigh", "upleg": "thigh",
    "upperleg": "thigh", "femur": "thigh", "leg": "shin", "shin": "shin",
    "lowerleg": "shin", "calf": "shin", "foot": "foot",
    "toe": "toe", "toebase": "toe",
}
_CHAINS = {"arm_chain": ("upper_arm", "forearm", "hand"), "leg_chain": ("thigh", "shin", "foot")}
_PAIRED = {fam for chain in _CHAINS.values() for fam in chain}


def _parts(name):
    stem = name.rsplit(":", 1)[-1]
    # Use shared word-side recognition, including unprefixed LeftArm/RightArm.
    side = side_of_name(name) or side_of_english(":" + stem)
    stem = re.sub(r"^(?:DEF-|ORG-|MCH-)", "", stem, flags=re.I)
    stem = re.sub(r"^(Left|Right)(?=[A-Z_]|$)|[._](L|R)(?=[._]|$)", "", stem)
    stem = re.sub(r"\d+$", "", stem)
    key = re.sub(r"[^a-z]", "", stem.lower())
    fam = _ALIASES.get(key, "other")
    prior = legacy_family(name)
    if prior != "other" and not (prior == "foot" and fam == "toe"):
        fam = prior
    return fam, side


def inspect(bones):
    """Record named families, corroborated chains and a rig-relative side frame.

    An unsupported/ambiguous rig is reported as such, never assigned a world-axis default.
    Parent traversal admits intermediate control/twist bones but never cycles.
    """
    by_name = {bone.name: bone for bone in bones}
    info = {name: {"family": fam, "name_side": side, "parent": by_name[name].parent}
            for name in by_name if by_name[name].deform for fam, side in [_parts(name)]}
    slots = {}
    for name, row in info.items():
        slots.setdefault((row["family"], row["name_side"]), []).append(name)

    def descends(child, parent):
        seen = {child}
        while child in by_name:
            child = by_name[child].parent
            if child in seen:
                return False
            if child == parent:
                return True
            seen.add(child)
        return False

    caps = {key: [side for side in ("L", "R")
                  if any(descends(b, a) and descends(c, b)
                         for a in slots.get((chain[0], side), ())
                         for b in slots.get((chain[1], side), ())
                         for c in slots.get((chain[2], side), ()))]
            for key, chain in _CHAINS.items()}
    matched, dirs = {}, []
    for fam in sorted(_PAIRED):
        left, right = slots.get((fam, "L"), []), slots.get((fam, "R"), [])
        if len(left) != 1 or len(right) != 1:
            continue
        l, r = (np.asarray(by_name[n].head[:2]) for n in (left[0], right[0]))
        dist = np.linalg.norm(l - r)
        if dist <= 1e-6:
            continue
        dirs.append((l - r) / dist)
        matched.update({fam + ".L": l, fam + ".R": r})
    warnings = []
    axis = mid = None
    if not dirs:
        warnings.append("NO_MIRROR_PAIRS")
    elif np.any(np.asarray(dirs) @ np.asarray(dirs).T <= 0.0):
        warnings.append("OPPOSED_MIRROR_PAIRS")
    else:
        axis, mid, _ = side_axis(matched)
    for name, row in info.items():
        p = by_name[name].parent
        if row["family"] in _PAIRED and row["name_side"] and p in info:
            pr = info[p]
            if pr["family"] in _PAIRED and pr["name_side"] not in (None, row["name_side"]):
                warnings.append("CROSS_SIDE_PARENT:" + name)
    profile = ("numbered" if {"DEF-spine", "DEF-spine.001", "DEF-spine.002",
                              "DEF-spine.003", "DEF-spine.004"} <= set(info) else "generic")
    return {"profile": profile, "parents": {name: b.parent for name, b in by_name.items()},
            "axis_xy": None if axis is None else axis.tolist(),
            "mid_xy": None if mid is None else mid.tolist(), "mirror_pairs": len(dirs),
            "capabilities": caps, "warnings": warnings, "bones": info}


def part_side(points, name, rig, eps=0.005):
    named = side_of_name(name)
    geom = "unknown"
    if len(points) and rig["axis_xy"] is not None:
        tags = geo_side_2d(np.asarray(points)[:, :2], rig["mid_xy"], rig["axis_xy"], eps=eps)
        left, right = int((tags == -1).sum()), int((tags == 1).sum())
        # A handful of vertices over the seam does not make the entire shell bilateral.
        limit = 0.05 * len(tags)
        geom = ("both" if left > limit and right > limit else
                "L" if left > limit else "R" if right > limit else "center")
    return {"name": named, "geometry": geom,
            "side_conflict": bool(named and geom in ("L", "R") and named != geom)}


def expand(tag, side, rig):
    """Resolve the existing role vocabulary against non-numbered skeletons.

    Region-specific torso tags use the available spine chain, not an invented
    numbered-joint mapping. This adapter does not change the old Rigify profile.
    """
    rows = rig["bones"]
    if tag == "ALL":
        return set(rows)
    spine = [n for n, r in rows.items() if r["family"] == "spine" and r["name_side"] is None]
    # Order by ancestry, not world height (the rest pose can be tilted).
    def ancestors(n):
        seen = {n}
        chain = set()
        while n in rig["parents"] and rig["parents"][n] not in seen | {None}:
            n = rig["parents"][n]
            chain.add(n)
            seen.add(n)
        return chain
    spine = sorted(spine, key=lambda n: (len(ancestors(n)), n))
    coherent = all(a in ancestors(b) for a, b in zip(spine, spine[1:]))
    if tag == "spine_noroot":
        return set(spine) if coherent else set()
    if tag in ("spine_low", "spine_12", "spine_4", "spine_34", "spine_345"):
        if not coherent:
            return set()
        ix = max(1, (len(spine) + 1) // 2)
        if tag in ("spine_low", "spine_12"):
            return set(spine[:ix])
        return set(spine[-1:] if tag == "spine_4" else spine[ix - 1:])
    families = {"spine_5": {"neck"}, "foot": {"foot", "toe"}}.get(tag, {tag})
    chosen = {n for n, r in rows.items() if r["family"] in families
              and (r["name_side"] is None or r["name_side"] == side)}
    # Head is the rigid fallback for recognized hair role when no deform hair chain exists.
    if tag == "hair" and not chosen:
        chosen = {n for n, r in rows.items() if r["family"] == "head"}
    return chosen
