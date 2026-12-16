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


def spine_chain(rig):
    """Ordered central deform spine, or empty if branched or cyclic."""
    ancestry = {}
    for name, row in rig["bones"].items():
        if row["family"] != "spine" or row["name_side"] is not None:
            continue
        current, chain = name, set()
        while (parent := rig["parents"].get(current)) is not None:
            if parent == name or parent in chain:
                return ()
            chain.add(parent)
            current = parent
        ancestry[name] = chain
    chain = tuple(sorted(ancestry, key=lambda n: (len(ancestry[n]), n)))
    return chain if all(a in ancestry[b] for a, b in zip(chain, chain[1:])) else ()


def small_piece_region(name, hint, points, segments, rig, height, *, split_surface=False):
    """Corroborate a hinted surface role before the unweighted-small-part policy.

    This is a role check, not point-to-bone assignment. Unlabeled, detached or
    side-ambiguous fragments remain unresolved. Coordinates follow the binding
    stage's upright asset frame, as for the other part features.
    """
    p = np.asarray(points, dtype=float)
    if (not split_surface or not height > 0 or name.lower().startswith("wgt")
            or p.ndim != 2 or p.shape[1] != 3 or not len(p) or not np.isfinite(p).all()):
        return None
    rows = rig["bones"]

    def near(names, radius):
        d = np.full(len(p), np.inf)
        for key in names:
            if key not in segments:
                continue
            a, b = np.asarray(segments[key], dtype=float)
            along = b - a
            length2 = float(along @ along)
            closest = a + np.clip((p - a) @ along / length2, 0, 1)[:, None] * along if length2 else a
            d = np.minimum(d, np.linalg.norm(p - closest, axis=1))
        return np.quantile(d, .9) <= radius * height

    if hint == "skin_head":
        heads = [n for n, row in rows.items() if row["family"] == "head"
                 and row["name_side"] is None and n in segments]
        for n in heads:
            anchor = np.asarray(segments[n][0], dtype=float)
            z = p[:, 2] - anchor[2]
            if (np.quantile(z, .1) >= -.035 * height and np.quantile(z, .9) <= .21 * height
                    and np.quantile(np.linalg.norm(p[:, :2] - anchor[:2], axis=1), .9) <= .13 * height):
                return "head"
    if hint in ("cloth_upper", "cloth_coat", "accessory_waist") and spine_chain(rig):
        center = [n for n, row in rows.items() if row["name_side"] is None
                  and row["family"] in ("spine", "neck", "pelvis")]
        if near(center, .12):
            return "torso"
    if hint == "shoe" or (hint == "skin_leg" and name.lower().startswith("foot")):
        side = part_side(p, name, rig)["geometry"]
        if side in rig["capabilities"]["leg_chain"]:
            distal = [n for n, row in rows.items()
                      if row["name_side"] == side and row["family"] in ("foot", "toe")]
            if near(distal, .06):
                return "foot"
    return None


def expand(tag, side, rig):
    """Resolve the role vocabulary against a non-numbered skeleton."""
    rows = rig["bones"]
    if tag == "ALL":
        return set(rows)
    if tag == "spine_noroot":
        return set(spine_chain(rig))
    if tag in ("spine_low", "spine_12", "spine_4", "spine_34", "spine_345"):
        spine = spine_chain(rig)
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
