# -*- coding: utf-8 -*-
"""chain_cov.py — 关节过渡带混合质量 + 腿链刚性占比（CHAINJSON JSON）。

锐评整改（2026-12-19）：
  - 骨链解析改用 chain.resolve/full_chain（实际存在的任意 .NNN 段，不再写死到 .002）；
  - 顶点坐标统一转到**骨架局部空间**（mesh 世界坐标 → arm.matrix_world⁻¹），不再拿网格局部坐标比骨坐标；
  - 关节过渡带改为**定向管状带**（chain_common.joint_band）：沿 parent→child 骨段折线的弧长
    距关节点 < band_mm，且径向距离 ≤ R（R 由该两骨 live 顶点到折线的 95% 分位自适应）。
    旧版 Z 水平截面在弯曲关节取错区域；改成关节球（到关节点 3D 距离）后，真实粗壮肢体
    皮肤离骨轴 60~180mm，10mm 球里取不到顶点（koharu 实测多数关节 n=0）。定向管状带同时
    解决弯曲关节与深层关节，左右腿同高时由径向 R 互相排除；
  - blend 分母改为**带内全部顶点**，另给 covered_pct（带内被这两段驱动的顶点占比）——
    旧版只在 live 顶点里算 blend，完全没有正确骨驱动的顶点会被排除；
  - 每侧 single_pct 只统计「该侧腿链主导（合计权重>0.5）」的顶点，左右侧不再共用同一份数据；
  - 旧的 `gap`（两骨全局权重和之比）改名 `wratio`，不再冒称几何间隙。

用法: blender -b <x.blend> -P chain_cov.py [-- <x.blend>] [--band-mm 10]
退出码：0 正常；2 存在缺段/空关节带/无腿链顶点。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import bpy, sys, json  # noqa: E402
import numpy as np  # noqa: E402
import chain as CH  # noqa: E402
from chain import chain_common as CC  # noqa: E402
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402

BAND_MM = 10.0


def body():
    # default=None：场景有 MESH 但都没挂 Armature 修改器时返回 None（由 analyze 抛
    # CHAINCOV-NO-MESH → rc2），不再让 max() 空表 ValueError 以 Traceback 形式崩掉
    return pick_largest_skinned_mesh(default=None)


def analyze(ob=None, arm=None, band_mm=BAND_MM):
    """ob=None 时汇总绑定到同一骨架的全部网格（拆分件资产不再只看最大单件）；显式传 ob 只测该件。"""
    if ob is None:
        seed = body()
        if seed is None:
            raise RuntimeError("CHAINCOV-NO-MESH 场景里没有蒙皮网格")
        if arm is None:
            arm = CC.armature_of_mesh(seed)
            if arm is None:
                raise RuntimeError("CHAINCOV-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % seed.name)
        meshes = CC.bound_meshes(arm) or [seed]
        mesh_label = seed.name
    else:
        if arm is None:
            arm = CC.armature_of_mesh(ob)
            if arm is None:
                raise RuntimeError("CHAINCOV-NO-ARM 网格 %s 没有指向骨架的 Armature 修改器" % ob.name)
        meshes = [ob]
        mesh_label = ob.name
    order, W = CC.weight_matrix_multi(meshes)
    col = {n: j for j, n in enumerate(order)}
    pm = CC.parent_map(arm.data.bones)
    co = np.concatenate([CC.mesh_coords_in_space(m, arm) for m in meshes]) * 1000.0   # mm，骨架局部空间
    geo = CC.bone_geo_mm(arm)
    N = len(co)
    out = {"file": bpy.data.filepath.split("/")[-1], "mesh": mesh_label,
           "meshes": [m.name for m in meshes], "verts": N,
           "groups": len(order), "band_mm": band_mm, "sides": {}}
    for side in ("L", "R"):
        segs = CH.full_chain(side, geo, col, parent_of=pm)
        rows = []
        for i in range(len(segs) - 1):
            sa, sb = segs[i], segs[i + 1]
            na, nb = sa["name"], sb["name"]
            ja, jb = sa["gi"], sb["gi"]
            if ja is None or jb is None:
                rows.append(dict(pair=na + "|" + nb, n=0, blend=None, covered_pct=None, live=0,
                                 wratio=None, absent=True, why="缺顶点组"))
                continue
            wa, wb = W[:, ja], W[:, jb]
            ba, bb = arm.data.bones[na], arm.data.bones[nb]
            ha = np.array(ba.head_local[:], dtype=np.float64) * 1000.0
            ta = np.array(ba.tail_local[:], dtype=np.float64) * 1000.0
            hb = np.array(bb.head_local[:], dtype=np.float64) * 1000.0
            tb = np.array(bb.tail_local[:], dtype=np.float64) * 1000.0
            wab = wa + wb
            live = wab > 0.5
            band, R = CC.joint_band(co, ha, ta, hb, tb, live, band_mm)
            nb_band = int(band.sum())
            if nb_band == 0:
                rows.append(dict(pair=na + "|" + nb, n=0, blend=None, covered_pct=None, live=0,
                                 wratio=None, absent=True, why="关节带内无顶点",
                                 band_r_mm=round(R, 1)))
                continue
            both = (np.minimum(wa, wb) > 0.08) & live
            rows.append(dict(pair=na + "|" + nb, joint_mm=[round(float(x), 1) for x in hb], n=nb_band,
                             band_r_mm=round(R, 1),
                             blend=round(float(both[band].mean()) * 100, 1),
                             covered_pct=round(float(live[band].mean()) * 100, 1),
                             live=int(live[band].sum()),
                             wratio=round(float(wa.sum() / max(wb.sum(), 1e-6)), 2)
                             if min(wa.sum(), wb.sum()) > 0 else None,
                             absent=bool(min(wa.sum(), wb.sum()) <= 0)))
        side_cols = [s["gi"] for s in segs if s["gi"] is not None]
        sel = W[:, side_cols].sum(1) > 0.5 if side_cols else np.zeros(N, dtype=bool)
        if sel.any():
            mx = W[sel][:, side_cols].max(1)      # 只看该侧腿链列：不被其它骨组（裙/饰物）稀释
            single_pct = round(float((mx >= 0.95).mean()) * 100, 1)
        else:
            single_pct = None
        out["sides"][side] = dict(segs=[s["name"] for s in segs], rows=rows,
                                  leg_verts=int(sel.sum()), single_pct=single_pct)
    return out


def main():
    a = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    band_mm = BAND_MM
    if "--band-mm" in a:
        i = a.index("--band-mm")
        band_mm = float(a[i + 1])
        a = a[:i] + a[i + 2:]
    if a:
        bpy.ops.wm.open_mainfile(filepath=a[0])
    try:
        out = analyze(band_mm=band_mm)
    except RuntimeError as e:
        print("CHAINJSON FAIL｜%s" % e)
        return 2
    print("CHAINJSON " + json.dumps(out, ensure_ascii=False))
    bad = False
    for s in out["sides"].values():
        if not s["segs"] or not s["leg_verts"] or any(r.get("absent") for r in s["rows"]):
            bad = True
    return 2 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())