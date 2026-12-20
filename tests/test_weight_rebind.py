# -*- coding: utf-8 -*-
"""test_weight_rebind.py — 件级骨白名单的判据钉住（docs/1003 §十一）

纯函数，不启 Blender。钉的是「哪根骨绝不该出现在哪个件上」：
崽雨那批离谱读数（弯右手小指 → 左腿 23.4 mm、抬右大臂 → 左腿 178.6 mm）
全部来自 heat 把手指/前臂焊在腿与臀上，白名单一旦漏掉一侧就会复现。
"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.weight import weight_rebind as w    # noqa: E402

BONES = [
    "DEF-spine", "DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
    "DEF-spine.005", "DEF-spine.006",
    "DEF-pelvis.L", "DEF-pelvis.R", "DEF-thigh.L", "DEF-thigh.R", "DEF-thigh.L.001",
    "DEF-shin.L", "DEF-shin.R", "DEF-foot.L", "DEF-toe.L.",
    "DEF-breast.L", "DEF-breast.R", "DEF-shoulder.L", "DEF-shoulder.R",
    "DEF-upper_arm.L", "DEF-forearm.L.001", "DEF-hand.L",
    "DEF-f_pinky.03.L", "DEF-f_pinky.03.R", "DEF-thumb.03.R",
    "DEF-hair_long_L_01_01", "DEF-hair_long_L_01_02", "DEF-hair_long_R_01_01",
]


def test_leg_has_no_hand_bones():
    """腿件不许有手指/前臂——这就是 178.6 mm 那条。（`DEF-toe.L.` 是测试里的坏名字，不该被吞）"""
    wl = w.zone_bones("leg_L_01", BONES)
    assert wl is not None
    assert not {b for b in wl if "pinky" in b or "forearm" in b or "thumb" in b}
    assert {"DEF-thigh.L", "DEF-shin.L"} <= wl


def test_leg_side_not_mixed():
    """左腿件不许拿右腿的骨（左右串味是多 agent 改白名单时最容易出的错）。"""
    wl = w.zone_bones("leg_R_02", BONES)
    assert "DEF-thigh.R" in wl and "DEF-thigh.L" not in wl


def test_head_has_no_breast_or_shoulder():
    """头壳挂 breast 0.26 / shoulder 0.73 是实测污染，白名单必须堵住。"""
    wl = w.zone_bones("head_01", BONES)
    assert "DEF-breast.L" not in wl and "DEF-shoulder.L" not in wl
    assert {"DEF-spine.005", "DEF-spine.006"} <= wl


def test_hair_only_own_chain():
    """长发件只留自己那条链 + spine.006；别的链骨不许混进来。"""
    wl = w.zone_bones("hair_long_L_01", BONES)
    assert wl == {"DEF-hair_long_L_01_01", "DEF-hair_long_L_01_02", "DEF-spine.006"}
    wl2 = w.zone_bones("hair_long_R_01", BONES)
    assert "DEF-hair_long_L_01_01" not in wl2


def test_mixed_piece_side_follows_dominant_bone():
    """`leg_L_01` 这种横跨两条腿的合壳：左右必须按**顶点主导骨**定，不许按件名一刀切。
    （按件名切会把右腿 1,147 个顶点强行吸到左大腿骨上。）"""
    wl = w.zone_bones("leg_L_01", BONES, "DEF-thigh.R")
    assert "DEF-thigh.R" in wl and "DEF-thigh.L" not in wl
    wl2 = w.zone_bones("leg_L_01", BONES, "DEF-thigh.L")
    assert "DEF-thigh.L" in wl2 and "DEF-thigh.R" not in wl2


def test_side_of():
    assert w.side_of("leg_L_01") == "L"
    assert w.side_of("arm_R_03") == "R"
    assert w.side_of("DEF-forearm.R.001") == "R"
    assert w.side_of("head_01") == "L"   # 无侧 → 默认 L，不影响无侧骨


def test_unknown_part_untouched():
    """认不出的件返回 None = 不动，宁可留污染也不许瞎改。"""
    assert w.zone_bones("mystery_01", BONES) is None


def test_far_ratio():
    wl = {"DEF-thigh.L"}
    assert w.far_ratio([("DEF-thigh.L", 0.6), ("DEF-f_pinky.03.R", 0.4)], wl) == 0.4
    assert w.far_ratio([("DEF-thigh.L", 1.0)], wl) == 0.0
    assert w.far_ratio([("x", 1.0)], None) == 0.0


def test_sum_stats():
    s = w.sum_stats([1.0, 1.0, 0.428, 0.95])
    assert s["min"] == 0.428
    assert s["lt_090"] == 25.0
    assert s["lt_099"] == 50.0



# ── 易混淆样本（2026-12-06 扩搜）：白名单只认「件是什么」，不认「件叫什么」 ──

def test_shell_named_L_but_dominant_R_goes_R():
    """合壳 `leg_L_01` 另一半被 heat 判给右腿：逐点主导骨是 R 时白名单必须是 R，
    否则 1,147 个右腿顶点被吸到左大腿骨上（§十一 实测那条）。"""
    wl = w.zone_bones("leg_L_01", BONES, dom_bone="DEF-thigh.R")
    assert "DEF-thigh.R" in wl and "DEF-thigh.L" not in wl


def test_leg_touching_fingers_stays_leg():
    """A-pose 手贴腿：腿件主导骨就算是手指，白名单也只出腿骨——手指权重必须被剪掉。"""
    wl = w.zone_bones("leg_L_01", BONES, dom_bone="DEF-f_pinky.03.L")
    assert wl and not any(("f_" in b or "hand" in b or "forearm" in b) for b in wl)


def test_hair_part_without_chain_only_keeps_head_bone():
    """链还没建时的长发件：只留头骨，不许掉进 body/leg 拿到一整套脊柱。"""
    # 骨架里没有这条发骨 → 这件不可能是真发（真发要么并进 head、要么带链），按带袖长衣
    # 处理：躯干 + 臂 + 腿。芦花 4,625 顶点那件就是这条（曾 100% 挂 spine.006 → 抬臂 0 位移）
    wl = w.zone_bones("hair_long_L_02", BONES)
    assert {"DEF-spine.005", "DEF-upper_arm.L", "DEF-forearm.L.001"} <= wl
    assert "DEF-spine.006" not in wl


def test_hair_part_never_gets_spine_or_thigh():
    """有链也只留自己那条链 + 头骨；`_02` 与 `_01` 的链不许串。"""
    wl = w.zone_bones("hair_long_L_01", BONES)
    assert wl == {"DEF-hair_long_L_01_01", "DEF-hair_long_L_01_02", "DEF-spine.006"}


def test_head_part_ignores_breast_dominant():
    """头壳主导骨是 breast（实测 417.4 权重质量）时，白名单仍只出头骨，不含 breast/shoulder。"""
    wl = w.zone_bones("head_01", BONES, dom_bone="DEF-breast.R")
    assert wl == {"DEF-spine.004", "DEF-spine.005", "DEF-spine.006"}


def test_long_cloth_uses_legs_not_shins():
    """裙摆只跟骨盆/大腿。带 `shin` 会让长裙下半段被小腿拽着走：
    芦花 `cloth_long_L_01` 抬腿 30° 实测 4.42× / 99 条边，去掉 shin 后 2.24× / 1 条。"""
    wl = w.zone_bones("cloth_long_L_01", BONES, dom_bone="DEF-shin.R")
    assert "DEF-thigh.R" in wl and "DEF-shin.R" not in wl
    assert not any(("f_" in b or "hand" in b) for b in wl)


def test_arm_dominant_side_overrides_part_name():
    """手臂件名 L、主导骨 R（非 canonical 资产）：按主导骨走 R，且一条腿骨都不许有。"""
    wl = w.zone_bones("arm_L_01", BONES, dom_bone="DEF-f_pinky.03.R")
    assert "DEF-f_pinky.03.R" in wl and "DEF-hand.L" not in wl
    assert not any(("thigh" in b or "shin" in b or "pelvis" in b) for b in wl)


def test_koharu_aliases():
    """旧资产命名别名（kimono/obi/sleeve_trim/hair_tail/shoe/skirt/face）：整模重建不许跳过。"""
    assert w.zone_bones("kimono_01", BONES) & {"DEF-shoulder.L", "DEF-upper_arm.L"}
    k3 = w.zone_bones("kimono_03", BONES)
    assert "DEF-thigh.L" in k3 and "DEF-thigh.R" in k3 and "DEF-upper_arm.L" not in k3
    obi = w.zone_bones("obi_bow_01", BONES)
    assert obi <= {"DEF-spine.001", "DEF-spine.002", "DEF-pelvis.L", "DEF-pelvis.R"}
    assert "DEF-spine.005" not in obi          # 42.75× 的元凶必须被剔掉
    assert w.zone_bones("hair_tail_L", BONES) == {"DEF-spine.006"}
    sh = w.zone_bones("shoe_L_01", BONES)
    assert "DEF-foot.L" in sh and "DEF-foot.R" not in sh
    assert w.zone_bones("skirt_01", BONES)  # 裙件两侧都给
    assert "DEF-breast.L" not in w.zone_bones("face_01", BONES)


def test_body_exact_name_gets_all_bones():
    """整壳皮肤按精确名给全骨架；`body_01` 这类横跨中线件仍按主导骨定侧。"""
    assert w.zone_bones("body", BONES) == set(BONES)
    assert "DEF-breast.L" not in w.zone_bones("body_01", BONES, "DEF-breast.R")


def test_unknown_name_with_dominant_still_none():
    """认不出的件名不许靠主导骨猜——猜错比不动更贵。"""
    assert w.zone_bones("blob_01", BONES, dom_bone="DEF-thigh.L") is None



def test_midline_piece_gets_both_sides():
    """横跨中线的件（胸口）左右两侧骨都合法，否则自己左半边全被算越区。"""
    bones = ["DEF-breast.L", "DEF-breast.R", "DEF-pelvis.L", "DEF-pelvis.R",
             "DEF-spine", "DEF-shoulder.L", "DEF-shoulder.R"]
    left = w.zone_bones("body_01", bones, "DEF-breast.L")
    right = w.zone_bones("body_01", bones, "DEF-breast.R")
    assert "DEF-breast.L" not in right and "DEF-breast.R" not in left
    assert ("DEF-breast.L" in left) and ("DEF-breast.R" in right)


def test_cloth_top_accepts_neck_root():
    """交领会吃到颈根 spine.005（实测 269 顶点越区）。"""
    bones = ["DEF-spine.001", "DEF-spine.002", "DEF-spine.003", "DEF-spine.004",
             "DEF-spine.005", "DEF-breast.L", "DEF-pelvis.L", "DEF-shoulder.L",
             "DEF-upper_arm.L"]
    wl = w.zone_bones("cloth_top_01", bones, "DEF-breast.L")
    assert "DEF-spine.005" in wl


def test_hand_part_not_skipped():
    """芦花 72 件里 `hand_L_01/02`、`hand_R_01` 曾整件被跳过（表里没有 hand 前缀）——
    跳过等于「原 heat 权重原样保留」，手贴腿那类串扰就会在那里活着。"""
    wl = w.zone_bones("hand_L_01", BONES, dom_bone="DEF-thigh.L")
    assert wl and "DEF-f_pinky.03.L" in wl
    assert not any(("thigh" in b or "shin" in b) for b in wl)


def test_leak_scope_is_limb_end_only():
    """肢端骨才查越区；长裙挂 thigh、长发挂 spine.006 是合法远距，不许误报。"""
    assert w.is_limb_end_bone("DEF-hand.L")
    assert w.is_limb_end_bone("DEF-f_pinky.03.R")
    assert w.is_limb_end_bone("DEF-shin.L")
    for legit in ("DEF-thigh.L", "DEF-spine.006", "DEF-head", "DEF-shoulder.L",
                  "DEF-hair_long_L_01_01"):
        assert not w.is_limb_end_bone(legit), legit


def _seg(z0, z1):
    return (np.array([0.0, 0.0, z0]), np.array([0.0, 0.0, z1]))


def test_reclaim_weights_keeps_nearest_bone_dominant():
    """k 股回收：最近骨吃绝大部分，权重和为 1，不许整块瞬移成单骨。"""
    seg = {"DEF-spine.006": _seg(-0.05, 0.10), "DEF-neck": _seg(0.10, 0.18),
           "DEF-spine.004": _seg(-0.4, -0.2)}
    out = w.reclaim_weights([0.0, 0.0, 0.02], list(seg), seg, k=2)
    assert len(out) == 2
    assert abs(sum(w for _, w in out) - 1.0) < 1e-9
    assert out[0][0] == "DEF-spine.006" and out[0][1] > 0.85


def test_reclaim_weights_respects_k_and_empty_targets():
    seg = {"a": _seg(-1, 0), "b": _seg(0, 1), "c": _seg(1, 2)}
    assert len(w.reclaim_weights([0, 0, 0.5], list(seg), seg, k=9)) == 3
    assert w.reclaim_weights([0, 0, 0.5], [], seg, k=3) == []


def test_vertex_islands_two_components():
    """两团互不相连 → 两个 id；同一团内 id 一致。"""
    edges = [(0, 1), (1, 2), (3, 4)]
    ids = w.vertex_islands(5, edges)
    assert ids[0] == ids[1] == ids[2]
    assert ids[3] == ids[4]
    assert ids[0] != ids[3]


def test_island_signature_is_stable():
    bb = [(153.2, 307.8), (-10.0, 12.0), (245.4, 387.9)]
    assert w.island_signature(440, bb) == "i440-z245-388-x153-308"


MIN_BONES = ["DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck", "DEF-head",
             "DEF-shoulder.L", "DEF-upper_arm.L", "DEF-forearm.L", "DEF-hand.L",
             "DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R",
             "DEF-thigh.L", "DEF-shin.L", "DEF-foot.L",
             "DEF-thigh.R", "DEF-shin.R", "DEF-foot.R"]


def test_minimal_rig_zone_fallback():
    """rig_stub 19 骨最小骨架（无 DEF-spine.00x / pelvis / breast）也要有正确分区白名单。

    真实蕾娜（2026-12-17）：zone_split 件名 body_hi/body_lo/head/cloth_skirt 落进
    Rigify 模板后只剩 {DEF-spine} 或 None → rebuild 整件单骨：G4 spine 47%、G6r FAIL 51%。
    """
    body = w.zone_bones("body_hi_material", MIN_BONES)
    assert body == {"DEF-hips", "DEF-spine", "DEF-chest", "DEF-neck"}
    assert w.zone_bones("body_lo_material", MIN_BONES) == body
    assert w.zone_bones("head_material", MIN_BONES) == {"DEF-head", "DEF-neck"}
    skirt = w.zone_bones("cloth_skirt_material", MIN_BONES)
    assert {"DEF-hips", "DEF-spine", "DEF-thigh.L", "DEF-thigh.R"} <= skirt
    arm = w.zone_bones("arm_R_material", MIN_BONES)
    assert {"DEF-shoulder.R", "DEF-upper_arm.R", "DEF-forearm.R", "DEF-hand.R"} <= arm
    # 非最小骨架（有 DEF-spine.001）仍走原 Rigify 模板，不被兜底改道
    rigify_body = w.zone_bones("body_01", BONES, "DEF-breast.L")
    assert "DEF-spine.003" in rigify_body and "DEF-breast.L" in rigify_body


def test_geo_chain_bones_locks_majority_limb():
    """无档件（tripo_part_*）：最近骨投票锁到单一肢体链，修 part_27 的 前臂+头骨 混权。

    真实莲（2026-12-17）：tripo_part_27 136v 最近骨 arm.R 81.6%（其中 head spine.006 18%）
    → 全骨距离赋权给 forearm.R 100 + spine.006 25，抬上臂 6.77×；锁 arm.R 链后单链内连续。
    """
    seg = {
        "DEF-upper_arm.R": ([0.0, 0, 0], [0.1, 0, 0]),
        "DEF-forearm.R": ([0.1, 0, 0], [0.2, 0, 0]),
        "DEF-upper_arm.L": ([0.0, 1, 0], [0.1, 1, 0]),
        "DEF-forearm.L": ([0.1, 1, 0], [0.2, 1, 0]),
        "DEF-spine.006": ([0.5, 0.5, 0], [0.5, 0.5, 0.2]),
    }
    pts = [[0.05, 0, 0]] * 8 + [[0.15, 0, 0]] * 8 + [[0.5, 0.5, 0.05]] * 4
    out = w.geo_chain_bones(list(seg), seg, pts)
    assert out == {"DEF-upper_arm.R", "DEF-forearm.R"}


def test_geo_chain_bones_refuses_ambidextrous_or_torso():
    seg = {
        "DEF-upper_arm.R": ([0.0, 0, 0], [0.1, 0, 0]),
        "DEF-forearm.R": ([0.1, 0, 0], [0.2, 0, 0]),
        "DEF-upper_arm.L": ([0.0, 1, 0], [0.1, 1, 0]),
        "DEF-forearm.L": ([0.1, 1, 0], [0.2, 1, 0]),
        "DEF-spine": ([0.5, 0.5, 0], [0.5, 0.5, 0.2]),
    }
    # 7 右 + 2 左 + 1 躯干：主链 0.7 但对侧 0.2 > 0.10 → 不锁（避免双腿/双臂全身件被单侧锁死）
    pts = [[0.05, 0, 0]] * 7 + [[0.05, 1, 0]] * 2 + [[0.5, 0.5, 0.05]]
    assert w.geo_chain_bones(list(seg), seg, pts) is None
    # 全躯干投票 → 锁躯干链（剔除 arm/leg，修 part_4 长裙混入 thigh 的问题）
    assert w.geo_chain_bones(list(seg), seg, [[0.5, 0.5, 0.05]] * 5) == {"DEF-spine"}
    # 主链占比不足 0.60（右 3 / 躯干 3 = 0.50）→ 不锁
    seg2 = {"DEF-upper_arm.R": ([0, 0, 0], [0.1, 0, 0]), "DEF-spine": ([0.5, 0.5, 0], [0.5, 0.5, 0.2])}
    assert w.geo_chain_bones(list(seg2), seg2, [[0.05, 0, 0]] * 3 + [[0.5, 0.5, 0.05]] * 3) is None


def test_plan_part_batch_matches_pointwise_reference():
    """向量化 plan_part 必须与逐点 reclaim_weights 同口径（顺序/权重/截断逐项对齐）。"""
    rng = np.random.default_rng(20261217)
    seg = {
        "DEF-spine": (np.array([0.0, 0.0, 0.4]), np.array([0.0, 0.0, 0.7])),
        "DEF-upper_arm.L": (np.array([0.1, 0.0, 0.75]), np.array([0.4, 0.0, 0.75])),
        "DEF-forearm.L": (np.array([0.4, 0.0, 0.75]), np.array([0.7, 0.0, 0.75])),
        "DEF-thigh.L": (np.array([0.1, 0.0, 0.45]), np.array([0.1, 0.0, 0.05])),
        "DEF-head": (np.array([0.0, 0.0, 0.95]), np.array([0.0, 0.0, 1.0])),
        "DEF-foot.L": (np.array([0.1, 0.0, 0.02]), np.array([0.12, 0.0, 0.0])),
        "zero": (np.array([0.1, 0.1, 0.1]), np.array([0.1, 0.1, 0.1])),  # 零长骨段
    }
    pts = rng.uniform([-0.2, -0.2, -0.05], [0.9, 0.2, 1.1], size=(300, 3))
    targets = ["DEF-spine", "DEF-upper_arm.L", "zero", "DEF-head", "DEF-thigh.L", "DEF-foot.L"]
    for k in (1, 3, 4, 8):
        for power in (4.0, 8.0):
            for cutoff in (0.0, 0.01, 0.05):
                got = w.plan_part(pts, targets, seg, k=k, power=power, cutoff=cutoff)
                ref = [w.reclaim_weights(p, targets, seg, k=k, power=power, cutoff=cutoff) for p in pts]
                assert len(got) == len(ref) == len(pts)
                for i, (g, r) in enumerate(zip(got, ref)):
                    assert [n for n, _ in g] == [n for n, _ in r], (k, power, cutoff, i, g, r)
                    for (_, gw), (_, rw) in zip(g, r):
                        assert abs(gw - rw) < 2e-9, (k, power, cutoff, i, gw, rw)
    assert w.plan_part(pts[:0], targets, seg) == []
    assert w.plan_part(pts[:3], [], seg) == [[], [], []]


def test_shared_seg_matrix_matches_legacy_geometry_paths():
    """共享距离矩阵缓存必须与各函数自带 _seg_dists 的旧路径逐项同结果。"""
    rng = np.random.default_rng(20261218)
    bones = ["DEF-spine", "DEF-head", "DEF-upper_arm.L", "DEF-forearm.L",
             "DEF-upper_arm.R", "DEF-forearm.R", "DEF-thigh.L", "DEF-thigh.R"]
    seg = {}
    for b in bones:
        z = 0.95 if "head" in b else (0.55 if "thigh" in b else 0.72)
        seg[b] = (np.array([0.0, 0.0, z]), np.array([0.25 if b.endswith(".L") else -0.25, 0.0, z]))
    seg["DEF-spine"] = (np.array([0.0, 0.0, 0.35]), np.array([0.0, 0.0, 0.85]))
    pts = rng.uniform([-0.35, -0.2, 0.3], [0.35, 0.2, 1.05], size=(400, 3))
    dist = w._seg_matrix(pts, bones, seg)
    legacy = np.stack([w._seg_dists(pts, *seg[n]) for n in bones], axis=1)
    assert float(np.abs(dist - legacy).max()) < 1e-12
    wl = set(bones)
    plan = w.plan_part(pts[:120], wl, seg, k=3, power=4.0, cutoff=0.01)
    H = 1.0
    assert w.arm_geometry_from_points(pts, seg, H, lat=0, dist=dist, dist_names=bones) == \
        w.arm_geometry_from_points(pts, seg, H, lat=0)
    assert w.prune_opposite_side(wl, pts, seg, dist=dist, dist_names=bones) == \
        w.prune_opposite_side(wl, pts, seg)
    assert w.side_gate_plan(plan, pts[:120], seg, dist=dist[:120], dist_names=bones) == \
        w.side_gate_plan(plan, pts[:120], seg)
    assert w.geo_zone_bones(bones, seg, pts, H, dist=dist, dist_names=bones) == \
        w.geo_zone_bones(bones, seg, pts, H)
    assert w.geo_chain_bones(bones, seg, pts, dist=dist, dist_names=bones) == \
        w.geo_chain_bones(bones, seg, pts)


def test_mix_share_clamps_and_power():
    assert w.mix_share(-1.0, 0.0, 10.0) == 0.0
    assert w.mix_share(11.0, 0.0, 10.0) == 1.0
    assert abs(w.mix_share(5.0, 0.0, 10.0) - 0.5) < 1e-12
    assert abs(w.mix_share(5.0, 0.0, 10.0, power=2.0) - 0.25) < 1e-12


def test_hair_verdict_thresholds():
    """PASS 要同时满足 follow≥0.75 与 str_p99≤1.15；任一越线给对应判词。"""
    assert w.hair_verdict(0.82, 1.05) == "PASS"
    assert w.hair_verdict(0.52, 1.10) == "LAG"
    assert w.hair_verdict(0.95, 2.27) == "DISTORT"
    assert w.hair_verdict(0.80, 1.16) == "DISTORT"
    assert w.hair_verdict(None, 1.0) == "NA"
from infrastructure.ci import testkit  # noqa: E402


def main():
    return testkit.sweep_or_raise(globals(), "weight_rebind")
import unittest  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）


class PlanPartTest(unittest.TestCase):
    """L1 确定性权重：不依赖任何既有权重，空件也能算满。"""

    def setUp(self):
        import numpy as np
        self.seg = {"DEF-thigh.L": (np.array([0.0, 0.0, 0.5]), np.array([0.0, 0.0, 0.3])),
                    "DEF-shin.L": (np.array([0.0, 0.0, 0.3]), np.array([0.0, 0.0, 0.05]))}
        self.wl = set(self.seg)

    def test_sum_is_one_and_k_bounded(self):
        import numpy as np
        pts = np.array([[0.02, 0.0, 0.45], [0.0, 0.0, 0.28], [0.0, 0.0, 0.08]])
        plan = w.plan_part(pts, self.wl, self.seg, k=2, power=4.0)
        for lst in plan:
            self.assertAlmostEqual(sum(w for _, w in lst), 1.0, places=9)
            self.assertLessEqual(len(lst), 2)

    def test_nearest_bone_dominates(self):
        import numpy as np
        pts = np.array([[0.0, 0.0, 0.46], [0.0, 0.0, 0.07]])
        plan = w.plan_part(pts, self.wl, self.seg)
        top0 = max(plan[0], key=lambda t: t[1])[0]
        top1 = max(plan[1], key=lambda t: t[1])[0]
        self.assertEqual(top0, "DEF-thigh.L")
        self.assertEqual(top1, "DEF-shin.L")
        self.assertGreater(plan[0][0][1] if plan[0][0][0] == "DEF-thigh.L" else dict(plan[0])["DEF-thigh.L"], 0.5)


class StripArmBonesTest(unittest.TestCase):
    def test_torso_drops_arm_chain(self):
        wl = {"DEF-spine.002", "DEF-upper_arm.L", "DEF-shoulder.L", "DEF-pelvis.L"}
        out = w.strip_arm_bones("cloth_top", wl)
        self.assertEqual(out, {"DEF-spine.002", "DEF-pelvis.L"})

    def test_arm_part_keeps_arm_chain(self):
        wl = {"DEF-spine.002", "DEF-upper_arm.L", "DEF-forearm.L"}
        self.assertEqual(w.strip_arm_bones("arm_L", wl), wl)
        # 手件：留臂链、摘脊柱（手上被平均进来的脊柱权重会让腕口撕开）
        self.assertEqual(w.strip_arm_bones("hand_R", wl),
                         {"DEF-upper_arm.L", "DEF-forearm.L"})


def test_arm_reach_threshold():
    """上衣是否「真包住手臂」：xspan/H ≥ 0.40。card1/2 实测 0.29/0.28 不该放行。
    整类放行的反证：card1 1.76→3.41、card2 1.82→3.45（ADR §二十.10）。"""
    assert w.arm_reach(0.29, 1.0) is False
    assert w.arm_reach(0.28, 1.0) is False
    assert w.arm_reach(0.534, 1.015) is True
    assert w.arm_reach(0.40, 1.0) is True
    assert w.arm_reach(0.5, 0.0) is False



class ArmGeometryByBoneShareTest(unittest.TestCase):
    """「这件包住手臂吗」= 多数顶点最近的一段骨落在臂链上，不看这件自己的横向跨度。

    复现形状（2026-12-17 莲 Tripo 103 分件，本地实测）：原始朝向 T-pose 手臂沿 Y（lat=Y）时，
    旧判据 arm_in_geometry 只量 x 跨度 → 两只袖子（0.23H）判 False、臂骨被 strip_arm_bones
    摘掉 → upper_arm/forearm 驱动 0 顶点；而 0.33H 宽的头/躯干壳反判 True，臂骨全落到壳上。
    换朝向（绕 Z 转 +90°，手臂沿 X）同一份数据就「通过」→ 判据对朝向敏感。
    """

    def _seg(self, swap=False):
        seg = {
            "DEF-hips": ((0.0, 0.0, 0.45), (0.0, 0.0, 0.56)),
            "DEF-spine": ((0.0, 0.0, 0.45), (0.0, 0.0, 0.56)),
            "DEF-chest": ((0.0, 0.0, 0.56), (0.0, 0.0, 0.85)),
            "DEF-upper_arm.L": ((0.0, 0.12, 0.76), (0.0, 0.26, 0.75)),
            "DEF-forearm.L": ((0.0, 0.26, 0.75), (0.0, 0.38, 0.75)),
            "DEF-hand.L": ((0.0, 0.38, 0.75), (0.0, 0.41, 0.75)),
        }
        if not swap:
            return seg
        # 绕 Z +90°：(x, y) → (-y, x) —— 与「旋转 90° 后」同一个变换
        rot = lambda p: (-p[1], p[0], p[2])
        return {k: (rot(h), rot(t)) for k, (h, t) in seg.items()}

    @staticmethod
    def _cloud(x0, x1, y0, y1, z0, z1, n=12):
        xs = np.linspace(x0, x1, n)
        ys = np.linspace(y0, y1, n)
        zs = np.linspace(z0, z1, n)
        g = np.array(np.meshgrid(xs, ys, zs, indexing="ij")).reshape(3, -1).T
        return g

    def _sleeve(self, swap=False):
        pts = self._cloud(-0.03, 0.03, 0.20, 0.40, 0.73, 0.79)   # 细长袖子：沿 Y 走
        if swap:
            pts = np.stack([-pts[:, 1], pts[:, 0], pts[:, 2]], axis=1)
        return pts

    def _torso(self, swap=False):
        pts = self._cloud(-0.17, 0.17, -0.06, 0.06, 0.70, 0.90)  # 宽头/躯干壳：x 跨度 0.34H
        if swap:
            pts = np.stack([-pts[:, 1], pts[:, 0], pts[:, 2]], axis=1)
        return pts

    def test_sleeve_in_y_lateral_frame_admitted(self):
        # 旧判据只看 x 跨度（0.06 < 0.30）→ 袖子永远过不了；新判据看最近骨占比
        self.assertEqual(float(np.ptp(self._sleeve()[:, 0])), 0.06)
        self.assertTrue(w.arm_geometry_from_points(self._sleeve(), self._seg(), 1.0, lat=1))

    def test_wide_torso_piece_not_admitted(self):
        # 旧判据：x 跨度 0.34 ≥ 0.30 → 误放行；新判据：顶点最近的是 chest/spine → 不给臂骨
        self.assertGreaterEqual(float(np.ptp(self._torso()[:, 0])), 0.30)
        self.assertFalse(w.arm_geometry_from_points(self._torso(), self._seg(), 1.0, lat=0))

    def test_answer_is_orientation_invariant(self):
        # 同一件绕 Z 转 90°（左右轴 Y→X）后，放行/拒绝的结论必须不变
        for swap in (False, True):
            lat = 0 if swap else 1
            self.assertTrue(w.arm_geometry_from_points(self._sleeve(swap), self._seg(swap), 1.0, lat=lat))
            self.assertFalse(w.arm_geometry_from_points(self._torso(swap), self._seg(swap), 1.0, lat=lat))


class SideLeakTest(unittest.TestCase):
    """一只鞋的件级左右隔离：最近骨投票几乎全在右侧 → 摘掉 .L 骨，跨中线件不剪。

    复现形状（2026-12-17 莲 Tripo 103 分件）：tripo_part_9（568 顶点的一只鞋）在
    --rebuild 后拿到 foot.R 0.85 + foot.L 0.09 的混权；抬左大腿 30° 时同件相邻顶点
    foot.L 份额 0.15↔0.07 跳变，3.2mm 的边拉到 3.84×（全是脚件贡献）。
    件名认不出左右（part 名是 tripo_part_N）时 zone_bones 给全集，必须由几何补这一刀。
    """

    SEG = {
        "DEF-spine": ((0.0, 0.0, 0.45), (0.0, 0.0, 0.60)),
        "DEF-thigh.L": ((0.07, 0.0, 0.47), (0.07, 0.0, 0.26)),
        "DEF-shin.L": ((0.07, 0.0, 0.26), (0.07, 0.0, 0.07)),
        "DEF-foot.L": ((0.07, 0.0, 0.07), (0.07, 0.06, 0.03)),
        "DEF-thigh.R": ((-0.07, 0.0, 0.47), (-0.07, 0.0, 0.26)),
        "DEF-shin.R": ((-0.07, 0.0, 0.26), (-0.07, 0.0, 0.07)),
        "DEF-foot.R": ((-0.07, 0.0, 0.07), (-0.07, 0.06, 0.03)),
    }
    WL = set(SEG)

    @staticmethod
    def _box(cx, half, z0, z1, n=6):
        xs = np.linspace(cx - half, cx + half, n)
        ys = np.linspace(-0.02, 0.04, n)
        zs = np.linspace(z0, z1, n)
        return np.array(np.meshgrid(xs, ys, zs, indexing="ij")).reshape(3, -1).T

    def test_one_sided_shoe_drops_opposite_side(self):
        right_shoe = self._box(-0.07, 0.03, 0.0, 0.07)
        out = w.prune_opposite_side(self.WL, right_shoe, self.SEG)
        self.assertIn("DEF-foot.R", out)
        self.assertIn("DEF-spine", out)
        self.assertNotIn("DEF-foot.L", out)
        self.assertNotIn("DEF-shin.L", out)

    def test_midline_spanning_skirt_untouched(self):
        skirt = self._box(0.0, 0.16, 0.30, 0.45)   # 跨中线左右对称
        self.assertEqual(w.prune_opposite_side(self.WL, skirt, self.SEG), self.WL)

    def test_threshold_is_two_sided(self):
        # 投票 0.10 以下/0.90 以上才剪：0.13 的跨中线大件（腿壳）保持双边，不误伤
        left = self._box(0.07, 0.03, 0.0, 0.07, n=9)
        out = w.prune_opposite_side(self.WL, left, self.SEG)
        self.assertIn("DEF-foot.L", out)
        self.assertNotIn("DEF-foot.R", out)
        # 对侧占 27/(125+27)=17.8%，落在 0.10–0.90 中间带 → 双边都留
        mixed = np.vstack([self._box(0.07, 0.03, 0.0, 0.07, n=5), self._box(-0.07, 0.03, 0.0, 0.07, n=3)])
        out = w.prune_opposite_side(self.WL, mixed, self.SEG)
        self.assertIn("DEF-foot.L", out)
        self.assertIn("DEF-foot.R", out)


class GeoHeadZoneTest(unittest.TestCase):
    """件名认不出（tripo_part_*）时的头区几何兜底 `geo_zone_bones`。

    复现（2026-12-17 莲 Tripo 103 分件 + 实拍渲染）：`zone_bones("tripo_part_*")` 返回
    None 后走「全集骨」距离赋权，头皮肤件 2228 顶点里 2128 个主导骨是 DEF-chest、只有 33
    个是 DEF-head；转头 35° 时脸实际最大位移 15mm（刚性应 46mm），眼/嘴/发饰件仍是
    chest/shoulder 刚性 —— 渲染里五官留在原地、头发滑过脸。拉伸指标全是绿的，图是坏的。
    判据：顶点到 head 骨段的距离 ≤ 0.16H 的占比 ≥ 50% → 整件归 {head}。
    """

    SEG = {
        "DEF-hips": ([0, 0, 0.45], [0, 0, 0.55]),
        "DEF-spine": ([0, 0, 0.45], [0, 0, 0.66]),
        "DEF-chest": ([0, 0, 0.66], [0, 0, 0.89]),
        "DEF-neck": ([0, 0, 0.89], [0, 0, 0.93]),
        "DEF-head": ([0, 0, 0.93], [0, 0, 0.99]),
        "DEF-shoulder.L": ([0, 0.06, 0.76], [0, 0.14, 0.76]),
        "DEF-upper_arm.L": ([0, 0.14, 0.76], [0, 0.26, 0.75]),
    }
    BONES = list(SEG)

    def _sphere(self, cx, cy, cz, r, n=200):
        import numpy as np
        g = np.linspace(0, 3.14159, 20)
        h = np.linspace(0, 6.28318, 10)
        G, Hh = np.meshgrid(g, h, indexing="ij")
        G, Hh = G.ravel(), Hh.ravel()
        return np.c_[cx + r * np.sin(G) * np.cos(Hh),
                     cy + r * np.sin(G) * np.sin(Hh),
                     cz + r * np.cos(G)]

    def test_face_cloud_goes_to_head(self):
        # 脸：球心 z 0.89、半径 0.075 —— 最低点 0.815 也还在 0.16H 头半径内
        pts = self._sphere(0.0, 0.0, 0.89, 0.075)
        out = w.geo_zone_bones(self.BONES, self.SEG, pts, 1.0)
        self.assertEqual(out, {"DEF-head"})

    def test_torso_and_shoulder_frill_stay_unknown(self):
        import numpy as np
        torso = self._sphere(0.0, 0.0, 0.72, 0.09)         # 胸 / 上衣
        self.assertIsNone(w.geo_zone_bones(self.BONES, self.SEG, torso, 1.0))
        frill = np.c_[np.full(60, -0.10), np.linspace(0.12, 0.17, 60), np.full(60, 0.79)]
        self.assertIsNone(w.geo_zone_bones(self.BONES, self.SEG, frill, 1.0))

    def test_empty_and_no_head_bone(self):
        import numpy as np
        self.assertIsNone(w.geo_zone_bones(self.BONES, self.SEG, np.zeros((0, 3)), 1.0))
        seg = {k: v for k, v in self.SEG.items() if k != "DEF-head"}
        pts = self._sphere(0.0, 0.0, 0.95, 0.05)
        out = w.geo_zone_bones(list(seg), seg, pts, 1.0)
        self.assertIn(out, (None, {"DEF-neck"}))   # 没 head 骨时取 tail 最高的骨，不许炸


class SoftCutoffTest(unittest.TestCase):
    """reclaim_weights 的软截断（cutoff）：权重低于 cutoff 才丢，不再让「第 k+1 根骨」硬跳进/跳出。

    为什么（2026-12-17 实拍后查权重跳变，audit_jump.py）：硬 top-k=4 时，第 5 根骨进候选集
    会让邻点权重瞬间重排（part_6 袖根 `upper_arm.L` 0.145↔0 在 2–3mm 边上 → 抬臂 45° 3.42×；
    part_4/part_5 各有 1–2 条 >2× 边同样来自候选切换）。cutoff 模式把全部候选按 d^-power
    归一后只丢 < cutoff 的零头，边界连续；超过 k 才截。
    """

    SEG = {
        "B1": ([0.05, 0, 0], [0.05, 0, 0.01]),
        "B2": ([0.10, 0, 0], [0.10, 0, 0.01]),
        "B3": ([0.20, 0, 0], [0.20, 0, 0.01]),
        "B4": ([0.25, 0, 0], [0.25, 0, 0.01]),
        "B5": ([0.30, 0, 0], [0.30, 0, 0.01]),
    }

    def test_hard_k_drops_small_bone_soft_keeps_it(self):
        p = [0.0, 0.0, 0.0]
        hard = dict(w.reclaim_weights(p, list(self.SEG), self.SEG, k=1))
        self.assertEqual(list(hard), ["B1"])
        self.assertAlmostEqual(hard["B1"], 1.0, places=6)
        soft = dict(w.reclaim_weights(p, list(self.SEG), self.SEG, k=1, cutoff=0.01))
        self.assertIn("B2", soft)                       # 份额 ~6% ≥ 1%：留下且权重连续
        self.assertAlmostEqual(sum(soft.values()), 1.0, places=6)
        self.assertGreater(soft["B2"], 0.03)
        self.assertLess(soft["B2"], 0.10)
        self.assertNotIn("B3", soft)                    # 份额 <1%：丢掉

    def test_cutoff_falls_back_to_nearest(self):
        seg = {"A": ([0.01, 0, 0], [0.01, 0, 0.01]), "B": ([0.5, 0, 0], [0.5, 0, 0.01])}
        out = w.reclaim_weights([0, 0, 0], list(seg), seg, k=4, cutoff=0.5)
        self.assertEqual([n for n, _ in out], ["A"])
        self.assertAlmostEqual(out[0][1], 1.0, places=6)

    def test_cutoff_influence_count_bounded_by_cutoff_not_k(self):
        # 软截断不设 top-k 硬帽：影响数由 cutoff 控（这里 5 根里只有 2 根 ≥1%）
        seg = dict(self.SEG)
        out2 = w.reclaim_weights([0, 0, 0], list(seg), seg, k=1, cutoff=0.01)
        self.assertEqual(sorted(n for n, _ in out2), ["B1", "B2"])
        out5 = w.reclaim_weights([0, 0, 0], list(seg), seg, k=1, cutoff=0.0005)
        self.assertGreaterEqual(len(out5), 4)
        self.assertAlmostEqual(sum(x for _, x in out5), 1.0, places=6)


class SideGateTest(unittest.TestCase):
    """单侧件逐顶点左右门控：取「最近左右骨」那侧，摘对侧；跨中线件整件不碰。"""

    SEG = {
        "DEF-thigh.L": ([0.10, 0, 0.5], [0.10, 0, 0.2]),
        "DEF-thigh.R": ([-0.10, 0, 0.5], [-0.10, 0, 0.2]),
        "DEF-spine": ([0, 0, 0.5], [0, 0, 0.8]),
    }

    def test_gate_drops_opposite_side_only(self):
        # 全部顶点都在右侧（单侧件）：.L 零头被摘并归一，非左右骨保留
        pts = [[-0.08, 0, 0.4], [-0.09, 0, 0.35], [-0.07, 0, 0.45]]
        plan = [[("DEF-thigh.R", 0.97), ("DEF-thigh.L", 0.02), ("DEF-spine", 0.01)],
                [("DEF-thigh.R", 0.8), ("DEF-thigh.L", 0.1), ("DEF-spine", 0.1)],
                [("DEF-thigh.R", 0.9), ("DEF-thigh.L", 0.05), ("DEF-spine", 0.05)]]
        out = w.side_gate_plan(plan, pts, self.SEG)
        for lst in out:
            self.assertNotIn("DEF-thigh.L", [n for n, _ in lst])
            self.assertIn("DEF-spine", [n for n, _ in lst])
            self.assertAlmostEqual(sum(x for _, x in lst), 1.0, places=6)
        self.assertAlmostEqual(dict(out[0])["DEF-thigh.R"], 0.97 / 0.98, places=6)

    def test_cross_midline_part_untouched(self):
        # 左右各半的跨中线件（裙/躯干）：整件不门控，保持原有双侧混合
        pts = [[-0.08, 0, 0.4], [0.0, 0, 0.4], [0.08, 0, 0.4], [0.09, 0, 0.35]]
        plan = [[("DEF-thigh.R", 0.7), ("DEF-thigh.L", 0.3)],
                [("DEF-thigh.R", 0.5), ("DEF-thigh.L", 0.5)],
                [("DEF-thigh.L", 0.6), ("DEF-thigh.R", 0.4)],
                [("DEF-thigh.L", 0.9), ("DEF-thigh.R", 0.1)]]
        self.assertEqual(w.side_gate_plan(plan, pts, self.SEG), plan)

    def test_gate_never_empties_vertex_and_noop_without_sided_bones(self):
        pts = [[-0.08, 0, 0.4]]
        plan = [[("DEF-thigh.L", 1.0)]]
        self.assertEqual(w.side_gate_plan(plan, pts, self.SEG), plan)
        seg = {"A": ([0, 0, 0], [0, 0, 1]), "B": ([1, 0, 0], [1, 0, 1])}
        plan = [[("A", 0.5), ("B", 0.5)]]
        self.assertEqual(w.side_gate_plan(plan, [[0, 0, 0.5]], seg), plan)

    def test_plan_keeps_total_weight_one(self):
        out = w.side_gate_plan([[]], [[0.0, 0.0, 0.4]], self.SEG)
        self.assertEqual(out, [[]])


class RebuildBudgetTest(unittest.TestCase):
    """rebuild 默认口径：power=8 + cutoff=0.01 让软截断后仍 ≤4 影响（引擎/glTF 预算）。

    为什么（2026-12-17 收口实测）：cutoff=0.01 + power=4 时 max_inf=9；事后 cap_influences(4)
    会把这轮修掉的 >2× 边全部打回来（抬臂 3.42×/2 边、spine 2.94×/1、chest 2.75×/4）——
    因为离群边本身就是「第 5 根骨被硬截掉」。把距离衰减加陡到 power=8 后，软截断天然
    只留 ≤6 根，再 cap 到 4 只动 187/25554 顶点（0.73%），六姿态 max 1.74×、0 条超 2×。
    """

    SEG = {f"B{i}": ([0.02 * (i + 1), 0, 0], [0.02 * (i + 1), 0, 0.01]) for i in range(6)}

    def test_steeper_power_narrows_influences(self):
        seg = self.SEG
        p4 = w.reclaim_weights([0, 0, 0], list(seg), seg, k=8, power=4.0, cutoff=0.01)
        p8 = w.reclaim_weights([0, 0, 0], list(seg), seg, k=8, power=8.0, cutoff=0.01)
        self.assertGreaterEqual(len(p4), 3)
        self.assertLessEqual(len(p8), len(p4))
        self.assertEqual(p8[0][0], "B0")
        self.assertAlmostEqual(sum(x for _, x in p8), 1.0, places=6)

    def test_rebuild_defaults_tie_to_profile(self):
        from tools.rig.rig_profile import WEIGHT_CUTOFF
        self.assertEqual(w.REBUILD_CUTOFF, WEIGHT_CUTOFF)
        self.assertEqual(w.REBUILD_POWER, 8.0)


class WholeBodyArmTest(unittest.TestCase):
    """合并成一件的全身网格：臂链顶点只占 25% < ARM_SHARE_MIN，但整件纵向覆盖 1.0H 且肩高带
    横向跨度 0.72H → 必须放行臂骨（否则 strip_arm_bones 把手臂全摘掉 → 抬臂 0 位移）。

    复现（2026-12-17 蕾娜 混元 v1 单件 29,813 顶点本地实测）：实测 arm_share=0.252、
    肩高带横向跨度 0.717H、纵向 z 跨度 1.0H；旧 arm_geometry_from_points 只看最近骨占比
    → False → upper_arm/forearm/hand 驱动顶点数全 0（抬臂 45° 最大位移 0.0mm）。分件资产里
    的「宽头/躯干壳」（z 跨度 0.2H）仍必须拒绝（ArmGeometryByBoneShareTest 那条不回退）。
    """

    def _seg(self, swap=False):
        seg = {
            "DEF-spine": ((0.0, 0.0, 0.45), (0.0, 0.0, 0.60)),
            "DEF-chest": ((0.0, 0.0, 0.56), (0.0, 0.0, 0.85)),
            "DEF-head": ((0.0, 0.0, 0.85), (0.0, 0.0, 0.98)),
            "DEF-thigh.L": ((0.05, 0.0, 0.46), (0.05, 0.0, 0.25)),
            "DEF-shin.L": ((0.05, 0.0, 0.25), (0.05, 0.0, 0.05)),
            "DEF-upper_arm.L": ((0.10, 0.0, 0.78), (0.24, 0.0, 0.78)),
            "DEF-forearm.L": ((0.24, 0.0, 0.78), (0.38, 0.0, 0.78)),
            "DEF-hand.L": ((0.38, 0.0, 0.78), (0.45, 0.0, 0.78)),
            "DEF-upper_arm.R": ((-0.10, 0.0, 0.78), (-0.24, 0.0, 0.78)),
            "DEF-forearm.R": ((-0.24, 0.0, 0.78), (-0.38, 0.0, 0.78)),
            "DEF-hand.R": ((-0.38, 0.0, 0.78), (-0.45, 0.0, 0.78)),
        }
        if not swap:
            return seg
        rot = lambda p: (-p[1], p[0], p[2])
        return {k: (rot(h), rot(t)) for k, (h, t) in seg.items()}

    @staticmethod
    def _body(swap=False):
        # 躯干+头+腿的柱体（点多，保证臂链最近骨占比 < 0.5），外加两条细臂 z 0.76–0.80 伸到 ±0.45
        g = np.array(np.meshgrid(np.linspace(-0.08, 0.08, 8), np.linspace(-0.05, 0.05, 4),
                                 np.linspace(0.0, 1.0, 60), indexing="ij")).reshape(3, -1).T
        armL = np.array(np.meshgrid(np.linspace(0.10, 0.45, 10), np.linspace(-0.02, 0.02, 2),
                                    np.linspace(0.76, 0.80, 2), indexing="ij")).reshape(3, -1).T
        armR = armL * np.array([-1, 1, 1])
        pts = np.concatenate([g, armL, armR], axis=0)
        if swap:
            pts = np.stack([-pts[:, 1], pts[:, 0], pts[:, 2]], axis=1)
        return pts

    def test_merged_whole_body_admits_arms(self):
        pts = self._body()
        self.assertTrue(w.arm_geometry_from_points(pts, self._seg(), 1.0, lat=0))

    def test_merged_whole_body_answer_orientation_invariant(self):
        self.assertTrue(w.arm_geometry_from_points(self._body(True), self._seg(True), 1.0, lat=1))

    def test_short_wide_shell_still_rejected(self):
        # z 跨度只有 0.2H 的宽壳（分件资产里的头/躯干壳，臂骨沿另一轴）：保持拒绝
        base = ArmGeometryByBoneShareTest()
        self.assertFalse(w.arm_geometry_from_points(base._torso(), base._seg(), 1.0, lat=1))


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
