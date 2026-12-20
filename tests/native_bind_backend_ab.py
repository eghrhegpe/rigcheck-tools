"""Native, supervised A/B; see the bind-layers evidence note for invocation.

Only initial weight generation differs. Use identical armature, candidate sets,
fixed rigid rows, deterministic constraint, topology and official dynamic gate.
Do not use this script as a release entry point.
"""
import argparse
from hashlib import file_digest
import json
from pathlib import Path
import sys

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rigcheck_util import write_json  # noqa: E402
from tools.weight.weight_bind_contract import audit, constrain, mesh_plan  # noqa: E402
from tools.weight.weight_rebind import _pick_arm, plan_part  # noqa: E402


def heat_batch(arm, objects, allowed):
    """Isolate Blender's heat solve; copy inputs and only expose candidate bones."""
    flags = {b.name: b.use_deform for b in arm.data.bones}
    duplicates, matrices = {}, {}
    try:
        for b in arm.data.bones:
            b.use_deform = b.name in allowed
        for o in objects:
            dup = o.copy()
            dup.data = o.data.copy()
            bpy.context.scene.collection.objects.link(dup)
            matrices[o.name] = o.matrix_world.copy()
            dup.parent = None
            dup.matrix_world = matrices[o.name]
            dup.vertex_groups.clear()
            dup.modifiers.clear()
            duplicates[o.name] = dup
        for o in bpy.context.selected_objects:
            o.select_set(False)
        bpy.context.view_layer.objects.active = arm
        arm.select_set(True)
        for o in duplicates.values():
            o.select_set(True)
        result = bpy.ops.object.parent_set(type="ARMATURE_AUTO", keep_transform=True)
        bpy.context.view_layer.update()
        if "FINISHED" not in result:
            raise RuntimeError("heat operator failed: " + repr(result))
        for name, dup in duplicates.items():
            if not np.allclose(np.array(dup.matrix_world), np.array(matrices[name]), atol=1e-6):
                raise RuntimeError("heat changed world matrix: " + name)
        return {name: mesh_plan(dup) for name, dup in duplicates.items()}
    finally:
        for b in arm.data.bones:
            b.use_deform = flags[b.name]
        for dup in duplicates.values():
            me = dup.data
            bpy.data.objects.remove(dup, do_unlink=True)
            bpy.data.meshes.remove(me)


def put(mesh, plan):
    mesh.vertex_groups.clear()
    groups = {}
    for i, influence in enumerate(plan):
        for name, value in influence:
            if name not in groups:
                groups[name] = mesh.vertex_groups.new(name=name)
            groups[name].add([i], value, "REPLACE")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    args.out_dir = args.out_dir.resolve()
    source = Path(bpy.data.filepath)
    with source.open("rb") as fp:
        source_sha = file_digest(fp, "sha256").hexdigest()
    trace = json.loads(args.trace.read_text())
    if trace["source_sha256"] != source_sha:
        raise ValueError("source .blend digest does not match candidate trace")
    arm = _pick_arm()
    if arm is None:
        raise ValueError("missing rig")
    deform = {b.name for b in arm.data.bones if b.use_deform}
    matrices, segments = {}, {}
    for b in arm.data.bones:
        if b.name in deform:
            segments[b.name] = tuple(np.array(arm.matrix_world @ p) for p in (b.head_local, b.tail_local))
    meshes = {o.name: o for o in bpy.context.scene.objects if o.type == "MESH"
              and any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers)}
    if set(meshes) != set(trace["parts"]):
        raise ValueError("trace mesh set does not match the rig")
    args.out_dir.mkdir(parents=True, exist_ok=True)
    if any((args.out_dir / fn).exists() for fn in ("distance.blend", "heat.blend", "ab.json")):
        raise ValueError("A/B output already exists; use a fresh directory")
    candidates, batches, distance, heat = {}, {}, {}, {}
    for name, o in meshes.items():
        ev = trace["parts"][name]
        if len(o.data.vertices) != ev["vertices"]:
            raise ValueError("trace vertex count mismatch: " + name)
        matrices[name] = np.array(o.matrix_world)
        pts = [tuple(o.matrix_world @ v.co) for v in o.data.vertices]
        # Both arms share the same rigid policy; reject the legacy unscoped fallback.
        cs = set(ev["final_candidates"]) & deform if ev["method"] != "rigid_fallback" else set()
        candidates[name] = cs
        if ev["method"] == "rigid" and len(cs) == 1:
            dist = [[(next(iter(cs)), 1.0)] for _ in pts]
            distance[name] = heat[name] = dist
        elif not cs:
            distance[name] = heat[name] = [[] for _ in pts]
        else:
            distance[name] = plan_part(pts, cs, segments, k=len(cs), power=4.0)
            batches.setdefault(tuple(sorted(cs)), []).append(o)
    for bones, batch in batches.items():
        heat.update(heat_batch(arm, batch, set(bones)))
    results = {}
    for method, rows in (("distance", distance), ("heat", heat)):
        results[method] = {}
        for name, o in meshes.items():
            if not np.array_equal(np.array(o.matrix_world), matrices[name]):
                raise RuntimeError("source mesh transform changed: " + name)
            plan = constrain(rows[name], candidates[name])
            put(o, plan)
            results[method][name] = {
                "vertices": len(plan), "candidates": sorted(candidates[name]),
                "initial": audit(rows[name], deform, allowed=candidates[name]),
                "written": audit(mesh_plan(o), deform, allowed=candidates[name]),
            }
        bpy.ops.wm.save_as_mainfile(filepath=str(args.out_dir / (method + ".blend")), copy=True)
    write_json(args.out_dir / "ab.json", {"source_sha256": source_sha, "backends": results})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
