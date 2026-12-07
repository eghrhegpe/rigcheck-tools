"""姿态取证出图（只读 blend，产出 PNG）：闸门的数字，眼睛能不能对上。

为什么重写（12-07）：第一版把探针轴当可视轴——`pb.rotation_euler=(rad,0,0)`
绕的是**骨局部 X**，对垂下来的手臂是「前后摆」，而相机是正面正交（从 +Y 看），
前后摆几乎不改变轮廓。于是九张图清一色「手臂朝下」，谁也看不出对错。
这不是工具的原生标准，是取证口径错了。现在的口径：

  1. **世界轴**：`骨:轴:角度`，轴取 X/Y/Z（世界坐标）。侧举＝绕 Y，前举＝绕 X，
     转体＝绕 Z。角度按世界轴算，换哪根骨头语义都一样。
  2. **一姿多视**：每个姿态出 front(+Y) / side(+X) / q34 三张，总有一个视角看得见。
  3. **图 + 数**：每张姿态同时打印目标件的质心位移 `MOVE <pose> <part> dx dy dz |d|`，
     位移不够就是「没动」，图看着像没动也对得上，不给"看起来动了"留想象空间。
  4. **差异图**：以 rest 为底做像素差，红＝变了、灰＝没变。整块红＝正常形变；
     一条红线＝撕裂；该红的地方不红＝刚性挂错（本段芦花外套就是这一条）。

用法：
  blender -b <blend> -P pose_proof.py -- --out <目录> [--res 640x900] \
          [--poses "rest,upper_arm.L:Y:-90,..."] [--views front,side,q34] \
          [--parts hand_L_01,hand_R_01,cloth_top_20] [--diff 1]
姿态语法：多骨用 `|` 连接（**不能用 `+`**：角度本身带 `+90`，会被当成骨分隔符）。
"""
import bpy, sys, os, json
import numpy as np
from mathutils import Vector, Matrix

sys.path.insert(0, "/home/user/dev/AI-3d-model-library/_rigcheck")
import shotlib as S                   # 出图清单（blend/机位/姿势）
import pose_util  # noqa: E402 （静音约束：不然底姿被 COPY_TRANSFORMS 盖回 rest，出的是假图）

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []


def g(n, d):
    return argv[argv.index(n) + 1] if n in argv else d


# 验收标准姿态集：每个姿态都在世界轴上，且每姿出三视。
# 「抬臂 90°」= 手臂从垂下转到水平——这是**验收**该看的动作，不是 G6 的 ±60° 探针动作。
STD = ",".join([
    "rest",
    "upper_arm.L:Y:-90",                    # 左臂侧举到水平
    "upper_arm.R:Y:+90",                    # 右臂侧举到水平
    "upper_arm.L:Y:-90|upper_arm.R:Y:+90",  # 双臂侧举
    "upper_arm.L:X:+90",                    # 左臂前举（朝镜头）
    "forearm.L:Y:-90",                      # 屈肘 90°
    "thigh.L:X:+45",                        # 抬腿 45°
    "spine.003:Z:30",                       # 转体 30°
    "spine.006:X:+25",                      # 点头 25°
])

OUT = g("--out", "/tmp/proof")
POSES = [x for x in g("--poses", STD).split(",") if x]
VIEWS = [x for x in g("--views", "front,side,q34").split(",") if x]
RES = g("--res", "640x900")
PARTS = [x for x in g("--parts", "").split(",") if x]
DO_DIFF = g("--diff", "1") != "0"
os.makedirs(OUT, exist_ok=True)

def _bound(ob, rig):
    return any(m.type == "ARMATURE" and m.object is rig for m in ob.modifiers)


arm = max([o for o in bpy.data.objects if o.type == "ARMATURE"],
          key=lambda x: sum(len(m.data.vertices) for m in bpy.data.objects
                            if m.type == "MESH" and _bound(m, x)))
meshes = [o for o in bpy.data.objects if o.type == "MESH" and _bound(o, arm)]

for o in meshes:
    nm = o.name.lower()
    if "hair" in nm:
        o.color = (0.85, 0.10, 0.10, 1.0)      # 头发类红
    elif nm.startswith(("hand", "arm", "palm", "thumb")):
        o.color = (0.10, 0.35, 0.95, 1.0)      # 手/臂蓝
    elif nm.startswith(("coat", "cloth_top")):
        o.color = (0.90, 0.55, 0.10, 1.0)      # 上身衣橙（区分「外套挂头骨」）
    else:
        o.color = (0.72, 0.72, 0.72, 1.0)

scene = bpy.context.scene
scene.render.engine = "BLENDER_WORKBENCH"
sh = scene.display.shading
sh.light = "STUDIO"
sh.color_type = "OBJECT"
sh.show_object_outline = True
rw, rh = (int(x) for x in RES.lower().split("x"))
scene.render.resolution_x, scene.render.resolution_y = rw, rh
scene.render.film_transparent = False
scene.world = bpy.data.worlds.new("proofw") if not scene.world else scene.world
scene.world.color = (0.94, 0.94, 0.94)

cam_data = bpy.data.cameras.new("proofcam")
cam_data.type = "ORTHO"
cam = bpy.data.objects.new("proofcam", cam_data)
scene.collection.objects.link(cam)
scene.camera = cam


def rest_bbox():
    lo = Vector((1e9, 1e9, 1e9))
    hi = Vector((-1e9, -1e9, -1e9))
    for o in meshes:
        mw = o.matrix_world
        step = max(1, len(o.data.vertices) // 400)
        for i in range(0, len(o.data.vertices), step):
            p = mw @ o.data.vertices[i].co
            lo = Vector((min(lo[j], p[j]) for j in range(3)))
            hi = Vector((max(hi[j], p[j]) for j in range(3)))
    return lo, hi


_z0, _z1 = rest_bbox()[0].z, rest_bbox()[1].z
H = _z1 - _z0


def frame(view, span, zc):
    """正交相机；span 是竖直视野高度。三视都用同一 span，跨视角可比。"""
    d = {"front": Vector((0, 4, 0)), "side": Vector((4, 0, 0)),
         "q34": Vector((2.8, 2.8, 0)), "back": Vector((0, -4, 0))}[view]
    cam_data.ortho_scale = span
    cam.location = Vector((0, 0, zc)) + d
    cam.rotation_euler = (-d).to_track_quat('-Z', 'Y').to_euler()


def clear_pose():
    for b in arm.pose.bones:
        b.rotation_mode = "XYZ"
        b.rotation_euler = (0.0, 0.0, 0.0)
        b.location = (0.0, 0.0, 0.0)


AX = {"X": Vector((1, 0, 0)), "Y": Vector((0, 1, 0)), "Z": Vector((0, 0, 1))}


def world_rot(bone_name, axis, deg):
    """把「世界轴 R」换算成该骨的 matrix_basis 旋转（前提：父级仍在 rest）。"""
    pb = arm.pose.bones.get(bone_name) or arm.pose.bones.get("DEF-" + bone_name)
    if pb is None:
        print("NO_BONE", bone_name)
        return None
    R = Matrix.Rotation(np.radians(deg), 3, AX[axis])
    M = pb.bone.matrix_local.to_3x3()
    basis = M.inverted() @ R @ M
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = basis.to_euler("XYZ")
    return pb


def apply(spec):
    clear_pose()
    pose_util.unmute_all()
    # 整条链的约束都要静音：只静音被测那根，子骨（forearm/hand）的 COPY_TRANSFORMS
    # 会把姿势拽回 rest —— 实测只静音 upper_arm.L 时手只走 78mm（该是 ~420mm）。
    for pb in arm.pose.bones:
        pose_util.mute(pb)
    bones = []
    for item in spec.split("|"):
        parts = [x.strip() for x in item.split(":")]
        if len(parts) != 3 or not parts[2]:
            print("BAD_POSE", repr(item), parts)
            continue
        pb = world_rot(parts[0], parts[1].upper(), float(parts[2]))
        if pb is not None:
            bones.append(pb)
    bpy.context.view_layer.update()


REST_PTS = {}


def sample_pts():
    """每个目标件取固定步长的顶点（世界坐标），rest 时存一份，后面按顶点算位移。

    为什么不用质心：`arm_L_01` 这种**跨关节**的件，质心就在肩关节附近，转 90° 只挪 14mm，
    可它远端的腕口已经走了 300mm+。质心读数会把「绑得好」报成「没动」，这是 12-07 实测踩的坑。
    """
    out = {}
    for name in PARTS:
        o = bpy.data.objects.get(name)
        if o is None:
            continue
        dg = bpy.context.evaluated_depsgraph_get()
        ev = o.evaluated_get(dg)
        mw = ev.matrix_world
        n = len(ev.data.vertices)
        step = max(1, n // 300)
        out[name] = np.array([[*(mw @ ev.data.vertices[i].co)] for i in range(0, n, step)])
    return out


def centroids():
    cur = sample_pts()
    res = {}
    for name, pts in cur.items():
        if name not in REST_PTS:
            continue
        ref = REST_PTS[name]
        d = np.linalg.norm(pts - ref, axis=1)
        res[name] = (float(np.mean(pts - ref, axis=0)[0]), float(np.mean(pts - ref, axis=0)[1]),
                     float(np.mean(pts - ref, axis=0)[2]), float(np.percentile(d, 95)))
    return res


def _load_px(path):
    img = bpy.data.images.load(path, check_existing=False)
    w, h = img.size
    buf = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(buf)
    a = buf.reshape(h, w, 4)[::-1, :, :3].copy()   # 翻成 PIL 那种「上到下」
    bpy.data.images.remove(img)
    return a


def diff_png(path_a, path_b, out):
    """差异图（纯 bpy+numpy，环境里没有 Pillow）：红＝变了、白＝没变、暗线＝rest 轮廓。

    为什么要有：光看两张姿势图，人眼分不清「外套没跟上手臂」和「外套跟了但变形小」。
    像素差把它变成面积读数：整块红＝正常形变，一条细红线＝撕裂，该红处全白＝刚性挂错。
    """
    a = _load_px(path_a)
    b = _load_px(path_b)
    d = np.abs(a - b).max(axis=2)
    mask = d > 0.06
    lum_a = a.mean(axis=2)
    out_img = np.ones_like(a)
    out_img[...] = 0.96
    out_img[lum_a < 0.62] = 0.78                  # rest 轮廓（浅灰）
    out_img[mask] = np.array([0.84, 0.12, 0.12])  # 变化区
    h, w, _ = out_img.shape
    img = bpy.data.images.new("diff", width=w, height=h, alpha=False)
    img.pixels.foreach_set(np.concatenate(
        [out_img[::-1], np.ones((h, w, 1), dtype=np.float32)], axis=2).ravel())
    img.filepath_raw = out
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)


span = max(H * 1.12, 2.0 * max(abs(_z0), abs(_z1)) * 0.5 + H * 0.05)
zc = (_z0 + _z1) / 2

clear_pose()
pose_util.unmute_all()
REST_PTS.update(sample_pts())
rest_c = centroids()
made = {}
for view in VIEWS:
    frame(view, span, zc)
    scene.render.filepath = os.path.join(OUT, f"rest_{view}.png")
    bpy.ops.render.render(write_still=True)
    made[view] = scene.render.filepath

moves = {}
for st in POSES:
    if st == "rest":
        continue
    apply(st)
    tag = st.replace(":", "").replace("+", "_").replace(".", "")
    c = centroids()
    for name, cc in c.items():
        if name in rest_c:
            a = Vector(rest_c[name][:3])
            dv = Vector(cc[:3])
            moves.setdefault(tag, {})[name] = [round(v, 4) for v in dv] + [round(cc[3], 3)]
            print("MOVE %-26s %-16s centroid=(%+.3f %+.3f %+.3f) p95=%.3fm"
                  % (tag, name, dv.x, dv.y, dv.z, cc[3]))
    for view in VIEWS:
        frame(view, span, zc)
        scene.render.filepath = os.path.join(OUT, f"{tag}_{view}.png")
        bpy.ops.render.render(write_still=True)
        print("SHOT", scene.render.filepath)
        if DO_DIFF and view in made:
            try:
                diff_png(made[view], scene.render.filepath,
                         os.path.join(OUT, f"diff_{tag}_{view}.png"))
                print("DIFF", os.path.join(OUT, f"diff_{tag}_{view}.png"))
            except Exception as e:  # noqa: BLE001
                print("DIFF_SKIP", e)

with open(os.path.join(OUT, "moves.json"), "w", encoding="utf-8") as fh:
    json.dump(moves, fh, ensure_ascii=False, indent=1)
print("MOVES_JSON", os.path.join(OUT, "moves.json"))
try:
    pngs = sorted(os.path.join(OUT, f) for f in os.listdir(OUT) if f.endswith(".png"))
    man = S.stamp(OUT, pngs, "pose_proof", 3, blend=bpy.data.filepath, cam=cam,
                  view=",".join(VIEWS), pose=",".join(POSES), res=(rw, rh),
                  extra={"diff": bool(DO_DIFF)})
    print("MANIFEST", man)
except Exception as e:
    print("STAMP_ERROR %s（清单缺失，shot_audit 会判来历不明）" % e)
clear_pose()
