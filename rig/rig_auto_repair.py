"""独立的短大腿修复试验。输入只读，输出目录必须不存在。

blender -b --factory-startup --disable-autoexec --python-exit-code 2 \
  -P rig/rig_auto_repair.py -- --src input.blend --work new-directory

PASS=0，REVIEW/REJECT=1，ERROR=2，SKIP=3。只产生候选，永不安装。
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from joint_prior import KNEE_FRAC, TOL  # noqa: E402
from rig.rig_leg_repair import repair  # noqa: E402

POSES = {"left": ("L", -55, 75), "right": ("R", -55, 75),
         "knee": ("L", 0, 90), "back": ("L", 25, 35), "high": ("L", -90, 105)}
RC = {"PASS": 0, "REVIEW": 1, "REJECT": 1, "ERROR": 2, "SKIP": 3}


def decide(before, after):
    """局部筛查策略，独立于共享门禁。距离单位 mm。"""
    errors, warnings = [], []
    for k in ("verdict", "g3", "g6"):
        if after["gate"].get(k) != "OK":
            errors.append("gate:" + k)
    if after["bad_weights"]:
        errors.append("invalid_weights")
    if len(after["ratios"]) != 2 or any(not math.isfinite(r) or abs(r - KNEE_FRAC) > TOL
                                        for r in after["ratios"]):
        errors.append("leg_ratio")
    for key, status in before["gate"].items():
        if status == "OK" and key not in ("verdict", "g3", "g6", "g6t") and after["gate"].get(key) != "OK":
            warnings.append("gate:" + key)
    if after["gate"].get("g6t") != "OK":
        warnings.append("torso_gate")
    for key in ("p999", "abs_p999_mm", "abs_max_mm"):
        a, b = before["torso"].get(key), after["torso"].get(key)
        if a is None or b is None or b > a:
            warnings.append("torso:" + key)
    if after.get("pairs") == 0:
        warnings.append("no_coincident_pairs")
    gain = False
    for key in POSES:
        old, new = before["poses"][key], after["poses"][key]
        if new["gap_mm"] > 3 or new["gap_mm"] > old["gap_mm"] + .01:
            errors.append(key + ":separation")
        if new["over2"] or new["peak"] > 2 or new["peak"] > old["peak"] + .01:
            errors.append(key + ":stretch")
        if new["opposite_mm"] > .1 or new["move_mm"] < 2:
            errors.append(key + ":motion")
        gain |= new["gap_mm"] < old["gap_mm"] - .1 or new["peak"] < old["peak"] - .01
    if not gain:
        errors.append("no_improvement")
    return ("REJECT" if errors else "REVIEW" if warnings else "PASS"), errors + warnings


def _snapshot(path):
    import bpy
    import numpy as np
    from mathutils import Matrix
    from mathutils.kdtree import KDTree

    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    arm, = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    meshes = sorted((o for o in bpy.context.scene.objects
                     if o.type == "MESH" and o.find_armature() == arm), key=lambda o: o.name)
    bones = arm.data.bones
    ankles = [bones["DEF-foot." + side].head_local for side in "LR"]
    axis = ankles[0] - ankles[1]
    axis.z = 0
    axis.normalize()
    ratios = []
    for side in "LR":
        thigh, shin = (bones["DEF-" + k + "." + side].length for k in ("thigh", "shin"))
        ratios.append(thigh / (thigh + shin))
    legs = {s: [] for s in "LR"}
    offset = bad = 0
    edges = []
    for obj in meshes:
        obj.hide_set(False)
        obj.hide_viewport = False
        side = next((s for s in legs if obj.name.split("_")[:2] == ["leg", s]), None)
        names = {g.index: g.name for g in obj.vertex_groups if g.name in bones}
        for vert in obj.data.vertices:
            weights = [(names[g.group], g.weight) for g in vert.groups if g.group in names and g.weight > 0]
            wrong = side and any(k.endswith(".R" if side == "L" else ".L") for k, _ in weights)
            if wrong or len(weights) > 4 or abs(sum(w for _, w in weights) - 1) > .0001:
                bad += 1
            if side:
                legs[side].append(offset + vert.index)
        # 与上轮一致，三角化后计算唯一边，包括四边形对角线。
        tris = np.empty(len(obj.data.loop_triangles) * 3, dtype=np.int32)
        obj.data.loop_triangles.foreach_get("vertices", tris)
        tris = tris.reshape(-1, 3) + offset
        edges.extend(tris[:, pair] for pair in ((0, 1), (1, 2), (2, 0)))
        offset += len(obj.data.vertices)
    if not all(legs.values()):
        raise ValueError("empty leg partition")
    edges = np.unique(np.sort(np.vstack(edges), axis=1), axis=0)

    def positions():
        bpy.context.view_layer.update()
        graph = bpy.context.evaluated_depsgraph_get()
        points = []
        for obj in meshes:
            ev = obj.evaluated_get(graph)
            if len(ev.data.vertices) != len(obj.data.vertices):
                raise ValueError("modifier changes topology")
            co = np.empty(len(ev.data.vertices) * 3, dtype=np.float32)
            ev.data.vertices.foreach_get("co", co)
            m = np.array(ev.matrix_world)
            points.append(co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3])
        result = np.vstack(points)
        if not np.isfinite(result).all():
            raise ValueError("non-finite coordinates")
        return result

    rest = positions()
    tree = KDTree(len(rest))
    for i, co in enumerate(rest):
        tree.insert(co, i)
    tree.balance()
    pairs = np.array([(i, j) for i, co in enumerate(rest)
                      for _, j, _ in tree.find_range(co, .00001) if j > i], dtype=int).reshape(-1, 2)

    def distances(points, idx):
        return np.linalg.norm(points[idx[:, 0]] - points[idx[:, 1]], axis=1)

    lengths = distances(rest, edges)
    valid = lengths > .001
    poses = {}
    for key, (side, hip, knee) in POSES.items():
        for bone in arm.pose.bones:
            bone.matrix_basis = Matrix.Identity(4)
        bpy.context.view_layer.update()
        for name, angle in (("thigh", hip), ("shin", knee)):
            bone = arm.pose.bones["DEF-" + name + "." + side]
            pivot = Matrix.Translation(bone.head)
            bone.matrix = pivot @ Matrix.Rotation(math.radians(angle), 4, axis) @ pivot.inverted() @ bone.matrix
            bpy.context.view_layer.update()
        posed = positions()
        stretch = distances(posed, edges)[valid] / lengths[valid]
        motion = np.linalg.norm(posed - rest, axis=1) * 1000
        gap = distances(posed, pairs) * 1000
        poses[key] = dict(gap_mm=float(gap.max(initial=0)), over3=int(sum(gap > 3)),
                          peak=float(stretch.max()), over2=int(np.count_nonzero(stretch > 2)),
                          move_mm=float(motion[legs[side]].max()),
                          opposite_mm=float(motion[legs["R" if side == "L" else "L"]].max()))
    return dict(poses=poses, ratios=ratios, bad_weights=bad, vertices=offset,
                pairs=len(pairs)), rest, edges


def _gate(path, output):
    import bpy
    from bind import bind_gate

    bpy.ops.wm.open_mainfile(filepath=str(path), use_scripts=False)
    rc = bind_gate.main(["--", "--json", str(output)])
    doc = json.loads(output.read_text(encoding="utf-8"))
    if rc not in (0, 1) or (rc == 0) != (doc["verdict"] == "OK"):
        raise RuntimeError("gate exit code mismatch")
    verdicts = {k: row["verdict"] for k, row in doc.items()
                if k.startswith("g") and isinstance(row, dict) and "verdict" in row}
    verdicts["verdict"] = doc["verdict"]
    return verdicts, doc["g6t"].get("worst") or {}


def run(src, work, report):
    import numpy as np

    if not src.is_file() or src.suffix != ".blend":
        raise ValueError("expected a .blend file")
    digest = hashlib.sha256()
    with src.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    report["source_sha256"] = digest.hexdigest()
    # 与最终文件同目录，重命名不改变相对贴图路径。
    candidate = work / ".trial.blend"
    try:
        try:
            repair(src, candidate)
        except ValueError as exc:
            if candidate.exists():
                raise
            return "SKIP", [str(exc)]
        baseline = None
        for key, path in (("before", src), ("after", candidate)):
            row, rest, edges = _snapshot(path)
            report[key] = row
            if baseline is None:
                baseline = rest, edges
            elif not np.array_equal(edges, baseline[1]) or not np.allclose(rest, baseline[0], atol=1e-6, rtol=0):
                return "REJECT", ["rest_geometry_changed"]
            row["gate"], row["torso"] = _gate(path, work / (key + ".gate.json"))
        # 先验证报告能安全序列化，再放行工程。
        json.dumps(report, allow_nan=False)
        verdict, reasons = decide(report["before"], report["after"])
        if verdict in ("PASS", "REVIEW"):
            target = work / ("candidate.blend" if verdict == "PASS" else "review.blend")
            candidate.rename(target)
            report["candidate"] = target.name
        return verdict, reasons
    finally:
        candidate.unlink(missing_ok=True)


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    args = parser.parse_args(argv)
    work = args.work.resolve()
    try:
        work.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        print("RESULT", json.dumps(dict(verdict="ERROR", rc=2, reasons=[str(exc)])))
        return 2
    report = dict(source=str(args.src.resolve()), poses=POSES)
    try:
        verdict, reasons = run(args.src.resolve(), work, report)
    except Exception as exc:
        import traceback
        traceback.print_exc()
        for key in ("before", "after"):
            try:
                json.dumps(report.get(key), allow_nan=False)
            except (TypeError, ValueError):
                del report[key]
        verdict, reasons = "ERROR", [str(exc)]
    report.update(verdict=verdict, reasons=reasons, rc=RC[verdict])
    (work / "report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False),
                                      encoding="utf-8")
    print("RESULT", json.dumps(dict(verdict=verdict, rc=RC[verdict], report=str(work / "report.json"))))
    return RC[verdict]


if __name__ == "__main__":
    sys.exit(main(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]))
