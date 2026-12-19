# -*- coding: utf-8 -*-
"""mesh_topo_gate.py — 白模拓扑准入（第 49 块校准后的口径）

判据只有一条设阈：**臂-裙同壳边密度**（臂/手顶点与腿/裙顶点直接相邻的同壳边数 / 千顶点）。
阈值来自全库 14 件 + 1 件人工作者参照的分布，不是从单件搬：
    p50 0.23 / p75 4.85 / p90 6.91 / max 29.2（茉子制服）；参照件 0

分档：
    红   dens > 10 且 edges >= 100   → REJECT_TOPO(8)，除非在 KNOWN_LIMIT 台账里
    黄   3 < dens <= 10              → 警告 TOPO_ARMSKIRT_YELLOW，须人工看 strain
    绿   dens <= 3                   → 放行

另外三项只留档、不设阈（各有反例）：
    连通块数       —— 单壳件与小碎壳件都正常（小春私服 1 块、茉子 41 块）
    硬非流形       —— 非流形 − 边界；莲常服 374 仍可热绑，故只作 HEAT 提示
    边界边         —— 人工作者参照件 34,581 条，是库内件的 15–43 倍，不构成缺陷
    跨侧腿同壳边   —— 不分段时判别力差（小春私服 522 条而 40mm 仅 1.04）；
                      按骨段分层后 foot↔foot 级判别力很强（丛雨私服 33 条 → 16.13mm，
                      丛雨制服 11 条 → 4.47mm，其余 13 件 0 条）。该位以 xside_foot 留档，
                      阈值待样本扩到 n≥6 再定，暂不进判档。

KNOWN_LIMIT 台账：known_limits.json，按 blend 文件名登记已判决件与其依据块号。
已判决件再红一次会把闸变成噪声（第 45 块「6 红压到 2 红」的同一精神）。
"""
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from proc_io import read_json  # noqa: E402
from paths_hash import md5_of  # noqa: E402
from core.cli import payload as _argv  # noqa: E402
import bpy
import bmesh
import json
import os
from pathlib import Path
from core.scene_boot import pick_largest_skinned_mesh  # noqa: E402

HERE = Path(__file__).resolve().parent.parent
REGISTRY = HERE / "known_limits.json"

RED_DENS, RED_EDGES = 10.0, 100
YELLOW_DENS = 3.0

# 判档口径：臂侧只认 forearm —— 这正是第 49 块拟合 10/3 阈所用的口径，不得改宽。
ARM_PREFIX = ("forearm",)
# 宽口径（含 hand/palm/thumb）只留档、不参与判档：它会把单手件的裙-手接触边也算进来。
ARM_WIDE = ("forearm", "hand", "palm", "thumb", "f_")
LEG_PREFIX = ("thigh", "shin", "pelvis")


def _side(name):
    if ".L" in name:
        return "L"
    if ".R" in name:
        return "R"
    return "C"


def _kind(name):
    return any(k in name for k in ARM_PREFIX), any(k in name for k in LEG_PREFIX)


def _seg(name):
    n = name.lower()
    for k in ("toe", "foot", "shin", "calf", "thigh", "pelvis", "hip"):
        if k in n:
            return "foot" if k in ("toe", "foot") else k
    return "other"


def _kind_wide(name):
    return any(k in name for k in ARM_WIDE), any(k in name for k in LEG_PREFIX)


def metrics(ob):
    """在已打开的 blend 上算拓扑四项 + 臂-裙同壳边密度。纯只读。"""
    me = ob.data
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    comps = []
    seen = set()
    for v in bm.verts:
        if v.index in seen:
            continue
        stack = [v]
        seen.add(v.index)
        cur = []
        while stack:
            x = stack.pop()
            cur.append(x.index)
            for e in x.link_edges:
                o = e.other_vert(x)
                if o.index not in seen:
                    seen.add(o.index)
                    stack.append(o)
        comps.append(cur)

    nonman = sum(1 for e in bm.edges if not e.is_manifold)
    boundary = sum(1 for e in bm.edges if e.is_boundary)

    names = [g.name for g in ob.vertex_groups]
    top = [names[max(v.groups, key=lambda g: g.weight).group] if v.groups else "" for v in me.vertices]

    armskirt = armskirt_wide = crossleg = xside_foot = 0
    for e in bm.edges:
        a, b = e.verts[0].index, e.verts[1].index
        ta, tb = top[a], top[b]
        arm_a, leg_a = _kind(ta)
        arm_b, leg_b = _kind(tb)
        if (arm_a and leg_b) or (arm_b and leg_a):
            armskirt += 1
        wa, _ = _kind_wide(ta)
        wb, _ = _kind_wide(tb)
        if (wa and leg_b) or (wb and leg_a):
            armskirt_wide += 1
        if leg_a and leg_b and _side(ta) != _side(tb) and "C" not in (_side(ta), _side(tb)):
            crossleg += 1
        # foot 级跨侧边独立判：原 crossleg 口径不含 foot/toe（第49块口径，须保持可比）
        if _side(ta) and _side(tb) and _side(ta) != _side(tb) \
                and _seg(ta) == "foot" and _seg(tb) == "foot":
            xside_foot += 1
    bm.free()

    n = max(len(me.vertices), 1)
    return dict(verts=len(me.vertices), comps=len(comps),
                comp_top=max((len(c) for c in comps), default=0),
                single_shell=(len(comps) == 1),
                nonman=nonman, boundary=boundary, hard_nonman=nonman - boundary,
                crossleg=crossleg, xside_foot=xside_foot,
                armskirt=armskirt, armskirt_wide=armskirt_wide,
                dens=round(armskirt / n * 1000, 2))


def load_registry():
    if REGISTRY.exists():
        try:
            return read_json(REGISTRY)
        except Exception:
            return {}
    return {}


def classify(m, blend_name):
    """返回 band / code / 台账命中。blend_name 用文件名（不带目录）。"""
    reg = load_registry().get(blend_name)
    if m["dens"] > RED_DENS and m["armskirt"] >= RED_EDGES:
        band = "red"
        code = 8
    elif m["dens"] > YELLOW_DENS:
        band = "yellow"
        code = 0
    else:
        band = "green"
        code = 0
    return dict(band=band, code=code, known_limit=reg, dens=m["dens"],
                armskirt=m["armskirt"], single_shell=m["single_shell"])


def for_open_scene():
    """当前已打开场景里的主蒙皮件 + 分档。须在 blender 进程内调用。"""
    ob = pick_largest_skinned_mesh(default=None)
    if ob is None:
        return dict(err="NO_SKINNED_MESH")
    m = metrics(ob)
    name = os.path.basename(bpy.data.filepath)
    out = dict(m)
    out.update(classify(m, name))
    out["object"] = ob.name
    # 件是会变的（并行重绑线会覆盖 blend），读数必须带件指纹，否则下次复核对不上
    try:
        p = Path(bpy.data.filepath)
        out["md5"] = md5_of(p, short=10)
        out["mtime"] = __import__("time").strftime("%m-%d %H:%M", __import__("time").localtime(p.stat().st_mtime))
    except Exception:
        out["md5"] = None
    return out


if __name__ == "__main__":
    import sys
    argv = _argv()
    if argv:
        bpy.ops.wm.open_mainfile(filepath=argv[0])
    print("TOPOGATE " + json.dumps(for_open_scene(), ensure_ascii=False))
