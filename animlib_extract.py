"""animlib_extract.py — 把 Tripo 库存动画抽成资产无关的 clip JSON（动画库第一步）

    blender -b --factory-startup --python _rigcheck/animlib_extract.py -- <src.fbx|src.glb> --out <dir> [--clip 名]

为什么要有这一层：
  Tripo 的绑定坏了（`docs/130`：四肢主骨 0 权重、78% 超线），但**动画曲线是好的且与权重无关**——
  纯 41 骨旋转。库存只有 3 条（afraid / angry_01 / agree），来源散在 6 个动作包与莲的 GLB 里，
  会员已过期、重下不下来。这批曲线是全项目唯一无法再生的生成端资产，必须先抽出来固化。

存什么：
  每骨每帧一个**相对 rest 的局部旋转增量** d = L(f) @ R⁻¹（与 `115` 的重定向公式同源）。
  d 与骨架无关，所以应用时只需 tgt.rotation_quaternion = d @ R_tgt，不必带源骨架。

clip JSON 结构：
  {clip, source_file, source_asset, fps, frame_start, frame_end, frames,
   bones: {bone: [[w,x,y,z] × frames]}}

注意：`bpy.context.scene.frame_set` 必须在插 action 之后才有意义——这里反过来，只读取
（源骨架的动作已经在 bpy.data.actions 里），所以每帧 frame_set + view_layer.update 后读
pose_bone.rotation_quaternion 即可，不需要写键。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import bpy


def argv():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if not a:
        raise SystemExit("用法: blender -b --python animlib_extract.py -- <src> --out <dir> [--clip 名]")
    src = Path(a[0])
    out = Path(a[a.index("--out") + 1]) if "--out" in a else Path("_animlib/clips")
    want = a[a.index("--clip") + 1] if "--clip" in a else None
    return src, out, want


def import_any(src: Path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if src.suffix.lower() == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(src))
    elif src.suffix.lower() in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=str(src))
    else:
        raise SystemExit(f"不支持的格式 {src.suffix}")
    arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
    if arm is None:
        raise SystemExit("源文件没有骨架")
    return arm


def extract(src: Path, out_dir: Path, want: str | None):
    arm = import_any(src)
    if arm.animation_data is None:
        raise SystemExit("源骨架没有动画数据")
    acts = [a for a in bpy.data.actions]
    if not acts:
        raise SystemExit("源文件没有 action")
    # GLB 多动画：每个 action 各抽一条；FBX 通常只有一条
    print(f"SRC {src.name} arm={arm.name} bones={len(arm.data.bones)} actions={len(acts)}")
    fps = bpy.context.scene.render.fps
    made = []
    for act in acts:
        clip = act.name.split("|")[-1].strip()
        clip = re.sub(r"\.\d{3}$", "", clip)          # Blender 去重后缀 .001
        if want and not clip.startswith(want):
            continue
        f0, f1 = (int(round(x)) for x in act.frame_range)
        arm.animation_data.action = act
        # 5.x 槽位动作要指定 slot，否则读出来是 rest
        if hasattr(arm.animation_data, "action_slot") and act.slots:
            try:
                arm.animation_data.action_slot = act.slots[0]
            except Exception:
                pass
        for pb in arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
        bones = {}
        for f in range(f0, f1 + 1):
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            for pb in arm.pose.bones:
                q = pb.rotation_quaternion
                bones.setdefault(pb.name, []).append(
                    [round(q.w, 6), round(q.x, 6), round(q.y, 6), round(q.z, 6)])
        # 丢掉全程恒等（没动的骨），库文件小一半
        keep = {}
        for bn, frames in bones.items():
            moved = any(abs(c - (1.0 if i == 0 else 0.0)) > 1e-5
                        for fr in frames for i, c in enumerate(fr))
            if moved:
                keep[bn] = frames
        rec = {
            "clip": clip,
            "source_file": str(src),
            "source_asset": src.parent.name if src.parent.name == "src" else src.stem,
            "fps": fps,
            "frame_start": f0,
            "frame_end": f1,
            "frames": f1 - f0 + 1,
            "source_bones": len(arm.data.bones),
            "bones_moved": len(keep),
            "bones": keep,
        }
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = out_dir / f"{clip}.json"
        dst.write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        made.append((clip, rec["frames"], len(keep), dst))
        print(f"  CLIP {clip:10s} {rec['frames']:3d} 帧  {len(keep)}/{len(arm.data.bones)} 骨有动  → {dst}")
    if not made:
        raise SystemExit(f"没有匹配的 clip（源里有：{[a.name for a in acts]}）")
    return made


def main():
    src, out, want = argv()
    extract(src, out, want)


main()
