# AI生成
"""part_blender_check.py — P0-b 面号保真（Blender polygon 序号）+ P2 五视图正交渲染

    # P0-b：Blender 导入后逐面序号是否仍等于原始 OBJ 文本序
    python3 _rigcheck/part/part_blender_check.py <x.obj> [--manifest m.json] [--out r.json]
    # P2：按 region 上色，出五视图正交渲染（用于和浏览器审查页对读）
    python3 _rigcheck/part/part_blender_check.py <x.obj> --reconciled <r.json> --render <dir>

为什么必须有这一段（docs/906 §五、docs/908）：
  906 只证明了「原始文本 ↔ 加载器 ↔ proxy ↔ region 查找」四处相等，全在纯 Python 里自证。
  真正会被人工用来看图的是 Blender（或任何第三方 loader），它一旦在导入时三角化、
  合并顶点、按 `o` 段重排，面号就整体错位——那时 100% 的确认都是错的。
  本机有 Blender 5.2.5（`blender_path.try_find()`，不在 PATH），所以这一道门现在能真跑。

两件事都不写资产：
  * 拓扑核验只读，结论落报告 JSON；
  * 渲染只出 PNG 到指定目录，material 只加在内存场景里。
"""
from __future__ import annotations

import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
sys.path.insert(0, str(Path(__file__).parent.parent / "part"))
from proc_io import read_json, write_json, run_capture  # noqa: E402
from infrastructure.registry.blender_path import blender_argv  # noqa: E402
from paths_hash import bytes_digest  # noqa: E402  摘要唯一实现
import part_manifest as PM  # noqa: E402
import part_review as RV  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, load_obj_faces, repo_rel  # noqa: E402

DUMP_SCRIPT = r'''
import bpy, bmesh, sys, json, struct
from paths_hash import bytes_digest

argv = sys.argv[sys.argv.index("--") + 1:]
obj_path, out_json, weld_mm = argv[0], argv[1], float(argv[2])

bpy.ops.wm.read_factory_settings(use_empty=True)
# use_split_objects=False：整个文件并进一个 mesh，顶点序=文件序，才能逐面比对
bpy.ops.wm.obj_import(filepath=obj_path, forward_axis='Y', up_axis='Z',
                      use_split_objects=False, use_split_groups=False,
                      validate_meshes=False)

obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
me = obs[0].data if obs else None
res = {"file": obj_path, "blender": bpy.app.version_string, "n_objects": len(obs)}
if me is not None:
    vs = [tuple(v.co) for v in me.vertices]
    raw = b"".join(struct.pack("<3f", x, y, z) for x, y, z in vs)
    res.update({
        "nverts": len(vs), "npolys": len(me.polygons),
        "verts_f32_sha": bytes_digest(raw, short=16),
        "bbox": [min(v[k] for v in vs) for k in range(3)] + [max(v[k] for v in vs) for k in range(3)],
        "polys": [[int(i) for i in p.vertices] for p in me.polygons],
    })
    bm = bmesh.new(); bm.from_mesh(me)
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld_mm / 1000.0)
    bm.verts.ensure_lookup_table()
    seen = [False] * len(bm.verts); comps = []
    for v in bm.verts:
        if seen[v.index]:
            continue
        stack, n = [v], 0; seen[v.index] = True
        while stack:
            cur = stack.pop(); n += 1
            for e in cur.link_edges:
                o2 = e.other_vert(cur)
                if not seen[o2.index]:
                    seen[o2.index] = True; stack.append(o2)
        comps.append(n)
    comps.sort(reverse=True)
    res["shells"] = {"count": len(comps), "weld_mm": weld_mm,
                     "merged_verts": len(bm.verts), "top": comps[:5]}
    bm.free()

with open(out_json, "w", encoding="utf-8") as f:
    json.dump(res, f)
print("DUMP_DONE")
'''

RENDER_SCRIPT = r'''
import bpy, sys, json, math
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:]
obj_path, rec_path, out_dir, w, h = argv[0], argv[1], argv[2], int(argv[3]), int(argv[4])

with open(rec_path, encoding="utf-8") as _f:
    rec = json.load(_f)

bpy.ops.wm.read_factory_settings(use_empty=True)
bpy.ops.wm.obj_import(filepath=obj_path, forward_axis='Y', up_axis='Z',
                      use_split_objects=False, use_split_groups=False,
                      validate_meshes=False)
obs = [o for o in bpy.context.scene.objects if o.type == 'MESH']
me = obs[0].data

PALETTE = ["#4e79a7", "#f28e2b", "#e15759", "#76b7b2", "#59a14f", "#edc948",
           "#b07aa1", "#ff9da7", "#9c755f", "#bab0ac", "#8cd17d", "#86bcb6"]
UNK = (0.55, 0.54, 0.52, 1.0)   # #8d8a84

def srgb2lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def mat(name, rgba):
    m = bpy.data.materials.new(name)
    m.use_nodes = False
    m.diffuse_color = tuple(srgb2lin(c) for c in rgba[:3]) + (1.0,)
    return m

mat_slot = {}
me.materials.clear()
for r in rec["regions"]:
    rid = r["region_id"]
    if rid == "region_unknown":
        col = UNK
    else:
        i = [x["region_id"] for x in rec["regions"] if x["region_id"] != "region_unknown"].index(rid)
        hx = PALETTE[i % len(PALETTE)]
        col = (int(hx[1:3], 16) / 255, int(hx[3:5], 16) / 255, int(hx[5:7], 16) / 255, 1.0)
    mat_slot[rid] = len(me.materials)
    me.materials.append(mat(rid, col))

# 面→region：解 face_runs
f2r = {}
for r in rec["regions"]:
    idx = mat_slot[r["region_id"]]
    for a, b in r["source_faces"]:
        for f in range(a, b + 1):
            f2r[f] = idx
total = len(me.polygons)
miss = 0
for i, p in enumerate(me.polygons):
    if i in f2r:
        p.material_index = f2r[i]
    else:
        miss += 1

sc = bpy.context.scene
sc.render.engine = 'BLENDER_WORKBENCH'
sh = sc.display.shading
sh.light = 'FLAT'
sh.color_type = 'MATERIAL'
sh.show_shadows = False
sc.display.render_aa = 'OFF'
sc.view_settings.view_transform = 'Standard'
sc.view_settings.look = 'None'
sc.render.film_transparent = True
sc.render.resolution_x, sc.render.resolution_y = w, h
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
sc.render.image_settings.color_mode = 'RGBA'

# 与浏览器页同一套正交投影：给 (yaw,pitch)，反解相机的 R/U/eye
def basis(yaw, pitch):
    cy, sy = math.cos(yaw), math.sin(yaw)
    cp, sp = math.cos(pitch), math.sin(pitch)
    R = Vector((cy, 0.0, sy))
    U = Vector((sy * sp, cp, -cy * sp))
    # 深度 D = 视线的反方向（观察者在 +D 侧，与浏览器页的画家排序一致）
    eye = Vector((-sy * cp, sp, cy * cp))    # 相机位 = 中心 + eye*距离，看向 -eye
    return R, U, eye

vs = [v.co for v in me.vertices]
bb = [[min(v[k] for v in vs) for k in range(3)], [max(v[k] for v in vs) for k in range(3)]]
cen = Vector([(bb[0][k] + bb[1][k]) / 2 for k in range(3)])
dim = max(bb[1][k] - bb[0][k] for k in range(3))
SC = min(w, h) / dim * 0.86          # 浏览器页同一个公式
ortho = w / SC

cam_data = bpy.data.cameras.new("cam")
cam_data.type = 'ORTHO'
cam_data.ortho_scale = ortho
cam = bpy.data.objects.new("cam", cam_data)
sc.collection.objects.link(cam)
sc.camera = cam

# 视角按相机所在轴命名：yaw=-pi/2 → 相机在 +X；pitch=+pi/2 → 相机在 +Y（Y 为 up）
VIEWS = [("xpos", -math.pi / 2, 0.0), ("xneg", math.pi / 2, 0.0),
         ("zpos", 0.0, 0.0), ("zneg", math.pi, 0.0),
         ("ypos", 0.0, math.pi / 2), ("yneg", 0.0, -math.pi / 2)]
meta = {"views": {}, "missing_faces": miss, "ortho_scale": ortho, "px_per_unit": SC}
for name, yaw, pitch in VIEWS:
    R, U, eye = basis(yaw, pitch)
    cam.location = cen + eye * (dim * 4)
    m = Matrix((
        (R.x, U.x, eye.x),
        (R.y, U.y, eye.y),
        (R.z, U.z, eye.z),
    ))
    cam.rotation_euler = m.to_euler()
    sc.render.filepath = out_dir.rstrip("/") + "/" + name + ".png"
    bpy.ops.render.render(write_still=True)
    meta["views"][name] = {"yaw": yaw, "pitch": pitch, "file": name + ".png"}

# 边界边独立复算：region 不同的相邻面 + 非流形边（>2 面共用）
def border(use_weld):
    vid = {}
    def key_of(i):
        if not use_weld:
            return i
        if i not in vid:
            co = me.vertices[i].co
            vid[i] = (round(co.x * 10000), round(co.y * 10000), round(co.z * 10000))
        return vid[i]
    ef = {}
    for i, p in enumerate(me.polygons):
        vs = [key_of(v) for v in p.vertices]
        for k in range(len(vs)):
            a, b = vs[k], vs[(k + 1) % len(vs)]
            if a == b:
                continue
            ef.setdefault((a, b) if a < b else (b, a), []).append(i)
    n = 0
    for owners in ef.values():
        if len(owners) > 2:
            n += 1
        elif len(owners) == 2 and me.polygons[owners[0]].material_index != me.polygons[owners[1]].material_index:
            n += 1
    return n

meta["border_edges_welded"] = border(True)
meta["border_edges_raw"] = border(False)
meta["regions"] = [{"region_id": r["region_id"], "material": mat_slot[r["region_id"]]}
                   for r in rec["regions"]]
with open(out_dir.rstrip("/") + "/render_meta.json", "w", encoding="utf-8") as _meta_f:
    json.dump(meta, _meta_f, ensure_ascii=False)
print("RENDER_DONE")
'''


def blender_exe():
    from infrastructure.registry.blender_path import try_find
    exe = try_find()
    if not exe:
        raise RuntimeError("找不到 Blender：设 RIGCHECK_BLENDER 或用 blender_path.try_find 能探到的安装位")
    return str(exe)


def _run_script(script_src, args, sentinel, timeout=900):
    """跑 Blender 脚本；blender 对脚本内异常仍返回 0，所以必须靠末尾哨兵行判成败。"""
    exe = blender_exe()
    root = Path(__file__).resolve().parent.parent
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(f"import sys\nsys.path.insert(0, {str(root)!r})\n" + script_src)
        script = f.name
    cmd = blender_argv(exe, script, factory_startup=True, exit_code=None, python_flag='--python') + [str(a) for a in args]
    r = run_capture(cmd, timeout=timeout)
    Path(script).unlink(missing_ok=True)
    if r.returncode != 0 or sentinel not in (r.stdout or ""):
        raise RuntimeError("Blender 失败 rc=%d 哨兵 %s 未出现\n%s\n%s"
                           % (r.returncode, sentinel, (r.stdout or "")[-2000:], (r.stderr or "")[-2000:]))
    return r


def dump_topology(obj, weld_mm=PM.WELD_MM):
    """Blender 导入 → 顶点/面序号/壳，全文件，不抽样。"""
    out = Path(tempfile.mkdtemp()) / "dump.json"
    _run_script(DUMP_SCRIPT, [str(Path(obj).resolve()), out, weld_mm], "DUMP_DONE")
    return read_json(out)


def compare(obj, dump, manifest=None, sample=0, seed=0):
    """逐面比对：Blender polygon 顶点号 vs 原始文本序 vs 加载器。返回 checks 列表。"""
    nv, (xs, ys, zs), faces, _remap, _nq = load_obj_faces(obj)
    raw = RV.raw_faces(obj)
    checks = []

    def add(code, ok, msg, detail=None):
        checks.append({"code": code, "ok": bool(ok), "msg": msg, "detail": detail})

    add("VERT_COUNT", dump["nverts"] == nv,
        f"Blender 顶点 {dump['nverts']} vs 加载器 {nv}")
    add("POLY_COUNT", dump["npolys"] == len(faces),
        f"Blender 面 {dump['npolys']} vs 加载器 {len(faces)} vs 文本 {len(raw)}")

    n = min(dump["npolys"], len(faces), len(raw))
    bad_bl, bad_raw = [], []
    for i in range(n):
        b = dump["polys"][i]
        if b != [v - 1 for v in faces[i]]:
            bad_bl.append(i)
        if [v - 1 for v in raw[i]] != [v - 1 for v in faces[i]]:
            bad_raw.append(i)
    add("POLY_INDEX_BLENDER", not bad_bl,
        f"Blender 面序 vs 加载器：{n - len(bad_bl)}/{n} 逐面相等",
        {"bad": bad_bl[:10], "bad_count": len(bad_bl)})
    add("POLY_INDEX_TEXT", not bad_raw,
        f"文本序 vs 加载器：{n - len(bad_raw)}/{n} 逐面相等",
        {"bad": bad_raw[:10], "bad_count": len(bad_raw)})

    # 顶点坐标：两边都按 float32 取 sha，round-trip 相同则逐点相等
    import struct
    raw = b"".join(struct.pack("<3f", x, y, z) for x, y, z in zip(xs, ys, zs))
    bits = bytes_digest(raw, short=16)
    add("VERT_BITS", bits == dump["verts_f32_sha"],
        f"顶点 float32 逐点哈希 {dump['verts_f32_sha']} vs {bits}")

    bb = dump["bbox"]
    d = max(abs(bb[0] - min(xs)), abs(bb[1] - min(ys)), abs(bb[2] - min(zs)),
            abs(bb[3] - max(xs)), abs(bb[4] - max(ys)), abs(bb[5] - max(zs)))
    add("BBOX", d < 1e-3, f"bbox 最大偏差 {d * 1000:.6f} mm")

    if manifest is not None:
        shells = manifest["components"]
        add("SHELL_COUNT", dump["shells"]["count"] == len(shells),
            f"Blender 焊 {dump['shells']['weld_mm']}mm 后壳 {dump['shells']['count']} vs manifest {len(shells)}",
            {"blender_top": dump["shells"]["top"],
             "manifest_top": sorted((c["face_count"] for c in shells), reverse=True)[:5]})

    if sample:
        import random
        rnd = random.Random(seed)
        pick = sorted(rnd.sample(range(n), min(sample, n)))
        ok = all(dump["polys"][i] == [v - 1 for v in faces[i]] for i in pick)
        add("SAMPLE", ok, f"抽样 {len(pick)} 面（seed={seed}）逐面相等", {"faces": pick[:12]})

    return checks


def render_views(obj, rec, out_dir, width=900, height=840):
    """按 region 上色，出六向正交视图（与浏览器页同一投影参数）。

    rec 直接传 dict：reconciled 是唯一的面→region 来源，渲染侧不接受别处来的映射。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rec_file = out / "_reconciled_used.json"
    write_json(rec_file, rec)
    _run_script(RENDER_SCRIPT, [str(Path(obj).resolve()), str(rec_file.resolve()),
                                str(out.resolve()), width, height], "RENDER_DONE")
    return read_json(out / "render_meta.json")


def main(argv=None) -> int:
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    obj = argv[0]

    def opt(flag, default=None):
        return argv[argv.index(flag) + 1] if flag in argv else default

    manifest = None
    if opt("--manifest"):
        manifest = read_json(Path(opt("--manifest")))
    dump = dump_topology(obj, float(opt("--weld-mm", PM.WELD_MM)))
    checks = compare(obj, dump, manifest, int(opt("--sample", 100)), int(opt("--seed", 20261214)))
    bad = [c for c in checks if not c["ok"]]
    for c in checks:
        print(("[ok]  " if c["ok"] else "[FAIL] ") + c["code"] + " · " + c["msg"])
    rep = {"asset": repo_rel(obj), "sha": PM.sha256_file(obj), "blender": dump["blender"],
           "weld_mm": dump["shells"]["weld_mm"], "checks": checks,
           "verdict": "PASS" if not bad else "FAIL"}
    if opt("--render"):
        rec = read_json(Path(opt("--reconciled")))
        meta = render_views(obj, rec["regions"] and rec, opt("--render"))
        rep["render"] = meta
        print(f"[render] {len(meta['views'])} 视图 → {opt('--render')}")
    if opt("--out"):
        Path(opt("--out")).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(opt("--out")), rep, indent=1, newline=True)
    print(f"[P0-b {'PASS' if not bad else 'FAIL'}] {len(checks) - len(bad)}/{len(checks)} 项 · "
          f"{rep['asset']}")
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())