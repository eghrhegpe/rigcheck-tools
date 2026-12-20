# -*- coding: utf-8 -*-
"""part_roles.py — 「件角色」单一真源：把 名称前缀表 换成 角色 → 骨族表达式

设计问题（ADR §十八）：曾经有三张各自为政的件名表
  1. `weight_rebind._ZONE_BONES`  件名 → 骨白名单（决定权重）
  2. `pose_sweep.klass`           件名 → skin/hair/cloth（决定闸门阈值）
  3. G6t 只取 cloth 类            按 2 的结果过滤
三张表各自靠 `startswith`，历史资产（kimono_*/obi_*/body）每加一件就得补一条；
同一件在 1 和 2 里可能被判成不同东西（小春 `body` 在 1 是 body 白名单、在 2 是 cloth）。

2026-12-19 收口：role 名、role→类、stem→role 三张词表下沉到 `core/part_vocab.py`，
`core/partclass.py`（闸门分类）与本模块（角色与白名单）都从它取，
`klass_for()` 转发到 `core.partclass.classify_role`——分类与白名单由同一 role 驱动。
本模块只留**绑定侧语义**：role → 骨族表达式（`_ROLE_FAMILIES`）与几何判定。

本模块只用两种输入：
  - 几何特征（part_features.py 导出的 bbox / zspan / xspan / crosses_mid / verts）
  - 权重质量（top_bones —— **只当弱信号**，因为老资产的权重本身就是错的）
输出：
  - `role`：skin_shell / skin_limb / skin_head / hair / cloth_upper / cloth_skirt /
            accessory_waist / accessory_sleeve / shoe / control / unknown
  - `conf`：high / mid / low（低置信必须由资产清单声明，不许静默猜）
  - `zone_for(role, side, bones)`：角色 → 骨集合（按骨名族表达式算，不再按件名写死）
  - `zone_of(f, bounds)` / `zones_for(features)`：件 → 几何 zone（命名初判，
    判据 `_ZONE_RULES`，优先级 `_ZONE_PRIORITY`，判不出返回 ""）

纯函数，无 bpy。
"""
from __future__ import annotations

import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))
from core import part_vocab as _vocab  # noqa: E402  （件语义词表：role 名 / role→类 / stem→role）

# 名称只当「提示」，命中后仍要过几何校验；没命中就走几何
_NAME_HINTS = (
    ("hair_long", "hair"), ("hair_tail", "hair"), ("hair_bun", "hair"),
    ("hair_cap", "hair"), ("hair_", "hair"),
    ("cloth_long", "cloth_skirt"), ("skirt", "cloth_skirt"),
    ("cloth_top", "cloth_upper"), ("kimono_01", "cloth_coat"), ("kimono_02", "cloth_upper"),
    ("kimono_03", "cloth_skirt"), ("coat", "cloth_coat"),
    ("arm", "skin_arm"), ("leg", "skin_leg"), ("hand", "skin_arm"), ("foot", "skin_leg"),
    ("body", "skin_shell"), ("hip", "skin_shell"), ("eye", "skin_head"),
    ("obi", "accessory_waist"),
    ("sleeve_trim", "accessory_sleeve"),
    ("shoe", "shoe"),
    ("face", "skin_head"), ("neck_head", "skin_head"), ("head", "skin_head"),
    ("neck_body", "skin_shell"),
    ("brow", "skin_head"), ("eyelid", "skin_head"), ("iris", "skin_head"),
    ("lash", "skin_head"), ("glint", "skin_head"), ("mouth", "skin_head"),
)



def bone_families(bones) -> dict:
    out = {}
    for b in bones:
        out.setdefault(family(b), []).append(b)
    return out


def name_hint(name: str) -> str:
    n = name.lower()
    for pref, role in _NAME_HINTS:
        if n.startswith(pref):
            return role
    return ""


def _bones_fam(f: dict, fam: str) -> float:
    return sum(w for n, w in f.get("top_bones", []) if family(n) == fam)


def is_small_fragment(f: dict) -> bool:
    return f["verts"] < 64 and f["zspan"] < .05


def propose(f: dict, *, head_region=False, small_region=None) -> dict:
    """特征 → (role, conf, why)。几何与权重的「矛盾」显式写进 why，不静默选一边。"""
    n = f["name"]
    v = f["verts"]
    zs = f["zspan"]
    hint = name_hint(n)
    why = []
    has_w = bool(f.get("top_bones"))
    small_fragment = is_small_fragment(f)
    supported_role = (
        (hint == "skin_head" and (head_region or small_region == "head"))
        or (hint in ("cloth_upper", "cloth_coat", "accessory_waist") and small_region == "torso")
        or (hint in ("shoe", "skin_leg") and small_region == "foot")
    )
    if not has_w and (n.lower().startswith("wgt") or (small_fragment and not supported_role)):
        return dict(role="control", conf="high", why=["控件件（WGT 命名或无权重小件）"],
                    families={}, side=f.get("side", "L"))

    fams = {family(b): round(w, 3) for b, w in f.get("top_bones", [])}
    role, conf = (hint or "unknown"), ("mid" if hint else "low")
    if hint:
        why.append("名提示 %s → %s" % (n, hint))
        if small_fragment and supported_role and small_region:
            why.append("小件的拆分来源、名称和解剖区域一致（%s）；保留骨族候选" % small_region)
        elif hint == "skin_head" and head_region and small_fragment:
            why.append("小件有头部命名和头骨近邻证据，不按尺寸视为控件")
    if hint:
        # 几何校验：名字说「上衣」却纵跨 0.7H，就是裙子/连体衣
        if hint == "cloth_upper" and zs >= 0.60 and f["bbox"][4] < 0.30 * f.get("height", 1):
            why.append("名提示上衣，但 z 跨 %.2fH 且下探到 0.30H 以下 → 实为长衣/裙" % zs)
            role, conf = "cloth_skirt", "mid"
        if hint == "cloth_skirt" and zs <= 0.15 and not f["crosses_mid"]:
            why.append("名提示裙，但 z 跨仅 %.2fH 且不跨中线 → 更像配件" % zs)
            role, conf = "accessory_waist", "low"
        if hint == "shoe" and f["bbox"][4] > 0.15 * f.get("height", 1):
            why.append("名提示鞋，但底边高于 0.15H → 不确定")
            conf = "low"
    if not hint:
        # 纯几何兜底：整身壳（含腿脚）最常见于单壳资产
        if v >= 8000 and zs >= 0.85:
            role, conf = "skin_shell", "mid"
            why.append("无名称提示；顶点 %d、z 跨 %.2fH（整身）→ 皮肤壳" % (v, zs))
        elif v < 80 and _bones_fam(f, "head") >= 0.95 and zs <= 0.05:
            role, conf = "skin_head", "mid"
            why.append("无名提示、%d 顶点、头骨 95%%+、z 跨 %.2fH → 眼睑/碎片级头部件" % (v, zs))
        elif v >= 1500 and zs >= 0.60 and _bones_fam(f, "foot") + _bones_fam(f, "thigh") > 0.15:
            role, conf = "skin_shell", "mid"
            why.append("无名称提示；顶点 %d、z 跨 %.2fH、腿脚骨质量 >15%% → 整身皮肤壳" % (v, zs))
        elif has_w and v >= 300 and _bones_fam(f, "head") >= 0.85 and zs <= 0.25:
            role, conf = "skin_head", "mid"
            why.append("无名提示但 85%%+ 质量在头骨、z 跨 %.2fH" % zs)
        elif has_w and v < 400 and _bones_fam(f, "spine") >= 0.85 and zs <= 0.12:
            role, conf = "accessory_waist", "low"
            why.append("小件、质量在脊柱、z 跨 %.2fH → 疑似腰饰（置信低）" % zs)
    if role in ("skin_head",) and zs > 0.35:
        conf = "low"
        why.append("头部件的 z 跨 %.2fH 过大（可能是长发或整身）" % zs)
    if role == "skin_limb":
        why.append("肢体件：顶点 %d、x 跨 %.2fH" % (v, f["xspan"]))
    side = f["side"]
    if has_w:
        # 侧别优先级：**主导骨说哪边就是哪边** > 件名 > 质心。
        # card1 `arm_L` 的顶点在 x<0（几何在右），但权重全在 shoulder.L —— 按质心定侧会
        # 把左臂件绑到右臂骨，G6 直接 4.36×（ADR §十八）。
        wl_top = [family(n) for n, w in f["top_bones"][:3]]
        sided = [n for n, w in f["top_bones"][:3] if bone_side(n)]
        if sided and family(sided[0]) in ("shoulder", "upper_arm", "forearm", "hand",
                                          "finger", "thigh", "shin", "foot"):
            side = bone_side(sided[0])
    else:
        m = _re.search(r"[._](L|R)(?:[._]|$)", n)
        if m:
            side = m.group(1)
    if f.get("crosses_mid") and not any(bone_side(n) for n, w in f.get("top_bones", [])[:3]):
        # 跨中线且权重里没有左右信号（上衣/裙子）→ 侧别取确定性默认 L。
        # 这不是「事实」，只是让「单侧白名单」有确定行为；两侧都给反而更差（见 why 注释）。
        if side != "L":
            why.append("跨中线件无侧别信号，侧别默认 L（实测两侧全给更差：2.72× vs 1.72×）")
        side = "L"
    return dict(role=role, conf=conf, why=why, families=fams, side=side)


# 角色 → 允许的骨族（族名表达式；具体骨由 side / 存在性再筛）
_ROLE_FAMILIES = {
    "skin_shell": ("ALL",),
    "skin_head": ("head", "spine_4"),
    "hair": ("hair",),
    # 上衣**不吃 forearm**：肩头顶点离前臂骨也不远，允许前臂会把领口/肩线拽出 2.58×
    # （card1 cloth_top 实测，ADR §十八）；袖段是 coat/accessory_sleeve 的职责
    "cloth_upper": ("spine_noroot", "spine_5", "pelvis", "breast", "shoulder", "upper_arm"),
    "cloth_coat": ("spine_noroot", "spine_5", "pelvis", "breast", "thigh",
                   "shoulder", "upper_arm", "forearm"),
    "cloth_skirt": ("spine_low", "pelvis", "thigh"),
    "accessory_waist": ("spine_12", "pelvis"),
    "accessory_sleeve": ("spine_345", "shoulder", "upper_arm", "forearm"),  # 袖口在肩→肘之间
    "shoe": ("foot", "shin"),
    "skin_arm": ("shoulder", "upper_arm", "forearm", "hand", "finger", "spine_34"),
    "skin_leg": ("thigh", "shin", "foot", "pelvis"),
    "control": (),
    "unknown": (),
}

_BOTH_TAGS = {
    "cloth_upper": (),
    "cloth_coat": ("pelvis", "thigh", "shoulder", "upper_arm", "forearm"),
    "cloth_skirt": ("pelvis", "thigh"),
    "accessory_waist": ("pelvis",),
    "accessory_sleeve": ("shoulder", "upper_arm", "forearm"),
}

_LEG_FAM = ("thigh", "shin", "foot")
_ARM_FAM = ("shoulder", "upper_arm", "forearm", "hand", "finger")


import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
import re as _re

from tools.rig.rig_bind_semantics import legacy_family as family  # noqa: E402


try:                                      # 唯一口径（core/side.py）；族目录引导没跑时回退同款正则
    from core.side import side_of_name as _side_of_name
except ImportError:                       # pragma: no cover
    def _side_of_name(n, d=None):
        m = _re.search(r"[._](L|R)(?:[._]|$)", n or "")
        return m.group(1) if m else d


def bone_side(b: str) -> str:
    r"""骨的左右，**委托 core/side.py 的唯一口径**。

    原来这里自备正则 `\.(L|R)(?:\.\d+)?$`，只认点号且必须在结尾：
    `DEF-hair_long_L_01_01` 这类（下划线中段）全部判不出（实测 634 个真实骨名里 6 个）。
    头发左右件形状对称、质心都在中线，侧别一丢就会被分到对侧，单侧白名单随之失效。
    """
    return _side_of_name(b, "") or ""


def _expand(tag: str, side: str, fams: dict, bones) -> set:
    if tag == "ALL":
        return set(bones)
    if tag == "spine":
        return set(fams.get("spine", []))
    if tag == "spine_noroot":
        # 布件不认 DEF-spine（骨盆根）：它离腰口最近，k=4 会把腰口顶点抢过去，
        # 弯腰时腰口变成「跟根骨一起整体平移」，读数不高但形状是错的（ADR §十八）
        return {b for b in fams.get("spine", []) if b != "DEF-spine"}
    if tag == "spine_low":
        return {b for b in fams.get("spine", [])
                if b in ("DEF-spine", "DEF-spine.001", "DEF-spine.002")}
    if tag == "spine_12":
        return {b for b in fams.get("spine", []) if b in ("DEF-spine.001", "DEF-spine.002")}
    if tag == "spine_4":
        return {b for b in fams.get("spine", []) if b == "DEF-spine.004"}
    if tag == "spine_5":
        return {b for b in bones if b == "DEF-spine.005"}
    if tag == "spine_34":
        return {b for b in fams.get("spine", []) if b in ("DEF-spine.003", "DEF-spine.004")}
    if tag == "spine_345":
        return {b for b in fams.get("spine", [])
                if b in ("DEF-spine.003", "DEF-spine.004", "DEF-spine.005")}
    if tag == "head":
        return set(fams.get("head", []))
    if tag == "hair":
        own = set(fams.get("hair", []))
        return own if own else {b for b in fams.get("head", []) if b == "DEF-spine.006"}
    if tag == "LIMB":
        pick = _LEG_FAM if side == "L" else _ARM_FAM
        # 侧别只对带 .L/.R 的骨生效；中线骨（thigh 无侧）两侧都给
        out = set()
        for fam in pick:
            for b in fams.get(fam, []):
                bs = bone_side(b)
                if bs == "" or bs == side:
                    out.add(b)
        return out
    out = set()
    for b in fams.get(tag, []):
        bs = bone_side(b)
        if bs == "" or bs == side:
            out.add(b)
    return out


def zone_for(role: str, side: str, bones, *, rig=None) -> set | None:
    """角色 → 骨集合。允许两侧的族（肩/臂/腿）两侧都给：顶点自己的距离会选对边
    （芦花外套实测：只给一侧时右袖 529 顶点被拉成三角披风）。"""
    tags = _ROLE_FAMILIES.get(role)
    if tags is None or not tags:
        return None
    from tools.rig.rig_bind_semantics import expand
    use_normalized = rig is not None and rig["profile"] != "numbered"
    fams = {} if use_normalized else bone_families(bones)

    def resolve(tag, sd):
        return expand(tag, sd, rig) if use_normalized else _expand(tag, sd, fams, bones)
    # 哪些骨族「两侧都给」：合并成一件的布件必须给（裙子要两条腿、外套要两只袖），
    # 但**上衣的臂骨只给本侧**——card1 cloth_top 实测两侧全给会把胸前顶点分给对侧
    # 上臂，G6t 从 1.72× 抬到 2.58×（ADR §十八）。
    both_tags = _BOTH_TAGS.get(role, ())
    out = set()
    for t in tags:
        if t in both_tags:
            for sd in ("L", "R"):
                out |= resolve(t, sd)
        else:
            out |= resolve(t, side)
    return {b for b in out if b in set(bones)} or None


def mirrored(wl, bones) -> set:
    """把白名单里的带侧骨全部镜像到另一侧（用于「宽/窄」两候选的宽档）。"""
    out = set(wl)
    for b in list(wl):
        sd = bone_side(b)
        if not sd:
            continue
        other = b.replace("." + sd, "." + ("R" if sd == "L" else "L"), 1)
        if other in set(bones):
            out.add(other)
    return out


CLOTH_ROLES = ("cloth_upper", "cloth_coat", "cloth_skirt",
               "accessory_waist", "accessory_sleeve")

# ── 几何 zone 圈定（单一真源；文档 part-roles.md 的 zone 表逐条对齐这里）────
# 坐标口径（本仓 part_features.py 导出）：x = 左右、y = 前后、z = 上下。
# z 按「模型 z 跨度」归一（bounds=(zmin,zmax)），不是按绝对世界坐标；
# 站立 T-pose 且脚底在 0 时 bounds 退化为 (0,1)。
# 判定顺序即优先级：先命中的 zone 生效；都不命中返回 ""（不猜）。
_ZONE_RULES = {
    "eye":       dict(z=(0.82, 0.91), y=0.08, x=0.04, max_verts=64),
    "foot":      dict(z=(0.00, 0.15)),
    "arm":       dict(z=(0.65, 0.80), x=0.30, zspan_max=0.45),
    "hair_long": dict(z=(0.50, 0.99), zmax_min=0.90, xspan_max=0.20),
    "head":      dict(z=(0.80, 1.00)),
    "skirt":     dict(z=(0.45, 0.60), zmin_min=0.30),
    "cloth_top": dict(z=(0.60, 0.85), zmin_min=0.45),
}

_ZONE_PRIORITY = ("eye", "foot", "arm", "hair_long", "head", "skirt", "cloth_top")


def zone_tokens(zone: str) -> list:
    """zone → 文档必须逐字出现的判据 token（同步闸用；文档抄错值即判红）。"""
    r = _ZONE_RULES[zone]
    out = ["z=(%.2f,%.2f)" % r["z"]]
    for key, fmt in (("zmax_min", "zmax≥%.2f"), ("zmin_min", "zmin≥%.2f"),
                     ("xspan_max", "xspan≤%.2f"), ("x", "x≥%.2f"),
                     ("y", "y≤%.2f"), ("max_verts", "verts≤%d"),
                     ("zspan_max", "zspan≤%.2f")):
        if key in r:
            out.append(fmt % r[key])
    return out


def zone_of(f: dict, bounds=None) -> str:
    """件 → zone 名（命名初判）。判据在 _ZONE_RULES，优先级 _ZONE_PRIORITY。

    bounds: (zmin, zmax) 模型 z 跨度；缺省按 (0, 件高) 归一。
    返回 "" 表示判不出——命名时留给 role/名称提示，不硬套。
    """
    xmin, xmax, ymin, ymax, zmin, zmax = f["bbox"]
    h = f.get("height") or 1.0
    if bounds is None:
        bounds = (0.0, h)
    span = bounds[1] - bounds[0]
    if span <= 0:
        return ""

    def zn(z):
        return (z - bounds[0]) / span

    zl, zh = zn(zmin), zn(zmax)
    zc = (zl + zh) / 2.0
    xspan = (xmax - xmin) / h
    y_max = max(abs(ymin), abs(ymax))
    x_max = max(abs(xmin), abs(xmax))
    for zone in _ZONE_PRIORITY:
        r = _ZONE_RULES[zone]
        z0, z1 = r["z"]
        if zone == "eye":
            if (f["verts"] <= r["max_verts"] and z0 <= zl and zh <= z1
                    and y_max <= r["y"] and xmax >= r["x"]):
                return zone
        elif zone == "foot":
            if zh <= z1:
                return zone
        elif zone == "arm":
            if (x_max >= r["x"] and zl <= z1 and zh >= z0
                    and (zh - zl) <= r.get("zspan_max", 1e9)):
                return zone
        elif zone == "hair_long":
            if zl >= z0 and zh >= r["zmax_min"] and xspan <= r["xspan_max"]:
                return zone
        elif zone == "head":
            if zl >= z0:
                return zone
        else:  # skirt / cloth_top：按件中心落带，跨带的件取靠下那条
            if zl >= r["zmin_min"] and zh >= z0 and zc <= z1:
                return zone
    return ""


def zones_for(features) -> dict:
    """整批件 → {件名: zone}。bounds 由这批件的 z 跨度现算（覆盖面要够，见卡内说明）。"""
    feats = list(features)
    if not feats:
        return {}
    zs = [f["bbox"][4] for f in feats] + [f["bbox"][5] for f in feats]
    bounds = (min(zs), max(zs))
    return {f["name"]: zone_of(f, bounds) for f in feats}


# ── 硬边规则（哪两个 role 之间必须切开）────────────────────────────────────
# mode=cut：该缝必须断成硬边（独立件）；mode=keep：默认保持一件，靠发与衣遮挡。
# 眼件是特例：同 role 之间按侧别成对切开（zone=eye）。
_SEAM_RULES = {
    "head_hair":  dict(a="skin_head", b="hair", mode="cut", note="头↔发、发↔脸"),
    "eye_pair":   dict(a="skin_head", b="skin_head", zone="eye", mode="cut", note="左右眼各一件"),
    "body_cloth": dict(a="skin_shell", b="cloth_upper", mode="cut", note="身↔衣"),
    "body_skirt": dict(a="skin_shell", b="cloth_skirt", mode="cut", note="身↔裙"),
    "body_arm":   dict(a="skin_shell", b="skin_arm", mode="cut", note="身↔臂"),
    "body_leg":   dict(a="skin_shell", b="skin_leg", mode="cut", note="身↔腿"),
    "arm_sleeve": dict(a="skin_arm", b="accessory_sleeve", mode="cut", note="臂↔袖"),
    "leg_shoe":   dict(a="skin_leg", b="shoe", mode="cut", note="脚↔鞋"),
    "head_body":  dict(a="skin_head", b="skin_shell", mode="keep", note="头身默认同件"),
}


def seam_tokens(seam: str) -> list:
    """缝 → 文档必须逐字出现的 token（同步闸用）。"""
    r = _SEAM_RULES[seam]
    out = ["mode=%s" % r["mode"]]
    if r.get("zone"):
        out.append("zone=%s" % r["zone"])
    else:
        out.append("%s↔%s" % (r["a"], r["b"]))
    return out


def required_seams(parts) -> list:
    """parts: [{"name","role","zone"?,"side"?}] → 该批件里**命中**的缝。

    两侧 role 都出现才命中；eye_pair 按 zone=eye 的左右两件命中。
    返回 [{"seam","mode","note"}]，cut 排在前面（该切），keep 记着别多切。
    """
    roles = set(p.get("role", "") for p in parts)
    eyes = set(p.get("side", "") for p in parts if p.get("zone") == "eye")
    out = []
    for seam, r in _SEAM_RULES.items():
        if r.get("zone"):
            hit = len(eyes - {""}) >= 2
        else:
            hit = r["a"] in roles and r["b"] in roles
        if hit:
            out.append(dict(seam=seam, mode=r["mode"], note=r["note"]))
    out.sort(key=lambda s: (s["mode"] != "cut", s["seam"]))
    return out


def suggest_names(features, zones=None) -> dict:
    """件 → 建议件名（zone 前缀 + 侧 + 序号），供分件后重命名用，最终由人审定。

    侧别沿用 part_features 的 bbox 中心判法（L/R）；zone 空串的件不给建议名。
    """
    zs = zones if zones is not None else zones_for(features)
    used = {}
    out = {}
    for f in features:
        z = zs.get(f["name"], "")
        if not z:
            continue
        if z == "eye":
            out[f["name"]] = "eye_%s" % (f.get("side") or "L")
            continue
        side = f.get("side") or "M"
        stem = z if z in ("cloth_top", "skirt", "head") else "%s_%s" % (z, side)
        used[stem] = used.get(stem, 0) + 1
        out[f["name"]] = "%s_%02d" % (stem, used[stem])
    return out


def klass_for(role: str) -> str:
    """role → 形变桶（skin/hair/cloth/control）。

    类表在 core/part_vocab.py（闸门分类 core/partclass.py 用的是同一张），
    这里只做转发：分类与白名单由同一 role 驱动（ADR §十八）。
    """
    from core import partclass as _pc

    return _pc.classify_role(role)


# ── 闸门分类：按名 还是 按几何 role ─────────────────────────────────────────
# 闸门（pose_sweep / bind_audit）按「形变桶」取阈值，而形变桶此前只有**按件名**的一条路
# （core.partclass.classify）。件名带资产前缀（`Matsuri_Body`）或改名后，
# 按名就落进 cloth 桶——阈值更宽，读数看着比实际安全。
# 这里的第二条路按**几何 role** 判：role → 类（klass_for），与绑定白名单同一 role。
# 默认仍走按名那条（行为不变）；闸门用 `--roles` 显式切到这条，并打印两套口径的差异。

ROLE_TRUSTED_CONF = ("high", "mid")


def role_of_feature(f: dict) -> dict:
    """特征 dict → propose() 的结果（role/conf/why）。已是 propose 结果的原样返回。"""
    if not f:
        return {"role": "unknown", "conf": "low", "why": []}
    if f.get("role") and f.get("conf"):
        return f
    return propose(f)


def classify_parts(names, features=None, *, use_roles=False) -> dict:
    """件名集合 → {件名: 形变桶}。

    use_roles=False（默认）：按件名分类（core.partclass.classify），与历史读数可比。
    use_roles=True：按几何 role 分类——`features` 为 {件名: 特征}（part_features 导出，
    或已带 role/conf 的 propose 结果）；role 置信度 high/mid 才采信，
    判不出（unknown / 低置信 / 缺特征）回落到按名分类，并在 diff 里列出来。
    """
    from core import partclass as _pc

    feats = features or {}
    out = {}
    for n in names:
        by_name = _pc.classify(n)
        if not use_roles:
            out[n] = by_name
            continue
        r = role_of_feature(feats.get(n))
        role = r.get("role") or "unknown"
        conf = r.get("conf") or "low"
        if role != "unknown" and conf in ROLE_TRUSTED_CONF:
            out[n] = klass_for(role)
        else:
            out[n] = by_name
    return out


def classify_diff(names, features=None) -> list:
    """两套口径的差异清单（按名 vs 按几何 role）。

    行形如 {"name","role","conf","by_name","by_role"}；空清单 = 两套口径一致。
    """
    by_role = classify_parts(names, features, use_roles=True)
    from core import partclass as _pc

    out = []
    for n in names:
        a = _pc.classify(n)
        b = by_role.get(n, a)
        if a == b:
            continue
        r = role_of_feature((features or {}).get(n))
        out.append({"name": n, "role": r.get("role") or "unknown",
                    "conf": r.get("conf") or "low", "by_name": a, "by_role": b})
    return out


# ── 件名 stem 规范表（拆分侧件名 ↔ role）────────────────────────────────────
# 拆分工具（part_split.py）发出的件名 stem、权重白名单（weight_rebind._ZONE_BONES）
# 的键、以及本仓的 zone 名，统一在 core/part_vocab.py 的 STEM_TO_ROLE 里对到 role。
# 与 _NAME_HINTS 是两套视角：那张按「前缀」判角色，这张按「stem 精确名」判；
# 两者必须一致（测试钉住），否则改名后权重白名单与角色推断会各说各话。
_STEM_TO_ROLE = _vocab.STEM_TO_ROLE


def stem_of(name: str) -> str:
    """件名 → stem（去掉侧别与序号）。"""
    return _vocab.stem_of(name)


def stem_role(stem: str) -> str:
    """stem → role 名；不在规范表里返回空串（判不出）。"""
    return _vocab.role_of_stem(stem)


def check_names(names) -> list:
    """件名表 → 问题清单（空清单 = 全合规）。

    合规：stem 在规范表内、stem 能对到 role（`other` 除外，它是兜底名）、侧别写大写 L/R/M。
    """
    bad = []
    for name in names:
        low = [t for t in name.split("_") if t in ("l", "r", "m")]
        if low:
            bad.append("%s：侧别要写大写 L/R/M" % name)
            continue
        stem = stem_of(name)
        if stem not in _STEM_TO_ROLE:
            bad.append("%s：stem %s 不在规范表" % (name, stem))
            continue
        if not stem_role(stem) and stem != "other":
            bad.append("%s：stem %s 对不到 role" % (name, stem))
    return bad


