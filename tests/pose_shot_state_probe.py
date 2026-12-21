# -*- coding: utf-8 -*-
"""真实 Blender pose_shot 场景状态事务探针。

在带四元数 Action 的 PassRig 夹具上故意设置非默认场景状态、约束静音、IK_FK 属性、
对象颜色/hide_render，执行会改姿态模式、FK、隔离显示、热力顶点色、图例、渲染和
临时相机的 pose_shot，验证正常/异常/重复执行后资产与场景状态完全恢复且没有数据块泄漏。
"""
import json
import os
import struct
import sys
from pathlib import Path

import bpy

argv = sys.argv[sys.argv.index("--") + 1:]
root = Path(argv[argv.index("--root") + 1]).resolve()
work = Path(argv[argv.index("--work") + 1]).resolve()
sys.path.insert(0, str(root))

from core import pose_shot, pose_state  # noqa: E402

sc = bpy.context.scene
arm = bpy.data.objects["PassRig"]
meshes = [o for o in bpy.data.objects if o.type == "MESH" and o.parent == arm]
act = bpy.data.actions["walk_fixture"]


def flush():
    for _ in range(2):
        bpy.context.view_layer.update()
        bpy.context.evaluated_depsgraph_get().update()


def bind_action():
    ad = arm.animation_data or arm.animation_data_create()
    ad.action = act
    slots = list(getattr(act, "slots", []) or [])
    ad.action_slot = next((s for s in slots
                           if getattr(s, "identifier", "") == "OBPassRig"), None)
    return ad


def action_snapshot():
    ad0 = arm.animation_data
    prev_action = ad0.action if ad0 else None
    prev_slot = ad0.action_slot if ad0 else None
    saved_pose = pose_state.capture_pose_transform(arm)
    ad = bind_action()
    out = {}
    try:
        for f in (1, 9, 17, 25, 33):
            sc.frame_set(f)
            flush()
            rows = {}
            for pb in arm.pose.bones:
                rows[pb.name] = {
                    "q": [round(float(v), 6) for v in pb.rotation_quaternion],
                    "m": [round(float(v), 6) for row in (arm.matrix_world @ pb.matrix) for v in row],
                }
            out[str(f)] = rows
    finally:
        ad.action = prev_action
        if prev_action is not None:
            ad.action_slot = prev_slot
        sc.frame_set(1)
        pose_state.restore_pose_transform(arm, saved_pose, flush=flush)
    return out


def pose_snapshot():
    return {
        "modes": pose_state.capture_rotation_modes(arm),
        "basis": {pb.name: [round(float(v), 6) for row in pb.matrix_basis for v in row]
                  for pb in arm.pose.bones},
        "constraints": {pb.name: [(c.name, bool(c.mute)) for c in pb.constraints]
                        for pb in arm.pose.bones},
        "ik_fk": {pb.name: round(float(pb["IK_FK"]), 6)
                  for pb in arm.pose.bones if "IK_FK" in pb.keys()},
    }


def scene_snapshot():
    sh = sc.display.shading
    return {
        "render": {
            "engine": sc.render.engine,
            "rx": sc.render.resolution_x, "ry": sc.render.resolution_y,
            "pct": sc.render.resolution_percentage,
            "film": bool(sc.render.film_transparent),
            "filepath": sc.render.filepath,
            "fmt": sc.render.image_settings.file_format,
        },
        "camera": sc.camera.name if sc.camera else None,
        "shading": {
            "light": sh.light, "color_type": sh.color_type,
            "show_cavity": bool(sh.show_cavity), "cavity_type": sh.cavity_type,
            "background_type": sh.background_type,
            "background_color": [round(float(v), 4) for v in sh.background_color],
            "show_xray": bool(sh.show_xray), "xray_alpha": round(float(sh.xray_alpha), 4),
        },
        "objects": {ob.name: [bool(ob.hide_render),
                               [round(float(v), 4) for v in ob.color]]
                    for ob in bpy.data.objects},
        "heat_attrs": {m.name: sorted(a.name for a in m.data.color_attributes)
                       for m in meshes},
    }


def png_size(path):
    data = path.read_bytes()[:24]
    return list(struct.unpack(">II", data[16:24])) if data[:8] == b"\x89PNG\r\n\x1a\n" else []


def block_snapshot():
    out = {}
    for attr in ("objects", "cameras", "curves", "meshes", "materials", "images"):
        coll = getattr(bpy.data, attr)
        out[attr] = sorted(coll.keys())
    return out


def action_peak(snap):
    return max(abs(v) for fr in snap.values() for row in fr.values() for v in row["q"])


# 基线：非默认渲染/着色/相机/对象显示/约束/IK_FK，并确认真实四元数骨架。
for m in meshes:
    m.hide_render = False
    m.color = (0.25, 0.5, 0.75, 1.0)
meshes[0].hide_render = True
meshes[0].color = (0.9, 0.1, 0.2, 1.0)
meshes[-1].color = (0.1, 0.9, 0.2, 1.0)

cam_data = bpy.data.cameras.new("ORIGCAM")
cam = bpy.data.objects.new("ORIGCAM", cam_data)
sc.collection.objects.link(cam)
sc.camera = cam

sc.render.engine = "CYCLES"
sc.render.resolution_x, sc.render.resolution_y = 321, 456
sc.render.resolution_percentage = 77
sc.render.film_transparent = True
sc.render.filepath = str(work / "sentinel_render_path")
sc.render.image_settings.file_format = "JPEG"
sh = sc.display.shading
sh.light = "FLAT"
sh.color_type = "MATERIAL"
sh.show_cavity = False
sh.cavity_type = "WORLD"
sh.background_type = "THEME"
sh.background_color = (0.2, 0.3, 0.4)
sh.show_xray = False
sh.xray_alpha = 0.25

target = arm.pose.bones["DEF-upper_arm.L"]
c1 = target.constraints.new("LIMIT_LOCATION")
c1.name = "PS_TEST_ACTIVE"
c1.mute = False
c2 = target.constraints.new("LIMIT_ROTATION")
c2.name = "PS_TEST_MUTED"
c2.mute = True
for pb in arm.pose.bones:
    pb["IK_FK"] = 0.0
    pb.matrix_basis.identity()
flush()

baseline_pose = pose_snapshot()
baseline_scene = scene_snapshot()
baseline_blocks = block_snapshot()
baseline_action = action_snapshot()
# action_snapshot 内已恢复姿态；复核基线稳定
assert pose_snapshot() == baseline_pose
assert scene_snapshot() == baseline_scene

common = [
    "--poses", "DEF-upper_arm.L:x:30;DEF-spine.003:y:20",
    "--views", "front,side", "--res", "160x220",
    "--fk", "1", "--isolate", "arm_L,body_01",
    "--heat", "1", "--heat-thresh", "5",
    "--legend", "1", "--label", "1",
]

runs = []
for tag in ("r1", "r2"):
    outdir = work / ("pose_shot_%s" % tag)
    outdir.mkdir(parents=True, exist_ok=True)
    rc = int(pose_shot.main(["--", "--outdir", str(outdir), "--tag", "ps"] + common))
    p = pose_snapshot()
    s = scene_snapshot()
    b = block_snapshot()
    a = action_snapshot()
    sheet = outdir / "ps_sheet.png"
    heat_json = outdir / "ps_heat.json"
    shot_files = sorted(str(x.name) for x in outdir.glob("ps_*.png"))
    single = next((x for x in outdir.glob("ps_rest_front.png")), None)
    runs.append({
        "tag": tag, "rc": rc,
        "pose_equal": p == baseline_pose,
        "scene_equal": s == baseline_scene,
        "blocks_equal": b == baseline_blocks,
        "action_equal": a == baseline_action,
        "sheet_exists": sheet.is_file() and sheet.stat().st_size > 1000,
        "heat_json_exists": heat_json.is_file(),
        "manifest_exists": (outdir / "manifest.json").is_file(),
        "shot_files": shot_files,
        "sheet_size": png_size(sheet) if sheet.is_file() else [],
        "shot_size": png_size(single) if single is not None else [],
        "extra_objects": sorted(set(b["objects"]) - set(baseline_blocks["objects"])),
        "extra_cameras": sorted(set(b["cameras"]) - set(baseline_blocks["cameras"])),
        "extra_curves": sorted(set(b["curves"]) - set(baseline_blocks["curves"])),
        "extra_materials": sorted(set(b["materials"]) - set(baseline_blocks["materials"])),
        "extra_images": sorted(set(b["images"]) - set(baseline_blocks["images"])),
        "pose": p, "scene": s,
    })

# 异常退出：在渲染/热力图/图例/临时图集都执行后、_dump_heat 阶段注入异常，
# 要求 finally 仍恢复完整场景状态、姿态并清理所有临时数据块。
orig_dump_heat = pose_shot._dump_heat
def boom_dump_heat(*a, **k):
    raise RuntimeError("injected pose_shot dump_heat failure")
pose_shot._dump_heat = boom_dump_heat
exc_raised = False
exc_out = work / "pose_shot_exc"
exc_out.mkdir(parents=True, exist_ok=True)
try:
    try:
        pose_shot.main(["--", "--outdir", str(exc_out), "--tag", "ps"] + common)
    except RuntimeError as e:
        exc_raised = "injected pose_shot dump_heat failure" in str(e)
finally:
    pose_shot._dump_heat = orig_dump_heat
exc_pose = pose_snapshot()
exc_scene = scene_snapshot()
exc_blocks = block_snapshot()
exc_action = action_snapshot()

# 异常后再次正常执行，确认没有累计污染/数据块增长。
outdir3 = work / "pose_shot_r3"
outdir3.mkdir(parents=True, exist_ok=True)
rc3 = int(pose_shot.main(["--", "--outdir", str(outdir3), "--tag", "ps"] + common))
r3_pose = pose_snapshot()
r3_scene = scene_snapshot()
r3_blocks = block_snapshot()
r3_action = action_snapshot()

result = {
    "modes_before": baseline_pose["modes"],
    "constraints_before": baseline_pose["constraints"]["DEF-upper_arm.L"],
    "action_quat_axis_peak": round(max(abs(v) for fr in baseline_action.values()
                                      for row in fr.values() for v in row["q"][1:]), 6),
    "action_peak": round(action_peak(baseline_action), 6),
    "cycles_before": baseline_scene["render"]["engine"],
    "runs": runs,
    "exc": {
        "raised": exc_raised,
        "pose_equal": exc_pose == baseline_pose,
        "scene_equal": exc_scene == baseline_scene,
        "blocks_equal": exc_blocks == baseline_blocks,
        "action_equal": exc_action == baseline_action,
        "extra_objects": sorted(set(exc_blocks["objects"]) - set(baseline_blocks["objects"])),
        "extra_cameras": sorted(set(exc_blocks["cameras"]) - set(baseline_blocks["cameras"])),
        "extra_curves": sorted(set(exc_blocks["curves"]) - set(baseline_blocks["curves"])),
        "extra_materials": sorted(set(exc_blocks["materials"]) - set(baseline_blocks["materials"])),
        "extra_images": sorted(set(exc_blocks["images"]) - set(baseline_blocks["images"])),
    },
    "r3": {
        "rc": rc3,
        "pose_equal": r3_pose == baseline_pose,
        "scene_equal": r3_scene == baseline_scene,
        "blocks_equal": r3_blocks == baseline_blocks,
        "action_equal": r3_action == baseline_action,
        "sheet_exists": (outdir3 / "ps_sheet.png").is_file(),
    },
}
(work / "pose_shot_probe_result.json").write_text(
    json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
print("POSE_SHOT_PROBE OK", work / "pose_shot_probe_result.json")
