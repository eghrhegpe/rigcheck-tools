"""rig_families.py — 骨名→解剖族、权重判词的**唯一口径**（`rig_anatomy` 与 `glb_gate` 共用）

为什么单独成文件：这条规则有两处消费者——
  - `rig_anatomy.py`：在 Blender 里跑，能读 .blend/.fbx，也能读网格侧顶点数；
  - `glb_gate.py`：纯 Python 读 GLB 二进制，是出库闸门（不装 Blender 也能跑）。
各抄一份必然漂移。历史上已经漂过两次，都是只改了一侧才被发现的：
  · `NeckTwist` 被 twist 规则误杀 → 颈族整根丢弃（Tripo 的颈骨就叫 NeckTwist）；
  · `DEF-pelvis.L/R` 混进脊柱链 → `Hip→DEF-pelvis.R` 这种明显错的映射静默通过。
所以：族表与判词只写在这里，两边 import。

判词口径（docs/130）：
  TWIST_FED      主骨自身 <1% 且同族 twist 子骨 >5% —— 形变靠子骨代偿，主骨转动无直接作用
  EMPTY_CHAIN    整族 0 权重 —— 这条链根本不动
  TOO_DOMINANT   单骨占比过高 —— 整片糊在一根骨上

级别（谁该被闸门挡）：
  四肢/躯干主链（CORE）的 TWIST_FED / EMPTY_CHAIN = FAIL，这是「骨在、但不动」的硬损伤；
  末梢族（EXTREMITY：clavicle/hand/foot/toe）的 EMPTY_CHAIN 只 WARN——
  某些资产本来就省略脚趾骨或锁骨权重，不等于坏；
  TOO_DOMINANT 只 WARN（阈值设在 40%，明显低于它的 32.7% 不清算，那是躯干网格形状问题不是错配）。

2026-12-20 从 rig/ 下沉 core：纯 stdlib 骨族分类/判据（core.quickcheck、glb_gate 与 rig 域共用）。
旧路径 tools/rig/rig_families.py 留兼容转发。
"""
from __future__ import annotations

import re
from collections import Counter
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import ensure_utf8_stdio as _u8; _u8()   # 本文件无 __main__ 入口（模块级直跑），编码兜底放这里；docs/143 修复 #6

# 顺序即报告顺序；key 是族名，值是骨名里可能出现的片段（小写、已去前缀）
FAMILIES = [
    ("hip",      ("hip", "pelvis", "hips", "root")),
    ("spine",    ("spine", "waist", "chest", "torso")),
    ("neck",     ("neck",)),
    ("head",     ("head",)),
    ("clavicle", ("clavicle", "shoulder")),
    ("upperarm", ("upperarm", "upper_arm")),
    ("forearm",  ("forearm", "lowerarm", "lower_arm")),
    ("hand",     ("hand",)),
    ("thigh",    ("thigh", "upperleg", "upper_leg")),
    ("calf",     ("calf", "shin", "lowerleg", "lower_leg")),
    ("foot",     ("foot",)),
    ("toe",      ("toe",)),
]

# 硬判族：四肢主骨。整个族 0 权重 = 这条肢体在引擎里不会弯，没有例外。
# 只有这四个进 FAIL —— 它们是「铰链」本身。
CORE = {"upperarm", "forearm", "thigh", "calf"}
# 其余（hip/spine/neck/head/clavicle/hand/foot/toe）整族为空只 WARN：
# 实测 15 个旧件的颈族恒为 0（颈段被 head 与 spine.003 两头吸收），
# 那是装饰骨密集绑定下的常态，不是错配。躯干塌成一根骨由 TOO_DOMINANT 管。

TOO_DOMINANT_PCT = 40.0

# 判据版本（R39-F1 / docs/738 方案 A）：**改 FAMILIES / CORE / TOO_DOMINANT_PCT
# 或下面任何一条家族判词 ⇒ 必须 bump 这个串**。
# 为什么要它：本文件是 `glb_gate` 的判据侧，族表一改，同一份字节就会拿到另一套判词，
# 而冻结读数里原本没有版本号 ⇒ 谁也查不出（实测：鞍马小春同一 sha，asset.json 记 PASS、
# 今日 gate 记 FAIL，成因就是这里的 CORE/EMPTY_CHAIN）。
# 形态同 `glb_uv_peek.REV`：语义日期串，比手写整数抗「忘记 +1」。
# 抄进冻结副本的键：`checks.glb_gate.rule_deps.rig_families`。
RIG_FAMILIES_REV = "2026-12-13"  # 2026-12-13: VRM UpperLeg 归 thigh（原落 calf）

_PREFIX = ("def-", "org-", "mch-", "j_bip_c_", "j_bip_l_", "j_bip_r_")


def family_of(bone: str):
    """返回 (族名|None, 是否代偿/辅助骨)。单骨版，不知道整条链的上下文。"""
    n = bone.lower()
    for p in _PREFIX:
        n = n.replace(p, "")
    n = re.sub(r"[._]?\d+$", "", n)
    is_helper = ("twist" in n) or ("tweak" in n) or ("roll" in n) or ("ik" in n)
    # R38-F7：外部骨架规范的三处命名缺口（自家命名完全不含这三种形态）：
    #  · Mixamo / 3ds Max Biped 的**上臂**就叫 `Arm`（`LeftArm` / `Bip01 L Arm`）。
    #    "arm" 不能直接加进 FAMILIES 的 upperarm keys——FAMILIES 是「先命中先归」，
    #    upperarm 排在 forearm 之前，裸 "arm" 会把 forearm/lowerarm 整族吃进上臂族。
    #    故按**结尾**判，并显式排除 fore/lower/upper（这三个本来就归 forearm/upperarm）。
    #  · Mixamo 的**大腿**叫 `UpLeg`（不是 `UpperLeg`，少一个字母）；**小腿**叫 `Leg`。
    #    子串匹配差这一个字母就归不上，三族全空 → CORE 硬判 FAIL（真实承重最大的腿骨
    #    被断言「整族 0 权重」）。upleg 必须先于 leg 判，否则被 leg 结尾吃掉。
    if n.endswith("arm") and not any(k in n for k in ("fore", "lower", "upper")):
        return "upperarm", is_helper
    # VRM/VRoid 的**大腿**叫 `J_Bip_L_UpperLeg`：剥掉 j_bip_l_ 后是 "upperleg"，
    # 比 Mixamo 的 "upleg" 多一个 ers，endswith("upleg") 抓不到，会落到下面的
    # endswith("leg") 归成 calf —— 大腿整体进小腿族，CORE 硬判随之全错。
    if n.endswith("upleg") or n.endswith("upperleg"):
        return "thigh", is_helper
    if n.endswith("leg"):
        return "calf", is_helper
    for fam, keys in FAMILIES:
        if any(k in n for k in keys):
            return fam, is_helper
    return None, is_helper


def _suffix(bone: str) -> int:
    # R38-F59：不要求 `.`/`_` 分隔符——`Spine01` 与 `spine.006` 都必须是同一把尺子。
    # 旧正则只认带分隔符的编号，`Spine01..06` 全部回 0；配合稳定排序，头颈回退的
    # 「末骨=head / 倒数第二=neck」就变成「取决于传入顺序」，打乱输入头颈直接互换。
    m = re.search(r"(\d+)$", bone)
    return int(m.group(1)) if m else 0


def classify_all(names) -> dict:
    """整条链一起判：返回 {骨名: (族, 是否辅助)}。

    为什么需要两遍：**Rigify 的 DEF 链里根本没有叫 head/neck 的骨**——
    头颈就是 `DEF-spine.004/.005/.006`。本项目 8 件交付件全部如此（实测 73 骨，
    head/neck 命名 0 命中）。只按名字单骨判，头颈会被整条折进 spine：
    于是 spine 虚高到 40%、head 变成「整族 0 权重」误报 FAIL。

    回退规则（仅当整副骨架没有任何 head/neck 命名的骨时生效）：把 spine 链按数字后缀排序，
    **末骨判 head、倒数第二判 neck**。Rigify 七骨链（spine..spine.006）即 .006=头、.005=颈，
    与真实解剖（.004=颈 .005/.006=头）差一档——这个「差一档」是刻意接受的：
    判词只需要区分「头颈有没有承载」，不需要精确到哪一节。
    早先试过「末两骨都判 head、倒数第三判 neck」，在六骨链上（.004=颈）会把颈骨判成头，
    于是颈族恒为 0，闸门对芦花的 luhua_textured_v3..v7 全线误报 EMPTY_CHAIN。
    """
    cls = {n: family_of(n) for n in names}
    # R38-F58：颈/头族若**整族都是 twist/tweak 形态**，它们不是代偿子骨，而是唯一承重骨。
    # Tripo 源的颈骨就叫 NeckTwist01/02（无任何非 twist 颈骨），若全判 helper，
    # 颈族 own=0 → 被 TWIST_FED/EMPTY_CHAIN 冤枉。只在该族没有别的非辅助骨时提升；
    # `head_ik`/`neck_ik` 这种 ik 辅助骨不提升（仍归 F67 的辅助骨口径）。
    for _fam in ("neck", "head"):
        _mem = [n for n, c in cls.items() if c[0] == _fam]
        if _mem and all(c[1] for c in (cls[n] for n in _mem)):
            for n in _mem:
                low = n.lower()
                if "twist" in low or "tweak" in low:
                    cls[n] = (_fam, False)
    # R38-F67：只认**非辅助**的 head/neck 命名骨。`head_ik`/`neck_ik` 是 IK 链常见辅助骨，
    # family_of 会把它们判成 head/neck 且 is_helper=True；旧判据不看 is_helper，
    # 于是这类骨架的回退整段跳过，DEF-spine.005/.006 留在 spine 族 → head 整族 0 权重误报。
    if any(c[0] in ("head", "neck") and not c[1] for c in cls.values()):
        return cls
    spine = [n for n, c in cls.items() if c[0] == "spine" and not c[1]]
    spine.sort(key=_suffix)
    if len(spine) >= 3:
        cls[spine[-1]] = ("head", False)
        cls[spine[-2]] = ("neck", False)
    return cls


def verdict(mass: dict, total: float | None = None, names=None) -> dict:
    """mass = {bone_name: 权重质量}；names = 骨架里的全部骨名（缺省就用 mass 的键）。

    `names` 要全：0 权重的骨不在 mass 里，但它们决定脊柱链的长度与头颈回退判定。
    返回 families / flags / verdict / findings。findings 是给闸门用的
    [(level, code, msg)] 或 [(level, code, msg, where)]——where 只放「哪根骨/哪条链」，
    让下游（查看器 / 报告）能把判词定位到 3D 里的骨，而不是只有一句人话。
    """
    total = sum(mass.values()) if total is None else total
    cls = classify_all(list(names) if names is not None else list(mass.keys()))
    own, helper = Counter(), Counter()
    for b, w in mass.items():
        fam, is_hlp = cls.get(b, family_of(b))
        if fam is None:
            continue
        (helper if is_hlp else own)[fam] += w

    rows = []
    for fam, _ in FAMILIES:
        o, h = own.get(fam, 0.0), helper.get(fam, 0.0)
        rows.append({
            "family": fam,
            "own_pct": round(100 * o / total, 2) if total else 0.0,
            "helper_pct": round(100 * h / total, 2) if total else 0.0,
        })

    flags, findings = [], []
    for r in rows:
        fam = r["family"]
        own, hlp = r["own_pct"], r["helper_pct"]
        if own == 0 and hlp == 0:
            # 整族在这张网格上没有任何权重：骨不存在，或存在但一个顶点都没分到
            lvl = "FAIL" if fam in CORE else "WARN"
            flags.append(f"EMPTY_CHAIN:{fam}（整族 0 权重）")
            fam_bones = sorted(b for b in (names or mass)
                               if (cls.get(b, family_of(b))[0]) == fam)
            findings.append((lvl, "EMPTY_CHAIN", f"{fam} 整族 0 权重：这条链在引擎里不会动",
                             {"family": fam, "bones": fam_bones}))
        elif own < 1.0 and hlp > 5.0:
            # 主骨贡献几乎为零，形变全靠同族 twist/tweak 子骨（Tripo 的典型病灶）。
            # R38-F66：阈值按口径 >5%（原实现 >0 会把 0.9% 的正常微量 twist 承重判成失能）；
            # FAIL 只属 CORE 铰链，其余族只 WARN——与 docstring 的级别表一致。
            lvl = "FAIL" if fam in CORE else "WARN"
            flags.append(f"TWIST_FED:{fam}（主骨 {own}% / twist 子骨 {hlp}%）")
            main_b = max((b for b in (names or mass)
                          if (cls.get(b, family_of(b))[0]) == fam and b in mass),
                         key=lambda b: mass[b], default=None)
            findings.append((lvl, "TWIST_FED",
                             f"{fam} 主骨自身仅 {own}%，同族 twist 子骨吃 {hlp}%——"
                             "主骨转动不直接驱动形变，铰链处没有权重过渡（整条肢体刚性平移）",
                             {"bones": [main_b] if main_b else []}))
        elif own < 1.0 and fam in CORE:
            # 主骨几乎不承重、又没有替代骨 —— 只记录不判定。
            # 实测这条在自家件上是纯噪声：丛雨的颈 0.24%、碧蓝独角兽的髋 0.28%，
            # 都是「头大颈短 / 骨盆被 pelvis.L/R 分掉」的正常解剖，不是错配。
            # 阈值以下的百分比无法区分「配错了」和「这块本来就小」，所以不进 flags。
            # 末梢族（hand/foot/toe/clavicle）同理更低：手掌被手指骨分掉、脚掌被脚趾骨分掉。
            pass

    for b, w in sorted(mass.items(), key=lambda kv: -kv[1]):
        pct = 100 * w / total if total else 0
        if pct > TOO_DOMINANT_PCT:
            flags.append(f"TOO_DOMINANT:{b} {pct:.1f}%")
            findings.append(("WARN", "TOO_DOMINANT",
                             f"{b} 单骨吃 {pct:.1f}% 权重（>{TOO_DOMINANT_PCT:.0f}%）："
                             "整片糊在一根骨上，弯曲会整块拖动", {"bones": [b]}))

    # R38-F66：verdict 只跟 findings 的**级别**走（FAIL 才算硬伤）。
    # 旧写法按 flag 文本前缀判，非 CORE 的 WARN 也会把整副骨架打成 SUSPECT。
    hard = any(f[0] == "FAIL" for f in findings)
    return {
        "families": rows,
        "flags": flags,
        "verdict": "SUSPECT" if hard else "OK",
        "findings": findings,
    }
