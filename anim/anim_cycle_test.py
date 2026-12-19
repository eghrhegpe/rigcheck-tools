# AI生成
"""
【DEPRECATED 口径】本脚本用 skirt_metrics.pen_of 的胶囊模型，已被 ADR-009 二十.237 证伪（rest/stride 假阳、deep_squat 低估 12.8×）。
迁移目标：BVH 体内射线（skirt_verdict.pen_bvh_mm）。
anim_cycle_test.py — 合成髋屈循环下的裙穿透（静态问不了的那部分：连续摆动）

为什么存在（2026-12-11）：
  静态扫描给了包络（35° 起，60° 峰值 462 点），但答不了「连续摆动里穿透是擦过还是滞留」。
  库存 clip（`_animlib/clips/*.json`）不在本机，所以先用**程序生成的动作**：
  一条正弦髋屈曲线，一个来回（抬→放）就是一次滞回实验——上升段弹簧被拖、下降段弹簧回弹慢。

口径：
  · 与 skirt_verdict.py 同一套度量（`skirt_metrics.pen_of`，骨局部系 >2mm 计点），避免两套实现漂移；
  · `rigid` = 关 spring_bone1.enable_animation，纯蒙皮，等同逐帧静态；
  · `spring` = 开物理，从静止姿态预热后逐帧推进，逐帧记点数；
  · 输出每帧点数序列 + 滞留（连续沾污帧长度），滞留长度是静态给不出的量。

用法（在 blender -b 里跑）：
  blender -b --factory-startup -P anim_cycle_test.py -- <blend> <out.json> [preset=walk|run] [peak=55] [frames=48] [cycles=2]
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
from tools.gate.units_contract import waist_z  # noqa: E402
from rigcheck_util import write_json  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import rigcheck_util as ru  # noqa: E402
from skirt import skirt_metrics as SM    # noqa: E402
from skirt import skirt_overlap as SO    # noqa: E402
import addon_utils  # noqa: E402

def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    src, outj = argv[0], argv[1]


    def arg(name, default):
        return ru.cliop(argv, name, default, eq=True)


    PEAK = arg("peak", 55.0)       # 峰值前抬角（度）
    LOW = arg("low", 20.0)         # 谷值
    NF = arg("frames", 48)         # 一个来回的帧数
    CYC = arg("cycles", 2)
    PRESET = arg("preset", "cycle")
    LIFT = arg("lift", 14)
    HOLD = arg("hold", 10)
    DROPF = arg("dropf", 6)
    REST = arg("rest", 10)
    WARM = arg("warm", 24)

    addon_utils.enable("bl_ext.user_default.vrm", default_set=True, persistent=True)
    bpy.ops.wm.open_mainfile(filepath=src)
    sc = bpy.context.scene
    arm = [o for o in bpy.data.objects if o.type == "ARMATURE"][0]
    if arm.animation_data:
        arm.animation_data.action = None
        for tr in list(arm.animation_data.nla_tracks):
            arm.animation_data.nla_tracks.remove(tr)
    for pb in arm.pose.bones:
        pb.matrix_basis.identity()

    SKIRTS = [n for n in ("tripo_part_7", "tripo_part_4") if n in bpy.data.objects]
    LEGS = [n for n in ("tripo_part_1", "tripo_part_2") if n in bpy.data.objects]
    SIDES = ("L_Thigh", "R_Thigh")
    ob4 = bpy.data.objects.get("tripo_part_4")
    BAND = np.array([(ob4.matrix_world @ v.co).z <= waist_z() for v in ob4.data.vertices]) if ob4 else None


    def wverts(name, dg=None):
        from core.eval import vert_array   # 唯一实现：core/eval.py（float64 世界坐标，内部用 context depsgraph）
        return vert_array(bpy.data.objects[name])


    def skirt_world(dg):
        out = []
        for nm in SKIRTS:
            v = wverts(nm, dg)
            if nm == "tripo_part_4" and BAND is not None:
                v = v[BAND]
            out.append(v)
        return np.vstack(out)


    def edge_table():
        e, base = [], 0
        for nm in SKIRTS:
            ob = bpy.data.objects[nm]
            idx = np.arange(len(ob.data.vertices))
            if nm == "tripo_part_4" and BAND is not None:
                idx = np.where(BAND)[0]
            keep = {int(v): i + base for i, v in enumerate(idx)}
            for ed in ob.data.edges:
                a, b = int(ed.vertices[0]), int(ed.vertices[1])
                if a in keep and b in keep:
                    e.append((keep[a], keep[b]))
            base += len(idx)
        return np.array(e, dtype=np.int64)


    E = edge_table()
    ths = {s: arm.pose.bones[s] for s in SIDES}
    for pb in ths.values():
        pb.rotation_mode = "XYZ"

    # 腿面剖面：静置取（与 skirt_verdict 一致）
    for f in range(1, 2 + 36):
        sc.frame_set(f)
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    Mrest = {s: arm.matrix_world @ arm.pose.bones[s].matrix for s in SIDES}
    LEG = {}
    for s in SIDES:
        buf = []
        for ln in LEGS:
            lp = SM.to_local(wverts(ln, dg), Mrest[s])
            _u, _t, r = SM.cyl(lp)
            near = (np.abs(_u) < 0.55) & (r > 0.015) & (r < 0.13)
            if near.mean() > 0.9:
                buf.append(lp)
        LEG[s] = np.vstack(buf) if buf else np.zeros((0, 3))
    rest_v = skirt_world(dg)


    def curve(t):
        """t∈[0,1)：一个来回。前 60% 抬到峰值，后 40% 放下——不对称，专门压弹簧回弹。"""
        if t < 0.6:
            s = t / 0.6
            s = 0.5 - 0.5 * math.cos(math.pi * s)      # 余弦加速
            return LOW + (PEAK - LOW) * s
        s = (t - 0.6) / 0.4
        s = 0.5 - 0.5 * math.cos(math.pi * s)
        return PEAK - (PEAK - LOW) * s


    def schedule():
        """一帧一个角度。cycle=余弦来回；impact=缓抬→停→快落→停（落段越短角速度越大）。"""
        if PRESET == "cycle":
            return [curve(i / NF) for i in range(NF)]
        out = []
        for i in range(LIFT):
            t = i / max(1, LIFT - 1)
            out.append(LOW + (PEAK - LOW) * (0.5 - 0.5 * math.cos(math.pi * t)))
        out += [PEAK] * HOLD
        for i in range(1, DROPF + 1):
            out.append(PEAK - (PEAK - LOW) * i / DROPF)
        out += [LOW] * REST
        return out


    SCHED = schedule()


    def run(mode):
        if mode == "spring":
            arm.data.vrm_addon_extension.spring_bone1.enable_animation = True
        else:
            try:
                arm.data.vrm_addon_extension.spring_bone1.enable_animation = False
            except (AttributeError, TypeError):
                pass      # 该 VRM 版本没有 spring_bone1，关不掉是正常的：别把「没有这个开关」当异常吞掉
        for pb in ths.values():
            pb.matrix_basis.identity()
        for f in range(1, 2 + WARM):
            sc.frame_set(f)
        # 静止推挤：预热结束后裙被动过多少（碰撞体插进裙里 → 顶点被推开/顶塌）
        dg0 = bpy.context.evaluated_depsgraph_get(); dg0.update()
        V0 = skirt_world(dg0)
        push = np.linalg.norm(V0 - rest_v, axis=1) * 1000
        print("RESTPUSH %-6s max=%.2fmm mean=%.2fmm" % (mode, push.max(), push.mean()))
        frames = []
        f = 1
        prev = None
        for c in range(CYC):
            for i in range(len(SCHED)):
                deg = SCHED[i]
                ths["L_Thigh"].rotation_euler[0] = math.radians(deg)
                ths["R_Thigh"].rotation_euler[0] = math.radians(-deg * 0.45)
                sc.frame_set(f)
                f += 1
                dg = bpy.context.evaluated_depsgraph_get()
                dg.update()
                V = skirt_world(dg)
                pen = np.zeros(len(V))
                for s in SIDES:
                    Mh = arm.matrix_world @ arm.pose.bones[s].matrix
                    pen = np.maximum(pen, SM.pen_of(SM.to_local(V, Mh), LEG[s]))
                g_objs = [bpy.data.objects[n] for n in SKIRTS]
                l_objs = [bpy.data.objects[n] for n in LEGS]
                gb, _gv, _gf = SO.bvh_of(g_objs, dg, keeps=[(BAND if n == "tripo_part_4" else None) for n in SKIRTS])
                lb, _lv, _lf = SO.bvh_of(l_objs, dg)
                op_pairs, _op_tris = SO.overlap_pairs(gb, lb)
                P = pen[pen > 0.002]
                p99, _smax, _amax, _ap99, _nbig, _ex = SM.stretch_stats(V, rest_v, E)
                spd = 0.0 if prev is None else abs(deg - prev)
                prev = deg
                frames.append({"i": len(frames), "deg": round(deg, 2), "n": int(len(P)),
                               "pen_max": round(float(P.max() * 1000) if len(P) else 0.0, 2),
                               "spd": round(spd, 2), "stretch_p99": round(p99, 2), "op": int(op_pairs)})
        return frames


    out = {"src": os.path.basename(src), "low": LOW, "peak": PEAK, "nf": NF, "cycles": CYC,
           "preset": PRESET, "lift": LIFT, "hold": HOLD, "dropf": DROPF, "rest": REST}
    for mode in ("rigid", "spring"):
        fr = run(mode)
        ns = [x["n"] for x in fr]
        oks = [x["op"] for x in fr]
        dirty = [n > 0 for n in oks]
        dirty_pts = [n > 0 for n in ns]
        # 连续沾污长度（帧）
        runs, cur = [], 0
        for dd in dirty:
            if dd:
                cur += 1
            elif cur:
                runs.append(cur)
                cur = 0
        if cur:
            runs.append(cur)
        per = 100.0 * sum(dirty) / max(1, len(dirty))
        per_pts = 100.0 * sum(dirty_pts) / max(1, len(dirty_pts))
        out[mode] = {"frames": fr, "max_n": max(ns), "max_op": max(oks), "dirty_pct_op": round(per, 1),
                     "dirty_pct_pts": round(per_pts, 1), "dirty_pct": round(per, 1),
                     "runs": runs, "max_run": max(runs) if runs else 0,
                     "pen_max": max(x["pen_max"] for x in fr),
                     "stretch_p99": max(x["stretch_p99"] for x in fr)}
        print("ANIMCYCLE %-6s 面-面 max=%4d dirty=%5.1f%% run=%2d | 邻近度 max=%4d dirty=%5.1f%% | pen_max=%.2fmm"
              % (mode, out[mode]["max_op"], per, out[mode]["max_run"], out[mode]["max_n"], per_pts, out[mode]["pen_max"]))
    write_json(outj, out)
    print("ANIMCYCLE_JSON", outj)


if __name__ == "__main__":
    main()
