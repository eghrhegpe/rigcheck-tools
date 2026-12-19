# -*- coding: utf-8 -*-
"""骨架层位普查（ADR-009 §二十.58）：把「标准骨架」说成可数的 DEF 语义集合，而不是总骨数。

背景：交付 .blend 的总骨数 79–706（Rigify 控制层 MCH/ORG/CTRL 会随 metarig 配置膨胀），
拿总骨数当标准等于没法判。形变层（DEF-*）才是权重落点，也是唯一跨件可比的口径。
段号（.001/.002…）是同一语义的细分，比较时剥掉，只比语义名。

三档：
  L-min  21 个语义：躯干 + 四肢（无手指）—— 最低可用，做不了手势
  L-hand 59 个 = 21 + 38 手指语义（f_/palm/thumb）—— 现行标准人形
  L-face 91 个 = 59 + 32 面部语义（brow/lid/lip/cheek/chin/ear/forehead/jaw/nose/temple/tongue）
附加链（发丝 DEF-hair_long_L_01_01、裙摆 DEF-skirt、壳 DEF-shell01_01）不属于任何档，
单列登记——它们的命名目前是两种风格混用（中划线 vs 下划线），不冒充标准。

2026-12-19 修（审查 P0）：`audit()` 原来只要**出现任意一根**手指骨就判 L-hand、任意一根
面部骨就判 L-face（空骨架也算 L-min）——发现某类骨 ≠ 具备该类完整功能。现在：
  `profile`        检测到哪类骨（旧口径快照，仅供参考）
  `capabilities`   {"core": bool, "hand": bool, "face": bool}（核心齐 / 手凑齐 38 / 面凑齐 32）
  `completeness`   {"core","hand","face"} 0–1 完整度
  `qualified_level` / `level`  真正通过验收的档位：L-none（缺核心）/ L-min / L-hand / L-face
    （L-hand 要求 21+38 全齐；L-face 要求 21+38+32 全齐；只有核心但缺手指 → L-min）

纯 stdlib，不 import bpy：传进来的是骨名列表，便于在 Blender 外做测试。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

import re

CORE_DEF = (
    "DEF-spine", "DEF-pelvis.L", "DEF-pelvis.R", "DEF-breast.L", "DEF-breast.R",
    "DEF-shoulder.L", "DEF-shoulder.R", "DEF-upper_arm.L", "DEF-upper_arm.R",
    "DEF-forearm.L", "DEF-forearm.R", "DEF-hand.L", "DEF-hand.R",
    "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R",
    "DEF-foot.L", "DEF-foot.R", "DEF-toe.L", "DEF-toe.R",
)
# 附加链命名（ADR-009 §二十.59）：语义[链号].段号[.侧]，侧在末尾；段号.侧 与 Rigify 同序（DEF-f_index.01.L）。
#   新写法  DEF-hair_long_01.01.L / DEF-shell_01.01 / DEF-skirt
#   旧写法  DEF-hair_long_L_01_01 / DEF-shell01_01（侧夹在中间、双下划线编号）→ 只登记为 legacy，不判红
ATTACH_DOTTED = re.compile(r"^DEF-(?P<stem>[a-z]+(?:_[a-z]+)*_\d{2})\.(?P<seg>\d{2})(?:\.(?P<side>[LR]))?$")
ATTACH_DOTTED_NOSIDE = re.compile(r"^DEF-(?P<stem>shell_\d{2}|skirt)\.(?P<seg>\d{2})$")
ATTACH_LEGACY = re.compile(r"^DEF-(?P<stem>[a-z_]+?)_(?P<side>[LR])_(?P<chain>\d{2})_(?P<seg>\d{2})$")
ATTACH_LEGACY_NOSIDE = re.compile(r"^DEF-(?P<stem>[a-z]+\d{2})_(?P<seg>\d{2})$")
ATTACH_PLAIN = re.compile(r"^DEF-(?P<stem>skirt|hair_long|shell)$")

HAND_RE = re.compile(r"^DEF-(f_[a-z]+|palm|thumb)\.")
FACE_RE = re.compile(r"^DEF-(brow|lid|lip|cheek|chin|ear|forehead|jaw|nose|temple|tongue)(\b|\.)")

LEVEL_MIN, LEVEL_HAND, LEVEL_FACE = "L-min", "L-hand", "L-face"
LEVEL_NONE = "L-none"
HAND_TOTAL = 38       # L-hand 要求的手指/掌语义数（f_/palm/thumb）
FACE_TOTAL = 32       # L-face 追加的面部语义数


def semantic(name):
    """剥段号：DEF-spine.003 → DEF-spine；DEF-hair_long_L_01_01 原样（本身带编号语义）。"""
    return re.sub(r"\.\d{3}$", "", name)


def parse_attached(name):
    """解析附加链骨名。返回 {style, stem, chain, seg, side}；不认识返回 {"style": "unknown"}。"""
    m = ATTACH_DOTTED.match(name) or ATTACH_DOTTED_NOSIDE.match(name)
    if m:
        gd = m.groupdict()
        stem = gd["stem"]
        return {"style": "dotted", "stem": stem, "seg": gd.get("seg"),
                "chain": stem.rsplit("_", 1)[1] if "_" in stem else None,
                "side": gd.get("side")}
    m = ATTACH_LEGACY.match(name) or ATTACH_LEGACY_NOSIDE.match(name)
    if m:
        gd = m.groupdict()
        return {"style": "legacy", "stem": gd["stem"], "chain": gd.get("chain"),
                "seg": gd.get("seg"), "side": gd.get("side")}
    m = ATTACH_PLAIN.match(name)
    if m:
        return {"style": "plain", "stem": m.group("stem"), "chain": None, "seg": None, "side": None}
    return {"style": "unknown"}


def attached_styles(names):
    """附加链命名风格统计：{'dotted': n, 'legacy': n, 'plain': n}，用于推行新写法。"""
    out = {"dotted": 0, "legacy": 0, "plain": 0}
    for n in names:
        if n.startswith(("DEF-hair", "DEF-shell", "DEF-skirt")):
            st = parse_attached(n)["style"]
            if st in out:
                out[st] += 1
    return out


def def_semantics(names):
    return {semantic(n) for n in names if n.startswith("DEF-")}


def audit(names):
    """给一具骨架的骨名列表，回答「它够哪一档、缺什么、附加链有哪些」。"""
    s = def_semantics(names)
    core_missing = sorted(set(CORE_DEF) - s)
    hand = {n for n in s if HAND_RE.match(n)}
    face = {n for n in s if FACE_RE.match(n)}
    attached = sorted(s - set(CORE_DEF) - hand - face)
    # 旧口径（只看「出现过哪类骨」）保留为 profile；验收档位看完整性
    if face:
        profile = LEVEL_FACE
    elif hand:
        profile = LEVEL_HAND
    else:
        profile = LEVEL_MIN
    caps = {"core": not core_missing, "hand": len(hand) >= HAND_TOTAL,
            "face": len(face) >= FACE_TOTAL}
    if caps["core"] and caps["hand"] and caps["face"]:
        qualified = LEVEL_FACE
    elif caps["core"] and caps["hand"]:
        qualified = LEVEL_HAND
    elif caps["core"]:
        qualified = LEVEL_MIN
    else:
        qualified = LEVEL_NONE
    completeness = {
        "core": round(1.0 - len(core_missing) / float(len(CORE_DEF)), 3),
        "hand": round(min(len(hand), HAND_TOTAL) / float(HAND_TOTAL), 3),
        "face": round(min(len(face), FACE_TOTAL) / float(FACE_TOTAL), 3),
    }
    return {
        "n_bones": len(names),
        "n_def_semantic": len(s),
        "level": qualified,
        "qualified_level": qualified,
        "profile": profile,
        "capabilities": caps,
        "completeness": completeness,
        "core_missing": core_missing,
        "n_hand": len(hand),
        "n_face": len(face),
        "attached": attached,
        "note": "总骨数不作标准；DEF 语义集合才是权重落点（ADR-009 §二十.58）；"
                "level 现在要求该类语义凑齐，profile 才是旧「出现过哪类骨」口径",
    }


if __name__ == "__main__":
    raise SystemExit("bone_census 是库，不是 CLI：请在自己的脚本里 import audit() 用法见 test_bone_census.py")
