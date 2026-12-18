"""两个 blend 在同一姿态下的顶点位移差（第五十三轮）

用途：量化"改权重/裁权重"的形变代价——`weight_prune4` 把超 4 影响裁到 4 之后，
形变掉多少毫米必须量出来，否则"裁到合规"只是纸面合规（用户口径：裁重了形变会掉）。
同源拓扑的两个文件（同顶点数/同对象名）逐顶点比较；`--deg 0` 是**正对照**，必须 0.00mm，
不为 0 说明两份文件拓扑不同，后续读数无意义。

用法:
  blender -b A.blend --python pose_pair_delta.py -- A.blend B.blend --bone 左腕 --deg 60 --axis z [--json out.json]
  多骨：--bone 左腕:60 --bone 左ひじ:45（每根带角度）
  --contact-ab 是独立的多骨接触诊断模式，见 README。
"""
import argparse
import hashlib
import json
import math
from pathlib import Path
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
import numpy as np


def _apply(blend, specs, axis, reset=True, mute=False):
    import bpy

    bpy.ops.wm.open_mainfile(filepath=blend)
    arms = [o for o in bpy.data.objects if o.type == 'ARMATURE']
    arm = max(arms, key=lambda a: sum(1 for b in a.data.bones if b.use_deform))
    if reset:
        # 文件里**可能存着非静止姿态**：不清掉的话"rest 正对照"量的是旧姿态下的权重差
        # （Koharu 实测：不清姿态时 rest 读数 1.604mm，清完全 0）。
        for pb in arm.pose.bones:
            pb.location = (0, 0, 0)
            pb.rotation_mode = 'QUATERNION'
            pb.rotation_quaternion = (1, 0, 0, 0)
            pb.scale = (1, 1, 1)
    if mute:
        for pb in arm.pose.bones:
            for c in pb.constraints:
                c.mute = True
    for name, deg in specs:
        pb = arm.pose.bones.get(name)
        if pb is None:
            raise SystemExit("PDELTA-BONE-MISSING %s in %s" % (name, blend))
        pb.rotation_mode = 'XYZ'
        idx = {'x': 0, 'y': 1, 'z': 2}[axis]
        pb.rotation_euler[idx] += deg * 3.141592653589793 / 180.0
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for o in bpy.data.objects:
        if o.type != 'MESH' or not any(m.type == 'ARMATURE' for m in o.modifiers):
            continue
        ev = o.evaluated_get(dg)
        me = ev.to_mesh()
        mw = ev.matrix_world
        co = np.empty(len(me.vertices) * 3, dtype=np.float64)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        co = np.c_[co, np.ones(len(co))] @ np.array(mw.transposed())
        out[o.name] = co[:, :3]
        ev.to_mesh_clear()
    return out


def main(argv):
    a, b = argv[0], argv[1]
    specs, axis, json_out = [], "z", ""
    i = 2
    while i < len(argv):
        if argv[i] == "--bone":
            nm, _, dg = argv[i + 1].partition(":")
            specs.append((nm, float(dg or 0)))
            i += 2
        elif argv[i] == "--deg":
            specs.append((specs[0][0] if specs else "hips", float(argv[i + 1])))
            i += 2
        elif argv[i] == "--axis":
            axis = argv[i + 1]
            i += 2
        elif argv[i] == "--json":
            json_out = argv[i + 1]
            i += 2
        else:
            i += 1
    A = _apply(a, specs, axis, reset="--keep-pose" not in argv, mute="--mute-constraints" in argv)
    B = _apply(b, specs, axis, reset="--keep-pose" not in argv, mute="--mute-constraints" in argv)
    if set(A) != set(B):
        raise SystemExit("PDELTA-TOPO 对象集不同：%s vs %s" % (sorted(A), sorted(B)))
    rows, allmax, tot = [], 0.0, 0
    acc = []
    for name in sorted(A):
        if A[name].shape != B[name].shape:
            raise SystemExit("PDELTA-TOPO %s 顶点数不同 %s vs %s" % (name, A[name].shape, B[name].shape))
        d = np.linalg.norm(A[name] - B[name], axis=1) * 1000.0
        acc.append(d)
        rows.append({"obj": name, "verts": int(len(d)), "max_mm": round(float(d.max()) if len(d) else 0, 3),
                     "gt1mm": int((d > 1).sum()), "gt5mm": int((d > 5).sum())})
        allmax = max(allmax, float(d.max()) if len(d) else 0.0)
        tot += len(d)
    d = np.concatenate(acc) if acc else np.zeros(1)
    rep = {"a": a, "b": b, "pose": specs, "axis": axis, "verts": tot,
           "max_mm": round(allmax, 3), "mean_mm": round(float(d.mean()), 4),
           "p50_mm": round(float(np.percentile(d, 50)), 4),
           "p95_mm": round(float(np.percentile(d, 95)), 4),
           "p999_mm": round(float(np.percentile(d, 99.9)), 4),
           "gt1mm": int((d > 1).sum()), "gt5mm": int((d > 5).sum()), "objects": rows}
    print("PDELTA pose=%s axis=%s verts=%d max=%.3fmm p95=%.3f p99.9=%.3f mean=%.4f gt1mm=%d gt5mm=%d"
          % ("+".join("%s:%.0f" % s for s in specs) or "rest", axis, rep["verts"], rep["max_mm"],
             rep["p95_mm"], rep["p999_mm"], rep["mean_mm"], rep["gt1mm"], rep["gt5mm"]))
    if json_out:
        open(json_out, "w", encoding="utf-8").write(json.dumps(rep, ensure_ascii=False, indent=2))
    return 0


# Opt-in contact diagnosis. The legacy displacement CLI above is unchanged.
POINT_TOL_M = 2e-5
SEVERE_PROXY_MM = 5.0
RAYS = 64
METRICS = ("confirmed", "visible", "severe", "severe_visible")


def parse_spec(raw):
    if not isinstance(raw, dict) or set(raw) != {"pairs", "poses"}:
        raise ValueError("spec requires exactly pairs and poses")
    for key in ("pairs", "poses"):
        block = raw[key]
        if not isinstance(block, dict) or not block or not all(isinstance(k, str) and k.strip() for k in block):
            raise ValueError(f"{key} must be a nonempty labeled object")
    seen_pairs = set()
    for name, pair in raw["pairs"].items():
        if (not isinstance(pair, list) or len(pair) != 2
                or not all(isinstance(n, str) and n.strip() for n in pair) or pair[0] == pair[1]):
            raise ValueError(f"invalid object pair: {name}")
        identity = frozenset(pair)
        if identity in seen_pairs:
            raise ValueError(f"duplicate object pair: {name}")
        seen_pairs.add(identity)
    for label, rows in raw["poses"].items():
        if not isinstance(rows, list):
            raise ValueError(f"invalid pose: {label}")
        seen = set()
        for row in rows:
            if (not isinstance(row, list) or len(row) != 4
                    or not isinstance(row[0], str) or not row[0].strip()
                    or any(type(v) not in (int, float) or not math.isfinite(v) or abs(v) > 360 for v in row[1:])
                    or row[0] in seen):
                raise ValueError(f"invalid or duplicate bone pose: {label}")
            seen.add(row[0])
    return raw


def confirm_pair(a, b, eps):
    from core.si_geom import closest_on_tris
    from self_intersect import _pair_kind

    kind, point, props = _pair_kind(a, b, eps)
    if kind not in ("TRANSVERSE", "EDGE_PIERCE") or point is None:
        return None
    nearest = closest_on_tris([point], *[np.stack((a, b))[:, k] for k in range(3)])[0]
    if np.linalg.norm(nearest - point, axis=1).max() > POINT_TOL_M:
        return None
    return kind, point, props["depth"] * 1000


def _groups(hits):
    visible = {k for k, h in hits.items() if h["visible_rays"]}
    severe = {k for k, h in hits.items() if h["proxy_mm"] > SEVERE_PROXY_MM}
    return dict(confirmed=set(hits), visible=visible, severe=severe, severe_visible=visible & severe)


def compare_hits(before, after, cap):
    a, b = _groups(before), _groups(after)
    added = {k: b[k] - a[k] for k in METRICS}
    removed = {k: a[k] - b[k] for k in METRICS}

    def evidence(hits, changes):
        keys = set.union(*changes.values())
        shown = sorted(keys, key=lambda k: (not hits[k]["visible_rays"], -hits[k]["proxy_mm"], k))[:cap]
        return [dict(pair=list(k), classes=[m for m in METRICS if k in changes[m]], **hits[k]) for k in shown], len(keys) > cap

    ae, ac = evidence(after, added)
    re, rc = evidence(before, removed)
    result = {name: {k: len(group[k]) for k in METRICS}
              for name, group in zip(("baseline", "candidate", "added", "removed"), (a, b, added, removed))}
    return dict(**result, added_evidence=ae, removed_evidence=re, evidence_truncated=ac or rc)


def measure_pose(points, tris, pairs, eps, *, dirs=None):
    """World-meter meshes at one evaluated pose, ordered source triangles are IDs."""
    from core.si_geom import sphere_dirs
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree

    if dirs is None:
        dirs = [Vector(v) for v in sphere_dirs(RAYS)]
    names = sorted(points)
    selected = {n for p in pairs.values() for n in p}
    vt, ft, offsets, triangles, trees = [], [], {}, {}, {}
    iv = it = 0
    for n in names:
        vertices, faces = points[n].tolist(), tris[n].tolist()
        offsets[n] = it
        vt.extend(vertices)
        ft.extend((tris[n] + iv).tolist())
        iv += len(vertices)
        it += len(faces)
        if n in selected:
            triangles[n] = points[n][tris[n]]
            trees[n] = BVHTree.FromPolygons(vertices, faces, all_triangles=True)
    world = BVHTree.FromPolygons(vt, ft, all_triangles=True)
    cloud = np.concatenate(list(points.values()))
    radius = max(2.0, float(np.linalg.norm(np.ptp(cloud, axis=0))) + POINT_TOL_M)
    output = {}
    for label, (a, b) in pairs.items():
        records = {}
        for i, j in trees[a].overlap(trees[b]):
            found = confirm_pair(triangles[a][i], triangles[b][j], eps)
            if found is None:
                continue
            kind, xyz, mm = found
            target = Vector(xyz)
            allowed = {offsets[a] + i, offsets[b] + j}
            rays = 0
            for d in dirs:
                _, _, hit, length = world.ray_cast(target + d*radius, -d)
                rays += int(hit in allowed and abs(length - radius) <= POINT_TOL_M)
            records[(i, j)] = dict(kind=kind, point_m=xyz.tolist(), visible_rays=rays, proxy_mm=mm)
        output[label] = records
    return output


def _same_arrays(a, b):
    return a.keys() == b.keys() and all(np.array_equal(a[n], b[n]) for n in a)


def measure_asset(path, spec, expected=None):
    import bpy
    from core import pose
    from core.eval import rest_world_array, vert_map
    from pose.pose_prims import _clear
    import pose_util
    from self_intersect import DEFAULT_EPS_REL

    with path.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    scene = bpy.context.scene
    objects = {o.name: o for o in scene.objects if o.type == "MESH" and len(o.data.polygons)}
    need_parts = {n for pairs in spec["pairs"].values() for n in pairs}
    need_bones = {row[0] for rows in spec["poses"].values() for row in rows}
    missing_parts = sorted(need_parts - objects.keys())
    if missing_parts:
        raise ValueError(f"missing parts={missing_parts}")
    targets = {m.object for n in need_parts for m in objects[n].modifiers
               if m.type == "ARMATURE" and m.show_viewport and m.object is not None}
    arms = list(targets) if targets else [o for o in scene.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise ValueError("requested parts do not resolve to one armature")
    arm = arms[0]
    if arm.animation_data and (arm.animation_data.action or len(arm.animation_data.nla_tracks)):
        raise ValueError("active armature animation is unsupported by the FK probe")
    missing_bones = sorted(need_bones.difference(arm.pose.bones.keys()))
    if missing_bones:
        raise ValueError(f"missing bones={missing_bones}")
    tris = {}
    # Deliberately fail closed for modifiers that may reorder vertices/triangles.
    for n, o in objects.items():
        if any(m.show_viewport and m.type != "ARMATURE" for m in o.modifiers):
            raise ValueError(f"unsupported active modifier on {n}")
        o.data.calc_loop_triangles()
        tris[n] = np.asarray([tuple(t.vertices) for t in o.data.loop_triangles], dtype=int)
    scale = float(scene.unit_settings.scale_length)
    if not math.isfinite(scale) or scale <= 0:
        raise ValueError("invalid scene unit scale")
    rest = {n: rest_world_array(o) * scale for n, o in objects.items()}
    bones = {n: (arm.data.bones[n].parent.name if arm.data.bones[n].parent else None,
                 tuple(tuple(row) for row in arm.matrix_world @ arm.data.bones[n].matrix_local))
             for n in arm.data.bones.keys()}
    identity = (tris, rest, bones, scale)
    if expected is not None and (not _same_arrays(tris, expected[0]) or not _same_arrays(rest, expected[1])
                                 or bones != expected[2] or scale != expected[3]):
        raise ValueError("A/B identity mismatch: topology, rest vertices, bones or units differ")
    eps = DEFAULT_EPS_REL * float(np.linalg.norm(np.ptp(np.concatenate(list(rest.values())), axis=0)))
    rows = {}
    try:
        for label, angles in spec["poses"].items():
            _clear(arm)
            for bone, x, y, z in angles:
                if not pose.apply_deg(arm, bone, x, y, z, mute_fn=pose_util.mute):
                    raise ValueError(f"cannot apply pose bone {bone}")
            bpy.context.view_layer.update()
            points = {n: p * scale for n, p in vert_map(objects.values()).items()}
            if any(points[n].shape != rest[n].shape or not np.isfinite(points[n]).all() for n in points):
                raise ValueError(f"unexpected evaluated topology or coordinates at pose {label}")
            rows[label] = measure_pose(points, tris, spec["pairs"], eps)
    finally:
        _clear(arm)
    return digest, identity, rows


def _unique_object(items):
    out = {}
    for key, value in items:
        if key in out:
            raise ValueError(f"duplicate JSON key: {key}")
        out[key] = value
    return out


def contact_main(argv=None):
    p = argparse.ArgumentParser(description="Read-only Blender FK pose contact A/B")
    p.add_argument("--baseline", required=True, type=Path)
    p.add_argument("--candidate", required=True, type=Path)
    p.add_argument("--spec", required=True, type=Path)
    p.add_argument("--out", required=True, type=Path)
    p.add_argument("--max-evidence", default=10, type=int)
    a = p.parse_args(argv)
    if a.max_evidence < 0:
        p.error("max-evidence must be nonnegative")
    if a.out.exists() or a.out.is_symlink():
        p.error("out must be a new file")
    spec = parse_spec(read_json(a.spec, object_pairs_hook=_unique_object))
    bsha, identity, b = measure_asset(a.baseline, spec)
    csha, _, c = measure_asset(a.candidate, spec, identity)
    rows = {pose: {pair: compare_hits(b[pose][pair], c[pose][pair], a.max_evidence)
                   for pair in spec["pairs"]} for pose in spec["poses"]}
    report = dict(tool_rev=1, diagnostic_only=True, baseline_sha256=bsha, candidate_sha256=csha,
                  spec=spec, visibility_ray_count=RAYS, severe_proxy_mm=SEVERE_PROXY_MM, poses=rows)
    with a.out.open("x", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"CONTACT_AB {len(rows)} poses × {len(spec['pairs'])} pairs → {a.out}")
    return 0


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    sys.exit(contact_main(args[1:]) if args and args[0] == "--contact-ab" else main(args))
