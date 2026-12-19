"""view_compare.py — 多版 / 参考图并排对照渲染（只渲不判）

    blender -b --factory-startup -P _rigcheck\\view_compare.py -- ^
        --models v1.obj v2.obj v3.obj v4.obj ^
        [--glob <通配>] [--ref-front views/front.png] [--ref-back views/back.png] ^
        --outdir <资产>/.work/viewcompare [--views front,back,right,q34] ^
        [--mode tex|gray] [--size 800] [--layout rows]

为什么存在（2026-12-03）：目视判定是「判据已清单化、执行完全自由化」的两截。
各渲染工具（mesh_render / run.py shots / overlay / uv_area_budget）都是**单模型单输入**，
想对照 v1/v2/v3/v4 得手动开多个 Blender 进程、各渲各的视角、再人肉拼图，口径还不一致。
本脚本把「一次吃 N 版、同口径正交、并排拼一张对照图、参考图置顶作基准」收成一条命令，
让 AI 能稳定产出标准化对照图，把「自由目视」变「标准化目视」。

定位：**只渲不判**（docs/110）。本脚本不出任何判读数字、不做 IoU——观感裁定是用户的事。
它只保证每次同样的输入、同口径、同布局，方便用户在固定对照图上按 skill 卡的可勾选清单逐项打勾。

口径与复用：
- **单进程内串行渲染**，不并发——沿用 viewer_serve.py:103「同机 blender -b 并发抢 GPU → 串行」
  既定纪律，规避 docs/149 GPU 抢用老坑。每模型一次 read_factory_settings 重置 + riglib.import_model，
  无场景残留假读数（AGENTS 硬规矩：导入一律走 riglib.import_model）。
- **朝向不硬编码**（docs/125：硬编码曾让 8 件渲反）。带骨架走 facing.detect_facing，
  无骨架白模走 obj_facing.facing_from_scene；LOW 置信仍按候选轴渲染并打印 FACING 低置信警告，
  只有判不出/up 非 Z 才回落 -Y 并打印 WARN（2026-12-18 修：旧逻辑低置信整段回落 -Y 会渲成侧视）。
- **带材质口径**走 `render_common.setup_tex_eevee`：EEVEE + 世界底(0.6) + 太阳(0.6) + Standard 变换不调色，
  贴图版出 baseColor，AI 读色不失真。灰模模式（--mode gray）走 `render_common.setup_gray_workbench`，
  单色 Workbench，用于白模对照。两套口径与 mesh_render / shot_turnaround **同源**（render_common 单源）。
- **拼图**纯 numpy 拼接；参考图/渲染图读像素走 `render_common.load_plane`（float32 口径，不引 PIL）。

布局 --layout rows：参考图一行置顶（若给了 --ref-*），其下每版一行、行内各视角横向并排，多版纵向堆叠。
同一批次各版尽量同尺寸（同 --size 正交），行高按内容对齐。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import os
import sys
import glob
import argparse

import bpy
import numpy as np
from mathutils import Vector

from tools.geometry import facing as facing_mod          # noqa: E402  骨架正面轴判据
from tools.geometry import obj_facing                     # noqa: E402  无骨架白模几何朝向判据
from tools.viewer import render_common                  # noqa: E402  渲染口径单源（灰模/带材质/相机/像素）
from core.view_cam import aim_at  # noqa: E402
from tools.viewer import shotlib as S                   # noqa: E402
from view import view_contract as VC           # noqa: E402  视图命名唯一契约  出图清单（manifest：机位/来源）
from rigcheck_util import argv_after_ddash, ensure_utf8_stdio, repo_rel  # noqa: E402
import riglib                         # noqa: E402  import_model 唯一实现
from riglib import static_bbox as mesh_bbox  # noqa: E402  rest 包围盒唯一实现

ensure_utf8_stdio()


def parse_args():
    ap = argparse.ArgumentParser()
    ap.add_argument("--models", nargs="*", default=[], help="多个模型路径（obj/glb/gltf/fbx）")
    ap.add_argument("--glob", default="", help="通配符，自动展开进 --models（如 'v*.obj'）")
    ap.add_argument("--ref-front", default="", help="正面参考图（置顶行）")
    ap.add_argument("--ref-back", default="", help="背面参考图（置顶行）")
    ap.add_argument("--refs", nargs="*", default=[], help="按 --views 顺序逐视角参考图（推荐：三视图输入源）")
    ap.add_argument("--outdir", required=True, help="输出目录（绝对路径）")
    ap.add_argument("--views", default=",".join(VC.DEFAULT_VIEWS), help="视角，逗号分隔；side 会归一为 right")
    ap.add_argument("--mode", default="tex", choices=["tex", "gray"],
                    help="tex=带材质 EEVEE；gray=白模单色 Workbench")
    ap.add_argument("--size", type=int, default=800, help="每视角渲染边长（px）")
    ap.add_argument("--layout", default="rows", choices=["rows"], help="布局（当前仅 rows）")
    ap.add_argument("--front-axis", default="", help="强制正面轴（+X/-X/+Y/-Y），默认自动判")
    return ap.parse_args(argv_after_ddash())


def collect_models(a):
    models = list(a.models)
    if a.glob:
        # 按通配展开；绝对/相对都行，保持用户给的顺序去重
        for pat in [a.glob] if not a.glob.startswith("[") else a.glob.split(","):
            for m in glob.glob(pat):
                if m not in models:
                    models.append(m)
    # 去重保序
    seen, out = set(), []
    for m in models:
        rp = os.path.abspath(m)
        if rp not in seen:
            seen.add(rp)
            out.append(rp)
    return out


def detect_front(scene, override):
    """返回 (front_dir, side_dir, back_dir, source)。朝向不硬编码。"""
    front_dir, side_dir, back_dir = (0, -1, 0), (1, 0, 0), (0, 1, 0)
    fsrc = "default(-Y)"
    ov = (override or "").strip().upper()
    if ov:
        m = obj_facing._AXIS_VEC
        if ov not in m:
            print(f"FRONT_AXIS_BAD {ov}（可选 " + "/".join(sorted(m)) + "）")
            return None
        front_dir = m[ov]
        side_dir = (-front_dir[1], front_dir[0], 0)
        back_dir = (-front_dir[0], -front_dir[1], 0)
        fsrc = f"override({ov})"
        return front_dir, side_dir, back_dir, fsrc
    arms = [ob for ob in scene.objects if ob.type == "ARMATURE"]
    if arms:
        arm = max(arms, key=lambda o: len(o.data.bones))
        front_dir, side_dir, back_dir, fsrc, info = facing_mod.front_frame(arm)
        if info.get("ok"):
            return front_dir, side_dir, back_dir, fsrc
        print("FACING 骨架判不出: " + str(info.get("reason", info)))
    else:
        try:
            info = obj_facing.facing_from_scene()
        except Exception as e:
            info = {"ok": False, "reason": f"obj_facing 异常: {e}"}
        vec = obj_facing._AXIS_VEC.get(info.get("front")) if info.get("ok") else None
        if vec and info.get("up_world_axis") == "Z":
            # 2026-12-18：LOW 置信时 front 字段仍是候选前后轴（矢状轴已定，只是符号弱）。
            # 旧逻辑整段丢弃 → 回落 -Y → 模型正面朝 +X 时渲成侧视（琴濑常服 v1、哥特裙 v2/v4 实测）。
            # 现在有候选轴就沿它渲，打印 LOW 警告（可能背面，需目检或 --front-axis 覆盖）。
            front_dir = (float(vec[0]), float(vec[1]), 0.0)
            side_dir = (-front_dir[1], front_dir[0], 0.0)
            back_dir = (-front_dir[0], -front_dir[1], 0.0)
            conf = info.get("confidence")
            fsrc = f"obj_facing({info['front']} {conf})"
            if conf == "LOW":
                print("FACING 无骨架低置信（LOW）：按候选轴 %s 渲染（可能背面，需目检/--front-axis 复核）: %s"
                      % (info.get("front"), info.get("reason", "")))
            return front_dir, side_dir, back_dir, fsrc
        print("FACING 无骨架且朝向判不出（或 up 非 Z），沿用 -Y 惯例（可能背面/侧视）: "
              + str(info.get("reason", "")))
    return front_dir, side_dir, back_dir, fsrc


def render_one_model(a, path, tag, gray):
    """导入一个模型、架场景、判朝向、渲各视角，返回 PNG 路径列表。

    riglib.import_model 内部 read_factory_settings(use_empty=True) 会**清掉整场景**
    （含上一轮架的相机/光照），所以场景架设必须放在导入**之后**、每版内重做——
    逐版独立串行，无场景残留、无被重置掉的对象。
    """
    meshes, armatures, others = riglib.import_model(path)
    objs = [o for o in meshes]
    if not objs:
        print(f"NO_MESH {path}")
        return []
    for ob in bpy.data.objects:
        ob.hide_render = ob.type != "MESH"
    if gray:
        for ob in objs:
            me = ob.data
            me.polygons.foreach_set("use_smooth", [True] * len(me.polygons))
            me.update()

    # 导入后重新架场景（相机 + 光照走 render_common 单源），避免被工厂重置清掉
    scene = bpy.context.scene
    if gray:
        render_common.setup_gray_workbench(scene, a.size, a.size)
    else:
        render_common.setup_tex_eevee(scene, a.size, a.size)
    cam, cam_data = render_common.create_ortho_cam(scene, "vc")

    # 取景只统计 ≥100 顶点的网格（流浪碎屑不参与，同 shot_turnaround 教训）
    big = [ob for ob in objs if len(ob.data.vertices) >= 100] or objs
    lo, hi = mesh_bbox(big)
    center = (lo + hi) / 2.0
    size = hi - lo
    tall = max(size.z, size.x, size.y)
    spans = np.array([size.x, size.y, size.z])
    print(f"MODEL {tag} {os.path.basename(path)} span={tuple(round(float(v), 3) for v in spans)}")

    fd = detect_front(bpy.context.scene, a.front_axis)
    if fd is None:
        return []
    front_dir, side_dir, back_dir, fsrc = fd
    print(f"FACING {tag} {fsrc} front={front_dir} side={side_dir} back={back_dir}")

    views = {"front": front_dir, "back": back_dir, "right": side_dir,
             "left": (-side_dir[0], -side_dir[1], -side_dir[2]),
             "q34": (-0.75, -0.65, 0.10), "q34b": (0.75, -0.65, 0.10), "top": (0, 0.001, 1)}
    aspect = a.size / max(1, a.size)

    def ortho_for(direction):
        d = np.asarray(direction, float)
        inplane = [i for i in range(3) if abs(d[i]) < 0.5]
        return float(max(spans[i] for i in inplane)) * 1.15

    dist = float(spans.max()) * 3
    os.makedirs(a.outdir, exist_ok=True)
    outs = []
    for name in a.views.split(","):
        name = VC.normalize_view(name.strip())
        if name not in views:
            continue
        forward = Vector(views[name]).normalized()
        cam.location = Vector(center) + forward * dist  # 相机放在正面上方看回来（与 shots 同口径，2026-12-07 修 180° 反）
        aim_at(cam, center)
        cam_data.ortho_scale = ortho_for(views[name])
        out = os.path.join(os.path.abspath(a.outdir), f"{tag}_{name}.png")
        bpy.context.scene.render.filepath = out
        bpy.ops.render.render(write_still=True)
        try:
            S.stamp(a.outdir, [out], "view_compare", 2, blend=None, cam=cam, view=name,
                    pose="as-is", res=(a.size, a.size),
                    extra={"source": repo_rel(os.path.abspath(path)), "mode": a.mode})
        except Exception as e:
            print("STAMP_ERROR %s（清单缺失，shot_audit 会判来历不明）" % e)
        print("RENDER " + out)
        outs.append(out)
    return outs


def load_plane(path, target_h):
    """读回 PNG 像素并按目标高度缩放（float32 RGBA 0~1）——口径单源在 render_common。"""
    return render_common.load_plane(path, target_h)


def main():
    a = parse_args()
    models = collect_models(a)
    if not models:
        print("没有模型：给 --models 或 --glob")
        return 2
    os.makedirs(os.path.abspath(a.outdir), exist_ok=True)

    # 逐版串行渲染（单进程内，每版导入后独立架场景）
    rows = []      # 每版一行：[(tag, [png,...])]
    for m in models:
        tag = os.path.splitext(os.path.basename(m))[0]
        outs = render_one_model(a, m, tag, gray=(a.mode == "gray"))
        if outs:
            rows.append((tag, outs))

    if not rows:
        print("VIEWCOMPARE_NO_OUTPUT")
        return 2

    # 参考图置顶行（若给了）
    ref_planes = []
    ref_list = list(a.refs) if a.refs else [p for p in (a.ref_front, a.ref_back) if p]
    for ref in ref_list:
        try:
            ref_planes.append(("ref", load_plane(ref, a.size)))
        except Exception as e:
            print(f"REF_LOAD_FAIL {ref}: {e}")

    # 行高对齐：取各视角渲染高度 a.size
    cell_h = a.size
    # 每行内各视角横向拼接
    grid_rows = []
    for tag, outs in rows:
        planes = [load_plane(p, cell_h) for p in outs]
        if not planes:
            continue
        h = max(p.shape[0] for p in planes)
        planes = [np.pad(p, ((0, h - p.shape[0]), (0, 0), (0, 0))) if p.shape[0] < h else p
                  for p in planes]
        grid_rows.append((tag, np.concatenate(planes, axis=1)))

    if ref_planes:
        ref_imgs = [p for _, p in ref_planes]
        # 统一「尺子」：参考图裁到人物外框，按模型格的人物高度缩放，脚底对齐同一基线。
        # 不裁不缩时 512×1024 的逐视角图和 1024 渲染格里的人物高度根本不可比。
        def _bbox(arr, tol=0.05):
            """人物外框；底部只认「宽行」，避开参考图上烤死的 正面/背面 小字（窄行会把框拉长、
            把人物缩一圈——2026-12-07 在私服2 上实测到）。"""
            edge = np.concatenate([arr[:, :6, :3], arr[:, -6:, :3]], axis=1)
            row_bg = np.median(edge, axis=1)
            m = (np.abs(arr[:, :, :3] - row_bg[:, None, :]).max(axis=2) > tol)
            if not m.any():
                return 0, arr.shape[0], 0, arr.shape[1]
            rows_w = m.sum(axis=1)
            has = rows_w > 0
            # 按「空行 >=2」切段，取最宽的一段当人物；参考图底部烤死的小字是另一段窄行
            runs = []
            start = None
            gap = 0
            for y in range(len(has)):
                if has[y]:
                    if start is None:
                        start = y
                    gap = 0
                elif start is not None:
                    gap += 1
                    if gap >= 8:
                        runs.append((start, y - gap + 1))
                        start = None
            if start is not None:
                runs.append((start, len(has)))
            top, bot = max(runs, key=lambda r: rows_w[r[0]:r[1]].max())
            cols = np.where(m[top:bot].any(axis=0))[0]
            return int(top), int(bot), int(cols.min()), int(cols.max()) + 1

        def _resize(arr, h, w):
            ys = np.linspace(0, arr.shape[0] - 1, h).astype(int)
            xs = np.linspace(0, arr.shape[1] - 1, w).astype(int)
            return arr[np.ix_(ys, xs)]

        model_cell = grid_rows[0][1][:, :a.size]
        mbg = model_cell[2, 2, :]
        my0, my1, mx0, mx1 = _bbox(model_cell)
        mh = my1 - my0
        mcx = (mx0 + mx1) / 2.0
        fixed = []
        for p in ref_imgs:
            y0, y1, x0, x1 = _bbox(p)
            crop = p[y0:y1, x0:x1]
            cap = int(a.size * 0.96)
            k = mh / max(1, crop.shape[0])
            w = int(round(crop.shape[1] * k))
            if w > cap:
                k = cap / max(1, crop.shape[1])
                w = cap
            h = max(1, int(round(crop.shape[0] * k)))
            crop = _resize(crop, h, w)
            # 参考图底色是浅米灰影棚，和渲染灰底不同：按「行内两侧边缘的中位色」判背景，
            # 换成渲染底色，人物白袜/白衬衫与底色差 >0.05 会被保留。
            edge = np.concatenate([crop[:, :4, :3], crop[:, -4:, :3]], axis=1)
            row_bg = np.median(edge, axis=1)
            d = np.abs(crop[:, :, :3] - row_bg[:, None, :]).max(axis=2)
            crop[:, :, :3] = np.where((d < 0.05)[:, :, None], mbg[:3], crop[:, :, :3])
            sq = np.ones((a.size, a.size, p.shape[2]), dtype=np.float32) * mbg
            yy = min(max(0, my1 - h), a.size - h)
            xx = min(max(0, int(round(mcx - w / 2.0))), a.size - w)
            # 参考图自带浅灰影棚底，直接贴会变成一块白方块：边缘 18px 羽化融进渲染底色
            fy = np.minimum(np.arange(h), np.arange(h)[::-1])[:, None]
            fx = np.minimum(np.arange(w), np.arange(w)[::-1])[None, :]
            alpha = np.clip(np.minimum(fy, fx) / 18.0, 0.0, 1.0)[:, :, None]
            sq[yy:yy + h, xx:xx + w, :3] = (sq[yy:yy + h, xx:xx + w, :3] * (1.0 - alpha)
                                            + crop[:, :, :3] * alpha)
            fixed.append(sq)
        ref_row = np.concatenate(fixed, axis=1)
        grid_rows.insert(0, ("ref", ref_row))

    # 纵向堆叠
    total_w = max(g.shape[1] for _, g in grid_rows)
    big = None
    for tag, g in grid_rows:
        if g.shape[1] < total_w:
            g = np.pad(g, ((0, 0), (0, total_w - g.shape[1]), (0, 0)))
        big = g if big is None else np.concatenate([big, g], axis=0)

    # 拼图：纯 numpy，不引 PIL（Blender 自带 numpy；PIL 不在 Blender 的 sys.path 内，
    # uv_area_budget 是纯 Python 跑所以有 PIL，Blender 内没有）。
    grid_path = os.path.join(os.path.abspath(a.outdir), "view_compare_grid.png")
    grid_sources = [p for _, outs in rows for p in outs]

    out_img = bpy.data.images.new("view_compare_grid", big.shape[1], big.shape[0], alpha=True)
    out_img.pixels.foreach_set(big.reshape(-1))
    out_img.filepath_raw = grid_path
    out_img.file_format = "PNG"
    out_img.save()
    try:
        S.stamp(a.outdir, [grid_path], "view_compare", 2, blend=None, cam=None, view="grid",
                pose="as-is", res=None,
                extra={"grid": True, "derived_from": grid_sources})
    except Exception as e:
        print("STAMP_ERROR %s（拼图缺清单，shot_audit 会判来历不明）" % e)
    print("VIEWCOMPARE_GRID " + grid_path)
    print(f"VIEWCOMPARE_DONE rows={len(grid_rows)} mode={a.mode} views={a.views}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
