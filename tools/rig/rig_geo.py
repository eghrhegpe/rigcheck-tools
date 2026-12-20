# -*- coding: utf-8 -*-
"""rig_geo.py — 确定性全身骨架器（ADR-009 L0 第 3 项）

输入：任意单网格 .blend（无骨架、无 joints.json、无 ARP/Tripo 依赖）。
输出：带 `DEF-*` 命名形变骨的 Armature + 网格上的 ARMATURE 修改器（权重另有 L1 工具写）。

做什么：只按**包围盒比例**放关节，不猜姿态、不查外部文件。
  - 脊柱 7 段（`DEF-spine` … `DEF-spine.006`），骨名与 Rigify 形变骨同名，
    这样 `weight_rebind.zone_bones` 的白名单可以直接认；
  - 骨盆 / 大腿 / 小腿 / 脚 / 趾 / 胸各一对，肩-上臂-前臂-手各一对；
  - 腕高 `hand_z` 从网格量出来（A-pose 手落在髋附近是常态，不假设 45°）。

不做什么（刻意的边界）：不写权重、不摆 pose、不做 IK/控制骨、不建手指。
这些是「骨架器」之外的事，权重交给 `weight_rebind --rebuild`，
控制骨链那是 rigify/ARP 的活，属 ADR-009 的 L2 可选层。

用法（Blender 内）：
  blender -b x.blend --python tools/rig/rig_geo.py -- --out y.blend [--mesh NAME] [--json r.json]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))
from proc_io import write_json  # noqa: E402
from core.eval import rest_world_array  # noqa: E402

REV = 3

ARMATURE_NAME = "RIG-geo"

# 关节高度按身高归一（0 = 脚底，1 = 头顶）。这些数只描述「人形比例」，
# 不描述这件资产的姿态；改这里就会改所有件的关节位置。
Z_PELVIS = 0.47
Z_SPINE_NODES = (0.47, 0.55, 0.61, 0.67, 0.73, 0.79, 0.845)
Z_HEAD_TIP = 0.97
Z_KNEE = 0.26
Z_ANKLE = 0.07
Z_FOOT_TIP = 0.03
Y_TOE = 0.10
Z_SHOULDER = 0.735
HIP_X = 0.07          # 髋/膝/踝离中线的距离，按半身宽的比例
SHOULDER_X = 0.11
ELBOW_X = 0.22
WRIST_X = 0.85        # 腕离中线的距离，按「最远顶点水平距离」的比例
HAND_X = 0.97


def rig_layout(z_min: float, z_max: float,
               x_min: float, x_max: float,
               y_min: float, y_max: float,
               hand_z: float | None = None,
               reach: float | None = None) -> dict:
    """包围盒 → 关节坐标字典（纯函数，单位米，世界坐标）。

    返回 `{"height": H, "bones": [(name, head, tail, parent), ...]}`：
    - `head/tail` 是 (x, y, z)；
    - 左右侧的骨以 `.{L,R}` 结尾，L = +x（本仓约定，见 `rigcheck_util.side`）；
    - `hand_z` 缺省时按「肩下 22% 身高」估，给了就用实测值。
    """
    h = float(z_max - z_min)
    if h <= 0:
        raise ValueError("height == 0")
    cx = 0.5 * (x_min + x_max)
    cy = 0.5 * (y_min + y_max)
    half = 0.5 * (x_max - x_min)
    # `reach` = 手能到多远：默认取包围盒半宽，调用方应传 **|x| 的 p95**——
    # 包围盒最远点常是细丝带/发梢（card1 实测最远 0.443 只有几百个点，p95 是 0.314），
    # 用最远点会把腕/手骨放到离手 10cm 外，距离权重直接把手的顶点判给脊柱。
    r = half if reach is None else min(float(reach), half)

    def z(t):
        return z_min + t * h

    if hand_z is None:
        hand_z = z(Z_SHOULDER - 0.22)
    hz = max(z_min + 0.15 * h, min(z_max - 0.15 * h, float(hand_z)))

    b = []
    b.append(("DEF-spine", (cx, cy, z(Z_SPINE_NODES[0])), (cx, cy, z(Z_SPINE_NODES[1])), None))
    for i in range(1, len(Z_SPINE_NODES) - 1):
        b.append((f"DEF-spine.{i:03d}", (cx, cy, z(Z_SPINE_NODES[i])),
                  (cx, cy, z(Z_SPINE_NODES[i + 1])), "DEF-spine" if i == 1 else f"DEF-spine.{i - 1:03d}"))
    b.append(("DEF-spine.006", (cx, cy, z(Z_SPINE_NODES[-1])), (cx, cy, z(Z_HEAD_TIP)),
              f"DEF-spine.{len(Z_SPINE_NODES) - 2:03d}"))

    for sd, k in (("L", 1.0), ("R", -1.0)):
        px = cx + k * HIP_X * half
        b.append((f"DEF-pelvis.{sd}", (cx, cy, z(Z_PELVIS)), (px, cy, z(Z_PELVIS - 0.02)), "DEF-spine"))
        b.append((f"DEF-thigh.{sd}", (px, cy, z(Z_PELVIS - 0.02)), (px, cy, z(Z_KNEE)), f"DEF-pelvis.{sd}"))
        b.append((f"DEF-shin.{sd}", (px, cy, z(Z_KNEE)), (px, cy, z(Z_ANKLE)), f"DEF-thigh.{sd}"))
        b.append((f"DEF-foot.{sd}", (px, cy, z(Z_ANKLE)), (px, cy + Y_TOE * 0.6 * h, z(Z_FOOT_TIP)), f"DEF-shin.{sd}"))
        b.append((f"DEF-toe.{sd}", (px, cy + Y_TOE * 0.6 * h, z(Z_FOOT_TIP)),
                  (px, cy + Y_TOE * h, z(Z_FOOT_TIP)), f"DEF-foot.{sd}"))
        b.append((f"DEF-breast.{sd}", (cx, cy, z(0.73)), (cx + k * 0.05 * half, cy - 0.05 * h, z(0.70)),
                  "DEF-spine.003"))
        sx = cx + k * SHOULDER_X * half
        ex = cx + k * min(ELBOW_X * half, 0.55 * r)
        wx = cx + k * WRIST_X * r
        hx = cx + k * HAND_X * r
        mid_z = 0.5 * (z(Z_SHOULDER) + hz)
        b.append((f"DEF-shoulder.{sd}", (cx, cy, z(0.73)), (sx, cy, z(Z_SHOULDER)), "DEF-spine.003"))
        b.append((f"DEF-upper_arm.{sd}", (sx, cy, z(Z_SHOULDER)), (ex, cy, mid_z), f"DEF-shoulder.{sd}"))
        b.append((f"DEF-forearm.{sd}", (ex, cy, mid_z), (wx, cy, hz), f"DEF-upper_arm.{sd}"))
        b.append((f"DEF-hand.{sd}", (wx, cy, hz), (hx, cy, hz - 0.02 * h), f"DEF-forearm.{sd}"))

    return {"height": round(h, 4), "center": [round(cx, 4), round(cy, 4)],
            "hand_z": round(hz, 4), "bones": b}


WRIST_ABOVE_BAND = 0.10   # 腕在「臂段下缘」上方多少身高：长袖和服的袖摆会比手低一大截


def wrist_from_band(rel: float) -> float:
    """臂段下缘的相对高度 → 腕的相对高度（纯函数）。"""
    return min(0.78, max(0.45, float(rel) + WRIST_ABOVE_BAND))


def hand_level(co, bins=20, ratio=0.6, default=0.50) -> float:
    """量手的高度：**按 z 分带看宽度**，最下面那条「还够宽」的带的底边就是腕高。

    为什么不用「最远点」：Tripo 件常有细丝带/发梢甩到身侧最远处（card1 实测最远
    0.44m 只挂着 356 个点，z 全在 0.25 一带），拿最远点会把手判到胸口。
    逐带取 |x| 的 p90 当「这带有多宽」，宽度 > peak*ratio 的最底一条带 ≈ 袖/臂下缘。
    返回值是**世界 z**；量不出来时退回 `z_min + default*H`。纯函数，测试喂点云。
    """
    import numpy as np

    co = np.asarray(co, dtype=float)
    if len(co) < 2:
        return 0.0
    cx = 0.5 * (co[:, 0].min() + co[:, 0].max())
    z0, z1 = float(co[:, 2].min()), float(co[:, 2].max())
    h = z1 - z0
    if h <= 0 or len(co) < 50:
        return z0 + default * h
    ax = np.abs(co[:, 0] - cx)
    edges = np.linspace(z0, z1, bins + 1)
    idx = np.clip(np.digitize(co[:, 2], edges) - 1, 0, bins - 1)
    widths = np.zeros(bins)
    for b in range(bins):
        m = idx == b
        if m.sum() >= 10:
            widths[b] = float(np.percentile(ax[m], 90))
    peak = float(widths.max())
    if peak <= 0:
        return z0 + default * h
    wide = widths >= peak * ratio
    lo_b = int(np.argmax(wide))          # 从下往上第一条"够宽"的带
    if not wide.any() or lo_b >= bins - 2:
        return z0 + default * h
    return float(edges[lo_b])


def _bounds(co) -> dict:
    return dict(z_min=float(co[:, 2].min()), z_max=float(co[:, 2].max()),
                x_min=float(co[:, 0].min()), x_max=float(co[:, 0].max()),
                y_min=float(co[:, 1].min()), y_max=float(co[:, 1].max()))


def canon_deg_for_delivery(front):
    """正面（四向字符串 / 水平向量）→ 绕 Z 把正面转到交付朝向 +Y 的角度（度）；判不出 None。

    交付朝向 = facing +Y（`facing.py` / `docs/172`，引擎 −Z）。复用 `axis_guard.canon_rot_deg`
    （它把正面转到 −Y 工作系）再 +180°。为什么要有（2026-12-17 莲 Tripo 103 分件实测）：
    旧 `riglib.to_canonical` 只看横向宽轴、只会 +90°——面朝 +Y/−Y/−X 的件不转或转反，
    脚骨（朝 +Y）就指向身后；且多分件时只量最大一件，103 分件被算成 0.3057m 高。
    """
    try:
        from tools.gate.axis_guard import canon_rot_deg
    except Exception:
        return None
    deg = canon_rot_deg(front)
    return None if deg is None else (deg + 180.0) % 360.0


def build(blend_obj, layout: dict, *, name: str = ARMATURE_NAME):
    """在 Blender 里落一根 Armature（对象级，原点在 0）。"""
    import bpy

    arm = bpy.data.armatures.new(name)
    ob = bpy.data.objects.new(name, arm)
    bpy.context.scene.collection.objects.link(ob)
    bpy.context.view_layer.objects.active = ob
    bpy.ops.object.mode_set(mode="EDIT")
    made = {}
    for bname, head, tail, parent in layout["bones"]:
        eb = arm.edit_bones.new(bname)
        eb.head = head
        eb.tail = tail
        eb.use_deform = True
        made[bname] = eb
    for bname, head, tail, parent in layout["bones"]:
        if parent:
            made[bname].parent = made[parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    return ob


def main(argv=None) -> int:
    from rigcheck_util import parse_kv_argv

    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    if not o.get("out"):
        print("用法：-- --out y.blend [--mesh NAME] [--json r.json]", file=sys.stderr)
        return 2
    import bpy
    import numpy as np

    meshes = [x for x in bpy.context.scene.objects if x.type == "MESH" and x.data]
    if not meshes:
        print("GEO_RIG|NO_MESH", file=sys.stderr)
        return 2
    want = o.get("mesh")
    targets = [m for m in meshes if m.name == want] if want else list(meshes)
    if not targets:
        print(f"GEO_RIG|NO_MESH|{want}", file=sys.stderr)
        return 2
    for m in targets:
        if m.parent and m.parent.type == "ARMATURE":
            print(f"GEO_RIG|BLOCKED|{m.name} 已经挂在 {m.parent.name} 上", file=sys.stderr)
            return 2

    def _cloud(objs):
        return np.concatenate([rest_world_array(m) for m in objs], axis=0)

    # 朝向归一：判正面（obj_facing，整场景判——分件时单件判不出）→ 全部件同一角度转到 +Y；
    # 判不出退旧路径：按合并点云的横向宽轴，y 宽才 +90°。多分件必须整组一起转。
    front = None
    try:
        from tools.geometry import obj_facing as _of
        _fi = _of.facing_from_scene()
        if _fi.get("ok"):
            front = _fi.get("front")
    except Exception as _e:                    # 判据炸了退旧路径，不让建骨挂掉
        _fi = {"ok": False, "reason": str(_e)}
    turned = canon_deg_for_delivery(front) if front else None
    if turned is None:
        from riglib import lateral_axis
        turns = 90.0 if lateral_axis(_cloud(targets)) == "y" else 0.0
    else:
        turns = float(turned)
    if turns:
        import math as _math
        from mathutils import Matrix
        R = Matrix.Rotation(_math.radians(turns), 4, "Z")
        for m in targets:
            m.matrix_world = R @ m.matrix_world
        for m in bpy.context.selected_objects:
            m.select_set(False)
        for m in targets:
            m.select_set(True)
        bpy.context.view_layer.objects.active = targets[0]
        bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        print(f"CANON {len(targets)} 件（绕 z {turns:g}°，front={front}）")

    ob = targets[0]
    co = _cloud(targets)
    b = _bounds(co)
    cx = 0.5 * (b["x_min"] + b["x_max"])
    reach95 = float(np.percentile(np.abs(co[:, 0] - cx), 95))
    rel = (hand_level(co) - b["z_min"]) / max(1e-9, b["z_max"] - b["z_min"])
    wrist_z = b["z_min"] + wrist_from_band(rel) * (b["z_max"] - b["z_min"])
    lay = rig_layout(**b, hand_z=wrist_z, reach=reach95)
    arm = build(ob, lay)
    for m in targets:
        m.parent = arm
        mod = m.modifiers.new("Armature", "ARMATURE")
        mod.object = arm

    print(f"GEO_RIG bones={len(lay['bones'])} height={lay['height']} hand_z={lay['hand_z']} "
          f"mesh={ob.name} meshes={len(targets)}")
    if "json" in o and o["json"]:
        Path(o["json"]).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(o["json"]),
                   {k: lay[k] for k in ("height", "center", "hand_z")} | {"canon_deg": turned} |
                   {"bones": [{"name": n, "head": hh, "tail": tt, "parent": pp}
                              for n, hh, tt, pp in lay["bones"]], "rev": REV, "mesh": ob.name,
                    "meshes": [m.name for m in targets]}, indent=2)
    if "dry-run" not in o:
        bpy.ops.wm.save_as_mainfile(filepath=str(Path(o["out"]).resolve()))
        print(f"→ {o['out']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
