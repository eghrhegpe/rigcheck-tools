"""绑前闸门：在骨架层拦住"绑了必串权"的姿势。

为什么不在网格层判
------------------
批39 试过两把尺，都不可靠：
  · 按权重分「手皮 / 腿皮」：脏件里本来就有手指骨主导的顶点长在髋上，它们不会随手臂外展离开，
    间隙永远抬不起来（congyu_sym 外展 50° 仍 1.0mm，且曲线非单调 1.5→9.7→1.5→37.7）。
  · 按最近骨分：会把"权重错、因此不跟着手走"的顶点算进手组，同样抬不起来
    （congyu_sym 外展 0→50° 的 p5 距离 7.3→5.2mm，全平），而且缝合线两侧相邻顶点恒为 0mm。
结论：**在已经串权的资产上，"外展能不能分开"这件事本身不可测**——"手"的定义已被污染。
所以闸门只用量骨架本身就定死的量：臂下垂角 + 手骨到腿骨的距离。这两个量与权重无关，
不 import bpy，绑之前就能算，也不受越界顶点污染。

实测口径（rest pose，批37）：T 姿参照件 下垂 5.6° / 手骨→腿骨 409mm；A 姿垂手件 54–81° / 32–102mm。
"""
import numpy as np

# 阈值来源（批37 全库 22 件）：能"免检"的只有 T 姿一类——
# 下垂 5.6° / 骨距 224mm 那几件 BLEED 全 0；A 姿垂手（下垂 54–81° / 骨距 32–102mm）
# 里既有 0.92% 也有 0.03%，单靠骨架数字分不出好坏（matsuri_tripo 74°/85mm 绑出来是 0）。
# 所以闸门只敢做"免检 / 必须复核"两档，不敢声称骨架数字能预测 BLEED。
DROOP_OK = 30.0       # ≤ 它且骨距够：常规绑定，免检
BONE_GAP_OK = 150.0
DROOP_FAIL = 85.0     # 近乎完全垂手 + 骨距很近：贴死，先改姿势
BONE_GAP_FAIL = 20.0


def droop_deg(upper_arm_head, upper_arm_tail):
    """upper_arm 相对水平面的下倾角：0°=T 姿，90°=完全垂手。"""
    v = np.asarray(upper_arm_tail, dtype=float) - np.asarray(upper_arm_head, dtype=float)
    h = np.hypot(v[0], v[1])
    return float(np.degrees(np.arctan2(-v[2], h)))


def seg_point_dist(p, a, b):
    """点到线段的距离（mm），供手骨头→腿骨段使用。"""
    p = np.asarray(p, dtype=float)
    a = np.asarray(a, dtype=float)
    b = np.asarray(b, dtype=float)
    ab = b - a
    L2 = float(ab @ ab)
    t = 0.0 if L2 <= 0 else float(np.clip(((p - a) @ ab) / L2, 0.0, 1.0))
    return float(np.linalg.norm(p - (a + t * ab)))


def verdict(droop, bone_gap):
    """OK = 免检；WARN = 能绑但必须在手/腿接触区加互斥掩码并复核；FAIL = 先改姿势再绑。"""
    if droop is None or bone_gap is None:
        return "UNDECIDED"
    if droop <= DROOP_OK and bone_gap >= BONE_GAP_OK:
        return "OK"
    if droop >= DROOP_FAIL or bone_gap <= BONE_GAP_FAIL:
        return "FAIL"
    return "WARN"


def report(shoulder_head, elbow_tail, hand_head, thigh_head, thigh_tail):
    """一站式：给骨点（mm），出 droop / bone_gap / verdict。"""
    droop = droop_deg(shoulder_head, elbow_tail)
    gap = seg_point_dist(hand_head, thigh_head, thigh_tail)
    return {"droop_deg": round(droop, 1), "bone_gap_mm": round(gap, 1),
            "verdict": verdict(droop, gap)}


def prebind_guard(rig):
    """骨架出口自检（§50）：本生成器只造手臂+手，所以只判能判的那一半——臂下垂角。

    臂下垂角 > DROOP_OK 说明产出的不是 T 姿基座，下游绑定时手会贴着躯干，权重必串（批37/38/39）。
    有腿骨时顺带判手→腿骨距（本生成器不造腿，通常拿不到）。
    """
    from core import limits as LIM

    B = {b.name: b for b in rig.data.bones}

    def pick(*keys):
        cand = [(n, b) for n, b in B.items() if any(k in n.lower() for k in keys)]
        cand.sort(key=lambda kv: (not kv[0].startswith("DEF-"), len(kv[0])))
        return cand[0][1] if cand else None

    def mm(b, which):
        v = getattr(b, which + "_local")
        return (v.x * 1000.0, v.y * 1000.0, v.z * 1000.0)

    ua = pick("upper_arm", "upperarm")
    thigh = pick("upleg", "thigh", "femur")
    hand = pick("hand.")
    if ua is None:
        return {"scope": "arms", "verdict": "UNDECIDED", "note": "no upper_arm bone"}
    d = round(droop_deg(mm(ua, "head"), mm(ua, "tail")), 1)
    rec = {"scope": "arms", "droop_deg": d, "droop_limit": DROOP_OK, "bone_gap_mm": None}
    if thigh is not None and hand is not None:
        rec["bone_gap_mm"] = round(seg_point_dist(mm(hand, "head"), mm(thigh, "head"), mm(thigh, "tail")), 1)
        rec["scope"] = "arms+legs"
    if d > DROOP_OK:
        rec["verdict"] = "FAIL"
    else:
        rec["verdict"] = "OK" if rec["bone_gap_mm"] is None or not LIM.over("rig_build_tpose", "bone_gap", rec["bone_gap_mm"]) else "WARN"
    return rec
