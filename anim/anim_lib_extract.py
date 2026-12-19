"""anim_lib_extract.py — 把 Tripo 库存动画抽成资产无关的 clip JSON（动画库第一步）

    blender -b --factory-startup --python _rigcheck/animlib_extract.py -- <src.fbx|src.glb> --out <dir> [--clip 名]

为什么要有这一层：
  Tripo 的绑定坏了（`docs/130`：四肢主骨 0 权重、78% 超线），但**动画曲线是好的且与权重无关**——
  纯 41 骨旋转。库存只有 3 条（afraid / angry_01 / agree），来源散在 6 个动作包与莲的 GLB 里，
  会员已过期、重下不下来。这批曲线是全项目唯一无法再生的生成端资产，必须先抽出来固化。

存什么：
  每骨每帧一个**相对 rest 的局部姿态旋转**，直接取 Blender pose bone 的
  `rotation_quaternion`（identity 即零旋转）；它已经在骨局部 rest 坐标系里。
  应用时直接写目标骨 `tgt.rotation_quaternion = d`，不要再乘目标 rest 朝向
  （旧版 `d @ R_tgt` 会把 X 向骨上的恒等旋转也转成 90°，见 animlib_apply 注释）。
  稀疏曲线不记录未动骨，所以另存完整 rest_bones（名字/父子/头尾/matrix_local）
  供下游映射解剖位置，且全骨架不依赖 active action 里碰巧有运动的骨。

clip JSON 结构：
  {clip, source_file, source_asset, fps, frame_start, frame_end, frames,
   coordinate_system, rest_bones: [{name,parent,head,tail,matrix_local}],
   bones: {bone: [[w,x,y,z] × frames]}}  # bones 仅存有动的稀疏曲线，rest_bones 存完整骨架

注意：`bpy.context.scene.frame_set` 必须在插 action 之后才有意义——这里反过来，只读取
（源骨架的动作已经在 bpy.data.actions 里），所以每帧 frame_set + view_layer.update 后读
pose_bone.rotation_quaternion 即可，不需要写键。

槽位（R38-F62）：4.4+/5.x 的动作分 slot，必须绑「属于本骨架」的那个——绑错读出来全是
rest。slot 归属走 `riglib.bind_action`（`OB`+骨架名精确匹配；单 slot 且未绑到别人时兜底），
匹配不到 → `SKIP_SLOT` 跳过；抽出来全骨恒等 → `CLIP_EMPTY` 不写盘。clip JSON 记 `slot`
出处，事后能分辨「源本来没动」还是「绑错 slot」。

退出码：0=至少抽出一条可用 clip；2=没产出（用法错误 / 无骨架 / 无动作 / slot 全不匹配 / 全空）。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import bpy
import sys as _sys, os as _os
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
from proc_io import write_json  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from riglib import import_model, bind_action, clear_pose  # noqa: E402  （导入收口 2026-12-02：工厂重置+按扩展名分发唯一实现）


def _die(msg: str):
    """用法/数据不可用 → stderr + rc=2（0=至少抽出一条可用 clip）。"""
    print(f"FAIL {msg}", file=sys.stderr)
    raise SystemExit(2)


def argv():
    a = _argv()
    if not a:
        _die("用法: blender -b --python animlib_extract.py -- <src> --out <dir> [--clip 名]")
    src = Path(a[0])
    out = Path(a[a.index("--out") + 1]) if "--out" in a else Path("_animlib/clips")
    want = a[a.index("--clip") + 1] if "--clip" in a else None
    return src, out, want


def import_any(src: Path):
    # 2026-12-02 收口：工厂重置+按扩展名分发已收进 riglib.import_model（本函数曾是第三份同构实现）
    _meshes, arms, _o = import_model(str(src))
    if not arms:
        _die("源文件没有骨架")
    return arms[0]


def extract(src: Path, out_dir: Path, want: str | None):
    arm = import_any(src)
    if arm.animation_data is None:
        _die("源骨架没有动画数据")
    acts = [a for a in bpy.data.actions]
    if not acts:
        _die("源文件没有 action")
    # GLB 多动画：每个 action 各抽一条；FBX 通常只有一条
    print(f"SRC {src.name} arm={arm.name} bones={len(arm.data.bones)} actions={len(acts)}")
    fps = bpy.context.scene.render.fps
    made, skipped, empty = [], [], []
    rest_bones = []
    for b in arm.data.bones:
        rest_bones.append({
            "name": b.name,
            "parent": b.parent.name if b.parent else None,
            "head": [round(float(x), 6) for x in b.head_local],
            "tail": [round(float(x), 6) for x in b.tail_local],
            "matrix_local": [[round(float(v), 6) for v in row] for row in b.matrix_local],
        })
    used_names = set()
    for act in acts:
        clip = act.name.split("|")[-1].strip()
        clip = re.sub(r"\.\d{3}$", "", clip)          # Blender 去重后缀 .001
        if want and not clip.startswith(want):
            continue
        f0, f1 = (int(round(x)) for x in act.frame_range)
        # 5.x 槽位动作必须绑「属于本骨架」的 slot，否则读出来全是 rest。
        # R38-F62：原实现盲取 slots[0] 且把设 slot 失败的异常整段吞掉——多 slot 源
        # （骨架 + 相机 / 别的骨架）时可能抢到别人的 slot，于是每骨都读成恒等，
        # 再被下面「丢掉全程恒等」过滤成 bones={} 的空 clip，全程无报错。
        # 现走 riglib.bind_action：OB+骨架名精确匹配 → 单 slot 且未绑到别人 → 都不满足
        # 返回 None，这里如实跳过（SKIP_SLOT），绝不把空 clip 写进库。
        ad, slot = bind_action(arm, act)
        if slot is None and getattr(act, "slots", None):
            ids = [getattr(s, "identifier", "?") for s in act.slots]
            print(f"  SKIP_SLOT {clip}：action 的 slot 不属于骨架 {arm.name}（slots={ids}）")
            skipped.append((clip, ids))
            continue
        for pb in arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
        # 每换一条动作先把姿态清回 rest：5.2 实测「slot 不匹配时 frame_set 不会重算骨架」，
        # 骨会停在**上一条动作最后一帧**的姿势上 —— 于是逐帧读到的是冻结的旧姿态（看着有数，
        # 全是假的），比读成 rest 更难发现。清干净后绑错 slot 一定读成恒等，交给 CLIP_EMPTY 拦。
        clear_pose(arm, keep_mode=True)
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
        if not keep:
            # 一条曲线都没动 = 空 clip。装到自家骨架上会「装成功但一动不动」，
            # 写进库只会让下游误以为这条动作可用 → 不写盘，报 CLIP_EMPTY。
            print(f"  CLIP_EMPTY {clip}：{len(bones)} 骨全恒等"
                  f"（slot={getattr(slot, 'identifier', None)}），未写盘")
            empty.append(clip)
            continue
        # 同一源里 stripping .001 后同名 action 不能静默覆盖前一条
        base_clip = clip
        if clip in used_names:
            k = 2
            while "%s_%d" % (base_clip, k) in used_names:
                k += 1
            clip = "%s_%d" % (base_clip, k)
            print("  WARN clip 名冲突 %s，改存 %s" % (base_clip, clip))
        used_names.add(clip)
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
            # 完整 rest 骨架（含未动骨）：下游映射/重定向必须按它做，不能看 keep 里的骨猜解剖位置
            "coordinate_system": "blender_armature_local_z_up_right_handed",
            "rest_bones": rest_bones,
            # 判据出处：这条 clip 是靠哪个 slot 读出来的（R38-F62 之前这个信息完全没留，
            # 空 clip 无法追查是「源没动」还是「绑错 slot」）。
            "slot": getattr(slot, "identifier", None),
            "bones": keep,
        }
        out_dir.mkdir(parents=True, exist_ok=True)
        dst = out_dir / f"{clip}.json"
        write_json(dst, rec)
        made.append((clip, rec["frames"], len(keep), dst))
        print(f"  CLIP {clip:10s} {rec['frames']:3d} 帧  {len(keep)}/{len(arm.data.bones)} 骨有动  → {dst}")
    if not made:
        why = []
        if skipped:
            why.append(f"slot 不匹配 {len(skipped)} 条（{[c for c, _ in skipped]}）")
        if empty:
            why.append(f"空 clip {len(empty)} 条（{empty}）")
        if not why:
            why.append(f"没有匹配 --clip={want}（源里有：{[a.name for a in acts]}）")
        _die("没有可用的 clip：" + "；".join(why))
    return made, skipped, empty


def main() -> int:
    src, out, want = argv()
    made, skipped, empty = extract(src, out, want)
    if skipped or empty:
        print(f"WARN 部分 clip 未产出：slot 不匹配 {len(skipped)} / 空 clip {len(empty)}"
              "（明细见上方 SKIP_SLOT / CLIP_EMPTY）")
    print(f"DONE {len(made)} 条 → {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
