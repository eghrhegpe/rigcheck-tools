# AI生成
"""tools/gate/axis_guard.py — 「轴」只有一个来源（facing），并给「T-pose 手臂/手袖存在」一条会红的断言

为什么存在（2026-12-11）：
  审「和服手袖会不会被裙骨吃掉」时，手写 `abs(co.x)` 当左右轴。这件 facing=+X，左右轴其实是 **Y**，
  手臂朝 ±Y 展开 → 量到全身最宽只有 0.18，差点得出「交付件缺手臂」。读数没错、轴错了、结论反了。
  与判据表第六节 1 号雷同一机理，只是这次踩在**审计脚本**上而不是判据上：
  判据写错会被负向用例抓住，审计脚本写错没人抓 —— 除非审计脚本也只有一条取轴的路。

本模块只做三件事：
  1. `axes_from_front(front)` —— 唯一的轴定义（纯函数，CPython 侧可测，不需要 bpy）；
  2. `span() / extents()` —— 沿指定轴量跨度（纯函数）；
  3. `tpose_guard()` —— 断言「左右跨度 > 前后跨度 × ratio」且手臂区有足够顶点。
     配 `test_axis_guard.py` 的反例：故意用错轴时这条断言必须红。

口径提醒：跨度只算**会导出的网格**。场景里 `glTF_not_exported` 集合内的助手物（如 r=1.0 的
Icosphere）量进来会把横向跨度放大到 2 米，从而把「手臂在不在」这个判据彻底失效。

用法：
  python3 _rigcheck/axis_guard.py x.blend [--json]        # 自动拉 blender
  blender -b x.blend --python _rigcheck/axis_guard.py -- --json
退出码：0=断言通过；1=断言失败（轴用错/手臂缺失）；2=输入错误。
"""

from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)

import json
import math
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, HERE)
from infrastructure.registry.blender_path import blender_argv  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
from proc_io import run_capture  # noqa: E402

# 不参与度量的集合：助手物/参考球不导出，算进来会把「手臂在不在」判成永远通过
EXCLUDE_COLLECTIONS = ("glTF_not_exported",)
# |lateral| 超过它即视为手臂/手袖区（H≈1.0 件实测：手袖顶点到 0.403，裙最宽 0.195）
ARM_LATERAL = 0.22
# T-pose 手臂展宽 ≈ 0.80，前后厚度 ≈ 0.30；1.3 倍是「明显展宽」的下限，不是精确比例
ARM_RATIO = 1.3


# ---------------------------------------------------------------- 纯函数（可 CPython 测）
def axes_from_front(front):
    """正面向量 → 三个正交轴。front 只需水平分量（x, y）。

    约定：lateral = (-fy, fx) 与 Blender/Rigify 的「面朝 -Y 时左手在 +X」一致：
    front=(0,-1) → lateral=(1,0)。本仓 Tripo 件 front=(1,0) → lateral=(0,1)。
    """
    fx, fy = float(front[0]), float(front[1])
    n = (fx * fx + fy * fy) ** 0.5
    if n < 1e-9:
        raise ValueError("front 向量水平分量接近零，取不出左右轴: %r" % (front,))
    fx, fy = fx / n, fy / n
    return {"front": (fx, fy, 0.0), "lateral": (-fy, fx, 0.0), "up": (0.0, 0.0, 1.0)}


# 工作系（canonical frame）：面朝 -Y、解剖左手 up×front 在 +X —— 与 Rigify/Blender 惯例一致，
# 也是 rig_stub.biped_joints 摆脚骨（朝 -dep）与 .L=+lat 两支假设的共同前提。
_FRONT_TO_DEG = {"+X": -90.0, "+Y": 180.0, "-X": 90.0, "-Y": 0.0}


def canon_rot_deg(front):
    """正面（"+X"/"+Y"/"-X"/"-Y" 或水平向量）→ 绕 Z 把正面转到 -Y 的旋转角（度）。

    为什么要有（2026-12-17 莲 Tripo 103 分件实测）：`rig_stub.detect_frame` 只判哪根轴是
    左右、不判正面朝 ±，四个朝向里两个（+X / +Y）脚骨指向身后、.L 落在解剖右手侧 →
    同一模型换个朝向自动建骨的读数就变。统一口径：先转到正面 -Y，再按工作系建骨，
    最后把关节转回世界系。判不出返回 None（调用方走旧路径并登记 FACING_UNKNOWN）。
    """
    if front is None:
        return None
    if isinstance(front, str):
        return _FRONT_TO_DEG.get(front.strip().upper())
    try:
        fx, fy = float(front[0]), float(front[1])
    except (TypeError, ValueError, IndexError):
        return None
    n = (fx * fx + fy * fy) ** 0.5
    if n < 1e-9:
        return None
    fx, fy = fx / n, fy / n
    for label, (ax, ay) in (("+X", (1.0, 0.0)), ("+Y", (0.0, 1.0)),
                            ("-X", (-1.0, 0.0)), ("-Y", (0.0, -1.0))):
        if abs(fx - ax) < 1e-6 and abs(fy - ay) < 1e-6:
            return _FRONT_TO_DEG[label]
    return None


def rotate_xy(x, y, deg):
    """绕 Z 旋转 (x, y)，右手系逆时针为正，返回 (x', y')。"""
    r = math.radians(float(deg))
    c, s = math.cos(r), math.sin(r)
    return x * c - y * s, x * s + y * c


def _proj(p, axis):
    return p[0] * axis[0] + p[1] * axis[1] + p[2] * axis[2]


def span(points, axis):
    if not points:
        return 0.0
    vals = [_proj(p, axis) for p in points]
    return max(vals) - min(vals)


def extents(points, axes):
    return {k: span(points, v) for k, v in axes.items()}


def tpose_guard(points, axes, ratio=ARM_RATIO, arm_lateral=ARM_LATERAL, min_arm_verts=50):
    """T-pose 件的手臂必须在「左右轴」上展得比「前后轴」宽。

    返回 dict(ok, reason, extents, arm_region_verts, arm_z)。轴用错时 ok 必为 False ——
    这是本模块存在的唯一理由（2026-12-11 用 X 当左右轴，得到「没有手臂」）。
    """
    e = extents(points, axes)
    lat, fr = e["lateral"], e["front"]
    arm = [p for p in points if abs(_proj(p, axes["lateral"])) > arm_lateral]
    zs = [p[2] for p in arm]
    ok = lat > fr * ratio and len(arm) >= min_arm_verts
    if not ok:
        why = ("左右跨度 %.3f 未超过前后 %.3f×%.1f（手臂区顶点 %d）"
               % (lat, fr, ratio, len(arm)))
    else:
        why = ""
    return {
        "ok": bool(ok), "reason": why, "extents": {k: round(v, 4) for k, v in e.items()},
        "ratio": round(lat / fr, 2) if fr > 1e-9 else None,
        "arm_region_verts": len(arm),
        "arm_z": [round(min(zs), 3), round(max(zs), 3)] if zs else None,
    }


# ---------------------------------------------------------------- Blender 侧
def collect_points():
    """会导出的网格顶点（世界坐标）。必须排除 glTF_not_exported 里的助手物。"""
    import bpy

    pts = []
    for o in bpy.data.objects:
        if o.type != "MESH":
            continue
        if any(c.name in EXCLUDE_COLLECTIONS for c in o.users_collection):
            continue
        mw = o.matrix_world
        pts.extend([tuple(mw @ v.co) for v in o.data.vertices])
    return pts


def measure(path, front=None, ratio=ARM_RATIO):
    """Blender 内：开件 → 取朝向（默认走 facing）→ 度量 + 断言。"""
    import bpy

    if path.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=path)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=path)

    from tools.geometry import facing as _facing

    frame = None
    if front is None:
        arms = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
        if not arms:
            return {"ok": False, "reason": "场景里没有骨架，取不出朝向", "facing": None}
        arms.sort(key=lambda o: len(o.data.bones), reverse=True)
        f, side, back, src, info = _facing.front_frame(arms[0])
        front, frame = (f[0], f[1]), {"source": src, "facing": info.get("facing")}
    axes = axes_from_front(front)
    pts = collect_points()
    r = tpose_guard(pts, axes, ratio=ratio)
    r.update({"file": os.path.basename(path), "front": list(front),
              "axes": {k: [round(c, 3) for c in v] for k, v in axes.items()},
              "points": len(pts), "frame": frame})
    return r


def _blender():
    from infrastructure.registry.blender_path import try_find

    return try_find()


def main(argv):
    try:
        import bpy  # noqa: F401
        inside = True
    except ImportError:
        inside = False
    if inside and "--" in sys.argv:
        argv = _argv()
    args = [a for a in argv if not a.startswith("--")]
    as_json = "--json" in argv
    ratio = ARM_RATIO
    for a in argv:
        if a.startswith("--ratio="):
            ratio = float(a.split("=", 1)[1])
    if len(args) != 1:
        print("用法: python _rigcheck/axis_guard.py <blend|glb> [--json] [--ratio=1.3]")
        return 2
    src = os.path.abspath(args[0])
    if not os.path.isfile(src):
        print("文件不存在: %s" % src)
        return 2

    if inside:
        r = measure(src, ratio=ratio)
    else:
        bl = _blender()
        if not bl:
            print("找不到 blender（设 RIGCHECK_BLENDER 或 BLENDER）")
            return 2
        cmd = blender_argv(bl, os.path.join(HERE, "tools/gate/axis_guard.py"),
                           src, "--json", "--ratio=%s" % ratio,
                           factory_startup=True, exit_code="1", python_flag="--python")
        p = run_capture(cmd, timeout=600)
        line = ""
        for ln in (p.stdout or "").splitlines():
            if ln.strip().startswith("{"):
                line = ln.strip()
        if not line:
            print("blender 未产出结果:\n" + "\n".join((p.stdout or "").splitlines()[-12:]))
            return 2
        r = json.loads(line)

    if as_json:
        print(json.dumps(r, ensure_ascii=False))
    else:
        print("文件      : %s" % r.get("file"))
        print("正面轴    : %s（来源 %s）" % (r.get("front"), (r.get("frame") or {}).get("source")))
        e = r.get("extents") or {}
        print("跨度      : 左右 %.3f  前后 %.3f  上下 %.3f（比值 %.2f）"
              % (e.get("lateral", 0), e.get("front", 0), e.get("up", 0), r.get("ratio") or 0))
        print("手臂区    : %d 顶点   z %s" % (r.get("arm_region_verts", 0), r.get("arm_z")))
        print("断言      : %s %s" % ("PASS" if r.get("ok") else "FAIL", r.get("reason") or ""))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
