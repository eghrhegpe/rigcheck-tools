# AI生成
#!/usr/bin/env python
"""glb_gate.py — glTF 出库闸门（P0）

只读 GLB 二进制，不依赖 Blender / 第三方库（numpy 可选，用于加速权重扫描）。

用法：
    python glb_gate.py <路径或目录> [--out report.json] [--strict] [--all] [--edge-mm 5.0]

判定分三级：
    FAIL  结构级硬错误，引擎里一定是坏的（例如有 JOINTS_0 却没有 skin）
    WARN  可能被某个引擎容忍，但应记录/收敛（例如 >4 骨影响、joint 越界）
    INFO  只做统计，不阻断（面数、材质数、动画名）

退出码：有 FAIL（--strict 时含 WARN）→ 1，否则 0。
"""
from __future__ import annotations
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import read_json  # noqa: E402
from infrastructure.registry import limits as LIM

import argparse
import json
import os
import struct
import sys
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from rigcheck_util import repo_rel, resolve, sha256_of  # noqa: E402  （读数路径单源：仓内一律相对 + 读侧对偶，docs/217）
from core.rig_families import verdict as anatomy_verdict  # noqa: E402  （2026-12-20 下沉 core；无第三方依赖）
from core.rig_families import RIG_FAMILIES_REV  # noqa: E402  （族表判据版本；随读数固化，见 R39-F1）
from core.glbchunk import parse_strict as _parse_strict, read_accessor as _read_accessor, \
    NUM_COMPONENTS as _NUM_COMPONENTS, tri_count as _tri_count, \
    accessor_np  # noqa: E402  （容器+accessor 唯一实现，R9-F5/R16-F7/R19）
from paths_hash import REPO_ROOT, VOLUME_DIST, reports_root  # noqa: E402  报告根/资产库根唯一事实源
from proc_io import write_json  # noqa: E402

try:                    # 头注既定「numpy 可选，用于加速权重扫描」，R14 把这句兑现进实现
    import numpy as _np
except ImportError:
    _np = None

# 面数预算（超出只 WARN，因为不同管线阈值不同；改这里或传参）
VERT_WARN = 200_000
TRIS_WARN = 300_000
# 读数指纹（toollint 规则 16，docs/720）：改判据 = GLB_GATE_REV+1，旧读数靠版本号区分。
GLB_GATE_REV = 1


def parse_glb(path):
    """容器解析已收敛到 glbchunk（R9-F5）。保留函数名：本文件其余调用点不动。

    严格语义（version / declared length 校验）由 glbchunk.parse_strict 保证，
    判据（accessor / 闸门级）仍留在本文件。
    """
    return _parse_strict(path)


def accessor_rows(g, binc, idx):
    """把 accessor 读成 list[tuple]；sparse 返回 None（R16-F7：实现收进 glbchunk）。"""
    return _read_accessor(g, binc, idx)


def _split_verdict_for(path, reports_dir=None):
    """交付件 → 所属资产的拆件闸门结论（docs/818 落差 2）。

    路径形如 `.../rigcheck-dist/<资产>/<服装>/<文件>.glb`，取 `<资产>` 段；
    读 `<reports_dir>/split/<资产>.json` 的 verdict。找不到资产段或报告即返回 (None, None)
    ——「没测过」不等于「过」，但也不该在这里编造红灯（判据只在有读数时成立）。
    """
    parts = Path(path).parts
    if VOLUME_DIST not in parts:
        return None, None
    i = parts.index(VOLUME_DIST)
    if len(parts) <= i + 1:
        return None, None
    asset = parts[i + 1]
    rd = Path(reports_dir) if reports_dir else reports_root()
    rep = rd / "split" / f"{asset}.json"
    if not rep.is_file():
        return None, None
    try:
        v = read_json(rep).get("verdict")
    except Exception:  # noqa: BLE001 - 坏报告当未测，不阻断
        return None, None
    return v, str(rep)


# 版本号写法实测两种：`莲-v22.glb`（连字符）与 `绑定基线v22.glb`（直接跟中文）。
# 只认「非拉丁字母/数字紧邻的 v+数字」，避免误抓 serv/rev 这类词。
_VER_RE = __import__("re").compile(r"(?<![A-Za-z0-9])v(\d+)(?!\d)")


def _is_latest_glb(path):
    """同目录里本件是否是最高版本（没有更高的 -vN/_vN）。无版本号视作唯一件。

    拆件闸门是**资产级**结论；同一资产的 v22…v24 并存时，若逐件都判 FAIL，
    一个资产会把 8 条 FAIL 灌进闸门（12-12 实测莲就是这样），真信号被淹。
    """
    p = Path(path)
    m = _VER_RE.search(p.name)
    if not m:
        return True
    n = int(m.group(1))
    for q in p.parent.glob("*.glb"):
        if q.name == p.name:
            continue
        mm = _VER_RE.search(q.name)
        if mm and int(mm.group(1)) > n:
            return False
    return True


@dataclass
class GlbScanResult:
    """GLB 结构/权重测量事实（不判词）：所有 policy 阶段只消费这里的结果。"""
    total_verts: int = 0
    total_tris: int = 0
    morph: int = 0
    has_j: bool = False
    has_w: bool = False
    has_j1: bool = False
    wsum_bad: int = 0
    zero_w: int = 0
    wsum_min: object = None
    wsum_max: object = None
    max_infl: int = 0
    jmax: int = -1
    prim_with_weight_no_skin: int = 0
    prim_j_no_w: int = 0
    prim_w_no_j: int = 0
    weights_unread: int = 0
    zero_ids: list = field(default_factory=list)
    wsum_ids: list = field(default_factory=list)
    infl_vid: object = None
    joint_names: list = field(default_factory=list)
    bone_mass: Counter = field(default_factory=Counter)


def scan_glb(g, binc, nbytes, rec):
    """一次遍历 primitive 收集结构/权重/包围盒事实，并写入 rec 统计段。"""
    meshes = g.get("meshes", [])
    skins = g.get("skins", [])
    nodes = g.get("nodes", [])
    joint_total = sum(len(s.get("joints", [])) for s in skins)
    rec.update({
        "bytes": nbytes,
        "meshes": len(meshes),
        "primitives": sum(len(m.get("primitives", [])) for m in meshes),
        "materials": len(g.get("materials", [])),
        "images": len(g.get("images", [])),
        "skins": len(skins),
        "joints": joint_total,
        "animations": [a.get("name", f"#{i}") for i, a in enumerate(g.get("animations", []))],
        "extensionsUsed": g.get("extensionsUsed", []),
    })
    st = GlbScanResult()
    bbox_min, bbox_max = None, None
    WHERE_CAP = 64
    if skins:
        st.joint_names = [nodes[i].get("name", f"#{i}") for i in (skins[0].get("joints") or [])
                          if 0 <= i < len(nodes)]
    for m in meshes:
        for p in m.get("primitives", []):
            at = p.get("attributes", {})
            vert_base = st.total_verts
            st.morph += len(p.get("targets") or [])
            if "POSITION" in at:
                acc = g["accessors"][at["POSITION"]]
                st.total_verts += acc.get("count", 0)
                mn, mx = acc.get("min"), acc.get("max")
                if mn and mx:
                    if bbox_min is None:
                        bbox_min, bbox_max = [1e9, 1e9, 1e9], [-1e9, -1e9, -1e9]
                    for i in (0, 1, 2):
                        bbox_min[i] = min(bbox_min[i], mn[i])
                        bbox_max[i] = max(bbox_max[i], mx[i])
            if "JOINTS_1" in at or "WEIGHTS_1" in at:
                st.has_j1 = True
            if "JOINTS_0" in at:
                st.has_j = True
            if "WEIGHTS_0" in at:
                st.has_w = True
            if "JOINTS_0" in at and "WEIGHTS_0" not in at:
                st.prim_j_no_w += 1
            if "WEIGHTS_0" in at and "JOINTS_0" not in at:
                st.prim_w_no_j += 1
            if ("JOINTS_0" in at or "WEIGHTS_0" in at) and not skins:
                st.prim_with_weight_no_skin += 1
            fast_j = (accessor_np(g, binc, at["JOINTS_0"])
                      if "JOINTS_0" in at and binc is not None else None)
            if "WEIGHTS_0" in at and binc is not None:
                fast_w = accessor_np(g, binc, at["WEIGHTS_0"])
                if fast_w is not None:
                    cnt_n, ncomp = fast_w.shape
                    if cnt_n:
                        w64 = fast_w.astype(_np.float64, copy=False)
                        ssum = _np.zeros(cnt_n)
                        for k in range(ncomp):
                            ssum += w64[:, k]
                        w1 = at.get("WEIGHTS_1")
                        if w1 and binc is not None:
                            fw1 = accessor_np(g, binc, w1)
                            if fw1 is not None and fw1.size:
                                n1 = min(cnt_n, fw1.shape[0])
                                ssum[:n1] += fw1[:n1].astype(_np.float64).sum(axis=1)
                        fmin, fmax = float(ssum.min()), float(ssum.max())
                        st.wsum_min = fmin if st.wsum_min is None else min(st.wsum_min, fmin)
                        st.wsum_max = fmax if st.wsum_max is None else max(st.wsum_max, fmax)
                        st.wsum_bad += int(_np.count_nonzero(_np.abs(ssum - 1.0) > 0.01))
                        st.zero_w += int(_np.count_nonzero(ssum < 1e-6))
                        if len(st.zero_ids) < WHERE_CAP:
                            st.zero_ids.extend(int(vert_base + i)
                                               for i in _np.flatnonzero(ssum < 1e-6)[:WHERE_CAP - len(st.zero_ids)])
                        if len(st.wsum_ids) < WHERE_CAP:
                            st.wsum_ids.extend(int(vert_base + i) for i in
                                               _np.flatnonzero(_np.abs(ssum - 1.0) > 0.01)[:WHERE_CAP - len(st.wsum_ids)])
                        row_infl = _np.count_nonzero(w64 > 1e-6, axis=1)
                        if int(row_infl.max()) > st.max_infl:
                            st.infl_vid = int(vert_base + int(row_infl.argmax()))
                        st.max_infl = max(st.max_infl, int(row_infl.max()))
                        if st.joint_names and fast_j is not None:
                            nrow = min(cnt_n, fast_j.shape[0])
                            if nrow:
                                jf = fast_j[:nrow].astype(_np.int64, copy=False)
                                wt = w64[:nrow]
                                mask = (wt > 1e-5) & (jf >= 0) & (jf < len(st.joint_names))
                                sel = jf[mask]
                                if sel.size:
                                    bsum = _np.bincount(sel, weights=wt[mask],
                                                        minlength=len(st.joint_names))
                                    for ji in _np.flatnonzero(bsum):
                                        st.bone_mass[st.joint_names[int(ji)]] += float(bsum[int(ji)])
                else:
                    rows = accessor_rows(g, binc, at["WEIGHTS_0"])
                    if rows is None:
                        st.weights_unread += 1
                    jrows = (accessor_rows(g, binc, at["JOINTS_0"])
                             if "JOINTS_0" in at else None)
                    if rows:
                        for ri, row in enumerate(rows):
                            ssum = sum(row)
                            st.wsum_min = ssum if st.wsum_min is None else min(st.wsum_min, ssum)
                            st.wsum_max = ssum if st.wsum_max is None else max(st.wsum_max, ssum)
                            if abs(ssum - 1.0) > 0.01:
                                st.wsum_bad += 1
                                if len(st.wsum_ids) < WHERE_CAP:
                                    st.wsum_ids.append(vert_base + ri)
                            if ssum < 1e-6:
                                st.zero_w += 1
                                if len(st.zero_ids) < WHERE_CAP:
                                    st.zero_ids.append(vert_base + ri)
                            n_infl = sum(1 for x in row if x > 1e-6)
                            if n_infl > st.max_infl:
                                st.max_infl, st.infl_vid = n_infl, vert_base + ri
                            if jrows and ri < len(jrows) and st.joint_names:
                                for ji, wv in zip(jrows[ri], row):
                                    if wv > 1e-5 and 0 <= ji < len(st.joint_names):
                                        st.bone_mass[st.joint_names[ji]] += wv
            if "JOINTS_0" in at and binc is not None:
                if fast_j is not None:
                    if fast_j.size:
                        st.jmax = max(st.jmax, int(fast_j.max()))
                else:
                    rows = accessor_rows(g, binc, at["JOINTS_0"])
                    if rows:
                        for row in rows:
                            st.jmax = max(st.jmax, max(row))
    st.total_tris = _tri_count(g)
    rec.update({
        "vertices": st.total_verts,
        "triangles": st.total_tris,
        "morph_targets": st.morph,
        "has_JOINTS_0": st.has_j,
        "has_WEIGHTS_0": st.has_w,
        "has_JOINTS_1": st.has_j1,
        "primitives_j_no_w": st.prim_j_no_w,
        "primitives_w_no_j": st.prim_w_no_j,
        "max_influences": st.max_infl,
        "joint_index_max": st.jmax,
    })
    if st.wsum_min is not None:
        rec["weight_sum_range"] = [round(st.wsum_min, 6), round(st.wsum_max, 6)]
        rec["weight_sum_bad_rows"] = st.wsum_bad
        rec["unweighted_vertices"] = st.zero_w
    if bbox_min and bbox_max:
        rec["bbox"] = {"min": [round(v, 4) for v in bbox_min], "max": [round(v, 4) for v in bbox_max]}
        rec["height"] = round(bbox_max[1] - bbox_min[1], 4)
        rec["up_extent"] = [round(bbox_max[i] - bbox_min[i], 4) for i in range(3)]
    return st


def apply_structure_findings(rec, add, g, st):
    """结构/权重/预算判定：消费 GlbScanResult，不重新遍历 primitive。"""
    skins = g.get("skins", [])
    joint_total = sum(len(s.get("joints", [])) for s in skins)
    if LIM.over("glb_gate", "multi_skin", len(skins)):
        add("WARN", "MULTI_SKIN_ANATOMY",
            f"{len(skins)} 个 skin：权重解剖只按第一个 skin 的 joint 调色板记名，"
            "其余 skin 的权重会被漏记或错记到同名索引")
    if st.weights_unread:
        add("WARN", "WEIGHTS_SPARSE_SKIPPED",
            f"{st.weights_unread} 个 primitive 的 WEIGHTS_0 是 sparse accessor，权重扫描已跳过："
            "本报告的 weight_sum / unweighted / anatomy 段不覆盖这些 primitive")
    if st.prim_with_weight_no_skin:
        add("FAIL", "RIG_NO_SKIN",
            f"{st.prim_with_weight_no_skin} 个 primitive 带 JOINTS_0/WEIGHTS_0，但文件里没有 skin —— "
            "权重存在、骨架未绑定，引擎会当静态网格")
    if st.prim_j_no_w:
        add("FAIL", "RIG_NO_WEIGHTS",
            f"{st.prim_j_no_w} 个 primitive 有 JOINTS_0 但没有 WEIGHTS_0（逐 primitive 判）")
    elif st.has_j and not st.has_w:
        add("FAIL", "RIG_NO_WEIGHTS", "有 JOINTS_0 但没有 WEIGHTS_0")
    if st.prim_w_no_j:
        add("FAIL", "RIG_NO_JOINTS",
            f"{st.prim_w_no_j} 个 primitive 有 WEIGHTS_0 但没有 JOINTS_0（逐 primitive 判）")
    elif st.has_w and not st.has_j:
        add("FAIL", "RIG_NO_JOINTS", "有 WEIGHTS_0 但没有 JOINTS_0")
    if skins and joint_total == 0:
        add("FAIL", "RIG_EMPTY_SKIN", "skin 存在但 joints 为空")
    if skins and st.jmax >= joint_total:
        add("FAIL", "JOINT_INDEX_OOR",
            f"JOINTS_0 里出现索引 {st.jmax}，但 skin 只有 {joint_total} 个 joints",
            {"joint": int(st.jmax)})
    if st.zero_w:
        add("FAIL", "UNWEIGHTED_VERTS", f"{st.zero_w} 个顶点权重全 0（会被甩到原点）",
            {"verts": st.zero_ids, "count": st.zero_w})
    if st.wsum_bad:
        add("FAIL", "WEIGHT_SUM", f"{st.wsum_bad} 行权重和偏离 1.0 超过 0.01",
            {"rows": st.wsum_ids, "count": st.wsum_bad})
    if st.has_j1:
        add("WARN", "JOINTS_1",
            "存在 JOINTS_1/WEIGHTS_1（>4 骨影响）：规范允许（每组 JOINT_n/WEIGHT_n 限 4，可多组），"
            "但导入/运行支持不一——glTFast/UE Interchange 截断到 4，Godot 丢弃第二组；"
            "当前交付链路按 4，多组只为探针留档")
    if LIM.over("glb_gate", "influences", st.max_infl):
        add("WARN", "MAX_INFLUENCES", f"单顶点最多 {st.max_infl} 骨影响（目标 ≤4）",
            {"verts": [st.infl_vid], "count": 1} if st.infl_vid is not None else None)
    if LIM.over("glb_gate", "joints", joint_total):
        add("WARN", "JOINT_PALETTE",
            f"skin 声明 {joint_total} 个 joint，超过 Unity 单 mesh 的 256 上限（多数是空骨）")
    if st.total_verts > VERT_WARN:
        add("INFO", "VERT_BUDGET", f"{st.total_verts:,} 顶点，超过实时预算参考线 {VERT_WARN:,}")
    if st.total_tris > TRIS_WARN:
        add("INFO", "TRI_BUDGET", f"{st.total_tris:,} 三角面，超过实时预算参考线 {TRIS_WARN:,}")
    if skins and not g.get("animations"):
        add("INFO", "NO_ANIM", "有骨架但无动画（静态绑定交付，正常）")
    if not skins:
        add("INFO", "STATIC_ONLY", "无 skin：静态网格")
        rec["skinned"] = False
        add("INFO", "ASSET_NOT_DELIVERED", "无蒙皮：素材件（未进绑定线），非交付件")
    else:
        rec["skinned"] = True


def apply_split_findings(rec, add, path, reports_dir=None):
    split_v, split_src = _split_verdict_for(path, reports_dir)
    if split_v:
        rec["split"] = {"verdict": split_v, "src": split_src}
        if split_v in ("SPLIT_FAIL", "SPLIT_FAIL_REGEN", "MONOLITH"):
            if _is_latest_glb(path):
                add("FAIL", "SPLIT_NOT_ACCEPTED",
                    f"拆件闸门判 {split_v}（{os.path.basename(split_src)}）——拆件未过不得交付，见 docs/818")
            else:
                add("INFO", "SPLIT_HISTORICAL",
                    f"历史版本；该资产拆件判 {split_v}，已在最新件上计 FAIL（{os.path.basename(split_src)}）")


def scan_animation_keys(g):
    anim_keys = []
    for i, a in enumerate(g.get("animations", [])):
        mx = 0
        for ch in a.get("channels", []):
            smp = a.get("samplers", [])[ch.get("sampler", 0)] if a.get("samplers") else None
            if not smp:
                continue
            mx = max(mx, g["accessors"][smp["input"]].get("count", 0))
        anim_keys.append({"name": a.get("name", f"#{i}"), "channels": len(a.get("channels", [])),
                          "max_keys": mx})
    return anim_keys


def apply_animation_findings(rec, add, g):
    anim_keys = scan_animation_keys(g)
    if anim_keys:
        rec["anim_keys"] = anim_keys
        dead = [x for x in anim_keys if LIM.over("glb_gate", "anim_keys", x["max_keys"])]
        if dead:
            add("FAIL", "ANIM_CONSTANT",
                "；".join(f"{x['name']}（{x['channels']} 通道全 ≤2 帧）" for x in dead)
                + " —— 常量动作，引擎里不会动。修：重导出前把该骨架所有 pose bone "
                  "rotation_mode 设成 QUATERNION（四元数键在欧拉骨上会被静默忽略），"
                  "见 docs/133")


def apply_anatomy_findings(rec, add, st):
    if st.bone_mass:
        total_mass = sum(st.bone_mass.values())
        anat = anatomy_verdict(dict(st.bone_mass), names=st.joint_names)
        rec["anatomy"] = {
            "verdict": anat["verdict"],
            "flags": anat["flags"],
            "bones_weighted": len(st.bone_mass),
            "families": [r for r in anat["families"] if r["own_pct"] or r["helper_pct"]],
            "top_bones": [{"bone": b, "pct": round(100 * w / total_mass, 2)}
                          for b, w in st.bone_mass.most_common(5)],
        }
        for f in anat["findings"]:
            lvl, code, msg = f[0], f[1], f[2]
            add(lvl, code, msg, f[3] if len(f) > 3 else None)


def gate(path, edge_mm=0.0, reports_dir=None):
    """交付门禁入口：解析 → 测量事实 → 各判定阶段 → 汇总判词。"""
    rec = {"file": repo_rel(path), "src_sha256": sha256_of(path, short=16), "findings": []}
    try:
        g, binc, nbytes = parse_glb(path)
    except Exception as e:  # noqa: BLE001 - 结构坏了就是 FAIL
        rec["findings"].append({"level": "FAIL", "code": "PARSE", "msg": str(e)})
        rec["verdict"] = "FAIL"
        return rec

    def add(level, code, msg, where=None):
        f = {"level": level, "code": code, "msg": msg}
        if where:
            f["where"] = where
        rec["findings"].append(f)

    try:
        st = scan_glb(g, binc, nbytes, rec)
    except Exception as e:  # noqa: BLE001 - 非法 accessor/属性结构按解析失败报告
        rec["findings"].append({"level": "FAIL", "code": "PARSE", "msg": str(e)})
        rec["verdict"] = "FAIL"
        return rec
    apply_structure_findings(rec, add, g, st)
    apply_split_findings(rec, add, path, reports_dir)
    apply_animation_findings(rec, add, g)
    apply_anatomy_findings(rec, add, st)
    levels = {f["level"] for f in rec["findings"]}
    rec["verdict"] = "FAIL" if "FAIL" in levels else ("WARN" if "WARN" in levels else "PASS")
    return rec


def main(argv=None):
    ap = argparse.ArgumentParser(description="glTF 出库闸门")
    ap.add_argument("path", help="GLB 文件或目录（递归）")
    ap.add_argument("--out", help="报告 JSON 路径")
    ap.add_argument("--strict", action="store_true", help="WARN 也算失败")
    ap.add_argument("--all", action="store_true",
                    help="目录模式扫真实全树（含 _rigcheck/upstream 等非资产区）；默认只扫资产目录，见 docs/191")
    ap.add_argument("--quiet", action="store_true", help="不打印逐文件明细")
    args = ap.parse_args(argv)

    targets = []
    zone_split = False
    if os.path.isdir(args.path):
        # R16 范围口径：「整棵树结构闸门」= 全部**交付资产目录**。实测非资产区
        # （_rigcheck/reports 的实验副本、_rigcheck/legacy、upstream 脚手架、_animlib）
        # 混进 8 条记录、4 个 FAIL，淹掉真闸门信号。判据直接复用 status_scan._is_asset_dir
        # （单源，别抄第二份）；仅当扫描根 == 仓库根时过滤——调用方显式指到子目录
        # 说明就是要看那块（--all 同义恢复）。单文件模式永不受影响。
        repo_root = str(REPO_ROOT)
        roots = None
        if not args.all and os.path.samefile(os.path.abspath(args.path), repo_root):
            from pathlib import Path as _P
            from infrastructure.registry.status_scan import _is_asset_dir
            roots = [d for d in sorted(_P(repo_root).iterdir())
                     if d.is_dir() and not d.name.startswith(("_", ".")) and _is_asset_dir(d)]
            print(f"范围：{len(roots)} 个资产目录（非资产区已排除，--all 扫真实全树）")
        # R17 素材分区：目录模式（非 --all）把「生成源件」另列素材——路径任一目录段命中
        # is_model_dir_name（layout/空目录红旗/指针正则共用的同一词表，含 生成源（…）、
        # obj…模型、模型输出 等命名）。素材照扫描、照进 records，但不计判定：
        # Tripo 原始件 TWIST_FED 是生成侧已知事实（100-AUTORIG「骨架是负担」线），
        # 计入交付判定只会淹信号；要看它没过闸，跑单件或 --all 就是。
        zone_split = not args.all
        for base in (roots if roots is not None else [args.path]):
            for dp, _dn, fn in os.walk(base):
                for f in fn:
                    if not f.lower().endswith(".glb"):
                        continue
                    # 全树扫描跳过中间件（AGENTS：dbg_*/diag_* 不进交付目录，
                    # 也不该进闸门统计——7 个 dbg FAIL 会淹掉真 FAIL）
                    if f.startswith(("dbg_", "diag_")) or ".work" in dp.split(os.sep):
                        continue
                    targets.append(os.path.join(dp, f))
    else:
        targets.append(args.path)

    records = [gate(t) for t in sorted(targets)]
    if zone_split:
        from infrastructure.registry.status_scan import is_model_dir_name
        for r in records:
            segs = str(resolve(r["file"]).parent).split(os.sep)
            r["zone"] = "source" if any(is_model_dir_name(s) for s in segs) else "delivery"
            r["counted"] = r["zone"] != "source"
    else:
        # 单文件 / --all：调用方要的就是逐件真实判定，素材照常计
        for r in records:
            r["counted"] = True

    counts = {"PASS": 0, "WARN": 0, "FAIL": 0}
    counts_source = {"PASS": 0, "WARN": 0, "FAIL": 0}
    for r in records:
        (counts if r.get("counted", True) else counts_source)[r["verdict"]] += 1
        if not args.quiet:
            flags = ",".join(f["code"] for f in r["findings"] if f["level"] != "INFO") or "-"
            tag = "" if r.get("counted", True) else "  [素材]"
            print(f'{r["verdict"]:4}  {flags:28}  {os.path.basename(r["file"])}{tag}')

    line = f"\n{len(records)} 个 GLB → PASS {counts['PASS']} / WARN {counts['WARN']} / FAIL {counts['FAIL']}"
    n_src = sum(counts_source.values())
    if n_src:
        line += (f"（素材 {n_src} 条不计判定：PASS {counts_source['PASS']} / "
                 f"WARN {counts_source['WARN']} / FAIL {counts_source['FAIL']}）")
    print(line)
    fails = [r for r in records if r["verdict"] == "FAIL"]
    for r in fails:
        tag = "" if r.get("counted", True) else "（素材，不计判定）"
        print(f"\n[FAIL] {r['file']}{tag}")
        for f in r["findings"]:
            if f["level"] == "FAIL":
                print(f"  - {f['code']}: {f['msg']}")

    report = {
        "generated": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "root": repo_rel(args.path),
        # 读数指纹（toollint 规则 16，docs/720）：单件扫描给 src_sha256，目录扫描给
        # src_sha256_list（同前缀即满足契约）；records 里逐件还带自己的 src_sha256。
        # 改判据 = GLB_GATE_REV+1（mtime 门控下旧读数不重算的病根防线）。
        "tool_rev": GLB_GATE_REV,
        # 判据侧依赖的版本（R39-F1）：本文件的判据不全在这一份里——族表判词在 rig_families.py，
        # 那份一改（CORE / EMPTY_CHAIN / TOO_DOMINANT_PCT），同一份字节就会拿到另一套结论。
        # 冻结读数里没有它 ⇒ 判据漂移查不出来。抄进 asset.json 的 checks.glb_gate.rule_deps。
        "rule_deps": {"rig_families": RIG_FAMILIES_REV},
        **({"src_sha256": sha256_of(args.path, short=16)}
           if os.path.isfile(args.path) else
           {"src_sha256_list": [r.get("src_sha256") for r in records]}),
        "counts": counts,
        "counts_source": counts_source,
        "records": records,
    }
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        write_json(args.out, report, indent=1)
        print(f"report → {args.out}")

    bad = counts["FAIL"] or (counts["WARN"] and args.strict)
    return 1 if bad else 0


if __name__ == "__main__":
    import os as _os, sys as _sys
    from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # GBK 控制台/管道下 print ✓⚠→ 会抛 UnicodeEncodeError（docs/143 修复 #6）
    sys.exit(main())
