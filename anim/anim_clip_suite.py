"""anim_clip_suite.py — Phase 2 动作能力：解析 IK 生成 walk / run / idle，逐帧量"能不能用"

为什么不是"播一段看看"：动作能力要拆成可证伪的几条——
  FROZEN       标记点幅度 < 5mm            → 根本没动
  WRONG_PHASE  两腿膝角相关 > 0            → 一起抬一起落，是蹦不是走
  FOOT_SLIP    支撑相每帧水平位移 > 3mm    → 脚在地上打滑
  FLOAT        支撑相脚底离地 > 8mm        → 悬空走
  JERK         单帧角度变化 > 12°          → 抽帧跳变
  GATE         任一采样帧 p99 拉伸 > 1.2   → 网格跟不上姿态

脚按世界轨迹走（支撑相匀速后滑、摆动相抬弧前摆），两骨解析 IK 反解 thigh/shin，
脚掌写回 rest 朝向；髋部另加 bob/sway，因为脚是"钉"在世界里的。

用法：
  blender -b --factory-startup <rig.blend> -P anim_clip_suite.py -- <out.json> [--render DIR] [--clips walk,run,idle]
"""
from __future__ import annotations

import json
import math
import os
import sys

import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from core.ik import aim, set_orientation  # noqa: E402
from core.rig import dominants  # noqa: E402
from core.mesh_scope import build_mesh_scope, MODE_ALL_BOUND  # noqa: E402
from core.deform_rollup import rollup_deformation  # noqa: E402  （global/part 拆分不变口径）
from core.skirt_semantics import diagnose_skirt  # noqa: E402
from core.strain_metrics import (batch_triangle_strain, cluster_strain_events,  # noqa: E402
                                filter_triangle_indices)
import anim_verdict  # noqa: E402
from anim_ik_math import (ankle_target, derive_pole, solve_knee, resolve_forward,  # noqa: E402
                           horizontal_unit, collect_forward_candidates, knee_forward_offset,
                           lateral_spread_mm)
from anim_action_eval import measure_edge_metrics  # noqa: E402  （几何原始测量单源）
from rigcheck_util import write_json, GATE_HEIGHT_RATIO  # noqa: E402  （读数落盘唯一写法：tmp+fsync+replace；gate 线唯一来源）

FPS = 30


def _crit_path():
    h = os.path.dirname(os.path.abspath(__file__))
    for p in (os.path.join(h, "criteria", "anim_clip.json"),
              os.path.join(os.path.dirname(h), "criteria", "anim_clip.json")):
        if os.path.exists(p):
            return p
    return os.path.join(os.path.dirname(h), "criteria", "anim_clip.json")


def _parse_args(argv=None):
    argv = (list(sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else [])
            if argv is None else list(argv))
    out_path = argv[0] if argv else None
    render_dir = argv[argv.index("--render") + 1] if "--render" in argv else None
    clips_wanted = (argv[argv.index("--clips") + 1].split(",") if "--clips" in argv
                    else ["walk", "run", "idle"])
    crit_path = (argv[argv.index("--criteria") + 1] if "--criteria" in argv
                 else _crit_path())
    return out_path, render_dir, clips_wanted, crit_path


def _load_scope():
    """角色级 MeshScope：默认 all_bound，多网格按材质拆件时不再只取第一个 MESH。"""
    scope = build_mesh_scope(bpy.context.scene.objects, arm=None, mode=MODE_ALL_BOUND)
    if scope.armature is None or not scope.meshes:
        raise SystemExit("anim_clip_suite: 找不到绑定到骨架的网格")
    return scope


# crouch 必须给：rest 腿几乎伸直（髋 0.50 → 踝 0.07 = 0.43，与腿长相等），
# 不给屈膝余量时 IK 每一帧都够不到，脚只能原地不动（实测 ikfail=64/64）。
CLIPS = {
    # walk: 32 帧时单帧膝角跳变 14.9° (>12 JERK)；44 帧平滑到 9.8°，其余步态参数不变。
    "walk": dict(frames=44, stride=0.26, duty=0.62, lift=0.035, bob=0.014, sway=0.010, crouch=0.045),
    "run": dict(frames=20, stride=0.44, duty=0.34, lift=0.090, bob=0.028, sway=0.012, crouch=0.070),
    "idle": dict(frames=96, stride=0.0, duty=0.62, lift=0.0, bob=0.004, sway=0.004, crouch=0.006),
    # 原地 180° 转向：两脚交替支撑，支撑脚踝点钉死在"落地那一刻的世界坐标"，
    # 只靠 hips 绕 Z 转 + 腿 IK 去够 → 支撑脚零滑移（不是整体转物体那种假转身）。
    "turn": dict(frames=24, yaw=180.0, crouch=0.010, lift=0.055, heel=18.0),
    # 起跳：蹲 → 蹬伸 → 腾空收腿 → 落地缓冲 → 回正，腾空段不走 IK（脚不该再被钉在地面）
    "jump": dict(frames=36, crouch_down=0.060, air_h=0.135, land_crouch=0.070),
    # 岔腿下蹲（马步方向）：两踝同时外移 + 髋下沉，脚不能滑回原位——走 IK 目标而不是直接转大腿
    "stance": dict(frames=32, spread=0.075, crouch=0.035),
    # 裙摆蜷缩（动作量级的裙骨基准）：逐层 4/10/17/24°、梢晚 1.2 帧，6 帧蜷 2 帧停 2 帧回 1 帧外弹。
    # 为什么要有：六条 clip 没有一条碰裙骨——walk/run/turn 里 SKIRT-ROOT 是 DEF-hips 的子骨，
    # 只做刚体跟随（实测 hips 转 180° 裙摆边长增量 0.00mm），所以裙骨从来没被考过。
    # 判据不是「拉了多少 mm」而是「按动作幅度摆时接缝还剩多少余量」（ADR-009 §二十.232）。
    "skirt_swing": dict(frames=13, amp={1: 4.0, 2: 10.0, 3: 17.0, 4: 24.0}, lag=1.2),
}

def clear():
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.location = (0, 0, 0)


def _maybe_skirt_follow():
    """实验开关：场景含 SKIRT-* 裙骨且 CLIP_SKIRT_FOLLOW=1 时，把大腿旋转分发给裙骨链。

    默认关闭，不影响无裙骨资产和原基线；复用 skirt.skirt_follow.apply 的确定性跟随层。
    """
    if os.environ.get("CLIP_SKIRT_FOLLOW", "") not in ("1", "true", "yes", "on"):
        return
    try:
        from skirt import skirt_follow
        skirt_follow.apply(arm)
    except Exception as exc:
        print("SKIRT_FOLLOW_FAIL %s" % exc)


def init_scene():
    """显式初始化场景（MeshScope / 骨骼 rest / 逐网格几何 / 裙骨表）。

    只在 CLI 入口或 pose 探针显式调用；import 本模块不再读取 argv、清姿态或创建相机。
    """
    global SCOPE, arm, ob, me, REST, THIGH, SHIN, FOOT, HIP, ANK, L1, L2
    global FOOT_REST_Q, TOE, HAS_TOE, HEAD_NAME, TOE_REST_Q, POLE, MESH_INFOS, H, FOOT_Z
    global SKIRT_PLAN, SKIRT_INFOS, SKIRT_SEMANTICS, FWD, LAT, FWD3, LAT3, FORWARD_INFO
    SCOPE = _load_scope()
    arm = SCOPE.armature
    clear()
    bpy.context.view_layer.update()
    REST = {b.name: (np.array(b.head_local[:]), np.array(b.tail_local[:])) for b in arm.data.bones}
    THIGH = {s: f"DEF-thigh.{s}" for s in "LR"}
    SHIN = {s: f"DEF-shin.{s}" for s in "LR"}
    FOOT = {s: f"DEF-foot.{s}" for s in "LR"}
    HIP = {s: np.array(arm.pose.bones[THIGH[s]].head[:]) for s in "LR"}   # armature 空间 rest 髋点
    ANK = {s: np.array(arm.pose.bones[FOOT[s]].head[:]) for s in "LR"}
    L1 = {s: float(np.linalg.norm(REST[THIGH[s]][1] - REST[THIGH[s]][0])) for s in "LR"}
    L2 = {s: float(np.linalg.norm(REST[SHIN[s]][1] - REST[SHIN[s]][0])) for s in "LR"}
    FOOT_REST_Q = {s: arm.pose.bones[FOOT[s]].bone.matrix_local.to_quaternion() for s in "LR"}
    TOE = {s: f"DEF-toe.{s}" for s in "LR"}
    HAS_TOE = all(TOE[s] in arm.pose.bones for s in "LR")
    HEAD_NAME = next((n for n in ("Head", "DEF-head", "head") if n in arm.pose.bones), None)
    if HEAD_NAME is None:
        _heads = sorted(b.name for b in arm.pose.bones if "head" in b.name.lower())
        HEAD_NAME = _heads[0] if _heads else None
    TOE_REST_Q = ({s: arm.pose.bones[TOE[s]].bone.matrix_local.to_quaternion() for s in "LR"}
                  if HAS_TOE else {})

    # 角色前向 / 屈膝 pole：多证据聚类（脚骨、脚趾骨、rest 膝平面），不把 +X 或单根脚骨当唯一真源。
    _fd, _td, _kd = [], [], []
    for _s in "LR":
        _fd.append(("foot." + _s, np.array(REST[FOOT[_s]][1]) - np.array(REST[FOOT[_s]][0])))
        if TOE[_s] in REST:
            _td.append(("toe." + _s, np.array(REST[TOE[_s]][1]) - np.array(REST[TOE[_s]][0])))
        # rest 膝平面：膝相对髋-踝中点的前突；近伸直位退化（<20mm）不参与投票
        _hh = np.array(REST[THIGH[_s]][0], dtype=float)
        _kk = np.array(REST[SHIN[_s]][0], dtype=float)
        _aa = np.array(REST[FOOT[_s]][0], dtype=float)
        _kd.append(("knee_plane." + _s, _kk - 0.5 * (_hh + _aa)))
    _cands = collect_forward_candidates(_fd, _td, _kd)
    _fmode = os.environ.get("CLIP_FORWARD_MODE") or os.environ.get("CLIP_POLE_MODE", "auto")
    _pmode = os.environ.get("CLIP_POLE_MODE") or _fmode
    if _fmode == "x":
        _fres = {"vector": (1.0, 0.0, 0.0), "source": "env_x", "confidence": 1.0,
                 "conflicts": [c["source"] for c in _cands], "candidates": _cands}
    elif _fmode == "foot":
        _fc = [c for c in _cands if c["source"].startswith("foot.")]
        _fres = resolve_forward(_fc, fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "env_foot:" + _fres["source"]
    elif _fmode == "rest_knee":
        _kc = [c for c in _cands if c["source"].startswith("knee_plane.")]
        _fres = resolve_forward(_kc, fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "env_rest_knee:" + _fres["source"]
    else:
        _fres = resolve_forward(_cands, fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "auto:" + _fres["source"]
    FORWARD_INFO = _fres
    FWD = np.array([_fres["vector"][0], _fres["vector"][1]], dtype=np.float64)
    _fn = float(np.linalg.norm(FWD)) or 1.0
    FWD = FWD / _fn
    LAT = np.array([-FWD[1], FWD[0]], dtype=np.float64)   # 与原 +X 前向时 +Y 侧向保持同手性
    FWD3 = np.array([FWD[0], FWD[1], 0.0], dtype=np.float64)
    LAT3 = np.array([LAT[0], LAT[1], 0.0], dtype=np.float64)
    POLE = {}
    for _s in "LR":
        _foot_v = np.array(REST[FOOT[_s]][1]) - np.array(REST[FOOT[_s]][0])
        _hh = np.array(REST[THIGH[_s]][0], dtype=float)
        _kk = np.array(REST[SHIN[_s]][0], dtype=float)
        _aa = np.array(REST[FOOT[_s]][0], dtype=float)
        _kv = _kk - 0.5 * (_hh + _aa)
        if _pmode == "foot":
            _pv = _foot_v
        elif _pmode == "rest_knee":
            _pv = _kv
        elif _pmode == "x":
            _pv = np.array([1.0, 0.0, 0.0])
        elif _pmode == "back":
            _pv = -FWD3
        else:
            _pv = np.array(_fres["vector"], dtype=np.float64)
        POLE[_s] = np.array(derive_pole(REST[THIGH[_s]][0], REST[SHIN[_s]][0], _pv), dtype=np.float64)
    print("FORWARD (%.3f,%.3f,0) source=%s conf=%.2f conflicts=%s" % (
        FWD[0], FWD[1], _fres["source"], _fres["confidence"], _fres["conflicts"]))
    print("POLE derived L=(%.3f,%.3f,%.3f) R=(%.3f,%.3f,%.3f)" % tuple(list(POLE["L"]) + list(POLE["R"])))

    # ---------- 逐网格几何缓存（MeshScope all_bound；每件独立保留，不糊成一个全局数组） ----------
    MESH_INFOS = []
    for _m in SCOPE.meshes:
        _me = _m.data
        _dom = dominants(_m)
        _gi = {g.index: g.name for g in _m.vertex_groups}
        _rest = np.array([(_m.matrix_world @ v.co)[:] for v in _me.vertices], dtype=np.float64)
        _foot_idx = {"L": [], "R": []}
        for _i, _b in enumerate(_dom):
            if _b == FOOT["L"]:
                _foot_idx["L"].append(_i)
            elif _b == FOOT["R"]:
                _foot_idx["R"].append(_i)
        _edges = np.array([[e.vertices[0], e.vertices[1]] for e in _me.edges], dtype=np.int64).reshape(-1, 2)
        if len(_edges):
            _l0 = np.linalg.norm(_rest[_edges[:, 0]] - _rest[_edges[:, 1]], axis=1)
            _keep = _l0 >= 0.0015
            _E, _L0k = _edges[_keep], _l0[_keep]
        else:
            _E = np.zeros((0, 2), dtype=np.int64)
            _L0k = np.zeros((0,), dtype=np.float64)
        # 三角形拓扑缓存（Experiment D：逐帧三角形应变/聚类复用；不改变原有边长判据）
        try:
            _me.calc_loop_triangles()
            _tris_all = np.array([tuple(lt.vertices) for lt in _me.loop_triangles],
                                 dtype=np.int64).reshape(-1, 3)
        except Exception:
            _tris_all = np.array([tuple(p.vertices) for p in _me.polygons],
                                 dtype=np.int64).reshape(-1, 3)
        # 与边长闸门同口径过滤微三角形/细长条（唯一实现见 core/strain_metrics）
        _tris = _tris_all[filter_triangle_indices(_rest, _tris_all)] if len(_tris_all) else _tris_all
        MESH_INFOS.append({"obj": _m, "name": _m.name, "me": _me, "part": SCOPE.part_of(_m),
                           "gi": _gi, "dom": _dom, "rest": _rest, "foot_idx": _foot_idx,
                           "E": _E, "L0k": _L0k, "tris": _tris,
                           "vertices": len(_me.vertices)})

    H = max(float(info["rest"][:, 2].max()) for info in MESH_INFOS if len(info["rest"])) if MESH_INFOS else 0.0
    FOOT_Z = min(float(info["rest"][:, 2].min()) for info in MESH_INFOS if len(info["rest"])) if MESH_INFOS else 0.0

    ob = max(MESH_INFOS, key=lambda info: (info["vertices"], info["name"]))["obj"] if MESH_INFOS else None
    me = ob.data if ob is not None else None

    # 裙骨的「向内倒」旋转轴：切向 = Z × 径向。绕骨本地 X 转是错的——8 根辐射骨 roll 不一致，
    # 各自的本地 X 指向不同，转起来互相抵消（实测裙摆半径几乎不动），必须先换成统一的世界切向轴。
    SKIRT_PLAN = {}
    for _pb in arm.pose.bones:
        if not _pb.name.startswith("SKIRT"):
            continue
        _v = _pb.bone.tail_local - _pb.bone.head_local
        _out = Vector((_v.x, _v.y, 0.0))
        if _out.length < 1e-6:            # SKIRT-ROOT 是竖直骨，没有径向 → 不参与卷
            continue
        _out.normalize()
        _axis = _pb.bone.matrix_local.to_3x3().inverted() @ Vector((0.0, 0.0, 1.0)).cross(_out)
        _axis.normalize()
        SKIRT_PLAN[_pb.name] = (_axis, _skirt_depth(_pb))

    # 裙摆下缘顶点（最低 18% 高度段）与「裙骨/非裙骨」跨界边——按网格各自保留，
    # 接缝撕裂只可能发生在跨界边上；多网格时逐件测接缝再取最坏，不把不同网格索引混在一起。
    for _info in MESH_INFOS:
        _skv = [i for i, n in enumerate(_info["dom"]) if n.startswith("SKIRT")]
        if not _skv:
            continue
        _me = _info["me"]
        _zs = [_me.vertices[i].co.z for i in _skv]
        _zlo = min(_zs) + (max(_zs) - min(_zs)) * 0.18
        _hem = [i for i in _skv if _me.vertices[i].co.z <= _zlo]
        _sv = set(_skv)
        _seam = [(e.vertices[0], e.vertices[1]) for e in _me.edges
                 if (e.vertices[0] in _sv) != (e.vertices[1] in _sv)]
        _info["skirt"] = {"hem": _hem, "seam": _seam, "rest_len": {}}
    SKIRT_INFOS = [info for info in MESH_INFOS if info.get("skirt")]
    _sk_meshes = []
    for _info in MESH_INFOS:
        _mats = [g.name for g in (getattr(_info["me"], "materials", None) or ()) if g is not None]
        _bones = sorted({b for b in _info["dom"] if b})
        _sk_meshes.append({"name": _info["name"], "materials": _mats, "bones": _bones})
    _hem_counts = {_info["name"]: len((_info.get("skirt") or {}).get("hem", ())) for _info in MESH_INFOS}
    SKIRT_SEMANTICS = diagnose_skirt(
        _sk_meshes, [pb.name for pb in arm.pose.bones], _hem_counts)
    print("SKIRT_SEMANTICS " + json.dumps(SKIRT_SEMANTICS, ensure_ascii=False))
    print("SCOPE " + json.dumps(SCOPE.summary(), ensure_ascii=False))
    return SCOPE

def move_hips(dx, dy, dz):
    pb = arm.pose.bones["DEF-hips"]
    bpy.context.view_layer.update()
    M = arm.matrix_world @ pb.matrix
    pb.matrix = arm.matrix_world.inverted() @ (Matrix.Translation(Vector((dx, dy, dz))) @ M)
    bpy.context.view_layer.update()


def two_bone_ik(side, ankle_target):
    """膝朝前（+X，这件资产面朝 +X）；解不出来就返回 False，不硬拽。
    pole 写反过一次：写 −X 出来是反关节（膝盖后折），角度读数完全正常、只有看图能抓。"""
    pb_t = arm.pose.bones[THIGH[side]]
    hip = np.array((arm.matrix_world @ pb_t.head)[:])
    A = np.array(ankle_target[:])
    d = float(np.linalg.norm(A - hip))
    l1, l2 = L1[side], L2[side]
    if d > 0.995 * (l1 + l2):
        return False
    # 方向由脚骨推出（见 POLE）；CLIP_POLE=back 只用于对照实验复现反关节那版读数
    pole = POLE[side] * (-1.0 if os.environ.get("CLIP_POLE") == "back" else 1.0)
    _ccd_fail = False
    if os.environ.get("CLIP_SOLVER", "analytic") == "ccd":
        # 同轨迹/同 pole 的 CCD 对照：先按 pole 给膝一个 25% 大腿长的前屈种子，
        # 避免近伸直奇点；然后标准两骨 CCD（小腿对准踝 → 大腿把踝甩向目标）。
        from mathutils import Matrix as _M, Vector as _V
        H0_ = np.array(hip, dtype=float); K0_ = np.array((arm.matrix_world @ arm.pose.bones[SHIN[side]].head)[:])
        _line = A - H0_; _u = _line / (np.linalg.norm(_line) or 1.0)
        _p = np.array(pole, dtype=float)
        _perp = _p - _u * np.dot(_p, _u)
        if np.linalg.norm(_perp) < 1e-4:
            _perp = np.array(FWD3, dtype=float)
        _seed = _u + 0.25 * _perp / np.linalg.norm(_perp)
        aim(arm, THIGH[side], _seed)
        _ccd_iters = int(os.environ.get("CLIP_CCD_ITERS", "60"))
        for _it in range(_ccd_iters):
            bpy.context.view_layer.update()
            _K = np.array((arm.matrix_world @ arm.pose.bones[SHIN[side]].head)[:])
            aim(arm, SHIN[side], A - _K)
            bpy.context.view_layer.update()
            _H = np.array((arm.matrix_world @ arm.pose.bones[THIGH[side]].head)[:])
            _F = np.array((arm.matrix_world @ arm.pose.bones[FOOT[side]].head)[:])
            _cv, _tv = _V(_F - _H), _V(A - _H)
            if _cv.length > 1e-9 and _tv.length > 1e-9:
                _q = _cv.normalized().rotation_difference(_tv.normalized())
                _Mth = arm.matrix_world @ arm.pose.bones[THIGH[side]].matrix
                _R = _M.Translation(_V(_H)) @ _q.to_matrix().to_4x4() @ _M.Translation(-_V(_H))
                arm.pose.bones[THIGH[side]].matrix = arm.matrix_world.inverted() @ (_R @ _Mth)
                bpy.context.view_layer.update()
                _K2 = np.array((arm.matrix_world @ arm.pose.bones[SHIN[side]].head)[:])
                aim(arm, SHIN[side], A - _K2)
        bpy.context.view_layer.update()
        _Ferr = np.array((arm.matrix_world @ arm.pose.bones[FOOT[side]].head)[:])
        _ccd_fail = float(np.linalg.norm(_Ferr - A)) > 0.003
    else:
        kt = solve_knee(hip, A, l1, l2, pole, reach_ratio=0.995)
        if kt is None:
            return False
        knee = np.array(kt, dtype=np.float64)
        aim(arm, THIGH[side], knee - hip)
        aim(arm, SHIN[side], A - np.array((arm.matrix_world @ arm.pose.bones[SHIN[side]].head)[:]))
    set_orientation(arm, FOOT[side], FOOT_REST_Q[side])
    # 反关节自检：膝相对髋-踝连线在角色前向的垂直偏移必须 > 0。
    # 不能用「膝 - 髋踝中点」：当大腿/小腿不等长（lena 大腿 70mm、小腿 243mm）时，
    # 沿腿轴的位移投影到前向会主导读数，正常前屈膝也会被误报成反关节。
    kn = np.array((arm.matrix_world @ arm.pose.bones[SHIN[side]].head)[:])
    _fwd_mm = knee_forward_offset(hip, kn, A, FWD3) * 1000.0
    if _fwd_mm <= 0.0:
        print(f"IK knee_behind {side}: fwd={_fwd_mm:+.1f}mm "
              f"(pole 与角色前向冲突；CLIP_POLE_MODE/POLE 证据需检查)")
        return False
    if _ccd_fail:
        return False
    return True


def ankle_traj(side, phase, stride, duty, lift, ground_z):
    """ground_z 传的是**踝点**的静息高度（不是鞋底），否则整条腿会往下沉 88mm。"""
    """phase ∈ [0,1)。沿角色前向 FWD：支撑相从 +stride/2 后滑到 −stride/2；摆动相抬弧前摆。"""
    if stride <= 1e-6:
        return None  # 原 `ANK[s] if False` 是死分支（s 未定义），pyflakes F821
    x, z, _planted = ankle_target(phase, stride, duty, lift, ground_z)
    return np.array([ANK[side][0] + x * FWD[0], ANK[side][1] + x * FWD[1], z])


_STRAIN_STRETCH = 2.0
_STRAIN_SHEAR = 0.8
_STRAIN_COMP = 1.0 / _STRAIN_STRETCH


def measure(frame=0, return_edge_samples=False):
    deps = bpy.context.evaluated_depsgraph_get()
    mesh_metrics = {}
    edge_samples = {}
    strain_events = []
    worst_candidates = []
    foot_pts = {"L": [], "R": []}
    for info in MESH_INFOS:
        ev = info["obj"].evaluated_get(deps)
        m = ev.to_mesh()
        P = np.array([(ev.matrix_world @ v.co)[:] for v in m.vertices], dtype=np.float64)
        ev.to_mesh_clear()
        tris = info.get("tris")
        strain_info = None
        if tris is not None and len(tris):
            st = batch_triangle_strain(info["rest"], P, tris)
            vmask = st["valid"]
            s1, s2, sh = st["stretch_max"], st["compression_min"], st["shear"]
            if vmask.any():
                sv1, sv2, ssh = s1[vmask], s2[vmask], sh[vmask]
                sar = st["area_ratio"][vmask]
                over = vmask & ((s1 > _STRAIN_STRETCH) | (sh > _STRAIN_SHEAR) | (s2 < _STRAIN_COMP))
                strain_info = {
                    "triangles": int(len(tris)), "valid_triangles": int(vmask.sum()),
                    "stretch_p99": round(float(np.quantile(sv1, 0.99)), 4),
                    "stretch_max": round(float(sv1.max()), 4),
                    "compression_min": round(float(sv2.min()), 4),
                    "shear_max": round(float(ssh.max()), 4),
                    "shear_p99": round(float(np.quantile(ssh, 0.99)), 4),
                    "area_ratio_min": round(float(sar.min()), 4),
                    "area_ratio_max": round(float(sar.max()), 4),
                    "over_threshold": int(over.sum()),
                }
                if os.environ.get("CLIP_DEBUG_STRAIN") and len(tris):
                    _wk = int(np.argmax(s1))
                    _tri = [int(x) for x in tris[_wk]]
                    _r = info["rest"][_tri]; _pp = P[_tri]
                    _re = [float(np.linalg.norm(_r[(j + 1) % 3] - _r[j])) for j in range(3)]
                    _de = [float(np.linalg.norm(_pp[(j + 1) % 3] - _pp[j])) for j in range(3)]
                    print("STRAINDBG f=%d mesh=%s k=%d tri=%s s1=%.2f s2=%.3f ar=%.2f rest_edges_mm=%s def_edges_mm=%s rest_area_mm2=%.3f" % (
                        frame, info["name"], _wk, _tri, float(s1[_wk]), float(s2[_wk]), float(st["area_ratio"][_wk]),
                        [round(x * 1000, 2) for x in _re], [round(x * 1000, 2) for x in _de],
                        0.5 * float(np.linalg.norm(np.cross(_r[1] - _r[0], _r[2] - _r[0]))) * 1e6))
                for k in np.nonzero(over)[0]:
                    strain_events.append({
                        "frame": int(frame), "mesh": info["name"], "part": info["part"],
                        "triangle_id": int(k),
                        "stretch_max": round(float(s1[k]), 4),
                        "compression_min": round(float(s2[k]), 4),
                        "shear": round(float(sh[k]), 4),
                        "area_ratio": round(float(st["area_ratio"][k]), 4)})
            else:
                strain_info = {"triangles": int(len(tris)), "valid_triangles": 0,
                               "stretch_p99": 1.0, "stretch_max": 1.0,
                               "compression_min": 1.0, "shear_max": 0.0, "shear_p99": 0.0,
                               "area_ratio_min": 1.0, "area_ratio_max": 1.0,
                               "over_threshold": 0}
        E, L0k = info["E"], info["L0k"]
        dom = info["dom"]
        if len(E):
            l1 = np.linalg.norm(P[E[:, 0]] - P[E[:, 1]], axis=1)
            raw = measure_edge_metrics(L0k, l1)
            ratio = raw["ratio"]
            mp99, msmax = raw["p99_ratio"], raw["max_ratio"]
            if os.environ.get("CLIP_DUMP_WORST"):
                ei = int(np.argmax(ratio))
                me, gi = info["me"], info["gi"]
                for vv in (int(E[ei, 0]), int(E[ei, 1])):
                    w = sorted(((gi.get(g.group, "?"), round(g.weight, 3)) for g in me.vertices[vv].groups),
                               key=lambda x: -x[1])
                    print("DUMP mesh=%s r=%.2f v%d L0=%.2fmm w=%s" % (
                        info["name"], ratio[ei], vv, L0k[ei] * 1000, w[:4]))
            for ei in np.argsort(-ratio)[:5]:
                a, b = int(E[ei, 0]), int(E[ei, 1])
                worst_candidates.append(dict(
                    ratio=round(float(ratio[ei]), 2), mesh=info["name"],
                    z=round(float(0.5 * (P[a][2] + P[b][2])), 3),
                    v=[dom[a] if a < len(dom) else "?", dom[b] if b < len(dom) else "?"]))
            edge_samples[info["name"]] = {"stretch": ratio}
        else:
            mp99, msmax = 1.0, 1.0
            edge_samples[info["name"]] = {"stretch": None}
        _mm = dict(p99=round(mp99, 4), smax=round(msmax, 4),
                   vertices=info["vertices"], part=info["part"])
        if strain_info is not None:
            _mm["strain"] = strain_info
        mesh_metrics[info["name"]] = _mm
        for s in "LR":
            ids = info["foot_idx"][s]
            if ids:
                foot_pts[s].append(P[ids])
    if not mesh_metrics:
        raise RuntimeError("anim_clip_suite.measure: MeshScope 为空")
    # 正式判据走语义部件并集 p99 + global max（按材质拆件不变）；逐网格 p99 仅作定位/兼容。
    deform = rollup_deformation(edge_samples,
                                part_of={info["name"]: info["part"] for info in MESH_INFOS},
                                stretch_threshold=2.0)
    p99_part = deform["worst_part_p99"]
    p99_global = deform["global_p99"]
    p99_worst_mesh = max(v["p99"] for v in mesh_metrics.values())
    exceedance_ratio = deform["exceedance_ratio"]
    p99 = p99_part
    smax = max(v["smax"] for v in mesh_metrics.values())
    worst_candidates.sort(key=lambda x: -x["ratio"])
    worst = worst_candidates[:5]
    fz = {s: (float(np.vstack(foot_pts[s])[:, 2].min()) if foot_pts[s] else 0.0) for s in "LR"}
    ank = {s: np.array((arm.matrix_world @ arm.pose.bones[FOOT[s]].head)[:]) for s in "LR"}
    knee = {}
    for s in "LR":
        a = np.array((arm.matrix_world @ arm.pose.bones[THIGH[s]].head)[:])
        b = np.array((arm.matrix_world @ arm.pose.bones[SHIN[s]].head)[:])
        c = np.array((arm.matrix_world @ arm.pose.bones[SHIN[s]].tail)[:])
        u, v = (b - a), (c - b)
        knee[s] = math.degrees(math.acos(max(-1, min(1, u.dot(v) / (np.linalg.norm(u) * np.linalg.norm(v) + 1e-12)))))
    kf = {}
    for s_ in "LR":
        hh = np.array((arm.matrix_world @ arm.pose.bones[THIGH[s_]].head)[:])
        kk = np.array((arm.matrix_world @ arm.pose.bones[SHIN[s_]].head)[:])
        aa = np.array((arm.matrix_world @ arm.pose.bones[FOOT[s_]].head)[:])
        kf[s_] = float(knee_forward_offset(hh, kk, aa, FWD3))
    hips = np.array((arm.matrix_world @ arm.pose.bones["DEF-hips"].head)[:])
    head = (np.array((arm.matrix_world @ arm.pose.bones[HEAD_NAME].head)[:])
            if HEAD_NAME else hips.copy())
    strain_summary = {}
    if strain_events or any("strain" in mm for mm in mesh_metrics.values()):
        meshes_with_strain = [n for n, mm in mesh_metrics.items() if mm.get("strain")]
        strain_summary = {
            "thresholds": {"stretch": _STRAIN_STRETCH, "shear": _STRAIN_SHEAR,
                           "compression": round(_STRAIN_COMP, 4)},
            "meshes": meshes_with_strain,
            "over_threshold_total": sum(int((mm.get("strain") or {}).get("over_threshold", 0))
                                        for mm in mesh_metrics.values()),
            "stretch_max": round(max((mm["strain"]["stretch_max"] for mm in mesh_metrics.values()
                                      if mm.get("strain")), default=1.0), 4),
            "compression_min": round(min((mm["strain"]["compression_min"] for mm in mesh_metrics.values()
                                          if mm.get("strain")), default=1.0), 4),
            "shear_max": round(max((mm["strain"]["shear_max"] for mm in mesh_metrics.values()
                                    if mm.get("strain")), default=0.0), 4),
        }
    out = dict(head=head, p99=p99, p99_part=p99_part, p99_global=p99_global,
               p99_worst_mesh=p99_worst_mesh, exceedance_ratio=exceedance_ratio,
               deform=deform, smax=smax, meshes=mesh_metrics,
               strain=strain_summary, _strain_events=strain_events,
               fz=fz, ank=ank, knee=knee, hips=hips, knee_fwd=kf, worst=worst)
    if return_edge_samples:
        out["_edge_samples"] = {
            info["name"]: {"ratio": edge_samples[info["name"]]["stretch"],
                           "edges": info["E"], "dom": info["dom"], "rest": info["rest"]}
            for info in MESH_INFOS if (edge_samples.get(info["name"]) or {}).get("stretch") is not None}
    return out



def _strain_cluster_report(events):
    """把逐帧 strain 事件按网格聚类并补骨骼归因/权重梯度/修复区域（只作证据，不改闸门）。"""
    total_events = len(events or ())
    if not events:
        return {"total_events": 0, "total_clusters": 0, "clusters": []}
    by_mesh = {}
    for e in events:
        by_mesh.setdefault(e["mesh"], []).append(e)
    info_by_name = {info["name"]: info for info in MESH_INFOS}
    clusters = []
    for name, evs in sorted(by_mesh.items()):
        info = info_by_name.get(name)
        if info is None:
            continue
        cs = cluster_strain_events(evs, info["rest"], info["tris"], rings=1)
        tris = info["tris"]
        dom = info["dom"]
        me = info["me"]
        # 顶点稀疏权重（仅缺陷三角形涉及的顶点需要）
        vw = {}
        for c in cs:
            bones = {}
            for v in c["vertex_ids"]:
                if 0 <= v < len(dom) and dom[v]:
                    bones[dom[v]] = bones.get(dom[v], 0) + 1
                if v not in vw:
                    acc = {}
                    for g in me.vertices[v].groups:
                        gn = info["gi"].get(g.group)
                        if gn and g.weight > 1e-6:
                            acc[gn] = float(g.weight)
                    vw[v] = acc
            wgrad = 0.0
            for ti in c["triangle_ids"]:
                if not (0 <= ti < len(tris)):
                    continue
                a, b, d = (int(tris[ti][0]), int(tris[ti][1]), int(tris[ti][2]))
                for u, v in ((a, b), (b, d), (d, a)):
                    if u not in vw or v not in vw:
                        continue
                    keys = set(vw[u]) | set(vw[v])
                    dist = math.sqrt(sum((vw[u].get(k, 0.0) - vw[v].get(k, 0.0)) ** 2 for k in keys))
                    rest_len = float(np.linalg.norm(info["rest"][u] - info["rest"][v]))
                    wgrad = max(wgrad, dist / max(rest_len, 1e-4))
            c.update({
                "kind": "strain_cluster", "mesh_id": name, "part": info["part"],
                "dominant_bones": [k for k, _ in sorted(bones.items(), key=lambda kv: (-kv[1], kv[0]))[:4]],
                "weight_gradient": round(wgrad, 2),
                "weight_gradient_unit": "1/m",
                "affected_area_cm2": round(float(c.get("affected_area", 0.0)) * 1e4, 2),
            })
            clusters.append(c)
    clusters.sort(key=lambda c: (-c["max_stretch"], -c["affected_area"], c["mesh_id"], c["triangle_ids"][0]))
    return {"total_events": total_events, "total_clusters": len(clusters),
            "returned_clusters": min(len(clusters), 40),
            "clusters": clusters[:40]}


def _rollup_mesh_frames(frames):
    """逐 clip 聚合：保留每网格/每部件的最坏证据，不丢小件。"""
    meshes = {}
    for fr in frames:
        for name, mm in (fr.get("meshes") or {}).items():
            slot = meshes.setdefault(name, {"part": mm.get("part", "body"),
                                            "vertices": mm.get("vertices", 0),
                                            "p99": 1.0, "smax": 1.0})
            slot["p99"] = max(slot["p99"], mm.get("p99", 1.0))
            slot["smax"] = max(slot["smax"], mm.get("smax", 1.0))
            st = mm.get("strain")
            if st:
                cur = slot.get("strain")
                if not cur:
                    cur = dict(st)
                    slot["strain"] = cur
                else:
                    cur["stretch_p99"] = round(max(cur.get("stretch_p99", 1.0), st.get("stretch_p99", 1.0)), 4)
                    cur["stretch_max"] = round(max(cur.get("stretch_max", 1.0), st.get("stretch_max", 1.0)), 4)
                    cur["compression_min"] = round(min(cur.get("compression_min", 1.0), st.get("compression_min", 1.0)), 4)
                    cur["shear_max"] = round(max(cur.get("shear_max", 0.0), st.get("shear_max", 0.0)), 4)
                    cur["shear_p99"] = round(max(cur.get("shear_p99", 0.0), st.get("shear_p99", 0.0)), 4)
                    cur["area_ratio_min"] = round(min(cur.get("area_ratio_min", 1.0), st.get("area_ratio_min", 1.0)), 4)
                    cur["area_ratio_max"] = round(max(cur.get("area_ratio_max", 1.0), st.get("area_ratio_max", 1.0)), 4)
                    cur["over_threshold"] = int(max(cur.get("over_threshold", 0), st.get("over_threshold", 0)))
    for v in meshes.values():
        v["p99"] = round(v["p99"], 4); v["smax"] = round(v["smax"], 4)
    parts = {}
    for name, mm in meshes.items():
        part = mm["part"]
        slot = parts.setdefault(part, {"meshes": [], "p99": 1.0, "smax": 1.0})
        slot["meshes"].append(name)
        slot["p99"] = max(slot["p99"], mm["p99"])
        slot["smax"] = max(slot["smax"], mm["smax"])
    for v in parts.values():
        v["meshes"].sort()
    return {"meshes": dict(sorted(meshes.items())),
            "parts": {k: dict(v) for k, v in sorted(parts.items())}}

def _setup_render(render_dir):
    """按需初始化工作台渲染相机（import 时不创建对象）。"""
    if not render_dir:
        return None
    os.makedirs(render_dir, exist_ok=True)
    sc = bpy.context.scene
    sc.render.engine = "BLENDER_WORKBENCH"
    sc.display.shading.light = "STUDIO"
    sc.display.shading.color_type = "SINGLE"
    sc.display.shading.single_color = (0.78, 0.78, 0.78)
    sc.render.resolution_x, sc.render.resolution_y = 300, 620
    cd = bpy.data.cameras.new("clip")
    cd.type = "ORTHO"
    cd.ortho_scale = 1.25
    cam = bpy.data.objects.new("clip", cd)
    sc.collection.objects.link(cam)
    sc.camera = cam
    tgt = Vector((0.0, 0.0, 0.5))
    loc = Vector((2.6, 2.6, 0.75))       # 侧前方看步幅
    cam.location = loc
    cam.rotation_euler = (tgt - loc).to_track_quat("-Z", "Y").to_euler()
    sc.render.fps = FPS
    return sc

def apply_pose(t, cfg, stride, duty, lift):
    """一帧完整姿态：髋位移 → 双腿 IK → 手臂（放下+摆）→ 躯干呼吸。
    测和渲染必须走同一个函数——分开写的那版渲染里没有手臂和躯干，条图看着像僵尸。"""
    clear()
    if stride > 1e-6:
        _sway = cfg["sway"] * math.sin(2 * math.pi * t)
        move_hips(float(LAT[0] * _sway), float(LAT[1] * _sway),
                  -(cfg["crouch"] + cfg["bob"] * (0.5 - 0.5 * math.cos(4 * math.pi * t))))
    fails = 0
    for side, ph in (("L", t), ("R", (t + 0.5) % 1.0)):
        if stride <= 1e-6:
            continue
        ank_t = ankle_traj(side, ph, stride, duty, lift, ANK[side][2])
        if not two_bone_ik(side, Vector(ank_t)):
            fails += 1
    sw = 20.0 if stride > 1e-6 else 2.0
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        pb = arm.pose.bones[f"DEF-upper_arm.{side}"]
        lower = Matrix.Rotation(math.radians(-78.0 * sgn), 3, Vector(FWD3))
        swing = Matrix.Rotation(math.radians(-sw * math.sin(2 * math.pi * (t + (0.0 if side == "L" else 0.5)))), 3, Vector(LAT3))
        R = (swing @ lower).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()
        pf = arm.pose.bones[f"DEF-forearm.{side}"]
        Rf = Matrix.Rotation(math.radians(-18.0 * sgn), 3, "Z").to_4x4()
        Mrf = pf.bone.matrix_local.to_3x3().to_4x4()
        pf.rotation_mode = "QUATERNION"
        pf.rotation_quaternion = (Mrf.inverted() @ Rf @ Mrf).to_quaternion()
    amp = 2.0 if stride > 1e-6 else 2.4
    for bone in ("DEF-spine", "DEF-chest"):
        pb = arm.pose.bones[bone]
        R = Matrix.Rotation(math.radians(amp * math.sin(4 * math.pi * t)), 3, Vector(LAT3)).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()
    bpy.context.view_layer.update()
    _maybe_skirt_follow()
    bpy.context.view_layer.update()
    return fails


def set_hips_yaw(deg):
    pb = arm.pose.bones["DEF-hips"]
    R = Matrix.Rotation(math.radians(deg), 3, "Z").to_4x4()
    Mr = pb.bone.matrix_local.to_3x3().to_4x4()
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()


def set_foot_pose(side, yaw_deg, pitch_deg=0.0):
    """yaw 绕世界 Z、pitch 绕世界 Y（正值=抬脚跟，绕前掌把踝抬起来）。"""
    R = (Matrix.Rotation(math.radians(yaw_deg), 4, "Z")
         @ Matrix.Rotation(math.radians(pitch_deg), 4, Vector(LAT3)))
    set_orientation(arm, FOOT[side], R.to_quaternion() @ FOOT_REST_Q[side])


def set_toe_flat(side, yaw_deg):
    """抬跟时让 toe 骨保持水平（脚背 pitch 掉、脚掌平贴地面）。"""
    if not HAS_TOE:
        return
    R = Matrix.Rotation(math.radians(yaw_deg), 4, "Z")
    set_orientation(arm, TOE[side], R.to_quaternion() @ TOE_REST_Q[side])


def set_foot_yaw(side, deg):
    set_orientation(arm, FOOT[side], Matrix.Rotation(math.radians(deg), 4, "Z").to_quaternion() @ FOOT_REST_Q[side])


def rest_ankle_rot(side, deg):
    a = np.array(ANK[side], dtype=np.float64)
    c, s_ = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([c * a[0] - s_ * a[1], s_ * a[0] + c * a[1], a[2]])


def ease(t):
    return t * t * (3 - 2 * t)


def swing_target(side, f, ang_from, ang_to, lift):
    a = rest_ankle_rot(side, ang_from)
    b = rest_ankle_rot(side, ang_to)
    p = a + (b - a) * f
    p[2] = a[2] + lift * math.sin(math.pi * f)
    return p


def _rot_about(piv, deg, p):
    """把点 p 绕竖轴过 piv 的线旋转 deg。"""
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    d = p - piv
    return np.array([piv[0] + c * d[0] - s * d[1], piv[1] + s * d[0] + c * d[1], p[2]])


def _foot_geom(side):
    """返回 (踝点 A, 前掌接地点 B)；B 在鞋底高度上，作为 pivot 轴心。"""
    pb = arm.pose.bones[f"DEF-foot.{side}"]
    A = np.array((arm.matrix_world @ pb.head)[:])
    t_ = arm.matrix_world @ pb.tail
    return A, np.array([t_[0], t_[1], FOOT_Z])


def _heel_marker(A, B):
    """鞋跟接地点：前掌点沿脚掌后端方向退 45mm，落在鞋底高度上。"""
    d = A - B
    d[2] = 0.0
    n = np.linalg.norm(d)
    d = d / n if n > 1e-9 else np.array([-1.0, 0.0, 0.0])
    return B + d * 0.045


def apply_pose_turn(t, cfg):
    """两步 90° 转身：绕"前脚掌"公转，支撑脚再抬跟（relevé）把鞋跟抬离地面。

    只绕前掌转而不抬跟，鞋跟会沿 45mm 半径在地面扫弧（滑移）；真人 pivot 是抬跟、
    前掌磨地。抬跟要求脚背绕前掌 pitch——没有 toe 骨时刚体脚会把脚尖压进地面，
    所以这一步依赖 `DEF-toe.*`（HAS_TOE）把脚掌前段保持水平。
    """
    clear()
    bpy.context.view_layer.update()
    aL, bL = _foot_geom("L")
    aR, bR = _foot_geom("R")
    vL, vR = aL - bL, aR - bR
    hips0 = np.array((arm.matrix_world @ arm.pose.bones["DEF-hips"].head)[:])
    yaw = cfg["yaw"] * ease(t)
    lift = cfg["lift"]
    heel = cfg.get("heel", 18.0) if HAS_TOE else 0.0
    fails = 0

    def place(side, ball, phi, h):
        nonlocal fails
        Ry = Matrix.Rotation(math.radians(phi), 3, Vector(LAT3))
        Rz = Matrix.Rotation(math.radians(yaw), 3, "Z")
        v0 = vL if side == "L" else vR
        v = Rz @ Ry @ Vector((float(v0[0]), float(v0[1]), float(v0[2])))
        tgt = Vector((float(ball[0]), float(ball[1]), float(ball[2]) + h)) + v
        if not two_bone_ik(side, tgt):
            fails += 1
        set_foot_pose(side, yaw, phi)
        set_toe_flat(side, yaw)

    if t < 0.5:
        u = t / 0.5
        hips_t = _rot_about(bR, yaw, hips0)
        plan = [("R", bR, heel * math.sin(math.pi * u), 0.0),
                ("L", _rot_about(bR, yaw, bL), 0.0, lift * math.sin(math.pi * u))]
    else:
        u = (t - 0.5) / 0.5
        piv = _rot_about(bR, 90.0, bL)
        hipsA = _rot_about(bR, 90.0, hips0)
        hips_t = _rot_about(piv, yaw - 90.0, hipsA)
        plan = [("L", piv, heel * math.sin(math.pi * u), 0.0),
                ("R", _rot_about(piv, yaw - 90.0, bR), 0.0, lift * math.sin(math.pi * u))]

    set_hips_yaw(yaw)      # 髋先动再解 IK：顺序反了会按未蹲的髋长判可达，误报失败
    move_hips(float(hips_t[0] - hips0[0]), float(hips_t[1] - hips0[1]), -cfg["crouch"])
    for side, ball, phi, h in plan:
        place(side, ball, phi, h)

    for side, sgn in (("L", 1.0), ("R", -1.0)):
        pb = arm.pose.bones[f"DEF-upper_arm.{side}"]
        R = (Matrix.Rotation(math.radians(-8.0 * math.sin(2 * math.pi * t)), 3, Vector(LAT3))
             @ Matrix.Rotation(math.radians(-72.0 * sgn), 3, Vector(FWD3))).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()
    bpy.context.view_layer.update()
    _maybe_skirt_follow()
    bpy.context.view_layer.update()
    return fails


def tuck(side, thigh_deg, shin_deg):
    for nm, deg in ((THIGH[side], thigh_deg), (SHIN[side], shin_deg)):
        pb = arm.pose.bones[nm]
        R = Matrix.Rotation(math.radians(deg), 3, Vector(LAT3)).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()


def apply_pose_jump(t, cfg):
    """u<t_toe 蹲；t_toe~t_air0 蹬伸；t_air0~t_air1 腾空（不走 IK）；t_air1~ 落地缓冲。"""
    clear()
    t_toe, t_air0, t_air1, t_end = 0.22, 0.34, 0.63, 0.75
    dz = 0.0
    airborne = False
    if t < t_toe:
        dz = min(-0.006, -cfg["crouch_down"] * ease(t / t_toe))
    elif t < t_air0:
        f = (t - t_toe) / (t_air0 - t_toe)
        # 蹬伸只回到 rest 高度：超过 rest 就等于"腿比腿长还长"，IK 必然失败
        dz = min(-0.006, -cfg["crouch_down"] * (1 - ease(f)))   # 别到 0：rest 腿零余量，伸直即 IK 失败
    elif t < t_air1:
        f = (t - t_air0) / (t_air1 - t_air0)
        dz = cfg["air_h"] * math.sin(math.pi * f) * 0.92
        airborne = True
    elif t < t_end:
        f = (t - t_air1) / (t_end - t_air1)
        dz = -cfg["land_crouch"] * math.sin(math.pi * 0.5 * f)
    else:
        f = (t - t_end) / (1 - t_end)
        dz = min(-0.006, -cfg["land_crouch"] * (1 - ease(f)))
    move_hips(0.0, 0.0, dz)
    fails = 0
    for side in "LR":
        tgt = rest_ankle_rot(side, 0.0)
        if airborne:
            f = (t - t_air0) / (t_air1 - t_air0)
            tuck(side, -18.0 - 26.0 * math.sin(math.pi * f), 30.0 + 40.0 * math.sin(math.pi * f))
            set_foot_yaw(side, 0.0)
        else:
            if not two_bone_ik(side, Vector(tgt)):
                fails += 1
                if os.environ.get("CLIP_DEBUG"):
                    print("JFAIL t=%.3f side=%s dz=%.4f" % (t, side, dz))
            set_foot_yaw(side, 0.0)
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        pb = arm.pose.bones[f"DEF-upper_arm.{side}"]
        sw = 55.0 if airborne else 10.0
        R = (Matrix.Rotation(math.radians(sw * (0.5 - t)), 3, Vector(LAT3))
             @ Matrix.Rotation(math.radians(-70.0 * sgn), 3, Vector(FWD3))).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()
    bpy.context.view_layer.update()
    _maybe_skirt_follow()
    bpy.context.view_layer.update()
    return fails


def _skirt_depth(pb):
    d = 0
    p = pb.parent
    while p:
        d += 1
        p = p.parent
    return d



def skirt_baseline():
    """在当前（应为 rest）姿态下重建接缝基线边长。必须在 clear()+update 之后调用。"""
    for info in SKIRT_INFOS:
        sk = info["skirt"]
        sk["rest_len"] = {}
        if not sk["seam"]:
            continue
        ev0 = info["obj"].evaluated_get(bpy.context.evaluated_depsgraph_get())
        m0 = ev0.to_mesh()
        if len(m0.vertices) != len(info["me"].vertices):
            print("WARN skirt seam baseline [%s]: evaluated vert count %d != mesh %d"
                  % (info["name"], len(m0.vertices), len(info["me"].vertices)))
        sk["rest_len"] = {e: (m0.vertices[e[0]].co - m0.vertices[e[1]].co).length for e in sk["seam"]}
        ev0.to_mesh_clear()


def skirt_metrics():
    """当前姿态的多网格裙摆平均半径、最低点、接缝最大边增量(mm)。无裙骨时返回 None。"""
    dg = bpy.context.evaluated_depsgraph_get()
    rs, zms = [], []
    mx = 0.0
    for info in SKIRT_INFOS:
        sk = info["skirt"]
        ev = info["obj"].evaluated_get(dg)
        m = ev.to_mesh()
        for i in sk["hem"]:
            rs.append(math.hypot(m.vertices[i].co.x, m.vertices[i].co.y))
            zms.append(m.vertices[i].co.z)
        worst = None
        for e in sk["seam"]:
            l0 = sk["rest_len"].get(e)
            if not l0:
                continue
            cur = (m.vertices[e[0]].co - m.vertices[e[1]].co).length
            d = abs(cur - l0) * 1000.0
            if d > mx:
                mx = d
                worst = (e[0], e[1], round(l0 * 1000, 3), round(cur * 1000, 3))
        if os.environ.get("CLIP_DEBUG"):
            print("SEAMDBG mesh=%s n=%d max=%.2f worst=%s" % (
                info["name"], len(sk["seam"]), mx, worst))
        ev.to_mesh_clear()
    r = sum(rs) / len(rs) if rs else None
    zm = min(zms) if zms else None
    return r, zm, mx

def apply_pose_skirt_swing(t, cfg):
    """裙摆蜷缩：逐层角、梢晚 lag 帧；6 帧蜷 → 2 帧停 → 2 帧回正 → 1 帧外弹 → 归位。"""
    clear()
    if not SKIRT_PLAN:
        return 0
    f = t * cfg["frames"]
    lag = cfg.get("lag", 1.2)
    amp = cfg.get("amp", {})
    for name, (axis, d) in SKIRT_PLAN.items():
        ff = f - max(0, d - 2) * lag
        if ff <= 0:
            k = 0.0
        elif ff <= 6:
            k = 1.0 - (1.0 - ff / 6.0) ** 2
        elif ff <= 8:
            k = 1.0
        elif ff <= 10:
            k = max(0.0, 1.0 - (ff - 8) / 2.0)
        elif ff <= 11:
            k = -0.15
        elif ff <= 12:
            k = 0.05
        else:
            k = 0.0
        pb = arm.pose.bones[name]
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion(axis, math.radians(amp.get(d, 0.0) * k))
    bpy.context.view_layer.update()
    return 0


def apply_pose_stance(t, cfg):
    """0.10–0.45 开腿并下沉，0.45–0.70 保持，0.70–0.95 收回。"""
    clear()
    if t < 0.10:
        k = 0.0
    elif t < 0.45:
        k = ease((t - 0.10) / 0.35)
    elif t < 0.70:
        k = 1.0
    elif t < 0.95:
        k = 1.0 - ease((t - 0.70) / 0.25)
    else:
        k = 0.0
    move_hips(0.0, 0.0, min(-0.006, -cfg["crouch"] * k))
    fails = 0
    for side, sgn in (("L", 1.0), ("R", -1.0)):
        tgt = rest_ankle_rot(side, 0.0).copy()
        tgt[0] += LAT[0] * sgn * cfg["spread"] * k
        tgt[1] += LAT[1] * sgn * cfg["spread"] * k
        if not two_bone_ik(side, Vector(tgt)):
            fails += 1
        set_foot_yaw(side, 0.0)
    for side, sgn in (("L", 1.0), ("R", -1.0)):        # 手臂放下（不然是 T-pose 僵尸手）
        pb = arm.pose.bones[f"DEF-upper_arm.{side}"]
        R = (Matrix.Rotation(math.radians(-6.0 * k), 3, Vector(LAT3))
             @ Matrix.Rotation(math.radians(-72.0 * sgn), 3, Vector(FWD3))).to_4x4()
        Mr = pb.bone.matrix_local.to_3x3().to_4x4()
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = (Mr.inverted() @ R @ Mr).to_quaternion()
    bpy.context.view_layer.update()
    _maybe_skirt_follow()
    bpy.context.view_layer.update()
    return fails


def hips_yaw_now():
    m = arm.pose.bones["DEF-hips"].matrix
    return math.degrees(math.atan2(m[1][0], m[0][0]))


def main(argv=None):
    """执行所选 clips 并落盘；仅作为 CLI 入口运行，import 时只定义函数/常量。"""
    out_path, render_dir, clips_wanted, crit_path = _parse_args(argv)
    if not out_path:
        raise SystemExit("anim_clip_suite: 缺少输出 JSON 路径参数")
    scope = init_scene()
    sc = _setup_render(render_dir)
    out = {"rig": os.path.basename(bpy.data.filepath), "scope": scope.summary(), "clips": {}}
    # 能力曲线：CLIP_SWEEP="0.16,0.20,0.26,0.32" 会把 walk 的几何按不同步幅各跑一遍（不渲染），
    # 量出"步幅 → 必须蹲多深 → 支撑膝多大"，用来画能力边界而不是拍脑袋。
    for _v in [x for x in os.environ.get("CLIP_SWEEP", "").split(",") if x.strip()]:
        _nm = f"walk_s{float(_v):.2f}"
        CLIPS[_nm] = dict(CLIPS["walk"])
        CLIPS[_nm]["stride"] = float(_v)
        clips_wanted.append(_nm)
    for name in clips_wanted:
        cfg = CLIPS[name]
        if name in ("turn", "jump", "stance", "skirt_swing"):
            n = cfg["frames"]
            if name == "skirt_swing":
                clear()
                bpy.context.view_layer.update()
                skirt_baseline()          # 基线必须在清零后的静止姿态上取，否则每帧都背一个常数偏差
            frames = []
            strain_events = []
            fails = 0
            for f in range(n):
                t = f / n
                fn = {"turn": apply_pose_turn, "jump": apply_pose_jump, "stance": apply_pose_stance,
                      "skirt_swing": apply_pose_skirt_swing}[name]
                fails += fn(t, cfg)
                fr_ = measure(f)
                strain_events.extend(fr_.pop("_strain_events", []))
                if name == "skirt_swing":                 # 裙的目标是「摆得动且接缝不裂」，量的是半径与接缝
                    _r, _z, _s = skirt_metrics()
                    fr_["hem_r"] = _r
                    fr_["hem_z"] = _z
                    fr_["seam"] = _s
                fr_["contact"] = {s_: (float((arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s_}"].tail)[0]),
                                       float((arm.matrix_world @ arm.pose.bones[f"DEF-foot.{s_}"].tail)[1])) for s_ in "LR"}
                frames.append(fr_)
            fz = {s_: np.array([fr["fz"][s_] for fr in frames]) for s_ in "LR"}
            hips_z = np.array([fr["hips"][2] for fr in frames])
            p99 = np.array([fr["p99"] for fr in frames])
            p99_global = np.array([fr.get("p99_global", fr["p99"]) for fr in frames])
            p99_worst = np.array([fr.get("p99_worst_mesh", fr["p99"]) for fr in frames])
            exc = np.array([fr.get("exceedance_ratio", 0.0) for fr in frames])
            smax = max(fr["smax"] for fr in frames)
            info = dict(frames=n, ik_fail=fails, smax=round(float(smax), 2),
                        p99=round(float(p99.max()), 3),
                        p99_part=round(float(p99.max()), 3),
                        p99_global=round(float(p99_global.max()), 3),
                        p99_worst_mesh=round(float(p99_worst.max()), 3),
                        exceedance_ratio=round(float(exc.max()), 5),
                        hips_z_mm=[round(float(min(hips_z)) * 1000, 1), round(float(max(hips_z)) * 1000, 1)],
                        foot_z_mm={s_: round(float(fz[s_].min()) * 1000, 1) for s_ in "LR"})
            if name == "skirt_swing":
                info["skirt_semantics"] = dict(SKIRT_SEMANTICS)
                _sk_status = SKIRT_SEMANTICS["status"]
                if _sk_status != "OK":
                    info["hem_r_mm"] = []
                    info["hem_closed_pct"] = None
                    info["hem_overshoot_pct"] = None
                    info["seam_max_mm"] = None
                    info["seam_mm"] = []
                    info["seam_gate_mm"] = round(GATE_HEIGHT_RATIO * float(H) * 1000.0, 1)
                    info["verdict"] = _sk_status
                else:
                    hem = np.array([fr["hem_r"] for fr in frames if fr.get("hem_r")], dtype=float)
                    seam = np.array([fr["seam"] for fr in frames], dtype=float)
                    r0 = float(hem[0]) if len(hem) else 0.0
                    gate = GATE_HEIGHT_RATIO * float(H) * 1000.0
                    info["hem_r_mm"] = [round(float(x) * 1000, 1) for x in hem]
                    info["hem_closed_pct"] = round((float(hem.min()) / r0 - 1) * 100, 1) if r0 else None
                    info["hem_overshoot_pct"] = round((float(hem.max()) / r0 - 1) * 100, 1) if r0 else None
                    info["seam_max_mm"] = round(float(seam.max()), 2)
                    info["seam_mm"] = [round(float(x), 2) for x in seam]
                    info["seam_gate_mm"] = round(gate, 1)
                    # 判词两头都要满足：摆得动（半径至少收 3%）且接缝留余量（≤ gate）——
                    # 一味加大幅度会把裙子卷成一团，仍然是「能过」，所以必须同时要求摆幅下限。
                    info["verdict"] = "OK" if (r0 and (info["hem_closed_pct"] or 0) <= -3.0
                                               and info["seam_max_mm"] <= gate) else "GATE"
                # 量具统一记录（2026-12-11 夜修）：接口从 `m.vertices[_vi[idx]]` 改成 `m.vertices[idx]`，
                # 逐帧恒定 54.09 → 4.39mm，与独立探针（skirt_curl_num）逐帧一致（0/1.11/2.32/3.25/
                # 3.88/4.24/4.37/4.39/4.39/2.81/0.97/0.41/0.16）。两份读数现在只有一个来源。
                info["seam_caliber"] = "eval-mesh 顶点索引直取（与独立探针逐帧一致）"
            elif name == "stance":
                # 水平侧向量 LAT 是 2D；踝点取世界坐标水平投影，rest 也先转到世界再比较。
                # 统一走 anim_ik_math.lateral_spread_mm，避免 3D 点与 2D LAT 维度错配。
                ank = {s_: np.array([fr["ank"][s_][:2] for fr in frames]) for s_ in "LR"}
                rest_ank_w = {s_: np.array((arm.matrix_world @ Vector(ANK[s_]))[:2]) for s_ in "LR"}
                spread = {s_: lateral_spread_mm(ank[s_], rest_ank_w[s_], LAT) for s_ in "LR"}
                info["spread_end_mm"] = {s_: spread[s_][0] for s_ in "LR"}
                info["max_spread_mm"] = {s_: spread[s_][1] for s_ in "LR"}
                info["knee_deg_max"] = {s_: round(float(max(fr["knee"][s_] for fr in frames)), 1) for s_ in "LR"}
                info["verdict"] = "OK" if (fails == 0 and info["p99"] <= 1.25 and info["smax"] <= 2.0) else "GATE"
            elif name == "turn":
                info["yaw_end"] = round(hips_yaw_now(), 1)
                con = {s_: np.array([fr["contact"][s_] for fr in frames]) for s_ in "LR"}
                ank = {s_: np.array([fr["ank"][s_][:2] for fr in frames]) for s_ in "LR"}
                info["contact_travel_mm"] = {s_: round(float(np.linalg.norm(np.diff(con[s_], axis=0), axis=1).sum()) * 1000, 1) for s_ in "LR"}
                info["ankle_travel_mm"] = {s_: round(float(np.linalg.norm(np.diff(ank[s_], axis=0), axis=1).sum()) * 1000, 1) for s_ in "LR"}
                creep = {}
                for s_ in "LR":
                    gz = np.array([fr["fz"][s_] for fr in frames])
                    step = np.linalg.norm(np.diff(con[s_], axis=0), axis=1)
                    grounded = (gz[:-1] <= FOOT_Z + 0.003) & (gz[1:] <= FOOT_Z + 0.003)
                    creep[s_] = round(float(step[grounded].max() * 1000) if grounded.any() else 0.0, 2)
                info["planted_creep_mm"] = creep
                info["verdict"] = "OK" if (fails == 0 and info["p99"] <= 1.25 and info["smax"] <= 2.0
                                           and min(info["foot_z_mm"].values()) >= -2.0) else "GATE"
            else:
                air = fz["L"] > FOOT_Z + 0.005            # 米制，5mm 离地
                info["air_frames"] = int(np.sum(air))
                info["air_frames_LR"] = {s_: int(np.sum(fz[s_] > FOOT_Z + 0.005)) for s_ in "LR"}
                info["max_foot_z_mm"] = {s_: round(float(fz[s_].max()) * 1000, 1) for s_ in "LR"}
                info["land_min_foot_z_mm"] = {s_: round(float(fz[s_].min()) * 1000, 1) for s_ in "LR"}
                info["verdict"] = "OK" if (info["air_frames"] >= 6 and fails == 0 and info["p99"] <= 1.25
                                           and min(info["land_min_foot_z_mm"].values()) >= -2.0) else "GATE"
            info["note"] = {"turn": "原地转身（两步 90°，支撑脚地面 pivot，两踝中点回中）", "jump": "原地起跳（腾空段不走 IK）",
                            "stance": "岔腿下蹲（两踝外移，IK 跟目标）",
                            "skirt_swing": "裙摆蜷缩（逐层 4/10/17/24°，梢晚 1.2 帧，快速回正 + 外弹）"}[name]
            info.update(_rollup_mesh_frames(frames))
            info["strain"] = _strain_cluster_report(strain_events)
            out["clips"][name] = info
            print("CLIP %-9s %-4s %s" % (name, info["verdict"], {k: v for k, v in info.items() if k != "verdict"}))
            if render_dir:
                for f in range(n):
                    t = f / n
                    {"turn": apply_pose_turn, "jump": apply_pose_jump, "stance": apply_pose_stance,
                     "skirt_swing": apply_pose_skirt_swing}[name](t, cfg)
                    bpy.context.scene.render.filepath = os.path.join(render_dir, "%s_%02d.png" % (name, f))
                    bpy.ops.render.render(write_still=True)
            continue
        n, stride, duty, lift = cfg["frames"], cfg["stride"], cfg["duty"], cfg["lift"]
        # 蹲深由"够得到"反解：rest 腿是伸直的（髋踝距 = 腿长），任何步幅都必须先降髋。
        LEG = float(np.linalg.norm(ANK["L"] - HIP["L"]))
        if stride > 1e-6:
            c_min = LEG - math.sqrt(max((LEG * 0.995) ** 2 - (stride / 2) ** 2, 1e-6))
            cfg["crouch"] = c_min + 0.008 + float(os.environ.get("CLIP_CROUCH_EXTRA", "0") or 0.0)
        print(f"CLIP {name}: reach-leg={LEG:.3f} crouch={cfg['crouch']*1000:.0f}mm")
        frames = []
        strain_events = []
        ik_fail = 0
        for f in range(n):
            t = f / n
            ik_fail += apply_pose(t, cfg, stride, duty, lift)
            fr = measure(f)
            strain_events.extend(fr.pop("_strain_events", []))
            frames.append(fr)

        fz = {s: np.array([fr["fz"][s] for fr in frames]) for s in "LR"}
        ank = {s: np.array([fr["ank"][s] for fr in frames]) for s in "LR"}
        knee = {s: np.array([fr["knee"][s] for fr in frames]) for s in "LR"}
        hips_z = np.array([fr["hips"][2] for fr in frames])
        p99 = np.array([fr["p99"] for fr in frames])

        # 支撑相由轨迹定义（phase<duty），不是"目测离地"——摆动相的起始几帧本来就贴地，
        # 用离地判会把整个摆动弧算进滑移（实测 R 腿 256mm 假滑）。
        stance_knee = {}
        slip = {}
        for side, off in (("L", 0.0), ("R", 0.5)):
            ph = (np.arange(n) / n + off) % 1.0
            sup = ph < duty
            stance_knee[side] = float(knee[side][sup].max()) if sup.any() else float("nan")
            v_exp = -stride / (duty * n)               # 原地片：支撑脚应当沿前向匀速后滑
            worst = 0.0
            run = []
            for fi in range(n):
                if sup[fi]:
                    run.append(fi)
                elif run:
                    xs = ank[side][run, :2] @ FWD
                    if len(xs) > 1:
                        worst = max(worst, float(np.abs(np.diff(xs) - v_exp).max()) * 1000)
                    run = []
            if run and len(run) > 1:
                xs = ank[side][run, :2] @ FWD
                worst = max(worst, float(np.abs(np.diff(xs) - v_exp).max()) * 1000)
            slip[side] = worst
        # 相位看踝的前向投影轨迹（两脚应当反相），膝角只用来测 ROM
        _ank_fwd = {s: ank[s][:, :2] @ FWD for s in "LR"}
        corr = float(np.corrcoef(_ank_fwd["L"], _ank_fwd["R"])[0, 1]) \
            if _ank_fwd["L"].std() > 1e-6 else 0.0
        corr_knee = float(np.corrcoef(knee["L"], knee["R"])[0, 1]) \
            if knee["L"].std() > 1e-6 and knee["R"].std() > 1e-6 else 0.0
        rom = {s: float(knee[s].max() - knee[s].min()) for s in "LR"}
        bob = float(hips_z.max() - hips_z.min())
        head = np.array([fr["head"] for fr in frames])
        head_disp = float(np.linalg.norm(head - head[0], axis=1).max())
        jerk = float(np.abs(np.diff(knee["L"])).max())
        kfw = min(fr["knee_fwd"][s_] for fr in frames for s_ in "LR") if stride > 1e-6 else 0.0

        # 判据外置（criteria/anim_clip.json）：阈值不再写死在 if 链里，
        # 换口径只改 JSON；判定结果仍保留旧判词字段，下游不用改。
        ev = anim_verdict.decide(
            rom=rom, bob=bob, head_disp=head_disp, stride=stride, phase_corr=corr,
            knee_fwd=kfw, stance_knee=stance_knee, slip=slip,
            foot_minz={s: float(np.nanmin(fz[s])) for s in "LR"},
            jerk=jerk, p99=float(p99.max()), crit_path=crit_path)
        verdict = ev["verdict"]
        why = [f"{r['id']}={r['value']}" for r in ev["rows"] if r["violated"]]

        wf = max(frames, key=lambda x: x["p99"])["worst"]
        out["clips"][name] = dict(**_rollup_mesh_frames(frames), worst_edges=wf,
                                  strain=_strain_cluster_report(strain_events), crouch_mm=round(cfg["crouch"] * 1000, 1), frames=n, stride=stride, duty=duty, lift=lift,
                                  ik_fail=ik_fail, rom_deg=rom, phase_corr=round(corr, 3),
                                  knee_corr=round(corr_knee, 3), stance_knee_deg=stance_knee,
                                  foot_minz_mm={s: [round(float(fz[s].min() * 1000), 1)] for s in "LR"},
                                  foot_maxz_mm={s: [round(float(fz[s].max() * 1000), 1)] for s in "LR"},
                                  slip_mm={s: (None if math.isnan(v) else round(v, 1)) for s, v in slip.items()},
                                  bob_mm=round(bob * 1000, 1), head_disp_mm=round(head_disp * 1000, 1), jerk_deg=round(jerk, 1),
                                  gate_p99=round(float(p99.max()), 3),
                                  p99_part=round(float(p99.max()), 3),
                                  p99_global=round(float(max(fr.get("p99_global", fr["p99"]) for fr in frames)), 3),
                                  p99_worst_mesh=round(float(max(fr.get("p99_worst_mesh", fr["p99"]) for fr in frames)), 3),
                                  exceedance_ratio=round(float(max(fr.get("exceedance_ratio", 0.0) for fr in frames)), 5),
                                  knee_fwd_min_mm=round(kfw * 1000, 1),
                                  verdict=verdict, why=why,
                                  verdict_class=ev["verdict_class"], score=ev["score"],
                                  blocking=ev["failure_classes"], criteria_hash=ev["criteria_hash"],
                                  readings={r["id"]: {"value": r["value"], "unit": r["unit"],
                                                      "limit": r["limit"], "excess": r["excess"]}
                                            for r in ev["rows"]})
        print(f"CLIP {name:5s} {verdict:12s} rom={rom['L']:.0f}/{rom['R']:.0f}° corr={corr:+.2f} "
              f"bob={bob*1000:.1f}mm jerk={jerk:.1f}° slipL={slip['L']} slipR={slip['R']} "
              f"fzMin={fz['L'].min()*1000:.0f}/{fz['R'].min()*1000:.0f}mm p99={p99.max():.2f} kfwd={kfw*1000:+.0f}mm ikfail={ik_fail} "
              + (" ".join(why)))

        if render_dir:
            sc.frame_start, sc.frame_end = 1, n
            for f in range(n):
                if f % max(1, n // 8) != 0:
                    continue
                apply_pose(f / n, cfg, stride, duty, lift)
                sc.render.filepath = os.path.join(render_dir, f"{name}_{f:03d}.png")
                bpy.ops.render.render(write_still=True)

    clear()
    write_json(out_path, out, indent=1)
    print("CLIP wrote " + out_path)


if __name__ == "__main__":
    main()
