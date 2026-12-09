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

纯 stdlib，不 import bpy：传进来的是骨名列表，便于在 Blender 外做测试。
"""
import re

CORE_DEF = (
    "DEF-spine", "DEF-pelvis.L", "DEF-pelvis.R", "DEF-breast.L", "DEF-breast.R",
    "DEF-shoulder.L", "DEF-shoulder.R", "DEF-upper_arm.L", "DEF-upper_arm.R",
    "DEF-forearm.L", "DEF-forearm.R", "DEF-hand.L", "DEF-hand.R",
    "DEF-thigh.L", "DEF-thigh.R", "DEF-shin.L", "DEF-shin.R",
    "DEF-foot.L", "DEF-foot.R", "DEF-toe.L", "DEF-toe.R",
)
HAND_RE = re.compile(r"^DEF-(f_[a-z]+|palm|thumb)\.")
FACE_RE = re.compile(r"^DEF-(brow|lid|lip|cheek|chin|ear|forehead|jaw|nose|temple|tongue)(\b|\.)")

LEVEL_MIN, LEVEL_HAND, LEVEL_FACE = "L-min", "L-hand", "L-face"


def semantic(name):
    """剥段号：DEF-spine.003 → DEF-spine；DEF-hair_long_L_01_01 原样（本身带编号语义）。"""
    return re.sub(r"\.\d{3}$", "", name)


def def_semantics(names):
    return {semantic(n) for n in names if n.startswith("DEF-")}


def audit(names):
    """给一具骨架的骨名列表，回答「它够哪一档、缺什么、附加链有哪些」。"""
    s = def_semantics(names)
    core_missing = sorted(set(CORE_DEF) - s)
    hand = {n for n in s if HAND_RE.match(n)}
    face = {n for n in s if FACE_RE.match(n)}
    attached = sorted(s - set(CORE_DEF) - hand - face)
    if face:
        level = LEVEL_FACE
    elif hand:
        level = LEVEL_HAND
    else:
        level = LEVEL_MIN
    return {
        "n_bones": len(names),
        "n_def_semantic": len(s),
        "level": level,
        "core_missing": core_missing,
        "n_hand": len(hand),
        "n_face": len(face),
        "attached": attached,
        "note": "总骨数不作标准；DEF 语义集合才是权重落点（ADR-009 §二十.58）",
    }


if __name__ == "__main__":
    raise SystemExit("bone_census 是库，不是 CLI：请在自己的脚本里 import audit() 用法见 test_bone_census.py")
