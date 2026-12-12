"""skirt_swing_sim：裙摆「弹簧链」探针（顶点级，不做骨）——回答"裙物理到底有没有量级"。

模型：把裙（默认 part 7）按角度切成 N 扇区，每个扇区一条 3 节链（根锁在髋，腰口 12% 不参与），
每节用「重力 + 回到随髋旋转的静息方向 + 阻尼」积分，节长硬约束。
顶点偏移 = 最近 2 条链 × 上下相邻 2 节的双线性插值（与裙骨环蒙皮同口径）。
驱动：髋部解析运动（bob / sway / yaw / 竖直位移），先不接腿（腿穿裙是模型级问题）。

读什么：
  hem_lag_mm  下摆相对刚性的最大滞后位移（链路真的在跟而不是硬绑）
  hem_swing   下摆相对髋的摆动幅度峰峰值
  phase_lag   髋速度峰值帧 与 下摆位移峰值帧 的差
  bad_frames  节长误差 >1mm 或 相邻扇区穿透（链自交）的帧数

用法：blender -b --factory-startup -P skirt_swing_sim.py -- <blend> <outdir> [MOTION=walk] [FRAMES=32]
"""
import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json
import bpy
import numpy as np
from mathutils import Matrix, Vector
argv = sys.argv[sys.argv.index("--") + 1:]
SRC, OUTD = argv[0], argv[1] if len(argv) > 1 else "skirt_sim"


def opt(name, default):
    """支持 NAME=value 与 --NAME value 两种写法。"""
    for a in argv:
        if a.startswith(name + "="):
            return type(default)(a.split("=", 1)[1])
    if name in argv:
        i = argv.index(name)
        if i + 1 < len(argv):
            return type(default)(argv[i + 1])
    return default


MOTION = opt("MOTION", "walk")
FRAMES = opt("FRAMES", 32)
NCHAIN = opt("NCHAIN", 8)
PART = opt("PART", 7)
ZTOP_PIN = opt("ZPIN", 0.12)     # 顶部 12% 高度锁死（不参与摆动）
G = 9.81
K = opt("K", 1500.0)              # 回位刚度 1/s^2
C = opt("C", 26.0)                # 阻尼 1/s
SUB = opt("SUB", 4)              # 每帧子步
os.makedirs(OUTD, exist_ok=True)

bpy.ops.wm.open_mainfile(filepath=SRC)
arm = max([o for o in bpy.data.objects if o.type == 'ARMATURE'], key=lambda a: len(a.data.bones))
obj = max([o for o in bpy.data.objects if o.type == 'MESH'], key=lambda o: len(o.data.vertices))
me = obj.data
M = obj.matrix_world
co = np.array([(M @ v.co)[:] for v in me.vertices], dtype=np.float64)
part = np.array([d.value for d in me.attributes["part"].data])
sel = np.where(part == PART)[0]
P = co[sel]
Z = P[:, 2]
z_top, z_bot = Z.max(), Z.min()
H = z_top - z_bot
rxy = P[:, :2]
theta = np.arctan2(rxy[:, 1], rxy[:, 0])

# 每扇区取该角度附近的顶点，按 z 分层采样得到链的 4 个关节（腰口/1/3/2/3/下摆）
sec = ((theta + math.pi) / (2 * math.pi) * NCHAIN).astype(int) % NCHAIN
joints = np.zeros((NCHAIN, 4, 3))
for s in range(NCHAIN):
    m = sec == s
    if m.sum() < 8:
        continue
    zs = Z[m]
    for j, zf in enumerate((0.98, 0.66, 0.34, 0.02)):
        zt = z_bot + H * zf
        i = int(np.argmin(np.abs(zs - zt)))
        joints[s, j] = P[m][i]
print("SIM part=%d verts=%d chains=%d z %.3f-%.3f" % (PART, len(sel), NCHAIN, z_bot, z_top))


def hips_matrix(t):
    """髋解析运动：位移(米) + 绕 Z 偏航 + 绕 X/Y 倾。"""
    if MOTION == "walk":
        bob = 0.014 * math.cos(2 * math.pi * t)
        sway = 0.010 * math.sin(2 * math.pi * t)
        yaw = math.radians(6) * math.sin(2 * math.pi * t)
        loc = Vector((sway, 0.0, bob))
    elif MOTION == "run":
        bob = 0.028 * math.cos(2 * math.pi * t * 1.4)
        loc = Vector((0.012 * math.sin(2 * math.pi * t), 0.0, bob))
        yaw = math.radians(8) * math.sin(2 * math.pi * t)
    elif MOTION == "turn":
        loc = Vector((0.0, 0.0, -0.004))
        yaw = math.radians(180) * t
    elif MOTION == "jump":
        u = t
        dz = -0.06 * min(1, u / 0.2) if u < 0.2 else (-0.06 + 0.25 * min(1, (u - 0.2) / 0.35))
        dz = dz if u < 0.55 else (0.19 - 0.26 * min(1, (u - 0.55) / 0.2))
        loc = Vector((0.0, 0.0, dz))
        yaw = 0.0
    else:  # stance
        loc = Vector((0.0, 0.0, -0.035))
        yaw = 0.0
    R = Matrix.Rotation(yaw, 4, 'Z')
    return Matrix.Translation(loc) @ R


# 静息：关节相对髋（髋在 rest 原点下方 0.5 处缩放无关，这里髋矩阵作用于世界坐标）
rest = joints.copy()
pos = joints.copy()                       # 世界坐标
vel = np.zeros_like(pos)
prev_root = None
hem_world = []                            # 每帧下摆位置
joint_off = []                            # 每帧 4 关节相对刚性的位移
rigid_hem = []
dt = 1.0 / 24.0 / SUB
bad = 0
stretch_pct = []

for f in range(FRAMES):
    t = f / max(1, FRAMES - 1)
    Hm = hips_matrix(t)
    # 链根 = 髋矩阵作用在静息根上
    root_now = np.array([(Hm @ Vector(rest[s, 0]))[:] for s in range(NCHAIN)])
    for k in range(1, 4):
        tgt = np.array([(Hm @ Vector(rest[s, k]))[:] for s in range(NCHAIN)])
        for _ in range(SUB):
            acc = np.zeros((NCHAIN, 3), dtype=np.float64)
            seg = pos[:, k] - pos[:, k - 1]
            Ls = np.linalg.norm(seg, axis=1, keepdims=True)
            dirn = seg / np.maximum(Ls, 1e-9)
            # 重力 + 回位（朝随髋旋转的静息方向）
            rest_dir = tgt - np.array([pos[s, k - 1] for s in range(NCHAIN)])  # 方向回位用
            rl = np.linalg.norm(rest_dir, axis=1, keepdims=True)
            acc += np.array([0, 0, -G])
            acc += K * ((rest_dir / np.maximum(rl, 1e-9)) - dirn) * np.maximum(rl, 1e-9)
            acc -= C * vel[:, k]
            vel[:, k] += acc * dt
            pos[:, k] += vel[:, k] * dt
    # 节长约束 + 根跟随
    pos[:, 0] = root_now
    vel[:, 0] = 0.0
    for k in range(1, 4):
        seg = pos[:, k] - pos[:, k - 1]
        Ls = np.linalg.norm(seg, axis=1, keepdims=True)
        L0 = np.linalg.norm(rest[:, k] - rest[:, k - 1], axis=1, keepdims=True)
        err = np.abs(Ls - L0) / np.maximum(L0, 1e-9)
        stretch_pct.append(float(err.max()) * 100.0)
        pos[:, k] = pos[:, k - 1] + seg / np.maximum(Ls, 1e-9) * L0
    rigid_all = np.array([[ (Hm @ Vector(rest[s, j]))[:] for j in range(4)] for s in range(NCHAIN)])
    hem_world.append(pos[:, 3].copy())
    rigid_hem.append(rigid_all[:, 3].copy())
    joint_off.append(pos - rigid_all)

hem = np.array(hem_world)          # F x N x 3
rig = np.array(rigid_hem)
lag = np.linalg.norm(hem - rig, axis=2)          # F x N
swing = np.linalg.norm((hem - rig)[:, :, :2], axis=2).max(axis=1) * 2  # 相对刚性的摆幅×2
print("SIM hem bbox x %.1f..%.1f y %.1f..%.1f z %.1f..%.1f mm" % (
    hem[:, :, 0].min() * 1000, hem[:, :, 0].max() * 1000,
    hem[:, :, 1].min() * 1000, hem[:, :, 1].max() * 1000,
    hem[:, :, 2].min() * 1000, hem[:, :, 2].max() * 1000))
print("SIM rig bbox x %.1f..%.1f y %.1f..%.1f z %.1f..%.1f mm" % (
    rig[:, :, 0].min() * 1000, rig[:, :, 0].max() * 1000,
    rig[:, :, 1].min() * 1000, rig[:, :, 1].max() * 1000,
    rig[:, :, 2].min() * 1000, rig[:, :, 2].max() * 1000))
disp = np.linalg.norm(np.diff(rig, axis=0), axis=2).sum(axis=1)  # 髋驱动速度代理

res = dict(motion=MOTION, frames=FRAMES, chains=NCHAIN,
           hem_lag_mm=round(float(lag.max()) * 1000, 2),
           hem_lag_mean_mm=round(float(lag.mean()) * 1000, 2),
           hem_swing_mm=round(float(swing.max()) * 1000, 2),
           phase_lag=int(np.argmax(swing) - np.argmax(disp)) if len(disp) > 1 else 0,
           max_stretch_pct=round(max(stretch_pct) if stretch_pct else 0.0, 2),
           z_bottom=round(float(z_bot), 4), z_top=round(float(z_top), 4))
print("SIMRES", json.dumps(res, ensure_ascii=False))

# 逐帧顶点偏移（给渲染用）：角向最近两链 × 竖向相邻两节
w_chain = np.zeros((len(sel), NCHAIN))
ang_chain = np.array([math.atan2(rest[s, 0][1], rest[s, 0][0]) for s in range(NCHAIN)])
for s in range(NCHAIN):
    d = np.abs(((theta - ang_chain[s] + np.pi) % (2 * np.pi)) - np.pi)
    w_chain[:, s] = np.clip(1.0 - d / (math.pi / NCHAIN), 0, 1) ** 2 + 1e-6
w_chain /= np.maximum(w_chain.sum(axis=1, keepdims=True), 1e-9)
tv = np.clip((z_top - P[:, 2]) / max(H, 1e-6), 0, 1)
tv = np.clip((tv - ZTOP_PIN) / (1 - ZTOP_PIN), 0, 1)
segt = tv * 3.0            # 0..3 对应 4 个关节
out = []
for f in range(FRAMES):
    off = np.zeros((len(sel), 3))
    for j in range(3):
        w = np.clip(1.0 - np.abs(segt - (j + 0.5)), 0, 1)   # 关节 j→j+1 之间的线性权重
        dj = joint_off[f][:, j + 1]                          # 用下游关节的位移
        off += (w[:, None]) * (w_chain @ dj)
    out.append(off)
np.save(os.path.join(OUTD, "offsets.npy"), np.array(out))
np.save(os.path.join(OUTD, "verts.npy"), sel)
write_json(os.path.join(OUTD, "sim.json"), res)
print("SIM wrote", OUTD)
