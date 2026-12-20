"""hair_pen_shot.py — 穿插取证图：把"发丝扎进躯干"画成能一眼看懂的尺寸图

    blender -b --factory-startup --python-exit-code 1 -P hair/hair_pen_shot.py -- <blend> [--hair tripo_part_0]
        [--torso tripo_part_4] [--pose Head:45X] [--min-mm 8] [--out <dir>]
    python run.py raw hair_pen_shot --blend <blend> -- --pose Head:45X --out <dir>

为什么要有这个：热力图和数字表回答"多少顶点"，回答不了"扎在哪、扎多深"。
这里把每个穿透顶点放一颗红球（深度越大球越大），再从最深点画一条标尺到躯干外表面，
底部 caption 直接写"穿点 N 个 / 最深 X.X mm / 上胸 y0.65-0.69"——像裁缝报腰围那样一句话说清。

注意口径：本图量的是**刚性摆姿**（骨骼摆好、无弹簧）。弹簧模拟后的网格数是另一把尺
（`spring_node/penetrate.mjs`），两者数值接近但不等，caption 里分开写。

--out 可重用；pen_delivery.json 的 READY + run_id 指向本轮证据（files 路径相对 --out）。
根目录七张 PNG 是兼容副本，不是原子批次。失败时 .pen-runs 保留诊断图，不自动删旧批次。
"""
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
from mathutils import Vector
from paths_hash import TOOL_REPO_ROOT, sha256_file  # noqa: E402
from proc_io import (
    atomic_write_bytes, argv_after_ddash, ensure_utf8_stdio, file_lock, py_argv,
    python_for_module, read_json, run_capture, write_json)  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
from hair.hair_cross import penetration_multi  # noqa: E402


def arg(name, default=None):
    from core.cli import opt   # 唯一实现：core/cli.py（两段式 name value）
    return opt(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [], name, default)


def pose_arm(spec):
    arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
              key=lambda a: len([c for c in a.children if c.type == "MESH"]))
    for item in spec.split(","):
        name, rot = item.split(":")
        ang, axis = float(rot[:-1]), rot[-1]
        pb = arm.pose.bones[name]
        pb.rotation_mode = "XYZ"
        pb.rotation_euler[{"X": 0, "Y": 1, "Z": 2}[axis]] = math.radians(ang)
    bpy.context.view_layer.update()
    return arm


def colorize(obj, rgb, alpha=1.0):
    obj.color = (rgb[0], rgb[1], rgb[2], alpha)
    for slot in obj.material_slots:
        if slot.material:
            slot.material.diffuse_color = (rgb[0], rgb[1], rgb[2], alpha)


def make_marker(radius):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=10, ring_count=6, radius=radius,
                                         location=(0, 0, 0))
    return bpy.context.object


def run_spring(arm, settle, hold):
    """Blender 侧真物理：开 spring_bone1.enable_animation，用 frame_set 推进。

    以前 blend 里 SPRINGS=0（链只注进 .vrm），所以永远量的是刚性；
    要量物理必须先跑 hair_spring.py SAVE_BLEND=1 出带链的 blend。
    """
    sb = arm.data.vrm_addon_extension.spring_bone1
    if not len(sb.springs):
        print("PENSHOT_FAIL blend 里没有 spring 链（先跑 hair_spring.py SAVE_BLEND=1）")
        return False
    sb.enable_animation = True
    sc = bpy.context.scene
    for f in range(1, settle + 1):      # 先让重力把发梢垂下来
        sc.frame_set(f)
    return True


def settle_frames(settle, hold):
    sc = bpy.context.scene
    for f in range(settle + 1, settle + hold + 1):
        sc.frame_set(f)


def _render_png(scene, output):
    # 每张图先写新文件，CANCELLED 时不能把上一次的同名图算作本次产物。
    with tempfile.TemporaryDirectory(prefix=".pen-render-", dir=os.path.dirname(output)) as stage:
        temp_png = os.path.join(stage, os.path.basename(output))
        scene.render.filepath = temp_png
        try:
            status = bpy.ops.render.render(write_still=True)
            if "FINISHED" not in status or not os.path.isfile(temp_png):
                raise RuntimeError(f"{os.path.basename(output)} not generated (render status: {status})")
            atomic_write_bytes(output, Path(temp_png).read_bytes())
        finally:
            scene.render.filepath = output


def _write_sheet(outdir, pose, count, deepest, minimum, mode, marker_count):
    helper = os.path.join(str(TOOL_REPO_ROOT), "tools/viewer/make_pen_sheet.py")
    try:
        if not os.path.isfile(helper):
            raise FileNotFoundError(helper)
        exe = python_for_module("PIL.Image")
        proc = run_capture(py_argv(helper, outdir, pose, count, f"{deepest:.1f}", f"{minimum:.0f}", mode,
                                   "--require-complete", "--marker-count", marker_count, exe=exe), timeout=120)
        rc = proc.returncode
        for line in proc.stdout.splitlines():
            if not line.startswith("SHEET "):
                print(line)
        for line in proc.stderr.splitlines():
            # raw 的成功摘要只读 stdout；只把可预期的字体降级说明送过去。
            stream = sys.stdout if not rc and line.startswith("SHEET_FONT_") else sys.stderr
            print(line, file=stream)
        if rc:
            print(f"PENSHOT_FAIL sheet helper rc={rc}; renders retained in {outdir}", file=sys.stderr)
    except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
        rc = 2
        print(f"PENSHOT_FAIL {exc}; renders retained in {outdir}", file=sys.stderr)
    return 2 if rc else 0


_VIEWS = ("front", "side", "back")
_DELIVERY_FILES = tuple(f"pen_{layer}{view}.png" for view in _VIEWS
                        for layer in ("", "marks_")) + ("pen_sheet.png",)


def _publish_compat(stage, out):
    """先复制齐，再逐件原子刷新旧命名；取证只认受清单引用的独立批次。"""
    with tempfile.TemporaryDirectory(prefix=".pen-publish-", dir=out) as tmp:
        tmp = Path(tmp)
        for name in _DELIVERY_FILES:
            shutil.copyfile(stage / name, tmp / name)
        for name in _DELIVERY_FILES:
            atomic_write_bytes(out / name, (tmp / name).read_bytes())


def _deliver(outdir, meta, produce):
    """同目录排他；READY 只在完整本轮通过后单点发布。"""
    out = Path(outdir).resolve()
    receipt = out / "pen_delivery.json"
    with file_lock(receipt, timeout=0):
        prev = read_json(receipt, default={})
        last_ready = prev.get("run_id") if prev.get("status") == "READY" else prev.get("last_ready")
        runs = out / ".pen-runs"
        runs.mkdir(exist_ok=True)
        # 生产与验收用同一规范目录；拒绝预先将 .pen-runs 指向别处。
        if runs.resolve(strict=True) != runs:
            raise ValueError(f"noncanonical .pen-runs directory: {runs}")
        stage = Path(tempfile.mkdtemp(prefix="run-", dir=runs))
        run_dir = stage.relative_to(out).as_posix()
        info = dict(schema_version=1, run_id=stage.name, run_dir=run_dir, last_ready=last_ready, **meta)
        write_json(receipt, dict(info, status="RUNNING"), indent=2)
        phase = "render_or_compose"
        try:
            rc = produce(stage)
            if rc:
                raise RuntimeError(f"render or compose rc={rc}")
            files = {}
            for name in _DELIVERY_FILES:
                png = stage / name
                if not png.is_file() or not png.stat().st_size:
                    raise RuntimeError(f"current run did not produce {name}")
                files[name] = dict(path=f"{run_dir}/{name}", sha256=sha256_file(png))
            phase = "publish"
            _publish_compat(stage, out)
            write_json(receipt, dict(info, status="READY", files=files), indent=2)
        except Exception as exc:
            write_json(receipt, dict(info, status="FAILED", phase=phase, error=str(exc)), indent=2)
            print(f"PENSHOT_FAIL {phase}: {exc}; run retained in {stage}", file=sys.stderr)
            print("SHEET_RC", 2)
            return 2
        for view in _VIEWS:
            print("SHOT", out / f"pen_{view}.png", out / f"pen_marks_{view}.png")
        print("SHEET", out / "pen_sheet.png")
        print("PENSHOT_READY", stage.name, receipt)
        print("SHEET_RC", 0)
    return 0


def main():
    args = argv_after_ddash()
    # 直调兼容显式 <blend>；run.py raw --blend 则由 Blender 在执行脚本前打开文件。
    explicit = bool(args and not args[0].startswith("-"))
    src = args[0] if explicit else bpy.data.filepath
    if not src:
        raise ValueError("specify <blend> after --, or preload it with raw --blend")
    src = os.path.abspath(src)
    pose = arg("--pose", "Head:45X")
    outdir = arg("--out", os.path.join(tempfile.gettempdir(), "lian", "pen_shot"))
    return _deliver(outdir, dict(source=src, pose=pose, args=args[1:] if explicit else args,
                                 blender=bpy.app.version_string),
                    lambda stage: _capture(stage, src, pose, preloaded=not explicit))


def _capture(outdir, src, pose, *, preloaded=False):
    hair_name = arg("--hair", "tripo_part_0")
    torso_name = arg("--torso", "tripo_part_4")
    min_mm = float(arg("--min-mm", "8"))

    spring_settle = int(arg("--spring", "0"))
    if spring_settle:
        import addon_utils
        addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    # 弹簧模式保留先启用扩展、再打开文件的顺序；普通预载不重复读取。
    if not preloaded or spring_settle:
        bpy.ops.wm.open_mainfile(filepath=src)
    hair = bpy.data.objects[hair_name]
    torso = [o for o in bpy.data.objects if o.type == "MESH" and o.name == torso_name]
    mode = "刚性摆姿（无弹簧）"
    if spring_settle:
        arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
        if not run_spring(arm, spring_settle, 0):
            return 2
        pose_arm(pose)
        settle_frames(spring_settle, 60)
        mode = "VRM 弹簧物理（静止 %d 帧 + 摆姿后 60 帧）" % spring_settle
    else:
        pose_arm(pose)
    r = penetration_multi(hair, "", torso, min_w=0.05, posed=True)
    if r is None:
        print("PENSHOT_FAIL 没有穿透读数")
        return 2
    inside = r["inside"]
    depth = r["depth"]
    verts_w = r["verts_w"]
    marks = sorted([i for i in inside if depth.get(i, 0) >= min_mm], key=lambda i: -depth[i])
    print("PENSHOT pose=%s mode=%s inside=%d 标出(>=%.0fmm)=%d 最深=%.2fmm"
          % (pose, mode, len(inside), min_mm, len(marks), max(depth.values()) if depth else 0))

    sc = bpy.context.scene
    # 只留发件、躯干、标记球
    solids = (hair, torso[0])
    for o in sc.objects:
        if o.type == "MESH":
            o.hide_render = o not in solids
    colorize(hair, (0.93, 0.92, 0.90))
    colorize(torso[0], (0.55, 0.68, 0.82), 1.0)
    # 躯干画成线框（X 光）：穿点本来就在壳**里面**，实心渲染会把红球全挡住
    torso[0].display_type = "WIRE"

    proto = make_marker(1.0)
    proto.data.materials.clear()
    proto.hide_render = True
    base_r = 0.0045
    mark_objs = []
    for i in marks:
        d = depth[i]
        s = base_r * (1.0 + min(d, 60.0) / 25.0)
        ob = bpy.data.objects.new("mark_%d" % i, proto.data)
        sc.collection.objects.link(ob)
        ob.location = verts_w[i]
        ob.scale = (s, s, s)
        colorize(ob, (0.90, 0.10, 0.10))
        mark_objs.append(ob)

    if marks:
        deep_i = marks[0]
        dp = verts_w[deep_i]
        # 黄杆 = 真实最短退出路径：穿透点 → 躯干最近表面点（审查 P2）
        near = (r.get("nearest") or {}).get(deep_i)
        if near is not None:
            import mathutils
            mid = (dp + near) / 2
            vec = near - dp
            length = vec.length
            if length > 1e-6:
                bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.0016, depth=1.0, location=(0, 0, 0))
                rod = bpy.context.object
                rod.name = "ruler"
                rod.scale = (1, 1, length)
                rod.location = mid
                rod.rotation_euler = mathutils.Vector((0, 0, 1)).rotation_difference(vec.normalized()).to_euler()
                colorize(rod, (0.95, 0.62, 0.05))
                mark_objs.append(rod)

    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.show_cavity = True
    sc.display.shading.cavity_type = "BOTH"
    sc.display.shading.background_type = "VIEWPORT"
    sc.display.shading.background_color = (0.97, 0.97, 0.98)
    sc.display.shading.color_type = "OBJECT"
    sc.render.image_settings.file_format = "PNG"
    sc.render.resolution_x, sc.render.resolution_y = 720, 900
    sc.render.resolution_percentage = 100
    sc.render.pixel_aspect_x = sc.render.pixel_aspect_y = 1.0
    sc.render.film_transparent = False
    sc.render.image_settings.color_mode = "RGBA"

    cam_data = bpy.data.cameras.new("Pcam")
    cam_data.type = "ORTHO"
    cam = bpy.data.objects.new("Pcam", cam_data)
    sc.collection.objects.link(cam)
    sc.camera = cam

    # 取景：发件下半 + 上胸（z 0.58..0.95），以穿点密集区为中心
    zlo, zhi = 0.58, 0.95
    cz = (zlo + zhi) / 2.0
    cam_data.ortho_scale = (zhi - zlo) * 1.12
    # 两遍渲染再合成：实体图（好看）+ 标记图（穿透可见）。
    # 单遍做不到——穿透点在壳**里面**，实体渲染必然被挡，只能做 X 光叠加。
    # 该模型面朝 +X（实测：相机在 +X 看到五官），故 front 取 +X
    for view, loc, rot in (("front", (2.0, 0.0, cz), (math.pi / 2, 0, math.pi / 2)),
                           ("side", (0.0, 2.0, cz), (math.pi / 2, 0, math.pi)),
                           ("back", (-2.0, 0.0, cz), (math.pi / 2, 0, -math.pi / 2))):
        cam.location = loc
        cam.rotation_euler = rot
        sc.render.film_transparent = False
        for o in solids:
            o.hide_render = False
        for o in mark_objs:
            o.hide_render = True
        fp = os.path.join(outdir, "pen_%s.png" % view)
        _render_png(sc, fp)
        sc.render.film_transparent = True
        for o in solids:
            o.hide_render = True
        for o in mark_objs:
            o.hide_render = False
        mp = os.path.join(outdir, "pen_marks_%s.png" % view)
        _render_png(sc, mp)

    return _write_sheet(outdir, pose, len(inside), max(depth.values(), default=0), min_mm, mode, len(marks))



if __name__ == "__main__":
    ensure_utf8_stdio()
    try:
        rc = main()
    except (RuntimeError, OSError, ValueError) as exc:
        print(f"PENSHOT_FAIL {exc}", file=sys.stderr)
        print("SHEET_RC", 2)
        rc = 2
    raise SystemExit(rc)
