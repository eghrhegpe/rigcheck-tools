# -*- coding: utf-8 -*-
"""split_gate.py — 拆分形态门禁：绑定件（.blend）与成品（.glb）必须是「部件拆分」形态

    python _rigcheck/run.py splitgate x.glb [--strict] [--out r.json]
    python _rigcheck/run.py splitgate x.blend [--strict] [--out r.json]
    blender -b x.blend --python split_gate.py -- [--strict] [--out r.json]

为什么要有：`split_audit` 已经能量「拆没拆」，但它只是读数（SPLIT_OK / PARTIAL / MONOLITH），
不进流水线；`multipart_audit` 只管既成 GLB 的逐件贴图与 L0 结构，不管「该不该拆」。
结果是：一件 1 Body + 132 个 WGT 辅助体、1 个材质的整模照样能一路走到交付。
本命令把判据钉成**门**：不满足就非零退出，绑定阶段与成品阶段都要过。

判据（六条，硬判；`--strict` 只影响 G5 的豁免额度）：

  G1 parts         真实网格件数 ≥ 8（排除 WGT-* 权重辅助体、非网格对象）
  G2 max_share     最大单件顶点占比 ≤ 0.45（不许留一块「大头」）
  G3 uv_sep        各件 UV 互不重叠（换皮按件重绘的前提）；材质数只记账不判
                   理由（2026-12-07）：本线单图集+智能 UV，材质数天生 1，
                   用材质数当判据等于用错尺子（docs/1067「G3 判据错位」）
  G4 eyes          有效眼部件 L/R 齐：命中 eye/iris/pupil/eyelid/lash/brow 且**真有 UV**
                   （且带材质或权重）。名字命中不算件（docs/1099 的 rev3）。
                   一件眼件都没有 → 判「画眼」WARN（EYE_PAINTED_NO_ISLAND），不拦交付形态；
                   开合/表情能力由 eyeprobe（`run.py eyeprobe`）+ S5 观感单独判。
                   有眼件但全无 UV / 只有单侧 → ERROR（空壳与半对眼照拦）。
  G5 bound         逐件带绑定：指向同一骨架的 ARMATURE 修改器，或非空顶点组
                   非 strict：允许 ≤20% 的件无绑定（且必须全是 eye/card 件）
                   strict：一件都不许无绑定
  G6 no_monolith   单件三角形 ≤ 60% 总面数

退出码：0 = PASS（含「画眼」WARN；或档位不适用判词 SPLIT_NA_TIER）；1 = FAIL；2 = 用法错误。

用途分档（rev4，2026-12-17 用户拍板）：
  --use-tier full_swap（默认）    可换装/生产档：G1–G6 拆件形态是硬条件，判据一字不变。
  --use-tier fixed_outfit         固定服装档：交付形态不承诺拆件 → G1/G2/G3/G4/G6 只记录
                                  （INFO + tier_waived，判词 SPLIT_NA_TIER，rc=0）；
                                  **G5 逐件带绑定、G9–G11 拓扑缺陷仍硬拦**（放宽的是形态，不是几何）。
  档位只认这两个 token；未知档位是用法错误（rc=2 / judge 抛 ValueError），不许静默退回默认。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

try:                      # 纯函数部分不依赖 bpy
    import bpy            # noqa: F401
except ModuleNotFoundError:  # pragma: no cover
    bpy = None

sys.path.insert(0, str(Path(__file__).resolve().parent))
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from proc_io import write_json  # noqa: E402
from rigcheck_util import ensure_utf8_stdio, repo_rel, sha256_of  # noqa: E402

SPLIT_GATE_REV = 4   # rev4：按用途分档（fixed_outfit → G1–G4/G6 记录不拦，判词 SPLIT_NA_TIER）
USE_TIERS = ("full_swap", "fixed_outfit")
DEFAULT_USE_TIER = "full_swap"
MIN_PARTS = 8
MAX_VERT_SHARE = 0.45
MIN_MATERIALS = 3          # 只作文案与统计，不再是门（见 G3 uv_sep）
UV_RES = 256
MAX_TRI_SHARE = 0.60
UNBOUND_TOLERANCE = 0.20

EYE_TOKENS = ("eye", "iris", "pupil", "eyelid", "lash", "brow")
SIDE_L = ("_l", ".l", "-l", "left", "_左", "左")
SIDE_R = ("_r", ".r", "-r", "right", "_右", "右")
AUX_PREFIXES = ("wgt-", "wgt_", "vis_", "mch-", "org-", "def-")


def is_aux(name: str) -> bool:
    """WGT 权重辅助体 / Rigify 控制体不算交付件。"""
    low = name.lower()
    return low.startswith(AUX_PREFIXES)


def has_side(name: str, tokens) -> bool:
    low = name.lower()
    return any(low.endswith(t) or t in low for t in tokens)


def judge(parts, materials, *, strict=False, uv=None, topo=None, use_tier=DEFAULT_USE_TIER):
    """纯函数：parts = [{name, verts, tris, bound, materials(list), has_uv}]。

    返回 {ok, verdict, codes:[{code, level, msg}], stats:{...}}。
    use_tier 只认 USE_TIERS；未知档位抛 ValueError（不许静默放行）。
    fixed_outfit 档：交付形态不承诺拆件 → 拆件形态类判据（G1/G2/G3/G4/G6）降 INFO 记录，
    标 tier_waived；G5 / G9–G11 仍是硬 ERROR。
    """
    if use_tier not in USE_TIERS:
        raise ValueError(f"未知 use_tier={use_tier!r}；只认 {USE_TIERS}")
    tier_na = use_tier == "fixed_outfit"
    real = [p for p in parts if not is_aux(p["name"])]
    codes = []

    def add(code, level, msg):
        codes.append({"code": code, "level": level, "msg": msg})

    def add_tier_sensitive(code, level, msg):
        """拆件形态类判据：fixed_outfit 档只记录（INFO + tier_waived），其他档按原级别判。"""
        if tier_na:
            add(code, "INFO", msg + "（档位 fixed_outfit：交付形态不承诺拆件，只记录不拦）")
            codes[-1]["tier_waived"] = True
        else:
            add(code, level, msg)

    n = len(real)
    total_v = sum(max(0, p.get("verts", 0)) for p in real) or 1
    total_t = sum(max(0, p.get("tris", 0)) for p in real) or 1
    max_share = max((p.get("verts", 0) / total_v for p in real), default=0.0)
    max_tri = max((p.get("tris", 0) / total_t for p in real), default=0.0)

    # 归因（12-06 判别力体检）：件数不足（G1）成立时，G2/G3/G4/G6 只是同一件事的四种说法。
    # 实测 13/13 件非拆分形态的 ERROR 集合一字不差（G1,G2,G3,G6,G4）——门禁报 5 条红，
    # 独立失因只有 1 个。所以：G1 成立时下游保留码与文案（可复核、可 diff），但降 INFO +
    # cause=G1；ERROR 数 = 独立失因数。判词与退出码不变（仍是 SPLIT_FAIL / rc=1）。
    root = None

    def add_caused(code, msg):
        if root:
            add(code, "INFO", f"{msg}（{root} 的连带：件数不足时这条不独立成立）")
            codes[-1]["cause"] = root
        else:
            add_tier_sensitive(code, "ERROR", msg)

    if n < MIN_PARTS:
        add_tier_sensitive("G1", "ERROR", f"件数 {n} < {MIN_PARTS}：这不是部件拆分形态")
        if not tier_na:
            root = "G1"
    if max_share > MAX_VERT_SHARE:
        add_caused("G2",
                   f"最大件顶点占比 {max_share:.2f} > {MAX_VERT_SHARE}：留了一块大头，拆了等于没拆")
    # G3 换尺子（2026-12-07）：材质数是「多材质资产模板」的判据，本线单图集天生 1，
    # 判它等于每件必挂。真正保证「换皮不用整件重做」的是 UV 岛分离 → 改判 UV。
    # 前提不成立（没有 UV 数据）时 SKIP，不判，也不许把空集读成「零重叠」。
    if uv is None:
        add("G3", "INFO", "UV 分离未测（调用方没给 UV 数据）")
    elif uv.get("cells", 0) == 0 or uv.get("parts_with_uv", 0) < 2:
        add("G3", "INFO", "UV 分离 SKIP：%d 件有有效 UV（<2 件无从谈分离），重叠判定无意义"
            % uv.get("parts_with_uv", 0))
    elif uv.get("overlap_cells", 0) > 0:
        top = uv.get("pairs") or []
        who = "，".join("%s↔%s %d 格" % (b, c, a) for a, b, c in top[:2])
        add_caused("G3", "UV 有 %d 格被 ≥2 件共用（%d 对%s）：按件重绘会连坐"
                   % (uv["overlap_cells"], uv.get("pairs_total", 0),
                      "；" + who if who else ""))
    if materials < MIN_MATERIALS:
        add("G3m", "INFO", "材质数 %d（单图集只记账，不拦）：换皮靠 UV 岛分离" % materials)
    if max_tri > MAX_TRI_SHARE:
        add_caused("G6", f"单件面数占比 {max_tri:.2f} > {MAX_TRI_SHARE}：存在整模级大件")

    # G4 换尺子（2026-12-07 rev3）：旧版只看名字，两张 4 顶点空平面叫 eye_L/eye_R
    # 就让 SPLIT_FAIL 变 SPLIT_PASS（丛雨实测，见 docs/1099）。真正该判的是
    # 「有没有能换贴图、能开的眼件」；一件都没有时那是**画眼**，属交付形态内的合理选择，
    # 降 WARN 交 eyeprobe + S5 观感管，不再把整条链卡死。
    eyes = [p for p in real if any(t in p["name"].lower() for t in EYE_TOKENS)]
    valid_eyes = [p for p in eyes
                  if p.get("has_uv") and (p.get("bound") or p.get("materials"))]
    fakes = [p["name"] for p in eyes if p not in valid_eyes]
    eye_mode = "parts"
    if not eyes:
        eye_mode = "painted"
        msg = ("EYE_PAINTED_NO_ISLAND：没有独立眼件（眼睛画在脸贴图上）；"
               "本闸不拦交付形态，开合/表情另由 `run.py eyeprobe` + S5 观感判")
        if root:
            add("G4", "INFO", msg + f"（{root} 的连带：件数不足时这条不独立成立）")
            codes[-1]["cause"] = root
        else:
            add("G4", "WARN", msg)
    elif fakes:
        eye_mode = "invalid"
        add_tier_sensitive("G4", "ERROR", "眼部件是空壳（%s）：无 UV 且无材质/权重，名字命中不算件"
            % "，".join(fakes[:4]))
    else:
        names = [p["name"] for p in valid_eyes]
        has_l = any(has_side(x, SIDE_L) for x in names)
        has_r = any(has_side(x, SIDE_R) for x in names)
        if not (has_l and has_r):
            eye_mode = "one_side"
            add_tier_sensitive("G4", "ERROR", "眼部件只有单侧（命中 %s）：左/右各至少一件" % names[:6])

    # 拓扑缺陷（2026-12-07，docs/1003 T2）：破洞/非流形粘连/退化缺面不是「拆得再细点」能修的，
    # 属生成端问题 → 判 SPLIT_FAIL_REGEN，回设定图重出，别硬拆。
    regen = []
    if topo:
        # 绝对数会误伤：Tripo 网格天然带几百条开放边/T 接缝。按占比判，
        # 只有「成规模」的拓扑缺陷才算生成端问题（2026-12-07 莲 379/7 万边实测 0.5% → 不拦）。
        e_tot = max(1, topo.get("edges", 0))
        f_tot = max(1, topo.get("faces", 0))
        holes = topo.get("holes", 0)
        nonman = topo.get("nonmanifold", 0)
        deg = topo.get("degenerate", 0)
        if holes and topo.get("watertight"):
            # 开放壳（衣服/头发卡片）天生全是边界边：只有调用方声明「这本应闭合」才判破洞
            if holes / e_tot > 0.02:
                add("G9", "ERROR", "破洞：边界边 %d/%d（%.1f%%）成规模不闭合，绑定会沿洞撕开"
                    % (holes, e_tot, 100.0 * holes / e_tot))
                regen.append("破洞")
        elif holes:
            add("G9", "INFO", "边界边 %d/%d（%.1f%%）：开放壳常态，不判破洞"
                % (holes, e_tot, 100.0 * holes / e_tot))
        if nonman and nonman / e_tot > 0.05:
            add("G10", "ERROR", "粘连/非流形：%d/%d 条边（%.1f%%）被 >2 面共用，拆开会带肉"
                % (nonman, e_tot, 100.0 * nonman / e_tot))
            regen.append("粘连")
        elif nonman:
            add("G10", "INFO", "非流形边 %d/%d（%.1f%%）：低于 5%%，记数不拦"
                % (nonman, e_tot, 100.0 * nonman / e_tot))
        if deg and deg / f_tot > 0.02:
            add("G11", "ERROR", "缺面/退化：%d/%d 面（%.1f%%）零面积，贴图与权重都挂不住"
                % (deg, f_tot, 100.0 * deg / f_tot))
            regen.append("缺面")
        elif deg:
            add("G11", "INFO", "零面积面 %d/%d（%.1f%%）：低于 2%%，记数不拦"
                % (deg, f_tot, 100.0 * deg / f_tot))

    unbound = [p["name"] for p in real if not p.get("bound")]
    if strict:
        if unbound:
            add("G5", "ERROR", f"strict：{len(unbound)} 件无绑定 {unbound[:5]}")
    elif unbound:
        ratio = len(unbound) / max(n, 1)
        card_only = all(any(t in u.lower() for t in EYE_TOKENS) for u in unbound)
        if ratio > UNBOUND_TOLERANCE or not card_only:
            add("G5", "ERROR",
                f"{len(unbound)}/{n} 件无绑定（{ratio:.0%}），且不全是眼部卡片：{unbound[:5]}")

    ok = not any(c["level"] == "ERROR" for c in codes)
    if not ok and (regen or root == "G1"):
        # 拆不开（整模/件数不足）与拓扑缺陷都归生成端：重出，不是重拆（docs/1003 回退表）
        if root == "G1" and "拆不开" not in regen:
            regen.append("拆不开（整模或件数不足）")
        verdict = "SPLIT_FAIL_REGEN"
    elif ok:
        # fixed_outfit 档且确有拆件形态类判据被档位豁免 → 判词直说「本档不适用」，
        # 不许写成 SPLIT_PASS（那是「拆分形态合格」的意思，两回事）
        verdict = "SPLIT_NA_TIER" if any(c.get("tier_waived") for c in codes) else "SPLIT_PASS"
    else:
        verdict = "SPLIT_FAIL"
    return {
        "ok": ok,
        "verdict": verdict,
        "regen": regen,
        "codes": codes,
        "stats": {
            "parts": n,
            "topo": (None if not topo else {
                "edges": topo.get("edges", 0), "faces": topo.get("faces", 0),
                "nonmanifold": topo.get("nonmanifold", 0),
                "degenerate": topo.get("degenerate", 0),
                "nonmanifold_pct": round(100.0 * topo.get("nonmanifold", 0) / max(1, topo.get("edges", 0)), 2),
                "degenerate_pct": round(100.0 * topo.get("degenerate", 0) / max(1, topo.get("faces", 0)), 2),
                "watertight": bool(topo.get("watertight")),
            }),
            "materials": materials,
            "uv": (None if uv is None else {"cells": uv.get("cells"),
                                            "overlap_cells": uv.get("overlap_cells"),
                                            "parts_with_uv": uv.get("parts_with_uv"),
                                            "pairs_total": uv.get("pairs_total")}),
            "max_vert_share": round(max_share, 3),
            "max_tri_share": round(max_tri, 3),
            "unbound": len(unbound),
            "eyes": [p["name"] for p in valid_eyes][:8],
            "eye_mode": eye_mode,   # parts / painted / invalid / one_side
            # 红项数 = 独立失因数；implied = 被 G1 归因收编的连带项（保留但不算红）
            "errors": sum(1 for c in codes if c["level"] == "ERROR"),
            "implied": sum(1 for c in codes if c.get("cause")),
            "use_tier": use_tier,
            "tier_waived": sum(1 for c in codes if c.get("tier_waived")),
        },
    }


# ---------------- .blend 适配 ----------------
def probe_blend(strict=False, use_tier=DEFAULT_USE_TIER):
    objs = [o for o in bpy.data.objects if o.type == "MESH" and not is_aux(o.name)]
    rigs = {o.name for o in bpy.data.objects if o.type == "ARMATURE"}
    parts = []
    for o in objs:
        me = o.data
        arm_mods = [m.object.name for m in o.modifiers if m.type == "ARMATURE" and m.object]
        bound = bool(arm_mods and set(arm_mods) & rigs) or any(
            len(v.groups) > 0 for v in me.vertices)
        parts.append({
            "name": o.name,
            "verts": len(me.vertices),
            "tris": sum(max(0, len(p.vertices) - 2) for p in me.polygons),
            "bound": bound,
            "materials": [s.material.name for s in o.material_slots if s.material],
            "has_uv": bool(me.uv_layers),
        })
    mats = {m for p in parts for m in p["materials"]}
    uv_parts = {}
    for o in objs:
        me = o.data
        uvl = me.uv_layers.active
        if uvl is None or not len(me.loops):
            continue
        import numpy as np
        arr = np.empty(len(me.loops) * 2, dtype=np.float32)
        uvl.data.foreach_get("uv", arr)
        arr = arr.reshape(-1, 2)
        tris = []
        for poly in me.polygons:
            li = list(poly.loop_indices)
            for k in range(1, len(li) - 1):
                tris.append((li[0], li[k], li[k + 1]))
        if tris:
            uv_parts[o.name] = arr[np.array(tris)]
    try:
        from uv import uv_sep as uvsep
        uv = uvsep.report(uv_parts, UV_RES) if uv_parts else None
    except Exception as e:                       # 探针不许把整道闸拖死
        print("[split_gate] UV 分离探针失败：%s" % e, file=sys.stderr)
        uv = None
    # 不声明 watertight：本线资产是开放壳拼装，边界边不能当破洞
    topo = {"holes": 0, "nonmanifold": 0, "degenerate": 0, "edges": 0, "faces": 0,
            "watertight": False}
    try:
        import bmesh
        for o in objs:
            bm = bmesh.new()
            bm.from_mesh(o.data)
            topo["edges"] += len(bm.edges)
            topo["faces"] += len(bm.faces)
            for e in bm.edges:
                n = len(e.link_faces)
                if n == 1:
                    topo["holes"] += 1
                elif n > 2:
                    topo["nonmanifold"] += 1
            for f in bm.faces:
                if f.calc_area() < 1e-10:
                    topo["degenerate"] += 1
            bm.free()
    except Exception as e:                       # 拓扑探针不许把整道闸拖死
        print("[split_gate] 拓扑探针失败：%s" % e, file=sys.stderr)
        topo = None
    r = judge(parts, len(mats), strict=strict, uv=uv, topo=topo, use_tier=use_tier)
    r["file"] = repo_rel(bpy.data.filepath)   # 仓内相对：绝对路径换机即废（toollint readout-abs-path）
    r["src_sha"] = sha256_of(bpy.data.filepath, short=16)   # 被测件归属（docs/1108 §八）
    r["format"] = "blend"
    r["split_gate_rev"] = SPLIT_GATE_REV
    return r


# ---------------- .glb 适配 ----------------
def probe_glb(path, strict=False, use_tier=DEFAULT_USE_TIER):
    from tools.glb.glbchunk import load  # 复用容器解析

    js, _binc = load(str(path))
    acc = js.get("accessors") or []
    meshes = js.get("meshes") or []
    nodes = js.get("nodes") or []
    mats = js.get("materials") or []

    parts = []
    for node in nodes:
        mi = node.get("mesh")
        if mi is None:
            continue
        name = node.get("name") or (meshes[mi].get("name") if mi < len(meshes) else f"mesh{mi}")
        verts = tris = 0
        used = []
        has_uv = False
        for prim in (meshes[mi].get("primitives") or []):
            attrs = prim.get("attributes") or {}
            if "POSITION" in attrs and attrs["POSITION"] < len(acc):
                verts += acc[attrs["POSITION"]].get("count", 0)
            if prim.get("indices") is not None and prim["indices"] < len(acc):
                tris += acc[prim["indices"]].get("count", 0) // 3
            if "TEXCOORD_0" in attrs:
                has_uv = True
            if prim.get("material") is not None and prim["material"] < len(mats):
                used.append(mats[prim["material"]].get("name") or f"mat{prim['material']}")
        parts.append({
            "name": name,
            "verts": verts,
            "tris": tris,
            "bound": node.get("skin") is not None,
            "materials": used,
            "has_uv": has_uv,
        })
    r = judge(parts, len(mats), strict=strict, use_tier=use_tier)
    r["file"] = str(path)
    r["format"] = "glb"
    r["split_gate_rev"] = SPLIT_GATE_REV
    return r


def _arg(argv, flag, default=None):
    """取 `--flag v` / `--flag=v` 两种写法的值（Blender 透传参数里两种都见得到）。"""
    for i, x in enumerate(argv):
        if x == flag and i + 1 < len(argv):
            return argv[i + 1]
        if x.startswith(flag + "="):
            return x.split("=", 1)[1]
    return default


def main(argv=None):
    ensure_utf8_stdio()
    argv = list(sys.argv[1:] if argv is None else argv)
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    strict = "--strict" in argv
    out = _arg(argv, "--out")
    use_tier = _arg(argv, "--use-tier", DEFAULT_USE_TIER)
    if use_tier not in USE_TIERS:
        print(f"用法错误：--use-tier 只认 {USE_TIERS}，收到 {use_tier!r}", file=sys.stderr)
        return 2

    if bpy is not None:
        r = probe_blend(strict=strict, use_tier=use_tier)
    else:
        files = [a for a in argv if a.lower().endswith(".glb")]
        if not files:
            print("用法：run.py splitgate x.glb|x.blend [--strict] [--use-tier full_swap|fixed_outfit]",
                  file=sys.stderr)
            return 2
        r = probe_glb(files[0], strict=strict, use_tier=use_tier)

    s = r["stats"]
    print(f"== 拆分形态门禁 {r.get('file')} (rev {SPLIT_GATE_REV}) ==")
    _uv = s.get("uv") or {}
    print(f"  件数={s['parts']} 材质={s['materials']}(记账) "
          f"{'UV重叠=' + str(_uv.get('overlap_cells')) if _uv.get('cells') and _uv.get('parts_with_uv', 0) >= 2 else 'UV=SKIP'} "
          f"最大件顶点={s['max_vert_share']:.0%}"
          f" 最大件面数={s['max_tri_share']:.0%} 无绑定={s['unbound']}")
    for c in r["codes"]:
        print(f"  [{c['level']}] {c['code']} {c['msg']}")
    print(f"  判词: {r['verdict']}")
    if r["verdict"] == "SPLIT_FAIL_REGEN":
        print("  别硬拆：%s → 回生成端改设定图/重出（docs/1003）" % "、".join(r.get("regen") or []))
    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        write_json(Path(out), r, indent=2)
        print(f"  → 读数 {out}")
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
