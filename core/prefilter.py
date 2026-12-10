"""骨架比例前置筛（不依赖骨段）。

依据 §二十.143：手臂链骨 head 锚在网格顶点（0.0mm），tail 普遍飘走；A0/A1 对段定义
敏感（同件 hand 1502 -> 0），不能作为 RIG_UNUSABLE 裁决。改用上游 PMX 实测带 + L/R 对称性。

带来源：6 个上游 PMX（初音/巡音/大肥鱼/空/凌波/芭芭拉），长度定义 = head -> 下游子骨 head。
"""
PALM_FORE = (0.26, 0.53)
FORE_UARM = (0.72, 0.99)
SH_UARM = (0.23, 0.41)
SYM_TOL = 0.10
BAND_SLACK = 0.15
BANDS = dict(**{"palm/fore": PALM_FORE, "fore/uarm": FORE_UARM, "sh/uarm": SH_UARM})

BN = dict(hand="DEF-hand.%s", fore="DEF-forearm.%s", uarm="DEF-upper_arm.%s",
          sh="DEF-shoulder.%s", mid="DEF-f_middle.01.%s")


def _b(rig, key, side):
    return rig.data.bones.get(BN[key] % side)


def chain_metrics(rig, side):
    """按 PMX 口径量一条手臂。缺骨返回 None 字段，不抛异常。"""
    import mathutils
    mw = rig.matrix_world
    P = {}
    for k in BN:
        b = _b(rig, k, side)
        P[k] = (mw @ b.head_local) if b else None
    miss = [k for k, v in P.items() if v is None]
    out = dict(side=side, missing=miss)
    if P["hand"] and P["fore"]:
        out["fore"] = round((P["hand"] - P["fore"]).length * 1000, 1)
    if P["hand"] and P["mid"]:
        out["palm"] = round((P["hand"] - P["mid"]).length * 1000, 1)
    if P["fore"] and P["uarm"]:
        out["uarm"] = round((P["fore"] - P["uarm"]).length * 1000, 1)
    if P["uarm"] and P["sh"]:
        out["sh"] = round((P["uarm"] - P["sh"]).length * 1000, 1)

    def r(a, b):
        if out.get(a) and out.get(b):
            return round(out[a] / out[b], 3)
        return None
    out["palm/fore"] = r("palm", "fore")
    out["fore/uarm"] = r("fore", "uarm")
    out["sh/uarm"] = r("sh", "uarm")
    out["axis"] = (P["hand"] - P["fore"]) if (P["hand"] and P["fore"]) else None
    out["palm_len"] = (P["hand"] - P["mid"]).length if (P["hand"] and P["mid"]) else None
    return out


def band_check(m):
    bad = []
    for k, (lo, hi) in BANDS.items():
        v = m.get(k)
        if v is None:
            continue
        if v < lo * (1 - BAND_SLACK) or v > hi * (1 + BAND_SLACK):
            bad.append((k, v, lo, hi))
    return bad


def verdict(mL, mR):
    """SKEL_OK / SKEL_OFF_RATIO / SKEL_ASYMMETRIC / SKEL_MISSING。"""
    miss = sorted(set(mL["missing"]) | set(mR["missing"]))
    if "hand" in miss or "fore" in miss:
        return "SKEL_MISSING", dict(missing=miss)
    badL, badR = band_check(mL), band_check(mR)
    asym = []
    for k in ("palm", "fore", "uarm", "sh"):
        a, b = mL.get(k), mR.get(k)
        if a and b and abs(a - b) / max(a, b) > SYM_TOL:
            asym.append((k, a, b, round(abs(a - b) / max(a, b), 3)))
    if badL or badR:
        return "SKEL_OFF_RATIO", dict(bad_L=badL, bad_R=badR, asym=asym)
    if asym:
        return "SKEL_ASYMMETRIC", dict(asym=asym)
    return "SKEL_OK", dict()
