# -*- coding: utf-8 -*-
"""anim_ik_gait.py — walk/run 解析 IK 步态共享实现（参数化单源）。

walk/run 的差异只剩 GAIT_SPECS 参数与几条显式分支（run 用解析 IK2 + 摆动离地 + 肘屈）。
入口脚本 anim_ik_walk.py / anim_ik_run.py 只负责选 mode 调用 run_gait(mode)。

多网格资产：默认用 MeshScope(all_bound) 收集全部绑定到主骨架的资产网格，
保留逐网格/逐部件证据（脚底最低点、顶点数、部件归属），不是只取第一个 MESH。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402

import riglib
import bpy
from core.ik import aim, set_orientation  # noqa: E402  （唯一实现在 core/ik.py）
from core.ik import bone_world_matrix as wmat  # noqa: E402  （唯一实现：core/ik.py）
from core.rig import dominants  # noqa: E402  （唯一实现：core/rig.py）
from core.io import load_rig, load_rig_scope  # noqa: E402  （唯一实现：core/io.py）
from core.mesh_scope import MODE_ALL_BOUND  # noqa: E402  （角色级 MeshScope）
from core.eval import evald, evald_full  # noqa: E402  （唯一实现：core/eval.py）
from core.geom import sole_z          # noqa: E402  （支撑脚掌最低点，唯一实现）
from core.skirt_bvh import skirt_pairs as _skirt_pairs   # noqa: E402  （裙穿模计数，唯一实现）
from core.contact_solver import solve_contact_plan  # noqa: E402  （足部接触约束纯逻辑）
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）
from anim_ik_math import (GAIT_SPECS, ankle_target, derive_pole, solve_knee,  # noqa: E402
                           resolve_forward, collect_forward_candidates,
                           evaluate_gait_verdict, knee_forward_offset)

import os
import sys
import json
import math
import numpy as np
from mathutils import Vector, Matrix, Quaternion


SKIRT = "DEF-skirt"
GROUND_TOL = 0.002
SLIDE_TOL = 0.003
PITCH_MAX = 20.0     # 脚踝滚筒角上限：40° 会把脚压成「踮脚」、比几毫米悬空更难看
ARM_DOWN = 45.0


def load(path):
    return load_rig(path, reset_actions=True, deselect=True)   # 兼容旧调用方


def load_scope(path, strict=True, allow_legacy_fallback=False):
    """默认 all_bound：按材质拆分的角色（lena 等）全部绑定网格参与。

    正式步态工具走严格作用域：无绑定/多骨架歧义/空作用域会显式抛判词，
    不静默回退「首个网格」。
    """
    return load_rig_scope(path, mode=MODE_ALL_BOUND, reset_actions=True, deselect=True,
                          strict=strict, allow_legacy_fallback=allow_legacy_fallback)


def clear(ao):
    riglib.reset_anim_channels(ao)


def run_gait(mode):
    if mode not in GAIT_SPECS:
        raise SystemExit(f"unknown gait mode: {mode!r}")
    spec = GAIT_SPECS[mode]
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, dst = argv[0], argv[1]
    outdir = argv[argv.index("--out") + 1] if "--out" in argv else None
    frames = int(argv[argv.index("--frames") + 1]) if "--frames" in argv else spec["frames"]
    stride = float(argv[argv.index("--stride") + 1]) if "--stride" in argv else spec["stride"]
    lift = float(argv[argv.index("--lift") + 1]) if "--lift" in argv else spec["lift"]
    STANCE = spec["stance"]
    BOB = spec["bob"]
    ARM = spec["arm"]
    ELBOW = spec["elbow"] or 70.0
    edge_metric = "--edge-metric" in argv

    scope, ao = load_scope(src)
    if ao is None or not scope.meshes:
        raise SystemExit("no bound meshes found in source: %s" % src)
    PELVIS = next((n for n in ("DEF-pelvis", "DEF-hips") if n in ao.pose.bones), "DEF-pelvis")
    clear(ao)
    bpy.context.view_layer.update()

    # 逐网格保存顶点/主导骨/部件，同时为脚掌接触和裙穿模分别建立按需聚合视图。
    mesh_infos = []
    offset = 0
    for m in scope.meshes:
        d = dominants(m)
        n = len(d)
        info = {"obj": m, "name": m.name, "off": offset, "n": n, "dom": d,
                "part": scope.part_of(m),
                "foot_local_ids": [i for i, b in enumerate(d) if b.startswith("DEF-foot")]}
        mesh_infos.append(info)
        offset += n
    foot_meshes = [x for x in mesh_infos if x["foot_local_ids"]]
    if not foot_meshes:
        raise SystemExit("no DEF-foot vertices in MeshScope meshes=%s" % scope.mesh_names)
    print("SCOPE " + json.dumps(scope.summary(), ensure_ascii=False))
    print("SCOPE_PART_MESHES " + json.dumps({p: v["meshes"] for p, v in scope.parts_summary().items()},
                                           ensure_ascii=False))
    mesh_stats = {
        info["name"]: {"part": info["part"], "vertices": info["n"],
                       "has_foot": bool(info["foot_local_ids"]),
                       "sole_max_mm": 0.0 if info["foot_local_ids"] else None}
        for info in mesh_infos
    }

    # 静息量：骨长、踝/脚朝向、脚掌 z
    H0, A0, footq = {}, {}, {}
    L1, L2 = {}, {}
    for s in "LR":
        H0[s] = wmat(ao, "DEF-thigh." + s).to_translation()
        k = wmat(ao, "DEF-shin." + s).to_translation()
        A0[s] = wmat(ao, "DEF-foot." + s).to_translation()
        L1[s] = (k - H0[s]).length
        L2[s] = (A0[s] - k).length
        footq[s] = wmat(ao, "DEF-foot." + s).to_quaternion()
    print("LEG L1=%.1f L2=%.1f ankle_z=%.3f reach=%.1fmm" %
          (L1["L"] * 1000, L2["L"] * 1000, A0["L"].z, (L1["L"] + L2["L"]) * 1000))
    # 膝盖前向由脚骨朝向推导（与 clip_suite 同口径），不再把 +X 写死。
    K0 = {s: wmat(ao, "DEF-shin." + s).to_translation() for s in "LR"}
    # 前向/pole 多证据：脚骨、脚趾骨、rest 膝平面；CLIP_POLE_MODE 仅用于对照实验。
    _foot_dirs, _toe_dirs, _knee_vecs = [], [], []
    for s in "LR":
        b = ao.pose.bones["DEF-foot." + s].bone
        _foot_dirs.append(("foot." + s, np.array(ao.matrix_world.to_3x3() @ (b.tail_local - b.head_local))))
        _tb = ao.pose.bones.get("DEF-toe." + s)
        if _tb is not None:
            _toe_dirs.append(("toe." + s, np.array(ao.matrix_world.to_3x3() @ (_tb.bone.tail_local - _tb.bone.head_local))))
        _knee_vecs.append(("knee_plane." + s, np.array(K0[s] - 0.5 * (H0[s] + A0[s]))))
    _cands = collect_forward_candidates(_foot_dirs, _toe_dirs, _knee_vecs)
    _fmode = os.environ.get("CLIP_POLE_MODE", "auto")
    if _fmode == "x":
        _fres = {"vector": (1.0, 0.0, 0.0), "source": "env_x", "confidence": 1.0,
                 "conflicts": [c["source"] for c in _cands], "candidates": _cands}
    elif _fmode == "foot":
        _fres = resolve_forward([c for c in _cands if c["source"].startswith("foot.")], fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "env_foot:" + _fres["source"]
    elif _fmode == "rest_knee":
        _fres = resolve_forward([c for c in _cands if c["source"].startswith("knee_plane.")], fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "env_rest_knee:" + _fres["source"]
    else:
        _fres = resolve_forward(_cands, fallback=(1.0, 0.0, 0.0))
        _fres["source"] = "auto:" + _fres["source"]
    FORWARD_INFO = _fres
    FWD = np.array(_fres["vector"][:2], dtype=float)
    FWD = FWD / (float(np.linalg.norm(FWD)) or 1.0)
    LAT = np.array([-FWD[1], FWD[0]], dtype=float)
    FWD3 = Vector((float(FWD[0]), float(FWD[1]), 0.0))
    LAT3 = Vector((float(LAT[0]), float(LAT[1]), 0.0))
    print("FORWARD (%.3f,%.3f,0) source=%s conf=%.2f conflicts=%s" % (
        FWD[0], FWD[1], _fres["source"], _fres["confidence"], _fres["conflicts"]))
    POLE = {}
    for s in "LR":
        _fv = np.array(ao.matrix_world.to_3x3() @ (ao.pose.bones["DEF-foot." + s].bone.tail_local - ao.pose.bones["DEF-foot." + s].bone.head_local))
        _kv = np.array(K0[s] - 0.5 * (H0[s] + A0[s]))
        if _fmode == "foot":
            _pv = _fv
        elif _fmode == "rest_knee":
            _pv = _kv
        elif _fmode == "x":
            _pv = np.array([1.0, 0.0, 0.0])
        else:
            _pv = np.array(_fres["vector"])
        POLE[s] = Vector(derive_pole(H0[s], K0[s], _pv))

    # 脚掌压平要用「局部旋转 + 抵消父级矢状角」，不能直接写世界朝向：
    # 写 pb.matrix 会给 connected 骨带进被丢弃的 location/缩错，打键后姿态与解算不一致（实测差 10mm）。
    shin_rest = {s: (wmat(ao, "DEF-shin." + s).to_quaternion()) for s in "LR"}
    foot_axis = {}
    for s in "LR":
        Mi = ao.pose.bones["DEF-foot." + s].bone.matrix_local.to_3x3().inverted()
        foot_axis[s] = (Mi @ Vector((0, 1, 0))).normalized()

    rest_rot = {s: (ao.matrix_world @ ao.pose.bones["DEF-foot." + s].bone.matrix_local).to_quaternion()
                for s in "LR"}
    rest_rel = {}
    for s in "LR":
        b = ao.pose.bones["DEF-foot." + s].bone
        rest_rel[s] = b.parent.matrix_local.inverted() @ b.matrix_local

    def roll_foot(s, p, pitch=None):
        """脚踝滚筒：支撑相让脚绕踝做「脚跟落地→放平→脚尖离地」，不强行每帧全脚掌平贴。
        只改 foot 的局部朝向，不动髋/骨盆——L2 的 69 对腰口嵌合与 k=0 定义不受影响。"""
        if pitch is None:
            if p < 0.12:
                pitch = 8.0 * (1.0 - p / 0.12)          # 脚跟着地，脚尖翘起
            elif p < 0.42:
                pitch = 0.0
            else:
                pitch = -16.0 * (p - 0.42) / 0.18       # 脚尖下压离地
        pb = ao.pose.bones["DEF-foot." + s]
        bpy.context.view_layer.update()
        parent_pb = pb.parent
        base = (ao.matrix_world @ parent_pb.matrix) @ rest_rel[s]
        R = Matrix.Rotation(math.radians(-pitch), 4, LAT3)   # 绕侧向轴（矢状面）
        target = Matrix.Translation(base.to_translation()) @ (R.to_3x3() @ rest_rot[s].to_matrix()).to_4x4()
        basis = base.inverted() @ target
        pb.rotation_quaternion = basis.to_quaternion()
        bpy.context.view_layer.update()

    def flat_foot(s):
        """把 foot 世界朝向写回静息朝向，用「basis 旋转」表达，不带 location。"""
        pb = ao.pose.bones["DEF-foot." + s]
        bpy.context.view_layer.update()
        parent_pb = pb.parent
        base = (ao.matrix_world @ parent_pb.matrix) @ rest_rel[s]
        target = Matrix.Translation(base.to_translation()) @ rest_rot[s].to_matrix().to_4x4()
        basis = base.inverted() @ target
        pb.rotation_quaternion = basis.to_quaternion()
        bpy.context.view_layer.update()

    # 裙穿模：只对含裙/腿/躯干三角面的网格建紧凑聚合视图（局部索引→统一偏移），
    # 逐帧只 eval 相关网格；保留每件网格既有三角面归属，不做全局顶点糊合后重算 p95。
    skirt_pending = []
    for info in mesh_infos:
        _, tris_m = evald_full(info["obj"])
        d = info["dom"]
        l_sk = [t for t in tris_m if all(d[i].startswith(SKIRT) for i in t)]
        l_lg = [t for t in tris_m if all(d[i].startswith(("DEF-thigh.", "DEF-shin.", "DEF-foot.")) for i in t)]
        l_tr = [t for t in tris_m if all(d[i].startswith(
            ("DEF-pelvis", "DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck")) for i in t)]
        if l_sk or l_lg or l_tr:
            skirt_pending.append((info, l_sk, l_lg, l_tr))
    skirt_bundle, sk_f, lg_f, tr_f = [], [], [], []
    skirt_off = 0
    for info, l_sk, l_lg, l_tr in skirt_pending:
        info["skirt_off"] = skirt_off
        skirt_bundle.append(info)
        skirt_off += info["n"]
        sk_f += [tuple(i + info["skirt_off"] for i in t) for t in l_sk]
        lg_f += [tuple(i + info["skirt_off"] for i in t) for t in l_lg]
        tr_f += [tuple(i + info["skirt_off"] for i in t) for t in l_tr]

    def skirt_pairs():
        vs_all = []
        for info in skirt_bundle:
            vs_all.extend(evald(info["obj"]))
        return _skirt_pairs(vs_all, sk_f, lg_f, tr_f)

    # 左右在 y 的哪一侧是量出来的，不是默认 L=负（本件 L 在 y=+0.075，之前写反了 → 量错脚）
    SIDESIGN = {"L": 1.0 if (H0["L"].x * LAT[0] + H0["L"].y * LAT[1]) > 0 else -1.0}
    SIDESIGN["R"] = -SIDESIGN["L"]
    print("SIDESIGN", SIDESIGN)

    def target(s, t):
        """踝目标：支撑相锁地后滑，摆动相前摆抬脚。沿角色前向 FWD 摆动。"""
        p = (t + (0.0 if s == "L" else 0.5)) % 1.0
        x, z, planted = ankle_target(p, stride, STANCE, lift, A0[s].z)
        return Vector((A0[s].x + x * FWD[0], A0[s].y + x * FWD[1], z)), planted, p

    act = bpy.data.actions.new(spec["action"])
    act.use_fake_user = True
    ad = ao.animation_data or ao.animation_data_create()
    ad.action = act

    # 裙×躯干：walk 设绝对参考线 + 静止位基线；run 只保穿模与 <=69 上限（保持原行为）。
    base_pl = base_pt = 0
    if mode == "walk":
        clear(ao)
        bpy.context.view_layer.update()
        base_pl, base_pt = skirt_pairs()
        print("SKIRT_BASE 裙×腿=%d 裙×躯干=%d（静止位，闸门基准）" % (base_pl, base_pt))
        REF_PT = 69
        force = "--force" in argv
        if base_pt > REF_PT:
            print("SKIRT_BASE_RISK 静止位 %d 对 > 参考件 %d 对（比例改动把裙顶进躯干）%s" % (
                base_pt, REF_PT, "；--force 已放行" if force else ""))

    skirt_log = []
    prev_x = {"L": None, "R": None}
    slides = []
    grounds = []
    edge_ref = []
    if edge_metric:
        for info in mesh_infos:
            _ob = info["obj"]
            _vs0 = np.array([tuple(v) for v in evald(_ob)], dtype=np.float64)
            _es = np.array([tuple(e.vertices) for e in _ob.data.edges], dtype=np.int64)
            _l0 = np.linalg.norm(_vs0[_es[:, 0]] - _vs0[_es[:, 1]], axis=1)
            _ok = _l0 > 1e-9
            edge_ref.append((_ob, _es[_ok], _l0[_ok]))
    max_edge_ratio = 0.0
    log = []
    knee_fwd_mm, pelvis_zs = [], []
    for f in range(frames + 1):
        bpy.context.scene.frame_set(f)
        t = f / frames
        clear(ao)

        # 1) 先在"无髋位移"下解一次，得到需要的髋高
        need = []
        for s in "LR":
            A, planted, p = target(s, t)
            dx = (A.x - H0[s].x) * float(FWD3.x) + (A.y - H0[s].y) * float(FWD3.y)
            reach = 0.999 * (L1[s] + L2[s])
            vz = math.sqrt(max(reach * reach - dx * dx, 0.0))
            need.append(A.z + vz)
        hip_z = min(need) - 0.003   # 髋再压 3mm：满步幅时腿接近伸直，压多了反而顶不到地
        bob = BOB * (0.5 - 0.5 * math.cos(4 * math.pi * t))
        drop = (H0["L"].z - hip_z) + bob
        pb = ao.pose.bones[PELVIS]
        M = ao.matrix_world @ pb.matrix
        M.translation.z -= drop
        pb.matrix = ao.matrix_world.inverted() @ M
        bpy.context.view_layer.update()

        # 2) CCD 两骨 IK（解析解在近伸直位会丢目标，改成迭代到收敛）
        def ik2(s, A, plant_pitch=None):
            """解析两骨 IK：显式膝位（pole=+X），近伸直/大幅弯曲都不丢目标。
            CCD 在「腿伸直+要抬脚」时会卡住（实测踝差 89mm、趾尖入地 12mm）。"""
            H = wmat(ao, "DEF-thigh." + s).to_translation()
            Kt = solve_knee(H, A, L1[s], L2[s], POLE[s], reach_ratio=0.9995)
            if Kt is None:
                return
            K = Vector(Kt)
            aim(ao, "DEF-thigh." + s, (K - H))
            aim(ao, "DEF-shin." + s, (A - K))
            bpy.context.view_layer.update()

        def bend_knee(s, deg):
            """把小腿绕膝转开一点：腿在近伸直位时 CCD 没有弯曲方向，
            要抬脚（dz>0）会卡在共线奇点，先把膝掰开 18° 再解。"""
            K = wmat(ao, "DEF-shin." + s).to_translation()
            M = wmat(ao, "DEF-shin." + s)
            R = Matrix.Rotation(math.radians(deg), 4, LAT3)
            pb2 = ao.pose.bones["DEF-shin." + s]
            pb2.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(K) @ R @ Matrix.Translation(-K) @ M)
            bpy.context.view_layer.update()

        def ccd_leg(s, iters=12, dz=0.0):
            A, planted, p = target(s, t)
            A = A + Vector((0, 0, dz))
            if mode == "run":
                ik2(s, A)
            else:
                for _ in range(iters):
                    K = wmat(ao, "DEF-shin." + s).to_translation()
                    aim(ao, "DEF-shin." + s, (A - K))
                    H = wmat(ao, "DEF-thigh." + s).to_translation()
                    F = wmat(ao, "DEF-foot." + s).to_translation()
                    aim(ao, "DEF-thigh." + s, (F - H))
                    K2 = wmat(ao, "DEF-shin." + s).to_translation()
                    aim(ao, "DEF-shin." + s, (A - K2))
            if planted:
                roll_foot(s, p)
            else:
                roll_foot(s, p, 0.0)     # 摆动脚也压平：脚跟着小腿一起翻会趾尖扫地（一直只量支撑脚，从没看过它）

        def ccd(passes=2, iters=12):
            for _ in range(passes):
                for s in "LR":
                    ccd_leg(s, iters)

        ccd()

        # 3) 接触分配：髋按「没有脚穿地」抬高；悬空那只脚用脚踝滚筒角找补。
        #    方向由解剖定：后脚可抬脚跟（正 pitch），前脚只能翘脚尖（负 pitch），
        #    不给前脚压脚尖——那会做出踮脚的接触帧，比几毫米悬空更假。
        def foot_parts(s_):
            """当前帧该侧脚掌：逐网格最低点 + 采样点（供质心计算）。"""
            sg = SIDESIGN[s_]
            per_mesh, pts = {}, []
            for info in foot_meshes:
                vs_m = evald(info["obj"])
                try:
                    mz = sole_z(vs_m, info["foot_local_ids"], sg, (LAT3.x, LAT3.y, LAT3.z))
                except ValueError:
                    continue
                per_mesh[info["name"]] = mz
                for i in info["foot_local_ids"]:
                    v = vs_m[i]
                    if (v.x * LAT[0] + v.y * LAT[1]) * sg > 0:
                        pts.append(v)
            return per_mesh, pts

        def sole_of(s_):
            per_mesh, _ = foot_parts(s_)
            if not per_mesh:
                raise ValueError("no foot vertices for side %s in scope" % s_)
            return min(per_mesh.values())

        def set_pitch(s, deg):
            roll_foot(s, target(s, t)[2], deg)

        planted_s = [s for s in "LR" if target(s, t)[1]]
        for _ in range(8):
            if not planted_s:
                break
            dz = min(sole_of(s) for s in planted_s)
            if abs(dz) < 0.0004:
                break
            pb = ao.pose.bones[PELVIS]
            M = ao.matrix_world @ pb.matrix
            M.translation.z -= dz
            pb.matrix = ao.matrix_world.inverted() @ M
            bpy.context.view_layer.update()
            ccd(passes=2, iters=18)

        if planted_s:
            ax = {s: (wmat(ao, "DEF-foot." + s).to_translation().x * FWD3.x
                      + wmat(ao, "DEF-foot." + s).to_translation().y * FWD3.y) for s in "LR"}
            front = max(planted_s, key=lambda s: ax[s])
            rear_s = [s for s in planted_s if s != front]

            def rear_pitch_to_zero(s):
                lo, hi = 0.0, PITCH_MAX
                set_pitch(s, hi)
                if sole_of(s) <= 0.0:
                    for _ in range(9):
                        mid = 0.5 * (lo + hi)
                        set_pitch(s, mid)
                        if sole_of(s) > 0:
                            lo = mid
                        else:
                            hi = mid
                    set_pitch(s, 0.5 * (lo + hi))
                else:
                    set_pitch(s, hi)

            # 耦合解：前脚悬空 → 髋下沉（骨盆越过支撑脚尖），后脚靠抬脚跟把穿地量吃掉
            for it in range(4):
                for s in rear_s:
                    if sole_of(s) != 0.0:
                        rear_pitch_to_zero(s)
                e = sole_of(front)
                if abs(e) <= 0.0006 or not rear_s:
                    break
                pb = ao.pose.bones[PELVIS]
                M = ao.matrix_world @ pb.matrix
                M.translation.z -= e * 0.7
                pb.matrix = ao.matrix_world.inverted() @ M
                bpy.context.view_layer.update()
                ccd(passes=2, iters=18)
            # 定完 pitch 再锁一次髋：抬脚跟在 pitch 里，落地误差仍归髋，别让 pitch 抬高整只脚
            set_pitch(front, -6.0 if sole_of(front) > 0.002 else 0.0)
            for _ in range(6):
                dz = min(sole_of(x) for x in planted_s)
                if abs(dz) < 0.0003:
                    break
                pb = ao.pose.bones[PELVIS]
                M = ao.matrix_world @ pb.matrix
                M.translation.z -= dz
                pb.matrix = ao.matrix_world.inverted() @ M
                bpy.context.view_layer.update()
                ccd(passes=2, iters=18)
                for s_ in rear_s:
                    rear_pitch_to_zero(s_)
            for s in planted_s:
                print("  CONTACT f=%02d %s %s sole=%.1fmm" % (
                    f, s, "front" if s == front else "rear", sole_of(s) * 1000))

        # 3b) run 专属：摆动脚不许扫地；飞行相（双脚都起）抬到 10mm
        if mode == "run":
            if f in (5, 6):
                for s_ in "LR":
                    A, pl_, p_ = target(s_, t)
                    print("  TGT f=%d %s planted=%s A=(%.3f,%.3f,%.3f) ankle=%.3f sole=%.1f" % (
                        f, s_, pl_, A.x, A.y, A.z, wmat(ao, "DEF-foot." + s_).to_translation().z, sole_of(s_) * 1000))
            CLEAR = 0.010 if not planted_s else 0.003
            for s in "LR":
                if s in planted_s:
                    continue
                for _it in range(3):
                    e = sole_of(s) - CLEAR
                    if f in (0, 7):
                        print("  CLEARDBG f=%d %s it=%d e=%.1fmm ankle_z=%.4f" % (
                            f, s, _it, e * 1000, wmat(ao, "DEF-foot." + s).to_translation().z))
                    if e >= 0:
                        break
                    ccd_leg(s, iters=12, dz=-e)
        # 3c) Experiment A：run 足底接触清理（目标地面修正 + 根节点可达性偏移）
        # 旧实现只上下搬髋骨，但 IK 目标踝世界 z 固定，脚底皮肤穿插/离地并不会被修正。
        if mode == "run" and planted_s:
            # 关键：修正量累积在目标 z 上（adj_z += ground - sole_err），不能每轮从基础目标重算，
            # 否则上一轮已抬高的目标会被错误撤回，脚底在 -2.4mm / -0.17mm 间来回振荡。
            _adj_targets = {}
            for s_ in planted_s:
                _A, _pl, _p = target(s_, t)
                _adj_targets[s_] = (_A.x, _A.y, _A.z)
            for _ci in range(5):
                _errs = {s_: sole_of(s_) for s_ in planted_s}
                if max(abs(_v) for _v in _errs.values()) <= 0.00015:
                    break
                _contacts, _hzs = [], []
                for s_ in planted_s:
                    _H = wmat(ao, "DEF-thigh." + s_).to_translation()
                    _hzs.append(float(_H.z))
                    _contacts.append({"side": s_, "target": _adj_targets[s_],
                                      "hip_xy": (_H.x, _H.y),
                                      "leg_length": L1[s_] + L2[s_],
                                      "sole_z": _errs[s_]})
                _plan = solve_contact_plan(sum(_hzs) / len(_hzs), _contacts,
                                           max_offset=0.02, reach_ratio=0.999, ground=0.0)
                _adj_targets = {s_: tuple(_plan["targets"][s_]) for s_ in planted_s}
                _rd = float(_plan["root_delta_z"])
                if abs(_rd) > 1e-5:
                    _pb = ao.pose.bones[PELVIS]
                    _M = ao.matrix_world @ _pb.matrix
                    _M.translation.z += _rd
                    _pb.matrix = ao.matrix_world.inverted() @ _M
                    bpy.context.view_layer.update()
                for s_ in planted_s:
                    _Aadj = Vector(_adj_targets[s_])
                    ik2(s_, _Aadj)
                    roll_foot(s_, target(s_, t)[2])
                bpy.context.view_layer.update()
            # 记录本帧接触残差（供 VALIDATION/调试，不改变判据）
            _res = {s_: round(sole_of(s_) * 1000.0, 3) for s_ in planted_s}
            if any(abs(v) > 1.0 for v in _res.values()):
                print("  CONTACT_CLEANUP_RESIDUAL f=%02d %s" % (f, _res))

        # 4) run 专属手臂：下放 45°（≤45 上限）+ 肘屈 70°（≤75 上限）+ 反相摆 32°
        if mode == "run":
            for s_ in "LR":
                pb = ao.pose.bones.get("DEF-forearm." + s_)
                if pb is not None:
                    M = wmat(ao, "DEF-forearm." + s_)
                    h = M.to_translation()
                    q = Quaternion(Vector((0, 0, 1)), math.radians(-ELBOW if s_ == "L" else ELBOW))
                    pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h) @ M)
                    bpy.context.view_layer.update()

        # 4) 手臂反相（左腿前 → 左臂后）
        for s, sgn in (("L", -1.0), ("R", 1.0)):
            sw = math.sin(2 * math.pi * t + (0.0 if s == "L" else math.pi))
            pb = ao.pose.bones["DEF-upper_arm." + s]
            M = wmat(ao, "DEF-upper_arm." + s)
            h = M.to_translation()
            q1 = Quaternion(FWD3, math.radians(-ARM_DOWN if s == "L" else ARM_DOWN))
            # 摆臂是矢状前后摆 = 绕侧向轴 LAT（绕竖轴是扭，垂着的手臂几乎看不出动）
            q2 = Quaternion(LAT3, math.radians(sgn * ARM * sw))
            pb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ (q2 @ q1).to_matrix().to_4x4() @ Matrix.Translation(-h) @ M)
            bpy.context.view_layer.update()

        # 4) 打键（裙骨跳过）
        for pb in ao.pose.bones:
            if pb.name.startswith(SKIRT):
                continue
            pb.keyframe_insert("rotation_quaternion", frame=f)
            if pb.name == PELVIS:
                pb.keyframe_insert("location", frame=f)

        # 5) 量读数
        pl, pt = skirt_pairs()
        skirt_log.append((f, pl, pt))
        sole = {}
        cen = {}
        for s in "LR":
            per_mesh, pts = foot_parts(s)
            if not per_mesh:
                raise ValueError("no foot vertices for side %s in scope" % s)
            sole[s] = min(per_mesh.values())
            cen[s] = sum(pts, Vector()) / len(pts)
            # 支撑滑移看「踝骨」而不是「脚掌质心」：脚踝滚筒会让质心随 pitch 前后跑，
            # 那是脚在滚，不是脚在打滑（旧读数 36.3mm/f 有一部分是这条量具错）
            _fp = wmat(ao, "DEF-foot." + s).to_translation()
            cen[s].x = _fp.x * FWD3.x + _fp.y * FWD3.y
            if target(s, t)[1]:
                for nm, mz in per_mesh.items():
                    st = mesh_stats.get(nm)
                    if st is not None:
                        st["sole_max_mm"] = round(max(st["sole_max_mm"] or 0.0, abs(mz) * 1000.0), 3)
        n_planted = sum(1 for s in "LR" if target(s, t)[1])
        for s in "LR":
            A, planted, p = target(s, t)
            if planted and prev_x[s] is not None:
                slides.append(cen[s].x - prev_x[s])
            if planted:
                grounds.append((abs(sole[s]), n_planted > 1))
                if abs(sole[s]) > 0.002:
                    ank = wmat(ao, "DEF-foot." + s).to_translation()
                    print("BAD f=%02d %s sole=%.1f ankle_z=%.4f target_z=%.4f hipz=%.4f" % (
                        f, s, sole[s] * 1000, ank.z, A.z, wmat(ao, "DEF-thigh." + s).to_translation().z))
                print("FRAME %02d %s sole=%.1fmm" % (f, s, sole[s] * 1000))
            else:
                print("FLIGHT %02d %s 离地 %.1fmm（双脚最低 %.1fmm）" % (
                    f, s, sole[s] * 1000, min(sole["L"], sole["R"]) * 1000))
            prev_x[s] = cen[s].x if planted else None
        log.append([f, round(sole["L"], 4), round(sole["R"], 4), round(cen["L"].x, 3), round(cen["R"].x, 3)])
        pelvis_zs.append(wmat(ao, PELVIS).to_translation().z)
        if edge_ref:
            for _ob, _es, _l0 in edge_ref:
                _vs = np.array([tuple(v) for v in evald(_ob)], dtype=np.float64)
                if len(_es):
                    _l = np.linalg.norm(_vs[_es[:, 0]] - _vs[_es[:, 1]], axis=1)
                    max_edge_ratio = max(max_edge_ratio, float((_l / _l0).max()))
        for _s in "LR":
            _H = wmat(ao, "DEF-thigh." + _s).to_translation()
            _K = wmat(ao, "DEF-shin." + _s).to_translation()
            _A = wmat(ao, "DEF-foot." + _s).to_translation()
            knee_fwd_mm.append(knee_forward_offset(tuple(_H), tuple(_K), tuple(_A),
                                                   tuple(FWD3)) * 1000.0)

    act.use_fake_user = True
    ad.action = None
    # 原地循环里支撑脚本来就在匀速后滑；要抓的是"速度不一致"（抖动/跳帧）
    if slides:
        import statistics
        med = statistics.median(slides)
        mx_slide = max(abs(v - med) for v in slides)
        print("SLIDE med=%.1fmm/f 目标=%.1f" % (med * 1000, stride / STANCE / frames * 1000))
    else:
        mx_slide = 0.0
    single = [g for g, dual in grounds if not dual]
    dual = [g for g, dual in grounds if dual]
    mx_ground = max(single) if single else 0.0
    mx_dual = max(dual) if dual else 0.0
    print("SKIRT_WALK 裙×腿 max=%d｜裙×躯干 range=%d..%d" % (
        max(x[1] for x in skirt_log), min(x[2] for x in skirt_log), max(x[2] for x in skirt_log)))
    print("%s 单支撑最大离地=%.1fmm 双支撑最大离地=%.1fmm 速度抖动=%.1fmm/f frames=%d" %
          (spec["read_tag"], mx_ground * 1000, mx_dual * 1000, mx_slide * 1000, frames))
    print("SAMPLE " + json.dumps(log[::4], ensure_ascii=False))

    # 5b) idle：零抬腿负控。2.4–3.2s 是成人呼吸的常规区间（联网核查：chest 0.8–2°、体表 1–1.5%），
    #     这里 72f@24fps = 3s；各通道异相，避免整块同步（同步会读成"机械"）。
    idle = bpy.data.actions.new("idle")
    idle.use_fake_user = True
    ad.action = idle
    iframes = 72
    CHEST, HEAD, PELV, ARMS = 1.2, 1.4, 0.002, 1.6

    def spin(name, axis, deg):
        pbb = ao.pose.bones.get(name)
        if pbb is None:
            return
        Mi = wmat(ao, name)
        h = Mi.to_translation()
        q = Quaternion(Vector(axis), math.radians(deg))
        pbb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-h) @ Mi)
        bpy.context.view_layer.update()

    for f in range(iframes + 1):
        bpy.context.scene.frame_set(f)
        t = f / iframes
        ph = lambda off: 2 * math.pi * (t + off)
        clear(ao)
        pb = ao.pose.bones[PELVIS]
        M = ao.matrix_world @ pb.matrix
        M.translation.z += PELV * math.sin(ph(0.15))
        pb.matrix = ao.matrix_world.inverted() @ M
        bpy.context.view_layer.update()
        for s_, down, off in (("L", -ARM_DOWN, 0.5), ("R", ARM_DOWN, 0.9)):
            pbb = ao.pose.bones["DEF-upper_arm." + s_]
            Mq = wmat(ao, "DEF-upper_arm." + s_)
            hq = Mq.to_translation()
            q = (Quaternion(FWD3, math.radians(down))
                 @ Quaternion(LAT3, math.radians(ARMS * math.sin(ph(off)))))
            pbb.matrix = ao.matrix_world.inverted() @ (Matrix.Translation(hq) @ q.to_matrix().to_4x4() @ Matrix.Translation(-hq) @ Mq)
            bpy.context.view_layer.update()
        spin("DEF-chest", FWD3, -CHEST * math.sin(ph(0.0)))
        spin("DEF-head", FWD3, HEAD * math.sin(ph(0.35)))
        for pbb in ao.pose.bones:
            if pbb.name.startswith(SKIRT):
                continue
            pbb.keyframe_insert("rotation_quaternion", frame=f)
            if pbb.name == PELVIS:
                pbb.keyframe_insert("location", frame=f)
    idle.use_fake_user = True
    ad.action = None
    print("IDLE_BUILT frames=%d chest=%.1f head=%.1f pelvis=%.1fmm arms=%.1f" % (
        iframes, CHEST, HEAD, PELV * 1000, ARMS))

    # 6) 导出 + 重载
    for ob in bpy.context.scene.objects:
        ob.select_set(True)
    bpy.ops.export_scene.gltf(filepath=dst, export_format="GLB", use_selection=True,
                              export_animations=True, export_animation_mode="ACTIONS",
                              export_force_sampling=True, export_apply=False)
    print("EXPORTED", dst)

    if mode == "walk":
        print("SKIRT_WALK_GATE 裙×腿 max=%d（要求 0）｜裙×躯干 %d..%d（要求 = %d）" % (
            max(x[1] for x in skirt_log), min(x[2] for x in skirt_log), max(x[2] for x in skirt_log), base_pt))
    knee_min = min(knee_fwd_mm) if knee_fwd_mm else None
    edge_ratio = max_edge_ratio if edge_metric else None
    ok, fail_reasons = evaluate_gait_verdict(
        mode, sole_max_m=mx_ground, sole_dual_max_m=mx_dual, slide_max_m=mx_slide,
        skirt_log=skirt_log, base_pt=base_pt, knee_forward_min_mm=knee_min,
        max_edge_ratio=edge_ratio)
    print("VERDICT %s｜单支撑离地 %.1fmm（≤%.0f）｜双支撑离地 %.1fmm（≤12，髋只有一只）｜速度抖动 %.1fmm/帧" %
          ("PASS" if ok else "FAIL", mx_ground * 1000, GROUND_TOL * 1000,
           mx_dual * 1000, mx_slide * 1000))
    if not ok:
        print("GATE_FAIL " + "; ".join(fail_reasons))
    if outdir:
        import pathlib
        pathlib.Path(outdir).mkdir(parents=True, exist_ok=True)
        rpt = pathlib.Path(outdir) / spec["report"]
        parts_report = {}
        for part, slot in scope.parts_summary().items():
            foot_names = [n for n in slot["meshes"] if (mesh_stats.get(n) or {}).get("has_foot")]
            part_sole = max((mesh_stats[n]["sole_max_mm"] or 0.0 for n in foot_names), default=None)
            parts_report[part] = {
                "meshes": slot["meshes"],
                "vertex_count": slot["vertex_count"],
                "has_foot": bool(foot_names),
                "sole_max_mm": None if part_sole is None else round(part_sole, 3),
            }
        write_json(rpt, {"frames": frames, "stride": stride, "lift": lift, "stance": STANCE,
             "scope": scope.summary(),
             "parts": parts_report,
             "meshes": {k: dict(v) for k, v in sorted(mesh_stats.items())},
             "sole_max_mm": round(mx_ground * 1000, 2),
             "sole_dual_max_mm": round(mx_dual * 1000, 2),
             "slide_max_mm": round(mx_slide * 1000, 2),
             "knee_forward_min_mm": round(min(knee_fwd_mm), 3) if knee_fwd_mm else None,
             "pelvis_z_range_mm": (round((max(pelvis_zs) - min(pelvis_zs)) * 1000, 3)
                                   if pelvis_zs else None),
             "max_edge_ratio": round(max_edge_ratio, 3) if edge_metric else None,
             "verdict": "PASS" if ok else "FAIL",
             "fail_reasons": fail_reasons,
             "log": log}, indent=1)
        print("JSON", rpt)
    return 0 if ok else 1


def main(mode):
    return run_gait(mode)


if __name__ == "__main__":
    raise SystemExit(emit_rc(main(os.environ.get("RIGCHECK_GAIT_MODE", "walk"))))
