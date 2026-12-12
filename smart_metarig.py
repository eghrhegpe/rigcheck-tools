"""smart_metarig.py — ARP AI 关节 → Rigify metarig 自动摆位（smart_metarig 流程第 3 步）

读 smart_joints.py 的 joints.json（ARP 帧：+Z 上、面朝 -Y），转回 stageA 帧
（+Y 前、+X 角色左，与 千恋万花-常陆茉子/.work/rig_v4/stageA_place.py 同惯例），
驱动与 stageA 完全相同的 metarig 摆位管线：断连→摆位→手指/面部簇→恢复 CONN。
后半段直接复用原 stageB_rigify.py。

跑法（blender 5.2，--factory-startup）：
  blender -b --factory-startup -P _rigcheck\\smart_metarig.py -- \
      --in <obj> --joints <joints.json> --out <stageA.blend> [--weld 0.0001] [--drop-face]
--drop-face：卡通头无五官几何时删 face 子树（koharu 教训：face 噪声占超线边 -47%）。
"""
import bpy
import json
import math
import sys
from mathutils import Vector, Matrix

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
IN = argv[argv.index("--in") + 1]
JOINTS = argv[argv.index("--joints") + 1]
OUT = argv[argv.index("--out") + 1]
WELD = float(argv[argv.index("--weld") + 1]) if "--weld" in argv else 0.0001
DROP_FACE = "--drop-face" in argv
HEAD_TIP_TOL = float(argv[argv.index("--head-tip-tol") + 1]) if "--head-tip-tol" in argv else 0.05


def check_head_tip(head_tip_z, mesh_top_z, tol=0.05):
    """head_tip 低于网格顶超过 tol → (gap, False)。ARP 会把下颌当头顶（独角兽差 132 mm）。"""
    gap = float(mesh_top_z) - float(head_tip_z)
    return gap, gap <= tol
BODY_NAME = argv[argv.index("--body-name") + 1] if "--body-name" in argv else "Body"
RIG_NAME = argv[argv.index("--rig-name") + 1] if "--rig-name" in argv else "Metarig"
YAW = math.radians(180.0)   # 与 smart_render.py 默认 --yaw 一致
V = Vector

# ---------- ARP 帧 → stageA 帧（undo --yaw 180 绕原点旋转） ----------
# 侧别交换（茉子实测：直配 err 100-600mm，交换后 30-45mm）——ARP 的 left/right
# 标签与 stageA 帧的 .L/.R 侧别相反（ARP"left"读数在 stageA 帧落在 -X，
# 对应 GT 的 .R）。这里交换键名后，J["left_*"] 喂 .L 骨，与 GT 侧别一致。
ROT_BACK = Matrix.Rotation(-YAW, 4, 'Z')
data = read_json(JOINTS)
raw = {k: (ROT_BACK @ V(v)).to_tuple()[:3] for k, v in data["joints"].items()}
J = {}
for k, v in raw.items():
    if k.startswith("left_"):
        k = "right_" + k[5:]
    elif k.startswith("right_"):
        k = "left_" + k[6:]
    J[k] = v
bbox = data["bbox"]

pelvis = V(J["pelvis"]); neck = V(J["neck"]); head_tip = V(J["head_tip"])
shL = V(J["left_shoulder"]); shR = V(J["right_shoulder"])
elL = V(J["left_elbow"]); wrL = V(J["left_wrist"]); htL = V(J["left_hand_tip"])
thL = V(J["left_thigh"]); knL = V(J["left_knee"]); akL = V(J["left_ankle"])
H = head_tip.z - bbox["z1"]   # 身高（bbox 底到头顶）

bpy.ops.wm.read_factory_settings(use_empty=True)

# ---------- 1. 导入 + 焊接 + 转正（与 stageA/smart_render 同惯例） ----------
bpy.ops.wm.obj_import(filepath=IN)
mesh = bpy.context.selected_objects[0]
bpy.ops.object.select_all(action="DESELECT")
mesh.select_set(True)
bpy.context.view_layer.objects.active = mesh
bpy.ops.object.mode_set(mode="EDIT")
bpy.ops.mesh.select_all(action="SELECT")
bpy.ops.mesh.remove_doubles(threshold=WELD)
try:
    bpy.ops.mesh.normals_make_consistent(inside=False)
except Exception as e:
    print(f"[normals] skipped: {e}")
bpy.ops.object.mode_set(mode="OBJECT")
mesh.rotation_euler = (math.radians(90), 0, math.radians(90))
bpy.ops.object.transform_apply(rotation=True)
mesh.name = BODY_NAME
zs = [(mesh.matrix_world @ v.co).z for v in mesh.data.vertices]
print(f"[smart_metarig] z[{min(zs):.3f},{max(zs):.3f}] joints_frame={data['frame']}")
_gap, _ok = check_head_tip(head_tip.z, max(zs), HEAD_TIP_TOL)
if not _ok:
    raise SystemExit(
        "[smart_metarig] head_tip 低于网格顶 %.0f mm（head_tip=%.3f, mesh_top=%.3f）："
        "ARP 关节把下颌/颈骨当成了头顶，头骨会天生偏短，拒绝摆位。"
        "改 joints.json 的 head_tip_z 后重跑，或显式传 --head-tip-tol 放宽。" % (_gap * 1000, head_tip.z, max(zs)))
print("[smart_metarig] head_tip ok: gap=%.1f mm" % (_gap * 1000))

# ---------- 2. metarig：抓默认，断连接（stageA 原样） ----------
import addon_utils
import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from rigcheck_util import read_json  # noqa: E402
import limits as LIM
addon_utils.enable("rigify", default_set=True, persistent=True)
bpy.ops.object.armature_human_metarig_add()
meta = bpy.context.active_object
meta.name = RIG_NAME

bpy.ops.object.mode_set(mode="EDIT")
eb = meta.data.edit_bones
DEF = {b.name: (b.head.copy(), b.tail.copy()) for b in eb}
CONN = {b.name: b.use_connect for b in eb}
for b in eb:
    b.use_connect = False
print(f"[metarig] bones={len(eb)} disconnected (conn={sum(CONN.values())})")

# ---------- 3. joints.json → 骨架坐标（stageA 帧） ----------
sh_mid = (shL + shR) * 0.5
pel = pelvis
L, R = "L", "R"
mir = lambda p: V((-p.x, p.y, p.z))   # 左→右镜像（角色近似对称）

SPINE = []
# pelvis→肩中线 4 段躯干（y 从骨盆插值到肩），肩上 neck/head 用实测关节
n_seg = 4
for i in range(n_seg):
    t0, t1 = i / n_seg, (i + 1) / n_seg
    h = V((pel.x, pel.y + (sh_mid.y - pel.y) * t0, pel.z + (sh_mid.z - pel.z) * t0))
    t = V((pel.x, pel.y + (sh_mid.y - pel.y) * t1, pel.z + (sh_mid.z - pel.z) * t1))
    SPINE.append((f"spine.{i:03d}" if i else "spine", h, t))
SPINE += [
    # neck 链起点必须精确接在躯干链尾上（rigify 对 spine 链要求重合，茉子 GT 同此）
    ("spine.004", SPINE[-1][2], neck),                                 # neck
    ("spine.005", neck, neck + (head_tip - neck) * 0.45),              # neck.001
    ("spine.006", neck + (head_tip - neck) * 0.45, head_tip),          # head
]

def limb(side, shoulder, elbow, wrist, hand_tip, thigh, knee, ankle):
    sgn = 1 if side == "L" else -1
    d = {}
    d[f"pelvis.{side}"] = (V((pel.x, pel.y, pel.z)), V((thigh.x * 0.95, pel.y + 0.01, pel.z - 0.045 * H)))
    d[f"thigh.{side}"] = (V((thigh.x, pel.y, pel.z)), knee)
    d[f"shin.{side}"] = (knee, ankle)
    d[f"foot.{side}"] = (ankle, V((ankle.x, ankle.y + 0.060 * H, max(bbox["z1"], ankle.z - 0.080 * H))))
    d[f"toe.{side}"] = (d[f"foot.{side}"][1], V((ankle.x, ankle.y + 0.095 * H, d[f"foot.{side}"][1].z - 0.010 * H)))
    d[f"heel.02.{side}"] = (V((ankle.x - 0.060 * H, ankle.y - 0.030 * H, bbox["z1"])),
                            V((ankle.x + 0.030 * H, ankle.y - 0.030 * H, bbox["z1"])))
    d[f"shoulder.{side}"] = (V((pel.x + sgn * 0.020 * H, shoulder.y, shoulder.z - 0.005 * H)), shoulder)
    d[f"upper_arm.{side}"] = (shoulder, elbow)
    d[f"forearm.{side}"] = (elbow, wrist)
    d[f"hand.{side}"] = (wrist, wrist + (hand_tip - wrist) * 0.45)
    d[f"breast.{side}"] = (V((shoulder.x * 0.65, shoulder.y + 0.060 * H, shoulder.z - 0.065 * H)),
                           V((shoulder.x * 0.65, shoulder.y + 0.060 * H, shoulder.z - 0.020 * H)))
    return d

LIMBS = {}
LIMBS.update(limb(L, shL, elL, wrL, htL, thL, knL, akL))
# 右侧直接用实测右关节（side 模型已对称化，front 模型分左右，两侧都有读数）
shR = V(J["right_shoulder"]); elR = V(J["right_elbow"]); wrR = V(J["right_wrist"])
htR = V(J["right_hand_tip"]); thR = V(J["right_thigh"]); knR = V(J["right_knee"])
akR = V(J["right_ankle"])
LIMBS.update(limb(R, shR, elR, wrR, htR, thR, knR, akR))

PLACED = set()
for name, h, t in SPINE:
    b = eb.get(name)
    if b:
        b.head, b.tail = V(h), V(t)
        PLACED.add(name)
for name, (h, t) in LIMBS.items():
    b = eb.get(name)
    if b is None:
        print(f"[place] MISSING {name}")
        continue
    b.head, b.tail = V(h), V(t)
    PLACED.add(name)

# ---------- 3c. 手指（stageA 原样：默认臂向→新臂向旋转 + S_F 缩放锚腕） ----------
S_F = 0.45
for side in ("L", "R"):
    dh, dt = DEF["upper_arm." + side]
    def_dir = (dt - dh).normalized()
    elbow, wrist = V(LIMBS["upper_arm." + side][1]), V(LIMBS["forearm." + side][1])
    new_dir = (wrist - elbow).normalized()
    rot = def_dir.rotation_difference(new_dir)
    dhh = DEF["hand." + side][0]
    n = 0
    for b in eb:
        nm = b.name
        if not (nm.startswith(("f_", "thumb.", "palm.")) and ("." + side) in nm):
            continue
        oh, ot = DEF[nm]
        b.head = wrist + rot @ ((oh - dhh) * S_F)
        b.tail = wrist + rot @ ((ot - dhh) * S_F)
        PLACED.add(nm)
        n += 1
    print(f"[fingers {side}] {n} bones")

# ---------- 3c'. AI 手指覆盖（smart_fingers.json，可选 --fingers） ----------
# ARP 关节 j1..j4 → metarig：f_*.01 head=j1, .02=j2, .03=j3, 尾=j4；
# 缺关节沿现有读数线性插值/外推；整指缺读数回退上面的默认缩放。
# palm.0N：head = wrist→指根 30% 处，tail = 指根（palm.01↔index … palm.04↔pinky）。
if "--fingers" in argv:
    FJ = read_json(argv[argv.index("--fingers") + 1])
    FING2BONE = {"index": "f_index", "middle": "f_middle", "ring": "f_ring",
                 "pinky": "f_pinky", "thumb": "thumb"}
    PALM = {"index": "palm.01", "middle": "palm.02", "ring": "palm.03", "pinky": "palm.04"}

    def complete(jo):
        """j1..j4 补全：缺的按位置比例在邻居间插值，两端缺失外推"""
        ts = {1: 0.0, 2: 1 / 3, 3: 2 / 3, 4: 1.0}
        got = {t: V(p) for t, p in jo.items()}
        if not got:
            return None
        out = {}
        for t, frac in ts.items():
            if t in got:
                out[t] = got[t]
            else:
                lo = max((k for k in got if k < t), default=None)
                hi = min((k for k in got if k > t), default=None)
                if lo is not None and hi is not None:
                    f = (frac - ts[lo]) / (ts[hi] - ts[lo])
                    out[t] = got[lo].lerp(got[hi], f)
                elif lo is not None:
                    out[t] = got[lo] + (got[lo] - (got[min(got)] if lo != min(got) else got[max(got)])) * (frac - ts[lo])
                elif hi is not None:
                    out[t] = got[hi] + (got[max(got)] - got[min(got)]) * (frac - ts[hi])
        return out

    nf = 0
    mw_inv = mesh.matrix_world.inverted()
    snap = lambda p: mesh.matrix_world @ mesh.closest_point_on_mesh(mw_inv @ p)[1]
    # 手指与身体同一条铁律：ARP 帧 → ROT_BACK + 侧别交换（AI"right"→.L）
    # 三角化噪声实测最大 65mm（离面），一律吸附网格最近表面点
    for jside, bside in (("right", "L"), ("left", "R")):
        wrist = V(LIMBS["forearm." + bside][1])
        fd = {f: {n: snap(ROT_BACK @ V(p)) for n, p in jo.items()}
              for f, jo in FJ.get(jside, {}).items()}
        for fname, bname in FING2BONE.items():
            if fname == "thumb":
                continue   # 拇指对掌+短链，三角化噪声实测毒化 fist（225mm vs 默认 19），一律默认缩放
            if fname not in fd or len(fd[fname]) < 2:
                print(f"[fingers-AI {bside}] {fname}: 读数<{2 if fname in fd else 0}，保留默认缩放")
                continue
            jo = complete({int(k): v for k, v in fd[fname].items()})
            # 实验 D：A-pose 手指近直，链上 j1→j4 直线重参数化消除三角化折线噪声
            if 1 in jo and 4 in jo:
                a_, b_ = jo[1], jo[4]
                jo = {n: a_.lerp(b_, (n - 1) / 3) for n in (1, 2, 3, 4)}
            if jo is None:
                continue
            for n in (1, 2, 3):
                b = eb.get(f"{bname}.{n:02d}.{bside}")
                if b:
                    b.head = jo[n]
                    b.tail = jo[n + 1]
                    PLACED.add(b.name)
                    nf += 1
            # palm 重摆实测伤害权重（超线姿态 +4/骨），默认 palm 保持模板位
            # pk = eb.get(PALM.get(fname, "") + "." + bside)
            # if pk and fname != "thumb":
            #     pk.head = wrist + (jo[1] - wrist) * 0.3
            #     pk.tail = jo[1]
            #     PLACED.add(pk.name)
    print(f"[fingers-AI] {nf} finger bones placed from AI joints")

# ---------- 3d. 面部簇（stageA 原样：绕簇心缩放 K + 翻 Y 锚眼位） ----------
if DROP_FACE:
    drop = [b.name for b in eb if b.name.startswith(("face", "nose", "lip", "jaw", "chin", "ear",
                                                     "brow", "lid", "teeth", "tongue", "eye",
                                                     "forehead", "cheek", "temple"))]
    for nm in drop:
        eb.remove(eb[nm])
    print(f"[face] dropped {len(drop)} face bones (--drop-face)")
else:
    FACE_PREFIX = ("face", "nose", "lip", "jaw", "chin", "ear", "brow", "lid", "teeth",
                   "tongue", "eye", "forehead", "cheek", "temple")
    fdef = {k: v for k, v in DEF.items() if k.startswith(FACE_PREFIX)}
    pts = [p for h, t in fdef.values() for p in (h, t)]
    fc = sum(pts, V((0, 0, 0))) / len(pts)
    eye_c = (DEF["eye.L"][0] + DEF["eye.R"][0]) * 0.5
    K = 0.80
    # 眼位 y 从网格实测：头部区间（膝弯以上 75% 身高到头顶）最前缘顶点
    head_z0 = neck.z + (head_tip.z - neck.z) * 0.25
    head_front_y = max((mesh.matrix_world @ v.co).y for v in mesh.data.vertices
                       if head_z0 <= (mesh.matrix_world @ v.co).z <= head_tip.z)
    desired_eye = V((0, head_front_y - 0.030 * H, head_tip.z - 0.075 * H))
    print(f"[face] head_front_y={head_front_y:+.3f}")
    def flip(p):
        return (p - fc) * V((K, -K, K))
    target = desired_eye - flip(eye_c)
    for name, (oh, ot) in fdef.items():
        b = eb[name]
        b.head = target + flip(oh)
        b.tail = target + flip(ot)
        PLACED.add(name)
    print(f"[face] {len(fdef)} bones K={K} eye -> {tuple(round(c, 3) for c in desired_eye)}")

# ---------- 3e. 兜底：未摆骨按默认 metarig 与实测身高比例缩放 ----------
meta_default_h = DEF["spine.006"][1].z - min(p.z for h, t in DEF.values() for p in (h, t))
SCALE = H / max(meta_default_h, 1e-6)
for b in eb:
    if b.name in PLACED:
        continue
    oh, ot = DEF[b.name]
    b.head = oh * SCALE
    b.tail = ot * SCALE
    print(f"[rest] {b.name} scale={SCALE:.3f}")

# ---------- 3f. 恢复 connect（stageA 原样：按默认 CONN 模式） ----------
n_conn = 0
for b in eb:
    if CONN.get(b.name):
        b.use_connect = True
        n_conn += 1
        if b.parent and (b.head - b.parent.tail).length > LIM.tol("bone_tail"):
            print(f"[connect] WARN {b.name} gap = {(b.head - b.parent.tail).length:.5f}")
print(f"[connect] restored {n_conn} per default pattern")

def rd(name):
    b = eb.get(name)
    if b is None:
        return f"CHK {name} MISSING"
    return (f"CHK {name} h=({b.head.x:+.3f},{b.head.y:+.3f},{b.head.z:+.3f}) "
            f"t=({b.tail.x:+.3f},{b.tail.y:+.3f},{b.tail.z:+.3f})")
for n in ("spine", "spine.004", "spine.006", "thigh.L", "shin.L", "foot.L",
          "upper_arm.L", "forearm.L", "hand.L", "f_index.01.L",
          "face", "nose", "eye.L", "pelvis.L"):
    print(rd(n))

bpy.ops.object.mode_set(mode="OBJECT")
bpy.ops.wm.save_as_mainfile(filepath=OUT)
print(f"[smart_metarig] saved {OUT}")
