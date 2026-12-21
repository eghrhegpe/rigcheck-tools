# -*- coding: utf-8 -*-
"""bind_gate.py — 绑定的**闸门**：把「今天靠人眼抓出来的三种假绿」变成机器判词

    blender -b asset.blend -P bind_gate.py -- [--json g.json] [--max-share 0.40]
        [--min-cov 0.99] [--min-move-mm 2.0] [--probe-bones ...] [--quiet]
        [--engine 1] [--chain-mode warn|fail|off]
        [--rigid-exempt-distal 1] [--rigid-part-min 8]

为什么要有：2026-12-07 一天里连撞三次「工具跑通了、判词 OK、其实是死的」——
  1. 整模 bone heat 全 0 权重 → `bind_audit` 只报 stretch 0.0x（皮肤不动就 0 倍拉伸），静默；
  2. 逐岛 heat 覆盖率 100%，但手臂权重总量 593/25,429 → 摆臂 90° 画面一动不动，
     姿态扫描 49 格全 1.00×（同样是 0 位移 = 0 拉伸）；
  3. `part_split` 报「50 件」，最大一件 13,346 顶点占 52.5%，把头发+上衣+双臂+躯干
     焊在一块 → 后面所有读数都建在这个壳上。
三次的共同点：**没有任何一道闸门问「这份 rig 到底动不动」**。
`bind_audit` 判的是「变形有多难看」，它默认「变形存在」；本工具判的是**变形是否存在**。

五道闸（每条都是「静默失败」的对症）：
  G1 part_share  最大件占总顶点比 ≤ --max-share（默认 0.40）：>此值就是没拆开
  G2 heat_cov    权重和 ≥0.9 的顶点占比 ≥ --min-cov（默认 0.99）：heat 静默失败的哨兵
  G3 bone_live   探针骨各转 --probe-deg，网格最大位移 ≥ --min-move-mm：**死骨检测**
  G4 owner_share 单骨权重占比 > --max-owner（默认 0.30）报警：一根骨吞掉大半张皮

  G7 deform_penetration 穿透：hair 类变号对 > 3 → FAIL（补 G6 的盲区：整件搬错）
  G6 deform_live 动作抽检：默认 `wide` 探针（四肢+腰 10 骨）× 5 格，按件分 skin/hair/cloth
                 取 p99.9 边长比，超 RIG_PARAMS 的 ACCEPT_STRETCH_* 就 FAIL。可用
                 `--deform-bones arm|core|wide|骨,骨` 覆盖；**这一道专治「绑上了但绑错了」**。

  G8 clip_motion 真实 clip 逐件参与度（2026-12-07 加）：每件位移 vs 它主导骨末端弧长，
                一件跟不上就 FAIL；全部骨都没动就 SKIP（NO_MOTION，别静默通过）。

  G9 skeleton_chain 骨架摊派（2026-12-09 加，ADR §二十.65）：带权重的骨若挂在非带权重骨
                （ORG/MCH 控制骨）下，引擎转 DEF 脊柱链时这根骨**不会跟着走**——koharu 的
                肩缝 65–81mm 就是这么来的，权重怎么调都补不上。默认 `--chain-mode warn`
                （存量 Rigify 件普遍如此，翻判词要有意为之）；`--chain-mode fail` 用于出口。

  G10 finger_count 数手指（2026-12-10 加，ADR §二十.65）：手部测地指尖 + 18mm 去重，
                每侧指管数 ≠ --finger-expect（默认 5）就报——白模阶段连蹼/多指肉眼数不清，
                同类缺陷等到贴图或特写才发现。默认 `--finger-mode warn`，出口用 fail/off。

`--engine 1`：先把当前件导出 glb 再重导入，所有闸改在**无约束骨链**上跑（与
`chain_gate` / `SKCHK --glb 1` 同源）；顶点被按 UV/法线拆分，件内绝对数不可与 blend 直接比。

G1/G2/G3/G6/G8 FAIL → 退出码 1（上游 `bind_flow` 直接落 FAIL 判词）；G4/G5 只 WARN。

为什么加 G6（2026-12-06）：体素权重 A/B 的三个变体 G2 全部 100%、G3/G4 全 OK，
动作下却 skin 16.99× / hair 23.57×。**现有闸只能证伪「没绑」，证不了「绑对了」**——
所以把 pose_sweep 的判据（p99.9，不看单边最大值）搬进闸门，作为最后一道。
"""
import json
import math
import os
import re
import sys
import tempfile
from dataclasses import dataclass, field

try:
    import bpy
except ModuleNotFoundError:      # pragma: no cover
    bpy = None
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import limits as LIM
import numpy as np
try:
    import mathutils
except ModuleNotFoundError:      # 纯判据单测（系统 python）
    mathutils = None

from rigcheck_util import ensure_utf8_stdio, parse_kv_argv, SUSPECT_BONE_SHARE  # noqa: E402
from paths_hash import reports_root  # noqa: E402  报告根唯一事实源
from core import rig_profile as rp    # noqa: E402  （G6 的阈值与 bind_audit/pose_sweep 同源，不另立一套）
from proc_io import write_json  # noqa: E402
from core import pose_state  # noqa: E402  统一姿态状态保护（退出路径恢复 rotation_mode）
from bind import bind_scope as bs  # noqa: E402  骨架/网格/辅助件作用域唯一实现

GATE_REV = 4
DEFAULT_PROBES = ("DEF-upper_arm.L", "DEF-upper_arm.R",
                  "DEF-forearm.L", "DEF-forearm.R",
                  "DEF-thigh.L", "DEF-thigh.R",
                  "DEF-shin.L", "DEF-shin.R",
                  "DEF-spine.006")

# G6 探针预设（ADR §二十.65 十三）：G6 历史默认只扫两根上臂骨，腿/腰的格子从来没进过
# 判词——茉子那套手绑 rig 腰 5.27×/42mm 仍被判 OK 就是这么来的。2026-12-19 起默认改
# `wide`（四肢+腰），覆盖盲区；要复现历史 arm 两骨判词须显式 `--deform-bones arm`。
DEFAULT_DEFORM_BONES = "wide"
PROBE_PRESETS = {
    "arm": ("DEF-upper_arm.L", "DEF-upper_arm.R"),                 # 历史默认（2 骨）
    "core": ("DEF-upper_arm.L", "DEF-upper_arm.R",
             "DEF-thigh.L", "DEF-thigh.R", "DEF-spine.005"),       # 臂 + 髋 + 腰（5 骨）
    "wide": DEFAULT_PROBES + ("DEF-spine.005",),                   # 四肢 + 腰（10 骨）
}


def expand_probes(spec):
    """探针规格 → 骨名表（纯函数）：`core`/`arm`/`wide` 走预设，其余按逗号表原样。

    预设只展开，不校验骨是否存在；缺失骨由 sweep 那边报缺骨行，闸门不至于默默少扫。
    """
    key = str(spec).strip()
    if key in PROBE_PRESETS:
        return list(PROBE_PRESETS[key])
    return [b.strip() for b in key.split(",") if b.strip()]


# ── 纯判据（无 bpy，单测钉住） ───────────────────────────────────────────────
def _part_probes(meshes):
    """件 → 它实际吃到的骨集合（用于 G6t 选探针：含臂骨的布件要弯臂）。"""
    out = {}
    for ob in meshes:
        gs = {g.name for g in ob.vertex_groups}
        out[ob.name] = gs
    return out


def _by_part(rows, probes=None, breadth=None):
    """把 sweep 的行按件聚合（cache_drift 的逐件基线；p99.9 与尖刺**各自取最大值**）。

    2026-12-10 三十六轮修：原来按 `(p999, spike)` 元组挑单行，落选行的 spike_rate
    直接丢——某件 p99.9 不是最坏、但尖刺 2% 时，这道读数看不见。现在两个维度分开聚合。
    """
    agg = {}
    for r in rows:
        k = (r["part"], r["class"])
        cur = agg.get(k)
        v = (r["p999"], r.get("spike_rate", 0.0), r["bone"], r["x"],
             r.get("worst_edge"), r.get("worst_faces"), r.get("z"))
        if cur is None:
            agg[k] = v
            continue
        take = v[0] > cur[0]
        agg[k] = (max(cur[0], v[0]), max(cur[1], v[1]),
                  v[2] if take else cur[2], v[3] if take else cur[3],
                  v[4] if take else cur[4], v[5] if take else cur[5],
                  v[6] if take else cur[6])
    out = []
    for (p, c), v in sorted(agg.items()):
        item = {"part": p, "class": c, "p999": round(v[0], 3),
                "spike_rate": round(v[1], 5), "worst_bone": v[2], "deg": v[3],
                "probes": sorted((probes or {}).get(p, [])),
                "breadth": (breadth or {}).get(p)}
        if v[4] is not None:
            item["worst_edge"] = list(v[4])
            item["worst_faces"] = list(v[5] or [])
            item["deg_z"] = v[6]
        out.append(item)
    return out


def annotate_worst_faces(rows, meshes):
    """给 G6 逐网格行补上最坏边相邻的本地三角号（与 defect_export 的 fetch_tris 同序）。"""
    import riglib
    dg = bpy.context.evaluated_depsgraph_get()
    tris = riglib.fetch_tris(meshes, dg)
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        part = r.get("part")
        if part == "*union*":
            part = r.get("part_worst")
        t = tris.get(part)
        edge = r.get("worst_edge")
        if t is None or not isinstance(edge, (list, tuple)) or len(edge) != 2:
            continue
        a, b = int(edge[0]), int(edge[1])
        hit = ((t[:, 0] == a) | (t[:, 1] == a) | (t[:, 2] == a)) & \
              ((t[:, 0] == b) | (t[:, 1] == b) | (t[:, 2] == b))
        r["worst_faces"] = [int(i) for i in np.nonzero(hit)[0]]
    return rows


ARM_PROBES = ("DEF-upper_arm.L", "DEF-upper_arm.R", "DEF-forearm.L", "DEF-forearm.R")


def fail_codes(pairs):
    """[(代号, 判词)] → 进汇总的代号。按**前缀**匹配，不按等值。

    2026-12-07 实测踩坑：`pose_sweep.verdict` 对 G6 返回的是 `"FAIL SKIN+CLOTH"`
    （带越线类别），而汇总处写的是 `v == "FAIL"` —— 于是 **G6 从来没进过判词**：
    芦花的 coat 被刚性挂到头骨、G6 打印 `FAIL SKIN+CLOTH`，最终判词却是 `OK`。
    """
    return [g for g, v in pairs if str(v).startswith("FAIL")]


def gate_verdict_summary(fail_pairs, warn_pairs):
    """最终闸门汇总（纯函数）：fail 按 FAIL 前缀收；warns 只收 WARN* 的代号（排序去重）。

    SKIP 表示没跑/不适用，不是警告；把它混进 warns 会让无头发/无手/无 clip 的资产
    每条都带一串假 WARN。每个闸门代号仍必须显式出现在清单里。
    """
    fail = fail_codes(fail_pairs)
    warns = sorted({str(w).split()[0] for w, v in warn_pairs if str(v).startswith("WARN")})
    return {"fail": fail, "warns": warns}


def engine_tmp_path(pid=None):
    """--engine 复导用的 GLB 临时路径：带 pid，避免并行两个 gate 互相覆盖。"""
    return os.path.join(tempfile.gettempdir(),
                        "bind_gate_engine_%s.glb" % (os.getpid() if pid is None else pid))


def abs_floor_verdict(verdict, worst, floor_mm, classes=("skin", "hair", "cloth")):
    """G6 的绝对下限（纯函数）：只有「比例超线」但该格绝对拉伸 < floor_mm 时降为 WARN。

    为什么要（ADR §二十.65 十一）：p99.9 不看绝对值，21 条 2.1–2.6mm 的短边就能把 skin
    拉到 2.4×，绝对只 +5mm；这种账和「11.5mm 的腋窝折痕」混在同一个 FAIL 里，
    验收时没法区分。判词里的类名（"FAIL SKIN+CLOTH"）与 worst 一一对应。
    """
    v = str(verdict)
    if not v.startswith("FAIL") or floor_mm <= 0:
        return v
    parts = v.split()
    if len(parts) < 2:
        return v
    bad = [c for c in parts[1].split("+") if c.lower() in classes]
    if not bad:
        return v
    for c in bad:
        w = (worst or {}).get(c.lower())
        if w is None or float(w.get("abs_p999_mm", 1e9)) >= floor_mm:
            return v
    return "WARN " + parts[1]


def chain_verdict(n_bad, mode="warn"):
    """G9 判词（纯函数）：0 断链 OK；有断链按 --chain-mode 给 WARN/FAIL；off 记 SKIP。

    默认 warn 是为了不翻存量件的判词——Rigify 件的 DEF 骨普遍挂在 ORG 下，
    这条要被当成硬门槛得显式 `--chain-mode fail`（出口/新件用）。
    """
    mode = str(mode or "warn").lower()
    if mode == "off":
        return "SKIP"
    if not n_bad:
        return "OK"
    return "FAIL" if mode == "fail" else "WARN"


def finger_gate_verdict(rows, expect=5, mode="warn", web_max=0.85):
    """G10 判词（纯函数）：每侧指管数 vs 期望；无手件 SKIP；异常见 WARN/FAIL。

    rows: [{"side": "L", "digits": 6}, ...]。默认 warn 与 G9 同口径——存量件别被翻判词，
    出口/新件显式 `--finger-mode fail`。
    """
    mode = str(mode or "warn").lower()
    if mode == "off" or not rows:
        return "SKIP"
    bad = [r for r in rows if int(r.get("digits", 0)) != int(expect)]
    # 反向判据（ADR 十九补八）：把指头「做少」的处置必须同时不让几何变脏，否则等于骗闸门。
    # rows[].geo 由 `--finger-geo-ref <基线 blend>` 算出（hand_geo_guard.compare）。
    geo_bad = [r for r in rows if (r.get("geo") or {}).get("verdict") == "FAIL"]
    # 多报太多（> expect+3）说明不是「多指」，是蹼口凸起/低模噪声被数成指管
    # （koharu_dessert 实测 L10 / R14，截图里手就是一片薄刃）——这种读数记「低置信」，
    # 不再假装它是精确计数。
    wild = [r for r in rows if int(r.get("digits", 0)) > int(expect) + 3]
    # 连蹼单列一条：指管数可以对（5 根都在），但指缝没通到底——koharu R 侧就是这样
    # （5 处指管、最近一对指尖 29mm 只绕出 40.6mm 表面距离，蹼比 0.71）。
    web_bad = [r for r in rows
               if float((r.get("web") or {}).get("max_ratio", 0.0)) > float(web_max)]
    if not bad and not web_bad and not geo_bad:
        return "OK %d" % int(expect)
    bits = []
    if wild:
        bits.append("低置信 " + "，".join("%s=%d（疑似蹼口/噪声）"
                                          % (r.get("side"), int(r.get("digits", 0)))
                                          for r in wild))
    if bad:
        bits.append("指管 " + "，".join("%s=%d" % (r.get("side"), int(r.get("digits", 0)))
                                       for r in bad) + "（期望 %d）" % int(expect))
    if geo_bad:
        def _gnum(r, path, default):
            g = r.get("geo") or {}
            for k in path:
                g = (g or {}).get(k)
                if g is None:
                    return default
            return g
        bits.append("改件脏 " + "，".join(
            "%s p95=%.2f×/自交%d" % (r.get("side"), float(_gnum(r, ("edge", "p95"), 1.0)),
                                     int(_gnum(r, ("self_intersect",), 0)))
            for r in geo_bad))
    if web_bad:
        bits.append("连蹼 " + "，".join("%s=%.2f>%.2f" % (r.get("side"),
                                                          float((r.get("web") or {}).get("max_ratio", 0.0)),
                                                          float(web_max)) for r in web_bad))
    return ("FAIL" if mode == "fail" else "WARN") + " " + "；".join(bits)


def part_weight_verdict(rows, min_verts=200, partial_share=0.3):
    """件级零权重判词（G2b，2026-12-09 加）。纯函数，单测直接钉。

    rows: [(件名, 零权重顶点数, 顶点数)] → (判词, 全零件, 部分零件)

    为什么单独一道：G2 是**整模**口径（有权重的顶点 / 总顶点），一个整件全零权重
    会被别的件的好权重平均进 100%——unicorn 的 hair_long_L 7136 顶点一直是 0，
    整模仍报 100%，直到单壳守卫顺带撞见。方向与 fit_probe 的骨→件 `EMPTY(nw=0)`
    对称：那边问「这根骨有没有顶点」，这边问「这件有没有骨」。

    2026-12-10 三十六轮修：全零件原来要求 `nz >= min_verts`，于是 **150 顶点的件
    整件零权重**既不进 zero_parts（不够 200）也不进 partial（nz < max(200, 0.3n)），
    静默 OK。整件零权重与大小无关，一律算全零；`min_verts` 只管「部分零权重」这条。
    """
    zero_parts, partial = [], []
    for name, nz, n in rows:
        if n <= 0 or nz <= 0:
            continue
        if nz == n:
            zero_parts.append((name, nz, n))
        elif nz >= max(min_verts, int(partial_share * n)):
            partial.append((name, nz, n))
    return ("FAIL" if zero_parts else "OK"), zero_parts, partial



def rigid_part_verdict(rows, warn=0.03, fail=0.10, single=0.95, min_part_verts=8,
                       part_warn=0.10, part_fail=0.30):
    """G6r 刚体件占比（2026-12-10 加，同轮修口径）。

    rows: [(件名, 单骨顶点数, 顶点数)] → (判词, 顶点占比, 全刚体件)

    为什么要单独一道：G6 量的是**边长拉伸比**，刚体的边长比恒等于 1.00，于是
    「把件绑死在一根骨上」会成为 G6 里最绿的那一档。凌波实测 124/257 件单骨、
    8,800v/29.3%，G6 skin 直接报 1.00× 判 OK——这是假绿，不是好绑定。

    2026-12-10 三十六轮修两处（都是静默放行）：
    1. **判据从「顶点占比」学会「按件」**：文档一直写"口径按件"，代码只算顶点。
       20 个 10 顶点小件全刚体 = 0.7% 顶点 → OK，而按件是 20/20。现在两个口径都判，
       取严的那个（顶点 >fail、或刚体件占 ≥min_part_verts 的件数 >part_fail）。
    2. **去掉 `int(single*n)` 截断**：3 顶点件里 2 个单骨（67%）原来算刚体，
       因为 `int(0.95*3)==2`；现在按 `nb/n >= single` 浮点比较。
    """
    tot = sum(n for _nm, _nz, n in rows) or 1
    rigid_v, rigid = 0, []
    for nm, nb, n in rows:
        if n <= 0:
            continue
        if nb / n >= single:
            rigid_v += n
            if n >= min_part_verts:
                rigid.append((nm, n))
    share = rigid_v / tot
    n_parts = sum(1 for _nm, _nz, n in rows if n >= min_part_verts) or 1
    pshare = len(rigid) / n_parts
    if share > fail or pshare > part_fail:
        return "FAIL", share, rigid
    if share > warn or pshare > part_warn:
        return "WARN", share, rigid
    return "OK", share, rigid


DISTAL_PREFIXES = ("DEF-foot", "DEF-toe", "DEF-shin")


def exempt_distal(rows, bones, prefixes=DISTAL_PREFIXES):
    """整件绑在远端骨（脚/趾/小腿）上的件不计入刚体统计。

    鞋、袜、绑带本来就该整件跟脚走，按件统计会把它们算成「假绿」缺陷。
    只剔除完全由这些骨主导的件；跨骨混合件照旧参与统计。
    """
    keep = []
    for r in rows:
        bone = bones.get(r[0], "")
        if any(bone == p or bone.startswith(p + ".") or bone.startswith(p) for p in prefixes):
            continue
        keep.append(r)
    return keep


HEADLIKE_PREFIXES = ("DEF-spine.005", "DEF-spine.006", "DEF-head", "DEF-neck")


def head_locked_bone(bone):
    b = bone or ""
    return any(b == h or b.startswith(h + ".") or b.startswith(h) for h in HEADLIKE_PREFIXES)


def exempt_head(rows, bones):
    """头部/面部刚性件不计入刚体口径（与 G6r_dom 的头区豁免对齐）。

    2026-12-17 莲 Tripo 103 分件：65 件头发/五官经 geo_zone_bones 整件归 DEF-spine.006
    （12,881v 占 50.4%）。G6r_dom 早已写明「头部刚性是解剖正确」并豁免，但 rigid_parts
    仍把它们全算成整件单骨 73/103 件、54.1% → FAIL；把同一豁免补进 rigid_rows 后，
    余下 23 件真实单骨小件（3.8–7.5% 顶点；均为 21–106v 的发饰/扣/带，如耳环、腕带），
    不再被头部件数字掩盖，由刚体判据独立裁决（莲实测仍 FAIL：按件 23/38>30%），
    头部件单列打印不静默丢弃。
    """
    ex = [r for r in rows if head_locked_bone(bones.get(r[0], ""))]
    rest = [r for r in rows if not head_locked_bone(bones.get(r[0], ""))]
    return rest, ex


def split_rigid_accessories(rigid_rows, extents, height, max_ext_share=0.10, single=0.95):
    """把「配件尺度」的单骨件从刚体缺陷口径里拆出来（纯函数，守恒）。

    rigid_rows: [(件名, 单骨顶点数, 顶点数)]；extents: {件名: 世界包围盒最大边}；
    height: 角色世界 Z 跨度（与 extents 同单位）。
    判据：包围盒最大边 ≤ max_ext_share × height（默认 10cm/1m 角色；保守不贴莲 0.12H 边界）。
    为什么按几何尺度而不是顶点数：12-10 的回归测试要求 20 个 10 顶点小件全刚体仍判
    FAIL（防「件小所以放行」）；这里只放行**实际几何尺寸就是小挂件**的件——
    莲 23 件红件实测最大边 0.003–0.120H（纽扣/腰结/袖口饰/领结），而长裙、头发、
    躯干远大于此。返回 (应变形刚体行, 配件刚体行)，两者并集严格等于输入。
    """
    rows = list(rigid_rows)
    if not height or height <= 0 or not max_ext_share or float(max_ext_share) <= 0:
        return rows, []
    lim = float(max_ext_share) * float(height)
    rest, acc = [], []
    for r in rows:
        n = r[2] if len(r) > 2 else 0
        is_rigid = n > 0 and (r[1] / float(n)) >= float(single)
        e = extents.get(r[0])
        if is_rigid and e is not None and float(e) <= lim:
            acc.append(r)
        else:
            rest.append(r)
    return rest, acc


def mesh_world_extents(meshes):
    """返回 ({件名: 世界包围盒最大边}, 角色 Z 跨度)。矩阵含平移，避免只量本地坐标。"""
    ext = {}
    zmin, zmax = float("inf"), float("-inf")
    for m in meshes:
        n = len(m.data.vertices)
        if not n:
            ext[m.name] = 0.0
            continue
        co = np.empty(n * 3, dtype=float)
        m.data.vertices.foreach_get("co", co)
        co = co.reshape(n, 3)
        mw = np.array(m.matrix_world, dtype=float)
        w = co @ mw[:3, :3].T + mw[:3, 3]
        ext[m.name] = float((w.max(0) - w.min(0)).max())
        zmin = min(zmin, float(w[:, 2].min()))
        zmax = max(zmax, float(w[:, 2].max()))
    height = float(zmax - zmin) if zmax > zmin else 0.0
    return ext, height


def share_verdict(max_share, limit):
    return "FAIL" if max_share > limit else "OK"


def coverage_verdict(cov, limit):
    return "FAIL" if cov < limit else "OK"


def motion_verdict(max_mm, min_mm):
    return "DEAD" if max_mm < min_mm else "OK"


def owner_verdict(share, limit):
    return "WARN" if share > limit else "OK"


def suspect_bones(lengths, height, limit=SUSPECT_BONE_SHARE):
    """骨长 > limit×身高 → 可疑（跨半身废骨）。返回 [(骨名, 比值)] 降序。

    六件实测都有同一批：DEF-shoulder 0.74~0.78H、DEF-breast 0.69~0.73H、
    DEF-pelvis 0.54~0.58H。它们带权重（breast.R 占 7.2%），摆姿会把大片皮带走；
    VRM/重定向也没有对应槽位。只报不判死：删骨会丢权重，重绑是另一件事。
    """
    if height <= 0:
        return []
    out = [(n, l / height) for n, l in lengths if l / height > limit]
    return sorted(out, key=lambda x: -x[1])


def moved_count(a, b, mm=2.0):
    """位移超过 mm 的顶点数——只报 max 会被「几根散点」骗（手臂饿死时正是这样）。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.shape != b.shape or not len(a):
        return 0
    return int((np.linalg.norm(a - b, axis=1) * 1000.0 >= mm).sum())


def max_disp(a, b):
    """两套同序点集的最大位移（mm 当量，输入单位=米时乘 1000）。"""
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    if a.shape != b.shape or not len(a):
        return 0.0
    return float(np.linalg.norm(a - b, axis=1).max()) * 1000.0


# ── bpy 侧 ─────────────────────────────────────────────────────────────────
def _meshes(arm):
    return bs.meshes_for_arm(bpy.context.view_layer.objects, arm)


def _deform_names(arm):
    return {b.name for b in arm.data.bones if b.use_deform}


def _eval_pts(objs, dg):
    """求值后世界坐标（统一走 riglib.world_co，不再自抄 to_mesh/foreach_get）。"""
    import riglib
    return [riglib.world_co(o, dg) for o in objs]


def own_clip_actions(actions, arm_name):
    """G8 选片：只留「属于这套骨架」的 action（纯函数，单测钉）。

    Blender 5.x 分段动作给每个 action 若干 slot，slot 标识是 `OB<物体名>`。
    一个 blend 里常躺着别人的动作（koharu 文件里有 3 段 `OBMatsuri_Rig`），
    拿别人的片子判自己＝假红：通道名一根都对不上 → 全 0 位移 → 被记成
    「件焊在死骨上」判 FAIL。4.x 的 action 没有 slots，这时只能放行（按骨名匹配兜底）。
    """
    out = []
    for a in actions:
        slots = list(getattr(a, "slots", []) or [])
        if not slots:
            out.append(a)
            continue
        if any(getattr(sl, "identifier", "") == "OB" + arm_name for sl in slots):
            out.append(a)
    return out


def pick_clip_actions(actions, arm_name, picks=None, max_n=2):
    """默认选片：走路优先 + 一段非 idle，且必须属于这套骨架；显式 picks 原样透传。"""
    if picks:
        return [a for a in actions if a.name in picks]
    own = own_clip_actions(actions, arm_name)
    return ([a for a in own if "walk" in a.name][:1]
            + [a for a in own if "walk" not in a.name][:1])[:max_n]


def _clip_bone_names(act):
    """action 里所有 `pose.bones[...]` 通道的骨名（跨 slot 取并，5.x 走 layers→bags）。"""
    names = set()
    try:
        import riglib
        fcs = list(riglib.iter_fcurves(act))
    except Exception:
        fcs = []
    for fc in fcs:
        m = re.search(r'pose\.bones\["([^"]+)"\]', fc.data_path)
        if m:
            names.add(m.group(1))
    return names


def _clip_action_fits(act, arm, min_share=0.5):
    """这段动作能不能拿来判这套骨架。

    Blender 5.x 的 slot 名常写着一个**已改名/已删除**的对象（koharu 的
    `agree_retarget` 写着 `OBKoharu_Sym_Rig`，文件里根本没有这个物体），
    但通道用的 `DEF-*` 骨名和绑定骨架完全对得上。只认 slot 字符串会把这种
    真能播的 clip 全判成「没有 action」，所以补一条「骨名重合 ≥min_share」的放行；
    反过来，别人的 clip（matsuri 的 `thigh_fk.L`）骨名 0 重合，照样挡住。
    """
    own = {b.name for b in arm.pose.bones}
    names = _clip_bone_names(act)
    if not names:
        return False, 0
    hit = len(names & own) / float(len(names))
    return hit >= min_share, hit


def _clip_rows(arm, meshes, act, step=8):
    """一段 clip 里逐件的 (位移, 主导骨末端弧长)。bpy 侧，判词在 clip_util。

    2026-12-09 补一条：slot 挑到了、但 bag 里的骨名**一根都不在这套骨架**上时，
    以前会照跑——结果是全 0 位移 + 全 0 骨弧长，被 `clip_verdict` 记成
    「这四件焊死骨」（koharu 就是这么被判 FAIL G8 的）。这种「借来的动作」必须如实跳过。
    """
    import riglib
    ad, slot = riglib.bind_action(arm, act)
    if getattr(act, "slots", None) and slot is None:
        return None, "没有属于 %s 的 slot" % arm.name
    if slot is not None:
        fit, share = _clip_action_fits(act, arm, 0.0)
        if not fit:
            return None, "slot %s 里的骨一根都不在 %s（借来的动作）" % (
                getattr(slot, "identifier", "?"), arm.name)
    f0, f1 = int(act.frame_range[0]), int(act.frame_range[1])
    frames = list(range(f0, max(f1, f0 + 1) + 1, max(1, step)))
    dg = bpy.context.evaluated_depsgraph_get()
    rest = {}
    for m in meshes:
        rest[m.name] = _eval_pts([m], dg)[0]
    tips, doms = {}, {}
    for m in meshes:
        tot = {}
        for v in m.data.vertices:
            for g in v.groups:
                nm = m.vertex_groups[g.group].name
                tot[nm] = tot.get(nm, 0.0) + g.weight
        doms[m.name] = max(tot, key=tot.get) if tot else ""
    rows = []
    for m in meshes:
        mx = 0.0
        for f in frames:
            bpy.context.scene.frame_set(f)
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            p = _eval_pts([m], dg)[0]
            mx = max(mx, float(np.linalg.norm(p - rest[m.name], axis=1).max()))
        rows.append((m.name, mx, doms[m.name]))
    travel = {}
    for f in frames:
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        for b in arm.pose.bones:
            travel.setdefault(b.name, []).append((arm.matrix_world @ b.tail).copy())
    out = []
    for name, mx, dom in rows:
        pts = travel.get(dom) or []
        tv = max((p - pts[0]).length for p in pts) if pts else 0.0
        out.append({"part": name, "move_mm": mx * 1000.0, "bone_mm": tv * 1000.0, "dom": dom,
                    "n": next(len(m.data.vertices) for m in meshes if m.name == name)})
    return out, ""


def _ug(ob, i):
    return ob.vertex_groups[i].name


TORSO_BONES = ("DEF-spine.002", "DEF-spine.003", "DEF-spine.004")
TORSO_DEG = "30,45,70"


def torso_spec(bones_arg, deg_arg, have, *, rig=None):
    """G6t 的探针规格（纯函数）：返回 (存在的骨, [−d,+d,−D,+D])。

    角度正负都扫：脊柱局部 X 的正负在左右/前後约定上可能相反，只扫一边会漏
    （card1 修前只有 +70° 到 5.65×，−70° 是 1.0×）。不存在的骨直接剔掉，闸门不许因
    骨架没这段就静默放过。
    """
    explicit = bool(bones_arg and str(bones_arg).strip())
    names = [b.strip() for b in str(bones_arg if explicit else ",".join(TORSO_BONES)).split(",")]
    bones = list(dict.fromkeys(b for b in names if b and b in have))
    if not explicit and not bones and rig is not None:
        from core.rig_bind_semantics import spine_chain
        chain = [b for b in spine_chain(rig) if b in have]
        bones = chain if len(chain) <= 3 else [chain[0], chain[len(chain) // 2], chain[-1]]
    degs = []
    for d in str(deg_arg or TORSO_DEG).split(","):
        try:
            v = float(d)
        except (TypeError, ValueError):
            continue
        if math.isfinite(v) and v != 0:
            degs += [-abs(v), abs(v)]
    return bones, degs


def torso_coverage(verdict, bones, angles, rows, *, enabled=True):
    """Arm-only rows may reveal a failure but cannot certify torso motion."""
    reason = ("disabled" if not enabled else "no_torso_bones" if not bones else
              "no_angles" if not angles else "no_torso_rows" if not rows else "")
    return ("SKIP" if reason and verdict == "OK" else verdict,
            {"bones": list(bones), "angles": list(angles), "rows": int(rows),
             "status": "unmeasured" if reason else "measured", "reason": reason})


def resolve_deform_model(requested: str, n_multi: int) -> str:
    """测哪一尺：`bbone`=按作者骨架原样（B-Bone 多段），`lbs`=折成单段（== glTF/引擎）。

    自报规则（ADR §二十.11）：显式指定优先；否则骨架带多段 B-Bone 就按 bbone，没有就是 lbs
    （自建 geo_rig 根本没有 B-Bone，报 bbone 会让读数看起来像「同尺」其实骨不同）。
    """
    if requested in ("bbone", "lbs"):
        return requested
    return "bbone" if n_multi else "lbs"


def apply_hair_arm_exempt(rows, w_arm, thresh=0.5):
    """长发件与臂骨无权重往来（w_arm<thresh）时，手臂格里的 hair 变号是姿势碰撞。

    只搬账、不改总变号：把 `by_klass["hair"]` 与 `hair_dragged` 挪进 `*_exempt`，
    让 G7 的 hair 判词不看这部分；诊断字段仍留在 cells 里可查。
    返回 (rows, 豁免条数)。
    """
    if w_arm >= thresh:
        return rows, 0
    n_ex = 0
    for c in rows:
        if str(c.get("bone", "")).split(".")[0] in ("DEF-upper_arm", "DEF-forearm", "DEF-hand"):
            n = int((c.get("by_klass") or {}).get("hair", 0))
            if n:
                c["hair_exempt"] = c.get("hair_exempt", 0) + n
                c["by_klass"]["hair"] = 0
                n_ex += n
            d = int(c.get("hair_dragged", 0))
            if d:
                c["hair_dragged_exempt"] = c.get("hair_dragged_exempt", 0) + d
                c["hair_dragged"] = 0
    return rows, n_ex


def _g6_closeup(arm, row, out_png, scale=0.14):
    """在最坏边位置拍一张 140mm 特写（Workbench + cavity），返回路径或空串。

    特写会临时摆骨；退出（含渲染异常）必须清姿态并恢复原始 rotation_mode，
    否则紧随其后的 G8 会读到被切成 XYZ 的四元数通道（全 0）。
    """
    part, bone, x, z = row.get("part"), row.get("bone"), float(row.get("x", 0)), float(row.get("z", 0))
    at = row.get("at")
    if not (part and bone and at):
        return ""
    from core import pose_sweep as ps
    sc = bpy.context.scene
    _eng = sc.render.engine
    old_cam = sc.camera
    cam = None
    with pose_state.preserve_rotation_modes(arm, clear=ps._clear, flush=ps._flush):
        try:
            ps._pose2(arm, bone, x, z)
            for ob in bpy.data.objects:
                if ob.type == "MESH" and ob.name.startswith("WGT-"):
                    ob.hide_render = True
            sc.render.engine = "BLENDER_WORKBENCH"
            sh = sc.display.shading
            sh.light = "STUDIO"; sh.color_type = "SINGLE"
            sh.single_color = (0.82, 0.70, 0.66)
            sh.show_cavity = True; sh.cavity_type = "BOTH"
            sc.render.resolution_x = sc.render.resolution_y = 900
            cam_d = bpy.data.cameras.new("g6cam"); cam_d.type = "ORTHO"; cam_d.ortho_scale = scale
            cam = bpy.data.objects.new("g6cam", cam_d); sc.collection.objects.link(cam)
            ctr = mathutils.Vector(at)
            cam.location = ctr + mathutils.Vector((0, -1, 0.10))
            cam.rotation_mode = "QUATERNION"
            cam.rotation_quaternion = (ctr - cam.location).to_track_quat("-Z", "Y")
            os.makedirs(os.path.dirname(out_png), exist_ok=True)
            sc.render.filepath = out_png
            sc.camera = cam
            bpy.ops.render.render(write_still=True)
            print("GATE G6 closeup -> %s（%s @ %s %+.0f°/%+.0f°）" % (out_png, part, bone, x, z))
            return out_png
        finally:
            sc.render.engine = _eng
            try:
                sc.camera = old_cam
            finally:
                if cam is not None:
                    bpy.data.objects.remove(cam, do_unlink=True)

def parse_gate_options(argv=None):
    """把 main 的选项默认值收在一处（纯函数，便于单测默认阈值不漂）。"""
    o = parse_kv_argv(argv) if argv is not None else parse_kv_argv()
    cfg = {
        "max_share": float(o.get("max-share", 0.40)),
        "min_cov": float(o.get("min-cov", 0.99)),
        "min_move": float(o.get("min-move-mm", 2.0)),
        "max_owner": float(o.get("max-owner", 0.30)),
        "probe_deg": float(o.get("probe-deg", 20.0)),
        "chain_mode": str(o.get("chain-mode", "warn")).lower(),
        "g6_abs": float(o.get("g6-abs-mm", 8.0)),
        "probes": [b.strip() for b in str(o.get("probe-bones", "")).split(",") if b.strip()]
                  or list(DEFAULT_PROBES),
        # 资产级「本来就没有这个部位」的探针（如半身像无手臂）：显式登记，G3 记 SKIP 不判死，
        # 但 JSON 里留 expected_empty，避免下次换个资产又当死骨（ADR §二十.29）。
        "probe_empty": {b.strip() for b in str(o.get("probe-empty", "")).split(",") if b.strip()},
        "quiet": "quiet" in o,
        "engine": str(o.get("engine", "")).lower() not in ("", "0", "false"),
    }
    return o, cfg


@dataclass
class RigidGateResult:
    """G6r 阶段输出：严格读数、策略判词、豁免记录与需打印日志。"""
    verdict: str
    rigid_share: float
    rigid_parts: list
    raw_verdict: str
    raw_share: float
    raw_parts: list
    accessories: list
    accessory_share: float
    accessory_verdict: str
    dom_bad: list
    exemptions: dict = field(default_factory=dict)
    logs: list = field(default_factory=list)


def run_rigid_gate(meshes, total, *, tags_path=None, warn=0.03, fail=0.10,
                   part_min_verts=8.0, accessory_ext=0.10, distal_exempt=False):
    """G6r 刚体件阶段：保留原口径严格读数，策略豁免只改可执行判词，不改证据。"""
    logs = []
    exemptions = {"tags": [], "head": {"rigid": [], "dom": []},
                  "accessories": [], "distal": []}
    # 原始严格读数必须在任何 tags/头部/配件/远端豁免之前留档。
    rigid_rows, dom_rows = rigid_part_rows(meshes)
    g6r_raw, raw_share, raw_parts = rigid_part_verdict(
        rigid_rows, warn=warn, fail=fail, min_part_verts=part_min_verts)
    if tags_path:
        from core import bone_tags
        _td = bone_tags.load(tags_path)
        _pref = bone_tags.exempt_prefixes(_td)
        if _pref:
            _ex = [r for r in rigid_rows if any(str(r[0]).startswith(p) for p in _pref)]
            _rest = [r for r in rigid_rows if r not in _ex]
            if not _ex:
                print("EMPTY-MATCH G6r 豁免命中 0 件（前缀 %s）" % _pref, file=sys.stderr)
                raise SystemExit(2)
            if len(_rest) + len(_ex) != len(rigid_rows) or sum(r[2] for r in _rest) + sum(r[2] for r in _ex) != sum(r[2] for r in rigid_rows):
                print("EXEMPT-SHAPE 豁免切分不守恒（不允许在此丢件或丢顶点）", file=sys.stderr)
                raise SystemExit(2)
            exemptions["tags"] = list(_ex)
            logs.append("GATE G6r exempt %d 件 / %d v（前缀 %s）｜非豁免件分子分母 %d/%d 逐位不变"
                        % (len(_ex), sum(r[2] for r in _ex), _pref,
                           sum(r[1] for r in _rest), sum(r[2] for r in _rest)))
            rigid_rows = _rest
            dom_rows = [r for r in dom_rows if not any(str(r[0]).startswith(p) for p in _pref)]
    _hbones = {nm: bone for nm, _sh, _n, bone in dom_rows}
    _r_rest, _r_head = exempt_head(rigid_rows, _hbones)
    _d_rest, _d_head = exempt_head(dom_rows, _hbones)
    if _r_head or _d_head:
        exemptions["head"] = {"rigid": list(_r_head), "dom": list(_d_head)}
        logs.append("GATE G6r head-exempt｜头部刚性件 %d 件 / %d v（余 %d 件 / %d v）"
                    % (len(_r_head), sum(r[2] for r in _r_head),
                       len(_r_rest), sum(r[2] for r in _r_rest)))
    rigid_rows, dom_rows = _r_rest, _d_rest
    acc_rows = []
    _ax = float(accessory_ext)
    if _ax > 0 and rigid_rows:
        _ext, _h = mesh_world_extents(meshes)
        _r_deform, acc_rows = split_rigid_accessories(rigid_rows, _ext, _h, _ax)
        if acc_rows:
            exemptions["accessories"] = list(acc_rows)
            _anames = {r[0] for r in acc_rows}
            logs.append("GATE G6r accessories｜配件尺度刚性 %d 件 / %d v（bbox≤%.2fH，限 %.3fm）｜%s"
                        % (len(acc_rows), sum(r[2] for r in acc_rows), _ax,
                           _ax * _h if _h > 0 else 0.0,
                           "，".join("%s %d" % (r[0], r[2]) for r in acc_rows[:6])
                           + ("…" if len(acc_rows) > 6 else "")))
            rigid_rows = _r_deform
            dom_rows = [r for r in dom_rows if r[0] not in _anames]
    if distal_exempt:
        _bones = {nm: bone for nm, _sh, _n, bone in dom_rows}
        _before_rows = list(rigid_rows)
        _before = len(rigid_rows)
        rigid_rows = exempt_distal(rigid_rows, _bones)
        dom_rows = exempt_distal(dom_rows, _bones)
        exemptions["distal"] = [r for r in _before_rows if r not in rigid_rows]
        logs.append("GATE G6r distal-exempt｜剔除远端骨件 %d 件（余 %d 件）"
                    % (_before - len(rigid_rows), len(rigid_rows)))
    g6r, rigid_share, rigid_parts = rigid_part_verdict(
        rigid_rows, warn=warn, fail=fail, min_part_verts=part_min_verts)
    _acc_v = sum(r[2] for r in acc_rows)
    acc_share = (_acc_v / float(total)) if total else 0.0
    acc_verdict = "WARN" if acc_share > warn else "OK"
    if acc_rows:
        logs.append("GATE G6r accessories %s｜配件刚性 %d 件 / %d v / %.1f%% 总顶点（仅提示，不参与按件 FAIL）"
                    % (acc_verdict, len(acc_rows), _acc_v, 100 * acc_share))
        if g6r != "FAIL" and acc_verdict != "OK":
            g6r = "WARN"
    dom_bad = [(nm, share, n) for nm, share, n, bone in dom_rows
               if not LIM.over("bind_gate", "dom_verts", n)
               and LIM.over("bind_gate", "dom_share", share)
               and not head_locked_bone(bone)]
    if dom_bad:
        g6r = "FAIL" if g6r != "FAIL" else g6r
        logs.append("GATE G6r_dom FAIL｜件≥200v 且单骨占比≥90%% 共 %d 件：%s"
                    % (len(dom_bad), "，".join("%s %.0f%%/%dv" % (nm, 100 * sh, n)
                                               for nm, sh, n in
                                               sorted(dom_bad, key=lambda x: -x[2])[:5])))
    logs.append("GATE G6r rigid_parts %s｜整件单骨 %d/%d 件、%.1f%% 顶点（阈值 WARN>3%% FAIL>10%%）%s"
                % (g6r, len(rigid_parts), len(rigid_rows), 100 * rigid_share,
                   "" if not rigid_parts else "｜最大：" + "，".join(
                       "%s %d" % r for r in sorted(rigid_parts, key=lambda x: -x[1])[:4])))
    if acc_rows:
        logs.append("GATE G6r raw(strict) %s｜按原口径（含配件）整件单骨 %d/%d 件、%.1f%% 顶点（仅存档，不覆盖策略判词）"
                    % (g6r_raw, len(raw_parts), len(rigid_rows) + len(acc_rows), 100 * raw_share))
    return RigidGateResult(
        verdict=g6r, rigid_share=rigid_share, rigid_parts=rigid_parts,
        raw_verdict=g6r_raw, raw_share=raw_share, raw_parts=raw_parts,
        accessories=acc_rows, accessory_share=acc_share,
        accessory_verdict=acc_verdict, dom_bad=dom_bad,
        exemptions=exemptions, logs=logs)


@dataclass
class ClipGateResult:
    """G8 阶段输出：动作归属、执行情况、跳过原因与动作读数。"""
    verdict: str
    info: dict
    used: list
    rows: list
    skipped: list
    ran: bool
    log: str = ""


def run_clip_gate(arm, meshes, *, enabled=True, picks=None, max_n=2, step=8,
                  dead_r=0.20, wild_r=2.0, min_bone_mm=20.0):
    """G8 真实动作参与度阶段：选片 → 逐件位移/骨弧长 → clip_util 判词。"""
    if not enabled:
        return ClipGateResult("SKIP", {}, [], [], [], False, "")
    from core import clip_util as cu
    picks = [a.strip() for a in (picks or []) if a.strip()]
    acts = bpy.data.actions
    if picks:
        acts = [a for a in acts if a.name in picks]
    else:
        acts = pick_clip_actions(bpy.data.actions, arm.name, None, max_n)
    rows8, used, reasons, skipped = [], [], [], []
    for act in acts[:max_n]:
        rows, why = _clip_rows(arm, meshes, act, step)
        if rows is None:
            reasons.append("%s：%s" % (act.name, why))
            skipped.append((act.name, why))
            continue
        used.append(act.name)
        rows8 += rows
    g8, clip_info = "SKIP", {}
    if used:
        g8, clip_info = cu.clip_verdict(rows8, dead_r, wild_r, min_bone_mm)
        clip_info["clips"] = used
        if clip_info.get("dead"):
            clip_info["worst"] = cu.worst_line(clip_info["dead"][0])
    else:
        others = [a.name for a in bpy.data.actions][:6]
        clip_info = {"reason": "；".join(reasons) or (
            "文件里没有可绑到该骨架的 action"
            + ("（有 %d 段：%s，slot 都不是 OB%s）"
               % (len(bpy.data.actions), ",".join(others), arm.name)
               if others else ""))}
    log = ("GATE G8 clip_motion %s｜clips %s｜%s%s"
           % (g8, ",".join(used) or "-",
              clip_info.get("reason") or "DEAD %d｜SUSPECT %d｜%s"
              % (len(clip_info.get("dead", [])), len(clip_info.get("big_suspect", [])),
                 clip_info.get("worst", "")),
              ("｜WILD %d" % len(clip_info["wild"])) if clip_info.get("wild") else ""))
    bpy.context.scene.frame_set(bpy.context.scene.frame_current)
    return ClipGateResult(g8, clip_info, used, rows8, skipped, True, log)


@dataclass(frozen=True)
class VerdictSummary:
    """最终汇总结论：阻断项、警告项、执行归因（weights_source）与打印行。"""
    scope_fail: list
    fail: list
    warns: list
    weights_source: str
    log: str


def summarize_gate_verdict(scope, *, g1, g2, g2b, g3, g4, g5, g6, g6t, g6r,
                           g7, g8, g9, g10, arm):
    _scope_fail = []
    if scope["unbound"]:
        _scope_fail.append(("UNBOUND", "FAIL"))
    if scope["other"]:
        _scope_fail.append(("OTHER_ARMATURE", "FAIL"))
    _sum = gate_verdict_summary(
        (("G1", g1), ("G2", g2), ("G2b", g2b), ("G3", g3), ("G6", g6), ("G6t", g6t),
         ("G6r", g6r), ("G7", g7), ("G8", g8), ("G9", g9), ("G10", g10))
        + tuple(_scope_fail),
        (("G4", g4), ("G5", "WARN" if g5 else "OK"), ("G6", g6), ("G6t", g6t),
         ("G6r", g6r), ("G9", g9), ("G10", g10)))
    fail, warns = _sum["fail"], _sum["warns"]
    wsrc = ""
    try:
        wsrc = str(arm.get("rigcheck_weights_source") or "")
    except Exception:
        wsrc = ""
    log = ("GATE verdict %s%s%s" % ("FAIL " + " ".join(fail) if fail else "OK",
                                    "" if not warns else "（%s WARN）" % "/".join(warns),
                                    "" if not wsrc else "｜weights_source=%s" % wsrc))
    return VerdictSummary(_scope_fail, fail, warns, wsrc, log)


@dataclass
class DeformGateResult:
    """G6 动作抽检输出：原始/绝对下限判词、最坏行、扫描行与并集口径。"""
    verdict: str
    verdict_raw: str
    auto_shot: str
    worst: dict
    rows: list
    union: bool
    union_all: bool
    union_class: str
    limits: dict = field(default_factory=dict)
    shadow: dict = field(default_factory=dict)


def split_sweep_grid_rows(rows, xs, zs):
    """把混合扫描行拆回固定网格行与加密行（影子验证不污染正式固定网格判词）。"""
    gx = {round(float(v), 6) for v in xs or ()}
    gz = {round(float(v), 6) for v in zs or ()}
    grid, extra = [], []
    for r in rows or ():
        try:
            on_grid = round(float(r.get("x")), 6) in gx and round(float(r.get("z")), 6) in gz
        except (TypeError, ValueError):
            on_grid = False
        (grid if on_grid else extra).append(r)
    return grid, extra


def shadow_g6_compare(fixed_rows, extra_rows, limits, abs_floor=8.0):
    """影子 G6 对比（纯函数）：正式判词只看 fixed_rows，全量行只用于额外发现。"""
    from core import pose_sweep as ps
    all_rows = list(fixed_rows or []) + list(extra_rows or [])
    worst_f, v_f_raw = ps.verdict(fixed_rows or [], limits)
    v_f = abs_floor_verdict(v_f_raw, worst_f, float(abs_floor))
    worst_a, v_a_raw = ps.verdict(all_rows, limits)
    v_a = abs_floor_verdict(v_a_raw, worst_a, float(abs_floor))
    new_fail = [c for c in ("skin", "hair", "cloth")
                if c.upper() in v_a.replace("+", " ").split()
                and c.upper() not in v_f.replace("+", " ").split()]
    delta, worst_shadow = {}, {}
    for c in ("skin", "hair", "cloth"):
        wf, wa = worst_f.get(c), worst_a.get(c)
        delta[c] = (None if not wf or not wa
                    else round(float(wa["p999"]) - float(wf["p999"]), 3))
        worst_shadow[c] = (None if not wa else {
            "p999": round(float(wa["p999"]), 3),
            "max": round(float(wa["ratio"]), 3),
            "part": wa.get("part"),
            "bone": wa.get("bone"),
            "x": wa.get("x"),
            "z": wa.get("z"),
        })
    poses = {(str(r.get("bone", "")), round(float(r.get("x", 0.0)), 6),
              round(float(r.get("z", 0.0)), 6)) for r in (extra_rows or [])}
    return {"verdict_fixed": v_f, "verdict_shadow": v_a,
            "verdict_shadow_raw": v_a_raw, "new_class_fail": new_fail,
            "delta_p999": delta, "worst_shadow": worst_shadow,
            "extra_cells": len(extra_rows or []), "extra_poses": len(poses)}


G6_SHADOW_MODES = ("legacy", "v1", "risk", "v2", "uniform", "sobol", "direct")


def run_deform_gate(arm, meshes, *, enabled=True, union="0", union_class="cloth",
                    deform_bones=DEFAULT_DEFORM_BONES, x_range="-60,60,60",
                    z_range="-60,60", skin_limit=None, hair_limit=None,
                    cloth_limit=None, abs_floor=8.0, shadow_refine=0,
                    shadow_mode="risk"):
    """G6 合成姿态抽检阶段（打印保持旧顺序，结果显式返回）。

    shadow_refine>0 时只在正式固定网格之外补点，结果写入 shadow 字段；
    正式 verdict 始终只由固定网格 rows6 计算。未开启时不产生 shadow 字段。
    """
    union_flag = str(union).lower() in ("1", "true", "yes", "on", "auto", "all")
    union_all = str(union).lower() == "all"
    if not enabled:
        return DeformGateResult("SKIP", "SKIP", "", {}, [], union_flag, union_all, union_class)
    from core import pose_sweep as ps
    pbones = expand_probes(deform_bones)
    dxs = ps.parse_range(x_range, (-60, 60, 60))
    dzs = ps.parse_range(z_range, (-60, 60, 120))
    lim6 = {
        "skin": float(rp.ACCEPT_STRETCH_SKIN if skin_limit is None else skin_limit),
        "hair": float(rp.ACCEPT_STRETCH_HAIR if hair_limit is None else hair_limit),
        "cloth": float(rp.ACCEPT_STRETCH_CLOTH if cloth_limit is None else cloth_limit),
    }
    shadow = {}
    try:
        shadow_refine = max(0, int(shadow_refine or 0))
    except (TypeError, ValueError):
        shadow_refine = 0
    shadow_mode = str(shadow_mode or "risk").lower()
    if shadow_mode not in G6_SHADOW_MODES:
        print("GATE G6 shadow mode=%s 不支持，回退 risk" % shadow_mode)
        shadow_mode = "risk"
    if shadow_refine > 0:
        stats = {}
        if union_flag:
            all_rows = ps.sweep_union(
                arm, meshes, pbones, dxs, dzs,
                klass_override=(union_class if union_all else None),
                refine=shadow_refine, refine_mode=shadow_mode, limits=lim6, stats=stats)
        else:
            all_rows = ps.sweep(
                arm, meshes, pbones, dxs, dzs, refine=shadow_refine,
                refine_mode=shadow_mode, limits=lim6, stats=stats)
        rows6, extra_rows = split_sweep_grid_rows(all_rows, dxs, dzs)
        shadow = shadow_g6_compare(rows6, extra_rows, lim6, abs_floor)
        shadow.update({"mode": str(shadow_mode),
                       "refined_points": stats.get("refined_points", 0),
                       "poses_scanned": stats.get("poses_scanned", 0),
                       "elapsed_s": stats.get("elapsed_s", 0.0)})
        print("GATE G6 shadow mode=%s fixed=%s shadow=%s extra_poses=%d new_fail=%s p999_delta=%s"
              % (shadow["mode"], shadow["verdict_fixed"], shadow["verdict_shadow"],
                 shadow["extra_poses"], "/".join(shadow["new_class_fail"]) or "-",
                 shadow["delta_p999"]))
    else:
        rows6 = (ps.sweep_union(arm, meshes, pbones, dxs, dzs,
                                klass_override=(union_class if union_all else None)) if union_flag
                 else ps.sweep(arm, meshes, pbones, dxs, dzs))
    ps._clear(arm)
    worst6, g6 = ps.verdict(rows6, lim6)
    g6_raw = g6
    g6 = abs_floor_verdict(g6, worst6, abs_floor)
    if g6 != g6_raw:
        print("GATE G6 abs_floor 降级 %s → %s（绝对 p99.9 < %.1fmm）" % (g6_raw, g6, abs_floor))
    g6_shot = ""
    if str(g6_raw).startswith("FAIL"):
        _cl = [c for c in ("skin", "hair", "cloth")
               if worst6.get(c) and str(g6_raw).find(c.upper()) >= 0]
        _c = _cl[0] if _cl else "skin"
        _w = worst6.get(_c) or {}
        if _w.get("at"):
            try:
                g6_shot = _g6_closeup(arm, _w, str(reports_root() /
                    ("g6_%s_%s_%+.0f.png" % (_w.get("part", "x"), _w.get("bone", "b").replace("DEF-", ""),
                                             float(_w.get("x", 0))))))
            except Exception as e:
                print("GATE G6 closeup 失败：%s" % e)
                g6_shot = ""
    desc = "，".join("%s p99.9 %.2fx（%s）" % (
        c, worst6[c]["p999"], worst6[c]["part"]) for c in ("skin", "hair", "cloth") if worst6[c])
    print("GATE G6 deform_live %s %d 格 × %d 件｜%s｜阈值 skin≤%.2f hair≤%.2f cloth≤%.2f"
          % (g6, len(pbones) * (len(dxs) * len(dzs) - 1), len(meshes), desc,
             lim6["skin"], lim6["hair"], lim6["cloth"]))
    if shadow:
        shadow["fixed_verdict"] = g6
    return DeformGateResult(g6, g6_raw, g6_shot, worst6, rows6,
                            union_flag, union_all, union_class, limits=lim6,
                            shadow=shadow)


@dataclass
class TorsoGateResult:
    """G6t 躯干弯折阶段输出：判词、最坏读数、扫描范围、覆盖状态与切面证据。"""
    verdict: str = "SKIP"
    worst: dict = field(default_factory=dict)
    rows: list = field(default_factory=list)
    bones: list = field(default_factory=list)
    angles: list = field(default_factory=list)
    classes: set = field(default_factory=set)
    union: bool = False
    union_all: bool = False
    union_class: str = "cloth"
    limits: dict = field(default_factory=dict)
    spike_limits: dict = field(default_factory=dict)
    probe: dict = field(default_factory=lambda: torso_coverage("SKIP", [], [], 0, enabled=False)[1])
    pb_all: dict = field(default_factory=dict)
    arm_b: list = field(default_factory=list)
    arm_parts: list = field(default_factory=list)
    wt: dict = field(default_factory=dict)
    worst_part: str = ""
    worst_bone: str = ""
    section_png: str = ""
    section_mat: str = ""
    matrix_cells: str = ""
    matrix_rows: list = field(default_factory=list)


def run_torso_gate(arm, meshes, *, enabled=True, deform_enabled=True,
                   bones=None, deg=None, classes="cloth",
                   union=False, union_all=False, union_class="cloth",
                   cloth_limit=None, skin_limit=None, hair_limit=None,
                   spike_rate=0.005, abs_floor=15.0, skin_mode="warn",
                   section=True, out_json=None, section_matrix=True, section_px=200,
                   section_scale=0.34):
    """G6t 躯干弯折阶段：选脊柱/臂探针、扫描、判词、覆盖与判红切面。

    探针规格、扫描范围、类别过滤、判词、覆盖状态与切面证据全部显式留存；
    `torso-check 0` 时仍返回默认结构与 `pb_all`，供报告组装使用。
    """
    tclasses = {x.strip() for x in str(classes).split(",") if x.strip()}
    pb_all = _part_probes(meshes)
    base = TorsoGateResult(classes=tclasses, union=union, union_all=union_all,
                           union_class=union_class, pb_all=pb_all)
    if not (enabled and deform_enabled):
        return base
    from core import pose_sweep as ps
    from core import probe_policy as pp
    from core.rig_bind_semantics import Bone, inspect
    rig = inspect([Bone(b.name, b.parent.name if b.parent else None,
                        tuple(b.head_local), b.use_deform) for b in arm.data.bones])
    tb, degs = torso_spec(bones, deg, set(arm.pose.bones.keys()), rig=rig)
    base.bones, base.angles = tb, degs
    rows_t = ([r for r in ps.sweep_union(arm, meshes, tb, degs, (0,),
                                         klass_override=(union_class if union_all else None))
               if r["class"] in tclasses]
              if union else
              [r for r in ps.sweep(arm, meshes, tb, degs, (0,)) if r["class"] in tclasses]) \
        if tb and degs else []
    torso_rows = len(rows_t)
    arm_b = [b for b in ARM_PROBES if b in arm.pose.bones]
    _roles = {ob.name: ob.get("rig_role") for ob in meshes}
    arm_parts = [ob.name for ob in meshes
                 if _roles.get(ob.name) in pp.ARM_PROBE_ROLES
                 or (_roles.get(ob.name) is None
                     and pb_all.get(ob.name, set()) & set(ARM_PROBES))]
    base.arm_b, base.arm_parts = arm_b, arm_parts
    rows_arm = []
    if union:
        bones_u = list(dict.fromkeys(list(tb) + arm_b))
        if bones_u and degs:
            rows_t = [r for r in ps.sweep_union(arm, meshes, bones_u, degs, (0,),
                                                klass_override=(union_class if union_all else None))
                      if r["class"] in tclasses]
    elif arm_b and arm_parts:
        rows_arm = [r for r in ps.sweep(arm, meshes, arm_b, degs, (0,))
                    if r["class"] in tclasses and r["part"] in arm_parts]
        best = {}
        for r in rows_t + rows_arm:
            k = r["part"]
            if k not in best or (r["p999"], r.get("spike_rate", 0)) > \
                    (best[k]["p999"], best[k].get("spike_rate", 0)):
                best[k] = r
        rows_t = list(best.values())
    lim_t = {"cloth": (cloth_limit if deform_enabled else None) or
                      float(rp.ACCEPT_STRETCH_CLOTH if cloth_limit is None else cloth_limit),
             "skin": float(rp.ACCEPT_STRETCH_SKIN if skin_limit is None else skin_limit),
             "hair": float(rp.ACCEPT_STRETCH_HAIR if hair_limit is None else hair_limit)}
    sp_lim_t = {c: float(spike_rate) for c in tclasses}
    worst_t, g6t = ps.verdict(rows_t, lim_t, sp_lim_t) if rows_t else ({}, "SKIP")
    g6t = abs_floor_verdict(g6t, worst_t, float(abs_floor))
    _exceed = [c for c in sorted(tclasses) if worst_t.get(c) and
               (worst_t[c]["p999"] > lim_t[c]
                or worst_t[c].get("spike_rate", 0.0) > sp_lim_t.get(c, 1e9))]
    if g6t.startswith("FAIL") and _exceed == ["skin"] and str(skin_mode).lower() != "fail":
        g6t = "WARN SKIN"
    g6t, torso_probe = torso_coverage(g6t, tb, degs, torso_rows)
    _bad = [c for c in ("skin", "hair", "cloth")
            if worst_t.get(c) and (worst_t[c]["p999"] > lim_t[c]
                                   or worst_t[c].get("spike_rate", 0.0) > sp_lim_t.get(c, 1e9))]
    wt = worst_t.get(_bad[0]) if _bad else (worst_t.get("cloth")
                                           or next((worst_t[c] for c in sorted(worst_t)
                                                    if worst_t[c]), {}))
    wpart = str(wt.get("part_worst") or wt.get("part") or "")
    wrow = wt if union else next((r for r in rows_t if r.get("part") == wt.get("part")), {})
    wbone = str(wt.get("worst_bone") or wrow.get("worst_bone") or wrow.get("bone") or "")
    print("GATE G6t torso_bend %s｜%d 骨 × %d 角度｜类别 %s｜%s｜阈值 %s 且 尖刺占比≤%.2f%%"
          % (g6t, len(tb), len(degs), "/".join(sorted(tclasses)),
             ("%s p99.9 %.2fx / ELS %.3f / 绝对 p99.9 %+.1fmm（max %+.1f）/ 尖刺 %.2f%%（%s%s %s°）｜本格最大边 %s"
              % (str(wt.get("class", "")), wt["p999"], wt.get("els", 0.0),
                 wt.get("abs_p999_mm", 0.0), wt.get("abs_max_mm", 0.0),
                 100 * wt.get("spike_rate", 0.0),
                 "并集·最坏件 " if union else "", wpart, int(wt["x"]),
                 ("%.2fx（p99.9 的 %.1f 倍）" % (wt["ratio"], wt["ratio"] / max(1e-6, wt["p999"])))
                 if wt.get("ratio") else "-")) if wt else "无 %s 件" % "/".join(sorted(tclasses)),
             "/".join("%s≤%.2f" % (c, lim_t[c]) for c in sorted(tclasses)),
             100 * float(spike_rate)))
    if torso_probe["reason"]:
        print("GATE G6t torso_unmeasured %s" % torso_probe["reason"])
    sect_png, sect_mat, mat_cells, mat_rows = "", "", "", []
    if g6t.startswith("FAIL") and wt and section:
        from pathlib import Path as _P
        base_path = _P(out_json) if out_json else _P(".")
        sect_png = str(base_path.with_suffix("")) + "_section.png"
        sect_png, _z = auto_section({"section-scale": section_scale}, wpart, wbone,
                                    float(wt.get("x", 0.0)), sect_png, hot_edges=True,
                                    arm=arm)
        sect_png = sect_png or ""
        if sect_png:
            print("GATE  section %s（%s %s %s° 热边高度，判红自动出图）"
                  % (sect_png, wpart, wbone, int(wt.get("x", 0))))
        if sect_png and section_matrix:
            try:
                from core import section_matrix as _sm
                _cdir = str(base_path.with_suffix("")) + ".sect"
                _rows = _sm.render_cells(wpart, [wbone], list(degs), _cdir,
                                         px=int(section_px), z_default=_z)
                if _rows:
                    mat_cells, mat_png = _cdir, str(base_path.with_suffix("")) + "_matrix.png"
                    mat_rows = [{"tag": t[0], "bone": t[1], "deg": t[2], "p999": t[4]}
                                for t in _rows]
                    print("GATE  cells %s" % mat_cells)
            except Exception as e:
                print("GATE  note matrix 失败：%s" % e)
    base.verdict, base.worst, base.rows = g6t, worst_t, rows_t
    base.limits, base.spike_limits, base.probe = lim_t, sp_lim_t, torso_probe
    base.wt, base.worst_part, base.worst_bone = wt, wpart, wbone
    base.section_png, base.section_mat = sect_png, sect_mat
    base.matrix_cells, base.matrix_rows = mat_cells, mat_rows
    return base


@dataclass
class PenetrationGateResult:
    """G7 穿透阶段输出：判词、明细、逐格行与贴合点对数量。"""
    verdict: str
    info: dict
    rows: list
    links: int
    logs: list = field(default_factory=list)


def run_penetration_gate(arm, meshes, stuck, *, enabled=True, hair_max=3, near=0.0015,
                         hair_arm_exempt="0"):
    """G7 穿透阶段：贴合点对 → 姿态扫 → hair 变号判词。"""
    if not enabled:
        return PenetrationGateResult("SKIP", {}, [], 0, [])
    from core import mesh_penetration_util as pu
    from core import pose_sweep as ps
    R, T = pu.rest_state(arm, meshes)
    L = pu.build_links(R, T, near)
    plan = [("DEF-upper_arm.L", 60.0, 0.0), ("DEF-upper_arm.L", -60.0, 0.0),
            ("DEF-upper_arm.R", 60.0, 0.0), ("DEF-thigh.L", 45.0, 0.0)]
    hair_names = set(pu.hair_parts(arm, meshes))
    n_hair_links = sum(name in hair_names for name in L["A"])
    rows7 = pu.cells(arm, meshes, L, T, plan, stuck=stuck,
                     hair_names=hair_names) if len(L["A"]) else []
    n_ex = 0
    logs = []
    if str(hair_arm_exempt).lower() in ("auto", "1", "yes", "true"):
        arm_g = {b.name for b in arm.data.bones
                 if b.name.split(".")[0] in ("DEF-upper_arm", "DEF-forearm", "DEF-hand")}
        w_arm = 0.0
        for ob in meshes:
            if ps.klass(ob.name) != "hair":
                continue
            gi = {g.index for g in ob.vertex_groups if g.name in arm_g}
            for v in ob.data.vertices:
                for g in v.groups:
                    if g.group in gi:
                        w_arm += g.weight
        if w_arm < 0.5:
            rows7, n_ex = apply_hair_arm_exempt(rows7, w_arm)
            if n_ex:
                logs.append("GATE  note hair-arm-collision 豁免 %d（长发件对臂骨权重和 %.2f<0.5）"
                            % (n_ex, w_arm))
    g7, pen = pu.verdict(rows7, hair_max, n_links=len(L["A"]),
                         n_hair_pieces=len(hair_names), n_hair_links=n_hair_links)
    pen["hair_exempt"] = n_ex
    w = pen.get("worst") or {}
    logs.append("GATE G7 deform_penetration %s｜贴合点对 %d｜hair 变号 %d（拖 %d/卡 %d，限 %d）｜总变号 %d"
                "｜最深 %s%s" % (g7, len(L["A"]), pen["hair"], pen.get("hair_dragged", 0),
                                pen.get("hair_stuck", 0), hair_max, pen["total"],
                                "%.2fmm" % w.get("max_mm", 0) if w else "-",
                                ("｜" + pen["reason"]) if pen.get("reason") else ""))
    ps._clear(arm)
    return PenetrationGateResult(g7, pen, rows7, len(L["A"]), logs)


def run_finger_gate(o):
    """G10 手指计数（必须在 engine 复导之前算，blend 原网格拓扑口径）。"""
    # G10 手指计数（2026-12-10 加）：白模阶段最容易漏的一类——多指/连蹼。只认手部顶点
    # （hand/finger/thumb 组）+ 测地指尖，不看视角。**必须在 engine 复导之前算**：glb 会把
    # 网格按 UV/法线拆成三点小岛（koharu 实测 arm_L 拆成 1192 个分量、指管数成 17），
    # 拓扑口径只能是 blend 原网格；没有 hand 骨的件 SKIP。
    finger_mode = str(o.get("finger-mode", "warn"))
    finger_rows = []
    if finger_mode.lower() != "off":
        try:
            from core import hand_finger_count as fc
        except Exception as e:
            fc = None
            print("GATE G10 finger SKIP（finger_count 不可用：%s）" % e)
        if fc is not None:
            expect = int(o.get("finger-expect", 5))
            _arm = next((x for x in bpy.data.objects
                         if x.type == "ARMATURE" and "DEF-hand.L" in x.data.bones), None)
            for side in ("L", "R"):
                bn = "DEF-hand." + side
                if _arm is None or bn not in _arm.data.bones:
                    continue
                part = str(o.get("finger-part-" + side.lower(), "arm_" + side))
                if part not in bpy.data.objects:
                    continue
                try:
                    r = fc.count_side(side, part, bn, float(o.get("finger-merge", 0.018)), expect)
                except Exception as e:
                    print("GATE G10 finger %s SKIP（%s）" % (side, e))
                    continue
                finger_rows.append(r)
    # --finger-geo-ref <基线 blend>：反向判据。把指头做少的处置必须同时保持几何卫生
    # （触边边长比 p95 ≤ 1.30、自交 0），否则判 G10「改件脏」。基线须同拓扑。
    geo_ref = str(o.get("finger-geo-ref", "") or "")
    if geo_ref and finger_rows:
        try:
            from core import hand_geo_guard as hgg
            import numpy as _np
            for r in finger_rows:
                part = str(r.get("part") or "")
                m = bpy.data.objects.get(part)
                if m is None:
                    continue
                P1 = _np.array([v.co[:] for v in m.data.vertices], dtype=float)
                E = _np.array([[e.vertices[0], e.vertices[1]] for e in m.data.edges])
                with bpy.data.libraries.load(geo_ref, link=False) as (src, dst):
                    dst.objects = [n for n in src.objects if n == part]
                ref = dst.objects[0] if dst.objects else None
                if ref is None:
                    print("GATE G10 geo SKIP %s（基线里没有 %s）" % (r.get("side"), part))
                    continue
                P0 = _np.array([v.co[:] for v in ref.data.vertices], dtype=float)
                if P0.shape != P1.shape:
                    r["geo"] = {"verdict": "SKIP", "why": "拓扑已变（%d→%d 顶点）"
                                % (len(P0), len(P1))}
                    continue
                r["geo"] = hgg.compare(P0, P1, E, tol=float(o.get("finger-geo-tol", 2.0)) / 1000.0)
        except Exception as e:
            print("GATE G10 geo SKIP（%s）" % e)
    g10 = finger_gate_verdict(finger_rows, int(o.get("finger-expect", 5)), finger_mode)
    return finger_rows, g10, finger_mode


def weight_coverage(meshes, deform_set):
    """G2/G2b/G7 共享的逐顶点权重覆盖统计（纯假对象可测）。"""
    good = 0
    worst = None
    stuck = {}          # 件名 -> 权重和<0.9 的顶点位掩码（G7 用来分「拖动」与「卡住」）
    for m in meshes:
        names = [g.name for g in m.vertex_groups]
        is_def = [nm in deform_set for nm in names]
        zero = 0
        for v in m.data.vertices:
            s = 0.0
            for gr in v.groups:                 # 显式循环：25k 顶点逐点 sum(generator) 在莲门禁占比明显
                w = gr.weight
                if w > 0 and is_def[gr.group]:
                    s += w
            if s > 1e-4:
                good += 1
            else:
                zero += 1
                if m.name not in stuck:
                    stuck[m.name] = np.zeros(len(m.data.vertices), dtype=bool)
                stuck[m.name][v.index] = True
        if zero and (worst is None or zero > worst[1]):
            worst = (m.name, zero, len(m.data.vertices))
    return good, worst, stuck


def deform_owner_totals(meshes, deform_set):
    """G4 单骨吃权重统计：只累加变形骨上的正权重。"""
    tot = {}
    for m in meshes:
        names = [g.name for g in m.vertex_groups]
        for v in m.data.vertices:
            for gr in v.groups:
                if not (0 <= gr.group < len(names)):
                    continue
                nm = names[gr.group]
                if nm in deform_set and gr.weight > 0:
                    tot[nm] = tot.get(nm, 0.0) + gr.weight
    return tot


def rigid_part_rows(meshes):
    """G6r 刚体/主导骨按件统计（不依赖 bpy；空件跳过）。"""
    rigid_rows = []
    dom_rows = []
    for m in meshes:
        n = len(m.data.vertices)
        if not n:
            continue
        nb = 0
        tot = {}
        gi = [g.name for g in m.vertex_groups]
        ngi = len(gi)
        for v in m.data.vertices:
            live_n = 0
            for g in v.groups:
                w = g.weight
                if w > 1e-3:
                    live_n += 1
                    gidx = g.group
                    nm = gi[gidx] if gidx < ngi else None
                    if nm:
                        tot[nm] = tot.get(nm, 0.0) + float(w)
            if live_n <= 1:
                nb += 1
        rigid_rows.append((m.name, nb, n))
        s = sum(tot.values())
        dom_bone = max(tot, key=tot.get) if tot else ""
        dom_rows.append((m.name, (max(tot.values()) / s) if s > 0 else 0.0, n, dom_bone))
    return rigid_rows, dom_rows


def run_bone_live_gate(arm, meshes, probes, probe_empty, probe_deg, min_move, min_verts):
    """G3 死骨检测：每根探针骨转一个角度，看皮动没动（探针期临时静音约束并恢复）。"""
    # G3 死骨检测：每根探针骨转一个角度，看皮动没动
    # 坑（实测）：rigify 的 DEF-* 挂着 `COPY_TRANSFORMS`（源=骨架自身），直接改
    # `pose.bones[x].rotation_euler` 会被约束**整个盖掉**，位移读 0.0mm → 9 根骨全报死。
    # 这不是死骨，是「测法被约束吃了」。所以探针期间把该骨的约束**临时静音**，
    # 测完原样恢复；读数旁边打印静音个数，避免下一次又被当成结论。
    dg = bpy.context.evaluated_depsgraph_get()
    rest = _eval_pts(meshes, dg)
    dead, moves, muted_n = [], [], 0
    # 探针名回退（ADR §二十.28）：手绑/Rigify 混用的资产里形变骨可能就叫 `upper_arm.L`，
    # 没有 `DEF-` 前缀。缺 DEF-xxx 时按裸名再找一次，并在 JSON 记录 bone_type，别当成死骨。
    all_modes = pose_state.capture_rotation_modes(arm)
    plan = []
    for bn in probes:
        if bn in arm.pose.bones:
            plan.append((bn, bn, "deform"))
        elif bn.startswith("DEF-") and bn[4:] in arm.pose.bones:
            plan.append((bn, bn[4:], "raw"))
        else:
            plan.append((bn, None, "missing"))
    for bn, actual, kind in plan:
        if bn in probe_empty:
            moves.append((bn, None, 0, None, "expected_empty"))
            continue
        pb = arm.pose.bones.get(actual) if actual else None
        if pb is None:
            moves.append((bn, None, 0, None, kind))
            continue
        cons = [(c, c.mute) for c in pb.constraints]
        old_basis = pb.matrix_basis.copy()
        old = list(pb.rotation_euler)
        try:
            for c, _ in cons:
                c.mute = True
            muted_n += len(cons)
            pb.rotation_mode = "XYZ"
            pb.rotation_euler = (old[0] + math.radians(probe_deg), old[1], old[2])
            bpy.context.view_layer.update()
            dg = bpy.context.evaluated_depsgraph_get()
            now = _eval_pts(meshes, dg)
            mm = max((max_disp(a, b) for a, b in zip(rest, now)), default=0.0)
            nv = sum(moved_count(a, b, min_move) for a, b in zip(rest, now))
        finally:
            pose_state.restore_rotation_modes(arm, all_modes)
            pb.matrix_basis = old_basis
            for c, m0 in cons:
                c.mute = m0
            bpy.context.view_layer.update()
        moves.append((bn, mm, nv, actual, kind))
        if mm < min_move or nv < min_verts:
            dead.append(bn)
    g3 = "FAIL" if dead else "OK"
    return g3, moves, dead, muted_n


@dataclass
class GateReportState:
    """GATE JSON 组装所需的显式阶段输出/输入（替代 locals() 隐式字典）。"""
    wsrc: object
    fail: object
    warns: object
    max_share: object
    min_cov: object
    min_move: object
    min_verts: object
    max_owner: object
    probe_deg: object
    arm: object
    meshes: object
    total: object
    _scope: object
    _scope_v: object
    o: object
    g1: object
    big: object
    g2: object
    cov: object
    worst: object
    g3: object
    moves: object
    probe_empty: object
    dead: object
    g4: object
    owner: object
    top: object
    g5: object
    height: object
    g2b: object
    part_zero: object
    part_partial: object
    g8: object
    clip_info: object
    g10: object
    finger_mode: object
    finger_rows: object
    g9: object
    chain_mode: object
    weighted: object
    chain_bad: object
    engine: object
    dm: object
    union_all: object
    union: object
    union_class: object
    bb_multi: object
    g6: object
    g6_raw: object
    g6_shot: object
    worst6: object
    rows6: object
    g6t: object
    torso_probe: object
    tclasses: object
    worst_t: object
    wt: object
    wpart: object
    wbone: object
    sect_png: object
    sect_mat: object
    mat_cells: object
    mat_rows: object
    rows_t: object
    tb: object
    arm_b: object
    arm_parts: object
    pb_all: object
    _bmap: object
    g7: object
    pen: object
    g6r: object
    rigid_share: object
    raw_share: object
    g6r_raw: object
    acc_rows: object
    acc_share: object
    acc_verdict: object
    rigid_parts: object
    dom_bad: object
    shadow6: object = field(default_factory=dict)


def build_gate_report(st):
    """GateReportState → GATE JSON 文档（字段顺序与旧实现一致）。"""
    wsrc = st.wsrc
    fail, warns = st.fail, st.warns
    max_share, min_cov, min_move = st.max_share, st.min_cov, st.min_move
    min_verts, max_owner, probe_deg = st.min_verts, st.max_owner, st.probe_deg
    arm, meshes, total = st.arm, st.meshes, st.total
    _scope, _scope_v = st._scope, st._scope_v
    o = st.o
    g1, big = st.g1, st.big
    g2, cov, worst = st.g2, st.cov, st.worst
    g3, moves, probe_empty, dead = st.g3, st.moves, st.probe_empty, st.dead
    g4, owner, top = st.g4, st.owner, st.top
    g5, height = st.g5, st.height
    g2b, part_zero, part_partial = st.g2b, st.part_zero, st.part_partial
    g8, clip_info = st.g8, st.clip_info
    g10, finger_mode, finger_rows = st.g10, st.finger_mode, st.finger_rows
    g9, chain_mode, weighted, chain_bad = st.g9, st.chain_mode, st.weighted, st.chain_bad
    engine, dm = st.engine, st.dm
    union_all, union, union_class, bb_multi = st.union_all, st.union, st.union_class, st.bb_multi
    g6, g6_raw, g6_shot = st.g6, st.g6_raw, st.g6_shot
    worst6, rows6 = st.worst6, st.rows6
    g6t, torso_probe, tclasses = st.g6t, st.torso_probe, st.tclasses
    worst_t, wt, wpart, wbone = st.worst_t, st.wt, st.wpart, st.wbone
    sect_png, sect_mat, mat_cells, mat_rows = st.sect_png, st.sect_mat, st.mat_cells, st.mat_rows
    rows_t, tb, arm_b, arm_parts, pb_all, _bmap = (
        st.rows_t, st.tb, st.arm_b, st.arm_parts, st.pb_all, st._bmap)
    g7, pen = st.g7, st.pen
    g6r, rigid_share, raw_share, g6r_raw = st.g6r, st.rigid_share, st.raw_share, st.g6r_raw
    acc_rows, acc_share, acc_verdict = st.acc_rows, st.acc_share, st.acc_verdict
    rigid_parts, dom_bad = st.rigid_parts, st.dom_bad
    doc = {"rev": GATE_REV,
           "weights_source": wsrc,
           "fail": fail,
           "warns": warns,
           "thresholds": {"max_share": max_share, "min_cov": min_cov,
                          "min_move_mm": min_move, "min_moved_verts": min_verts,
                          "max_owner": max_owner,
                          "probe_deg": probe_deg},
           "scope": {"verdict": _scope_v, "arm": arm.name, "meshes": len(meshes),
                     "verts": total, "unbound": _scope["unbound"],
                     "other_armatures": _scope["other"]},
           "g1": {"verdict": g1, "max_share": round(big / max(1, total), 4),
                  "parts": len(meshes), "verts": total},
           "g2": {"verdict": g2, "coverage": round(cov, 4), "worst": worst},
           "g3": {"verdict": g3,
                  "moves": {b: {"max_mm": (None if m is None else round(m, 2)),
                                "n_moved": c, "as": a, "bone_type": k}
                            for b, m, c, a, k in moves},
                  "expected_empty": sorted(probe_empty),
                  "min_moved_verts": min_verts, "dead": dead},
           "g4": {"verdict": g4, "owner": round(owner, 4),
                  "top": [[k, round(v, 2)] for k, v in top]},
           "g5": {"verdict": "WARN" if g5 else "OK", "height_m": round(height, 4),
                  "bones": [[n, round(r, 3)] for n, r in g5]},
           "g2b": {"verdict": g2b,
                   "zero_parts": [{"part": nm, "zero": nz, "verts": n} for nm, nz, n in part_zero],
                   "partial_parts": [{"part": nm, "zero": nz, "verts": n} for nm, nz, n in part_partial]},
           "g8": {"verdict": g8,
                  "clips": clip_info.get("clips", []),
                  "dead": [{"part": r["part"], "move_mm": round(r["move_mm"], 1),
                            "bone_mm": round(r["bone_mm"], 1)} for r in clip_info.get("dead", [])],
                  "big_suspect": [{"part": r["part"], "move_mm": round(r["move_mm"], 1),
                                   "bone_mm": round(r["bone_mm"], 1), "dom": r.get("dom")}
                                  for r in clip_info.get("big_suspect", [])],
                  "reason": clip_info.get("reason")},
           "g10": {"verdict": g10, "mode": finger_mode,
                   "expect": int(o.get("finger-expect", 5)),
                   "sides": [{"side": r["side"], "digits": r["digits"],
                              "hand_verts": r["hand_verts"],
                              "tips": r["tip_candidates"],
                              "web": r.get("web"),
                              "points": [p for _, p in r["points"]]} for r in finger_rows]},
           "g9": {"verdict": g9, "mode": chain_mode,
                  "weighted": len(weighted),
                  "broken": [{"bone": b, "parent": p, "verts": n}
                             for b, p, n in chain_bad]},
           "engine": bool(engine),
           "deform_model": dm,
           "union": ("all" if union_all else bool(union)),
           "union_class": union_class if union_all else None,
           "bbone_multi": len(bb_multi),
           "g6": {"verdict": g6, "verdict_raw": g6_raw,
                  "auto_shot": g6_shot,
                  "worst": {c: (None if not worst6.get(c) else
                                {"p999": round(worst6[c]["p999"], 3),
                                 "max": round(worst6[c]["ratio"], 3),
                                 "part": worst6[c]["part"]}) for c in ("skin", "hair", "cloth")},
                  "cells": len(rows6),
                  "parts": [] if union else _by_part(rows6)},
           "g6t": {"verdict": g6t,
                   "torso_probe": torso_probe,
                   "classes": sorted(tclasses),
                   "worst": (None if not worst_t else
                             {"p999": round(wt["p999"], 3),
                              "els": round(wt.get("els", 0.0), 4),
                              "abs_p999_mm": round(wt.get("abs_p999_mm", 0.0), 2),
                              "abs_max_mm": round(wt.get("abs_max_mm", 0.0), 2),
                              "class": wt.get("class"),
                              "spike_rate": round(wt.get("spike_rate", 0.0), 5),
                              "part": wpart,
                              "bone": wbone,
                              "deg": wt["x"]}),
                   "auto_section": sect_png,
                   "auto_section_matrix": sect_mat,
                   "auto_section_matrix_cells": mat_cells,
                   "section_matrix_rows": mat_rows,
                   "parts": [] if union else
                            _by_part(rows_t, {n: (set(tb + arm_b) if n in arm_parts
                                                  else set(tb)) for n in pb_all}, _bmap)},
           "g7": ({"verdict": g7, "hair_dragged": pen.get("hair_dragged"),
                   "hair_stuck": pen.get("hair_stuck"), "cells": pen.get("cells", {}),
                   "worst": pen.get("worst")} |
                  ({"hair": pen.get("hair"), "total": pen.get("total"), "hair_links": pen.get("hair_links"),
                    "limit": pen.get("limit"), "reason": pen.get("reason")} if pen else {})),
           "motion_smoke": {"ran": bool(rows6 or clip_info.get("clips")),
                            "g6": g6, "g8": g8,
                            "clip": len(clip_info.get("clips", [])),
                            "cells": len(rows6),
                  "parts": _by_part(rows6)},
           "g6r": {"verdict": g6r, "rigid_share": round(100 * rigid_share, 2),
                   "raw_verdict": g6r_raw, "raw_share": round(100 * raw_share, 2),
                   "accessories": [{"part": nm, "verts": n} for nm, n, _nv in acc_rows],
                   "accessory_share": round(100 * acc_share, 2),
                   "accessory_verdict": acc_verdict,
                   # 只导「真刚体」件（nb/n≥0.95），不是全部 62 件；dom_bad 单独列
                   "parts": [{"part": nm, "verts": n} for nm, n in rigid_parts],
                   "dom_parts": [{"part": nm, "share": round(sh, 3), "verts": n}
                                 for nm, sh, n in sorted(dom_bad, key=lambda x: -x[2])[:10]]},
           "verdict": "FAIL" if fail else "OK"}
    if (st._scope or {}).get("mesh_scope"):
        doc["mesh_scope"] = dict(st._scope["mesh_scope"])
    if getattr(st, "shadow6", None):
        doc["g6"]["shadow"] = st.shadow6
    return doc


def skeleton_chain_gate(arm, meshes, tags_path=None):
    """G9 骨架摊派：带权重的骨必须挂在带权重的骨下（返回 weighted, chain_bad）。"""
    # G9 骨架摊派（2026-12-09 加）：带权重的骨必须挂在带权重的骨下，否则引擎摊派时冻结
    wcnt = {}
    for m in meshes:
        gname = [g.name for g in m.vertex_groups]
        ng = len(gname)
        for v in m.data.vertices:
            for gr in v.groups:
                if gr.weight > 0:
                    gi = gr.group
                    nm = gname[gi] if gi < ng else None
                    wcnt[nm] = wcnt.get(nm, 0) + 1
    bones_all = {b.name for b in arm.data.bones}
    parent_of = {b.name: (b.parent.name if b.parent else None) for b in arm.data.bones}
    weighted = {n for n in wcnt if n in bones_all}
    chain_bad = [[b, parent_of.get(b), wcnt.get(b, 0)] for b in sorted(weighted)
                 if parent_of.get(b) not in weighted and parent_of.get(b) not in ("root", None)]
    # 2026-12-10 四十六轮：G9 也按同一张标签表豁免——「分段刚性 + 零权重过桥」是**结构形状**，
    # 不是绑错：中间 G06–G10 只做关节树，承重只在段骨上。判据收窄到「断点两端都在同一条 built 链里」，
    # 跨链的断点照样报（防止拿一张宽标签把真断链一起免掉）。
    if tags_path:
        from core import bone_tags as _bt
        _td = _bt.load(tags_path)
        _structural = set()
        for _t in _bt.built_tags(_td):
            _structural |= set(_t.get("joints") or [])
        _ex9 = [r for r in chain_bad if r[0] in _structural and r[1] in _structural]
        if _ex9 and len(_ex9) + len([r for r in chain_bad if r not in _ex9]) != len(chain_bad):
            print("EXEMPT-SHAPE G9 豁免切分不守恒", file=sys.stderr)
            raise SystemExit(2)
        if _ex9:
            print("GATE G9 exempt %d 条（built 链内零权重过桥）：%s｜非豁免断链 %d 条"
                  % (len(_ex9), "，".join("%s←%s" % (b, p) for b, p, _n in _ex9),
                     len(chain_bad) - len(_ex9)))
            chain_bad = [r for r in chain_bad if r not in _ex9]
    return weighted, chain_bad


def _auto_section_now(sc, o, part, bone, deg, out_png, hot_edges=False):
    z, n_hot = sc.hottest_z(part, bone, deg)
    if z is None:
        return "", None
    p = sc.render_slice(part, z, out_png, px=560, scale=float(o.get("section-scale", 0.34)),
                        hot=hot_edges)
    if p:
        print("SECTION %s @%s %+.0f° z=%.3f（热边 %d 条）-> %s"
              % (part, bone, deg, z, n_hot, out_png))
    return p, z


def auto_section(o, part, bone, deg, out_png, hot_edges=False, arm=None):
    """G6t 判红自动切面（原 main 内嵌函数；失败返回 ("", None) 不把判词带崩）。

    `hottest_z` 会把目标骨 set_world 成 XYZ 且保持姿势给 `render_slice` 拍摄；
    这里统一包一层保护：无论切面成功、无热边还是抛异常，退出都清姿态并恢复旋转模式。
    """
    # 判红自动切面（ADR §二十.16）：G6t FAIL 时按「最热边高度」切一刀出图。
    # 为什么挂在闸门里而不是事后手搓：判红的瞬间才知道是哪根骨、哪个角度、哪个件；
    # 隔一天再查，`worst_bone/deg` 是有的，但「坏在哪一圈」得重新摆姿势才算得出来。
    try:
        from core import section_compare as _sc
    except Exception:
        return "", None
    if arm is None:
        find_arm = getattr(_sc, "_main_armature", None)
        arm = find_arm() if callable(find_arm) else None
    if arm is None:
        return _auto_section_now(_sc, o, part, bone, deg, out_png, hot_edges)
    from core import pose_sweep as ps
    with pose_state.preserve_rotation_modes(arm, clear=ps._clear, flush=ps._flush):
        return _auto_section_now(_sc, o, part, bone, deg, out_png, hot_edges)


@dataclass
class PartitionGateResult:
    """G1 最大件占比阶段输出。"""
    verdict: str
    big: int
    total: int
    share: float
    log: str


def run_partition_gate(meshes, total, max_share):
    big = max(len(m.data.vertices) for m in meshes)
    share = big / max(1, total)
    g1 = share_verdict(share, max_share)
    log = ("GATE G1 part_share %s 最大件 %.1f%%（%d/%d 顶点，%d 件，阈值 ≤%.0f%%）"
           % (g1, 100.0 * share, big, total, len(meshes), 100 * max_share))
    return PartitionGateResult(g1, big, total, share, log)


@dataclass
class HeatCoverageResult:
    """G2 热权重覆盖阶段输出（含零权重位掩码，供 G2b/G7 复用）。"""
    verdict: str
    good: int
    worst: object
    stuck: dict
    coverage: float
    total: int
    log: str


def run_heat_coverage_gate(meshes, deform_set, total, min_cov):
    good, worst, stuck = weight_coverage(meshes, deform_set)
    cov = good / max(1, total)
    g2 = coverage_verdict(cov, min_cov)
    log = ("GATE G2 heat_cov %s 有权重覆盖 %.1f%%（%d/%d）%s"
           % (g2, 100 * cov, good, total,
              "" if not worst else "｜最差 %s %d/%d 顶点" % worst))
    return HeatCoverageResult(g2, good, worst, stuck, cov, total, log)


@dataclass
class PartWeightResult:
    """G2b 件级零权重阶段输出。"""
    verdict: str
    part_zero: list
    part_partial: list
    rows: list
    log: str


def run_part_weight_gate(meshes, stuck, min_verts):
    rows = []
    for m in meshes:
        n = len(m.data.vertices)
        mask = stuck.get(m.name)
        rows.append((m.name, int(np.count_nonzero(mask)) if mask is not None and n else 0, n))
    g2b, part_zero, part_partial = part_weight_verdict(rows, int(min_verts))
    log = ("GATE G2b part_weights %s%s%s"
           % (g2b,
              "" if not part_zero else "｜零权重件 %d：%s"
              % (len(part_zero), "，".join("%s %d/%d" % r for r in part_zero)),
              "" if not part_partial else "｜部分零权重 %d：%s"
              % (len(part_partial), "，".join("%s %d/%d (%d%%)"
                                             % (r[0], r[1], r[2], 100 * r[1] // max(1, r[2]))
                                             for r in part_partial))))
    return PartWeightResult(g2b, part_zero, part_partial, rows, log)


@dataclass
class OwnerShareResult:
    """G4 单骨吞权重阶段输出。"""
    verdict: str
    owner: float
    top: list
    totals: dict
    log: str


def run_owner_share_gate(meshes, deform_set, max_owner):
    tot = deform_owner_totals(meshes, deform_set)
    top = sorted(tot.items(), key=lambda kv: -kv[1])[:3]
    owner = top[0][1] / max(1.0, sum(tot.values())) if top else 0.0
    g4 = owner_verdict(owner, max_owner)
    log = ("GATE G4 owner_share %s 最大骨 %s 占 %.1f%%（阈值 ≤%.0f%%）｜前三 %s"
           % (g4, top[0][0] if top else "-", 100 * owner, 100 * max_owner,
              ", ".join("%s %.1f%%" % (k, 100 * v / max(1e-9, sum(tot.values())))
                        for k, v in top)))
    return OwnerShareResult(g4, owner, top, tot, log)


@dataclass
class BoneExtentResult:
    """G5 骨长合理性阶段输出。"""
    verdict: str
    height: float
    suspicious: list
    log: str


def run_bone_extent_gate(arm, meshes, weighted, engine=False):
    zs = [(m.matrix_world @ v.co).z for m in meshes for v in m.data.vertices]
    height = max(zs) - min(zs) if zs else 0.0
    # engine 口径下导入器会把所有骨标成 use_deform（含 IK target / MCH），
    # 那不是「这块皮会被谁拖走」，只拿真正吃到权重的骨来判（否则 15 根控制骨全是假 WARN）。
    _g5_bones = [(b.name, b.length) for b in arm.data.bones
                 if (b.name in weighted if engine else b.use_deform)]
    g5 = suspect_bones(_g5_bones, height)
    log = ("GATE G5 bone_extent %s 可疑骨 %d 根%s｜阈值 长>%.2fH（身高 %.0fmm）"
           % ("WARN" if g5 else "OK", len(g5),
              "" if not g5 else "：" + ", ".join("%s %.2fH" % (n, r) for n, r in g5),
              0.35, height * 1000.0))
    return BoneExtentResult("WARN" if g5 else "OK", height, g5, log)


def format_bone_live_log(g3, moves, dead, muted_n, probe_deg, min_move, min_verts):
    detail = "，".join("%s%s:%.1fmm/%dv" % (b, "" if a in (None, b) else "→%s" % a,
                                            m if m is not None else float("nan"), c)
                       for b, m, c, a, _k in moves)
    return ("GATE G3 bone_live %s 转 %.0f° 位移 %s｜阈值 ≥%.1fmm 且 ≥%d 顶点%s%s"
            % (g3, probe_deg, detail, min_move, min_verts,
               "" if not dead else "｜死骨 %d 根：%s" % (len(dead), ", ".join(dead)),
               "" if not muted_n else "｜（探针期静音 %d 个约束：COPY_TRANSFORMS 会盖掉直接摆骨）" % muted_n))


def format_finger_count_log(g10, finger_rows):
    return ("GATE G10 finger_count %s｜%s%s"
            % (g10,
               "，".join("%s %d 指（%d 顶点、候选 %d、蹼 %.2f）"
                         % (r["side"], r["digits"], r["hand_verts"], r["tip_candidates"],
                            (r.get("web") or {}).get("max_ratio", 0.0))
                         for r in finger_rows) or "无手件",
               "｜blend 拓扑口径（引擎复导会按 UV/法线拆点，指管不可数）"))


@dataclass
class ScopeGateResult:
    """骨架选择 + 作用域结论阶段输出（None 表示入口应返回 2）。"""
    arm: object
    meshes: list
    bmap: dict
    deform: list
    total: int
    scope: dict
    scope_verdict: str
    logs: list


def run_engine_roundtrip():
    """--engine：glb 导出再导入，返回日志行（不改判词逻辑）。"""
    tmp = engine_tmp_path()
    try:
        bpy.ops.export_scene.gltf(filepath=tmp, export_format="GLB", export_skins=True,
                                  export_all_influences=False, export_materials="NONE",
                                  use_selection=False)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.gltf(filepath=tmp)
    finally:
        try:
            os.remove(tmp)
        except OSError as e:
            print("GATE ENGINE 清理临时 glb 失败：%s" % e)
    return ("GATE ENGINE glb 复导（约束烘进层级，B-Bone 折单段）｜顶点会按 UV/法线拆点，"
            "件内绝对数不可与 blend 口径直接对比")


def resolve_gate_scope(o):
    """选主骨架并汇总作用域；无可跑骨架/网格时打印原因并返回 None。"""
    arms = [x for x in bpy.data.objects if x.type == "ARMATURE"]
    if not arms:
        print("GATE arm 找不到骨架")
        return None
    _objs = list(bpy.context.view_layer.objects)
    want = str(o.get("arm", ""))
    if want:
        arm = next((x for x in arms if x.name == want), None)
        if arm is None:
            print("GATE arm 找不到骨架 %s（有：%s）" % (want, ", ".join(x.name for x in arms)))
            return None
    else:
        arm = bs.pick_primary_armature(_objs, tie_break=lambda x: len(_deform_names(x)))
        if arm is None:
            arm = max(arms, key=lambda x: len(_deform_names(x)))
    scope = bs.scope_summary(_objs, arm=arm)
    meshes = scope["meshes"]
    from core.mesh_scope import build_mesh_scope, MODE_ALL_BOUND
    from core.pose_targets import tri_order_digest
    import riglib
    ms = build_mesh_scope(_objs, arm=arm, mode=MODE_ALL_BOUND)
    tris = riglib.fetch_tris(ms.meshes, bpy.context.evaluated_depsgraph_get())
    scope["mesh_scope"] = {
        "mode": ms.mode,
        "source_hash": ms.source_hash,
        "mesh_order": list(ms.mesh_names),
        "vertex_counts": dict(sorted(ms.vertex_counts.items())),
        "tri_counts": {n: int(len(tris.get(n, []))) for n in ms.mesh_names},
        "mesh_source_hashes": dict(sorted(ms.mesh_source_hashes.items())),
        "face_order_hashes": {n: tri_order_digest(tris[n]) for n in ms.mesh_names if n in tris},
        "mesh_parts": ms.part_map(),
        "parts": ms.parts_summary(),
    }
    bmap = {ob.name: ob.get("rig_breadth") for ob in meshes}
    if not meshes:
        print("GATE arm 骨架 %s 下没有网格（骨架：%s）"
              % (arm.name, ", ".join("%s=%d件" % (x.name, len(_meshes(x))) for x in arms)))
        return None
    deform = _deform_names(arm)
    total = sum(len(m.data.vertices) for m in meshes)
    scope_verdict = bs.scope_verdict(scope["unbound"], scope["other"])
    logs = ["GATE scope %s｜主骨架 %s 绑定件 %d｜未绑定 %d｜其他骨架 %d"
            % (scope_verdict, arm.name, len(meshes), len(scope["unbound"]),
               sum(len(v) for v in scope["other"].values()))]
    if scope["unbound"]:
        logs.append("GATE scope 未绑定网格：" + ", ".join(scope["unbound"]))
    if scope["other"]:
        logs.append("GATE scope 其他骨架网格：" + "; ".join(
            "%s(%s)" % (k, ",".join(v)) for k, v in scope["other"].items()))
    return ScopeGateResult(arm, meshes, bmap, deform, total, scope, scope_verdict, logs)


@dataclass
class DeformModelResult:
    """形变模型选择阶段输出。"""
    model: str
    bbone_multi: list
    log: str


def configure_deform_model(arm, o):
    bb_multi = [(b.name, b.bbone_segments) for b in arm.data.bones if b.bbone_segments > 1]
    dm = resolve_deform_model(str(o.get("deform-model", "")), len(bb_multi))
    if "collapse-bbones" in o or dm == "lbs":
        for b in arm.data.bones:
            if b.bbone_segments > 1:
                b.bbone_segments = 1
        dm = "lbs"
    log = ("GATE deform_model %s｜B-Bone 多段骨 %d 根%s"
           % (dm, len(bb_multi), "" if dm == "bbone" else "（已折叠为单段）"))
    return DeformModelResult(dm, bb_multi, log)


@dataclass
class ChainGateResult:
    """G9 骨架摊派阶段输出。"""
    verdict: str
    weighted: list
    broken: list
    log: str


def run_chain_gate(arm, meshes, tags_path=None, mode="warn"):
    weighted, chain_bad = skeleton_chain_gate(arm, meshes, tags_path)
    g9 = chain_verdict(len(chain_bad), mode)
    log = ("GATE G9 skeleton_chain %s｜带权重骨 %d｜断链 %d%s%s"
           % (g9, len(weighted), len(chain_bad),
              "（mode=%s）" % mode if mode != "warn" else "",
              "" if not chain_bad else "：" + "，".join(
                  "%s←%s %d" % (b, p, n) for b, p, n in chain_bad[:6])
              + (" 等" if len(chain_bad) > 6 else "")))
    return ChainGateResult(g9, weighted, chain_bad, log)


def main(argv=None) -> int:
    o, _cfg = parse_gate_options(argv)
    max_share = _cfg["max_share"]
    min_cov = _cfg["min_cov"]
    min_move = _cfg["min_move"]
    max_owner = _cfg["max_owner"]
    probe_deg = _cfg["probe_deg"]
    chain_mode = _cfg["chain_mode"]
    g6_abs = _cfg["g6_abs"]
    probes = _cfg["probes"]
    probe_empty = _cfg["probe_empty"]
    quiet = _cfg["quiet"]
    engine = _cfg["engine"]

    finger_rows, g10, finger_mode = run_finger_gate(o)

    # --engine：把当前件导出成 glb 再重导入，后面所有闸都在**无约束骨链**上跑。
    if engine:
        print(run_engine_roundtrip())

    # 骨架选择：--arm 显式 > 绑网格顶点最多 > 形变骨最多；作用域与选臂同源。
    scope_res = resolve_gate_scope(o)
    if scope_res is None:
        return 2
    arm, meshes, _bmap = scope_res.arm, scope_res.meshes, scope_res.bmap
    deform, total = scope_res.deform, scope_res.total
    _scope, _scope_v = scope_res.scope, scope_res.scope_verdict
    for line in scope_res.logs:
        print(line)

    # 形变模型自报（ADR §二十.11）：显式指定 > 多段 B-Bone 则 bbone，否则 lbs。
    dm_res = configure_deform_model(arm, o)
    dm, bb_multi = dm_res.model, dm_res.bbone_multi
    print(dm_res.log)

    # G1 最大件占比
    part_share = run_partition_gate(meshes, total, max_share)
    g1, big = part_share.verdict, part_share.big
    print(part_share.log)

    # G2 heat 覆盖（**至少一个 DEF 组有权重**就够）
    # 口径修正（ADR §二十.29）：原来是「权重和 ≥0.9」。Armature 修改器在变形时会按
    # 顶点总权重归一化，所以 `spine.002 0.45 + spine.003 0.30`（和 0.75）和 1.00 的
    # 效果完全一样。matsuri 源权重里有 4563 个顶点和落在 0.5–0.9（美术手刷未 Normalize
    # All），旧口径把它们判成「heat 没覆盖」→ 触发了整模重绑，反而把 1.76×/2.18× 的
    # 好权重换成 2.92×/3.04× 并摘掉臂骨（G3 FAIL）。这里只判「一个变形权重都没有」。
    deform_set = set(deform)
    heat = run_heat_coverage_gate(meshes, deform_set, total, min_cov)
    good, worst, stuck, cov, g2 = heat.good, heat.worst, heat.stuck, heat.coverage, heat.verdict
    print(heat.log)

    # G9 骨架摊派（2026-12-09 加）：带权重的骨必须挂在带权重的骨下，否则引擎摊派时冻结
    chain = run_chain_gate(arm, meshes, o.get("tags"), chain_mode)
    g9, weighted, chain_bad = chain.verdict, chain.weighted, chain.broken
    print(chain.log)

    print(format_finger_count_log(g10, finger_rows))
    # G2b 件级零权重（2026-12-09 加）：G2 是**整模**口径，一个整件全零权重会被别的件的
    # 好权重平均进 100%（unicorn 的 hair_long_L 7136 顶点就是这么被漏掉的，还是单壳守卫
    # 顺带撞见的）。方向与 fit_probe 的骨→件 `EMPTY(nw=0)` 对称：这里是 件→骨。
    part_w = run_part_weight_gate(meshes, stuck, int(o.get("part-min-verts", 200)))
    g2b, part_zero, part_partial = part_w.verdict, part_w.part_zero, part_w.part_partial
    print(part_w.log)

    rigid = run_rigid_gate(
        meshes, total, tags_path=o.get("tags"),
        warn=float(o.get("rigid-warn", 0.03)),
        fail=float(o.get("rigid-fail", 0.10)),
        part_min_verts=float(o.get("rigid-part-min", 8)),
        accessory_ext=float(o.get("rigid-accessory-ext", 0.10)),
        distal_exempt=str(o.get("rigid-exempt-distal", "0")) not in ("0", "", "false", "False"),
    )
    g6r, rigid_share, rigid_parts = rigid.verdict, rigid.rigid_share, rigid.rigid_parts
    g6r_raw, raw_share = rigid.raw_verdict, rigid.raw_share
    acc_rows, acc_share, acc_verdict = (
        rigid.accessories, rigid.accessory_share, rigid.accessory_verdict)
    dom_bad = rigid.dom_bad
    for line in rigid.logs:
        print(line)

    # G3 死骨检测：每根探针骨转一个角度，看皮动没动
    min_verts = int(o.get("min-moved-verts", 20))
    g3, moves, dead, muted_n = run_bone_live_gate(
        arm, meshes, probes, probe_empty, probe_deg, min_move, min_verts)
    print(format_bone_live_log(g3, moves, dead, muted_n, probe_deg, min_move, min_verts))

    # G4 单骨吞权重
    owner_gate = run_owner_share_gate(meshes, deform_set, max_owner)
    g4, owner, top = owner_gate.verdict, owner_gate.owner, owner_gate.top
    print(owner_gate.log)

    # G5 骨长合理性（跨半身废骨）：只 WARN
    extent = run_bone_extent_gate(arm, meshes, weighted, engine=engine)
    g5, height = extent.suspicious, extent.height
    print(extent.log)

    do_deform = str(o.get("deform-check", "1")) not in ("0", "false", "no")
    deform = run_deform_gate(
        arm, meshes,
        enabled=do_deform,
        union=o.get("union", "0"),
        union_class=str(o.get("union-class", "cloth")),
        deform_bones=o.get("deform-bones", DEFAULT_DEFORM_BONES),
        x_range=o.get("deform-x", "-60,60,60"),
        z_range=o.get("deform-z", "-60,60"),
        skin_limit=float(o.get("limit-skin", rp.ACCEPT_STRETCH_SKIN)),
        hair_limit=float(o.get("limit-hair", rp.ACCEPT_STRETCH_HAIR)),
        cloth_limit=float(o.get("limit-cloth", rp.ACCEPT_STRETCH_CLOTH)),
        abs_floor=g6_abs,
        shadow_refine=int(o.get("g6-shadow-refine", 0) or 0),
        shadow_mode=str(o.get("g6-shadow-mode", "risk")),
    )
    g6, g6_raw, g6_shot = deform.verdict, deform.verdict_raw, deform.auto_shot
    worst6, rows6 = deform.worst, deform.rows
    annotate_worst_faces(rows6, meshes)
    union, union_all, union_class = deform.union, deform.union_all, deform.union_class
    torso = run_torso_gate(
        arm, meshes,
        enabled=str(o.get("torso-check", "1")) not in ("0", "false", "no"),
        deform_enabled=do_deform,
        bones=o.get("torso-bones"), deg=o.get("torso-deg"),
        classes=str(o.get("torso-classes", "cloth")),
        union=union, union_all=union_all, union_class=union_class,
        cloth_limit=(deform.limits.get("cloth") if do_deform else None),
        skin_limit=float(o.get("limit-skin", rp.ACCEPT_STRETCH_SKIN)),
        hair_limit=float(o.get("limit-hair", rp.ACCEPT_STRETCH_HAIR)),
        spike_rate=float(o.get("torso-spike-rate", 0.005)),
        abs_floor=float(o.get("torso-abs-floor", 15.0)),
        skin_mode=str(o.get("torso-skin", "warn")).lower(),
        section=not ("no-section" in o), out_json=o.get("json"),
        section_matrix=str(o.get("section-matrix", "1")).lower() not in ("0", "no", "false"),
        section_px=int(o.get("section-px", 200)),
        section_scale=float(o.get("section-scale", 0.34)),
    )
    g6t, worst_t, rows_t = torso.verdict, torso.worst, torso.rows
    tclasses, tb, torso_probe = torso.classes, torso.bones, torso.probe
    pb_all, arm_b, arm_parts = torso.pb_all, torso.arm_b, torso.arm_parts
    wt, wpart, wbone = torso.wt, torso.worst_part, torso.worst_bone
    sect_png, sect_mat, mat_cells, mat_rows = (
        torso.section_png, torso.section_mat, torso.matrix_cells, torso.matrix_rows)

    penetration = run_penetration_gate(
        arm, meshes, stuck,
        enabled=str(o.get("pen-check", "1")) not in ("0", "false", "no"),
        hair_max=int(o.get("pen-hair-max", 3)),
        near=float(o.get("pen-near", 0.0015)),
        hair_arm_exempt=o.get("hair-arm-exempt", "0"),
    )
    g7, pen = penetration.verdict, penetration.info
    for line in penetration.logs:
        print(line)

    clip = run_clip_gate(
        arm, meshes,
        enabled=str(o.get("clip-check", "1")) not in ("0", "false", "no"),
        picks=str(o.get("clip-pick", "")).split(","),
        max_n=int(o.get("clip-max", 2)),
        step=int(o.get("clip-step", 8)),
        dead_r=float(o.get("clip-dead", 0.20)),
        wild_r=float(o.get("clip-wild", 2.0)),
        min_bone_mm=float(o.get("clip-min-bone-mm", 20.0)),
    )
    g8, clip_info = clip.verdict, clip.info
    if clip.ran:
        print(clip.log)

    summary = summarize_gate_verdict(
        _scope, g1=g1, g2=g2, g2b=g2b, g3=g3, g4=g4, g5=g5, g6=g6, g6t=g6t,
        g6r=g6r, g7=g7, g8=g8, g9=g9, g10=g10, arm=arm)
    fail, warns, wsrc = summary.fail, summary.warns, summary.weights_source
    print(summary.log)
    if o.get("json"):
        state = GateReportState(
            wsrc=wsrc, fail=fail, warns=warns,
            max_share=max_share, min_cov=min_cov, min_move=min_move, min_verts=min_verts,
            max_owner=max_owner, probe_deg=probe_deg,
            arm=arm, meshes=meshes, total=total, _scope=_scope, _scope_v=_scope_v, o=o,
            g1=g1, big=big, g2=g2, cov=cov, worst=worst, g3=g3, moves=moves,
            probe_empty=probe_empty, dead=dead, g4=g4, owner=owner, top=top,
            g5=g5, height=height, g2b=g2b, part_zero=part_zero, part_partial=part_partial,
            g8=g8, clip_info=clip_info, g10=g10, finger_mode=finger_mode, finger_rows=finger_rows,
            g9=g9, chain_mode=chain_mode, weighted=weighted, chain_bad=chain_bad,
            engine=engine, dm=dm, union_all=union_all, union=union,
            union_class=union_class, bb_multi=bb_multi, g6=g6, g6_raw=g6_raw, g6_shot=g6_shot,
            worst6=worst6, rows6=rows6, g6t=g6t, torso_probe=torso_probe, tclasses=tclasses,
            worst_t=worst_t, wt=wt, wpart=wpart, wbone=wbone,
            sect_png=sect_png, sect_mat=sect_mat, mat_cells=mat_cells, mat_rows=mat_rows,
            rows_t=rows_t, tb=tb, arm_b=arm_b, arm_parts=arm_parts, pb_all=pb_all, _bmap=_bmap,
            g7=g7, pen=pen, g6r=g6r, rigid_share=rigid_share, raw_share=raw_share,
            g6r_raw=g6r_raw, acc_rows=acc_rows, acc_share=acc_share, acc_verdict=acc_verdict,
            rigid_parts=rigid_parts, dom_bad=dom_bad, shadow6=deform.shadow)
        doc = build_gate_report(state)
        write_json(o["json"], doc, indent=1)
        if not quiet:
            print("GATE json -> %s" % o["json"])
    return 1 if fail else 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    sys.exit(main())
