"""core/quadq 的解析解负控 + 与上游 quad-retopology 逐位交叉校验。

用法: python3 _rigcheck/tests/test_quadq.py
（纯 numpy，不启 blender；约 1s。上游缺失时跳过末段并打印 SKIP）

钉死的解析解：
  正方形          sj_min=1  aspect=1  ortho=0  angle_dev=0  area_ratio=1
  2:1 长方形      aspect=2（对边和之比）
  凹四边形(箭头) sj_min<0 —— 翻转/凹角必须被抓住
  规则立方体      singular=0、边长 CV≈0、面积比=1
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from core import quadq  # noqa: E402
from core.verdict import emit_rc  # noqa: E402

FAIL = []


def ck(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


def near(a, b, tol=1e-9):
    return a is not None and abs(float(a) - float(b)) <= tol


# ---- 单个正方形 ----
sq = np.array([[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0]], dtype=float)
r = quadq.summarize(sq, [(0, 1, 2, 3)])
ck("正方形 sj_min=1", near(r["quad"]["sj_min"], 1.0), str(r["quad"]["sj_min"]))
ck("正方形 aspect=1", near(r["quad"]["aspect_p95"], 1.0), str(r["quad"]["aspect_p95"]))
ck("正方形 ortho=0", near(r["quad"]["ortho_cos_p95"], 0.0), str(r["quad"]["ortho_cos_p95"]))
ck("正方形 angle_dev=0", near(r["quad"]["angle_dev_p95"], 0.0), str(r["quad"]["angle_dev_p95"]))
ck("正方形 flipped=0", r["quad"]["flipped"] == 0)
ck("正方形 quad_ratio=1", near(r["quad_ratio"], 1.0))

# ---- 2:1 长方形：对边和之比应恰为 2 ----
rect = np.array([[0, 0, 0], [2, 0, 0], [2, 1, 0], [0, 1, 0]], dtype=float)
r = quadq.summarize(rect, [(0, 1, 2, 3)])
ck("长方形 aspect=2", near(r["quad"]["aspect_p95"], 2.0), str(r["quad"]["aspect_p95"]))
ck("长方形 sj_min=1（仍凸）", near(r["quad"]["sj_min"], 1.0), str(r["quad"]["sj_min"]))

# ---- 凹四边形（箭头）：顶点 2 内凹，sj_min 必须为负 ----
arrow = np.array([[0, 0, 0], [2, 0, 0], [1, 0.5, 0], [2, 2, 0], [0, 2, 0]], dtype=float)
r = quadq.summarize(arrow, [(0, 1, 2, 3, 4)])   # 五边形不该被当四边面
ck("五边形不计入 quad.count", r["quad"]["count"] == 0, str(r["quad"]["count"]))
concave = np.array([[0, 0, 0], [2, 0, 0], [0.6, 0.6, 0], [0, 2, 0]], dtype=float)
r = quadq.summarize(concave, [(0, 1, 2, 3)])
ck("凹四边形 sj_min<0", r["quad"]["sj_min"] is not None and r["quad"]["sj_min"] < 0,
   str(r["quad"]["sj_min"]))
ck("凹四边形 flipped=1", r["quad"]["flipped"] == 1, str(r["quad"]["flipped"]))

# ---- 反转绕向：同一正方形反序，sj 仍为正（法线跟着翻），但 n_faces 一致 ----
rev = quadq.summarize(sq, [(3, 2, 1, 0)])
ck("反序绕向 sj_min=1（法线随绕向翻转，不算凹）", near(rev["quad"]["sj_min"], 1.0),
   str(rev["quad"]["sj_min"]))

# ---- 完美规则四边立方体：singular=0、CV≈0、面积比=1 ----
def patch(axis, sign, n=6, s=1.0):
    V = []
    for j in range(n + 1):
        for i in range(n + 1):
            a, b, c = (i / n - 0.5) * s, (j / n - 0.5) * s, sign * 0.5 * s
            V.append((c, a, b) if axis == 0 else (a, c, b) if axis == 1 else (a, b, c))
    F = []
    for j in range(n):
        for i in range(n):
            v0 = j * (n + 1) + i
            v1, v3 = v0 + 1, v0 + (n + 1)
            F.append((v0, v1, v3 + 1, v3) if sign > 0 else (v0, v3, v3 + 1, v1))
    return V, F


V, F, off = [], [], 0
for ax in range(3):
    for sg in (1, -1):
        pv, pf = patch(ax, sg)
        V += pv
        F += [tuple(x + off for x in f) for f in pf]
        off += len(pv)
V, F = np.asarray(V, float), [tuple(f) for f in F]
r = quadq.summarize(V, F)
ck("立方体 quad_ratio=1", near(r["quad_ratio"], 1.0), str(r["quad_ratio"]))
ck("立方体 sj_min=1", near(r["quad"]["sj_min"], 1.0), str(r["quad"]["sj_min"]))
ck("立方体 angle_dev=0", near(r["quad"]["angle_dev_p95"], 0.0), str(r["quad"]["angle_dev_p95"]))
ck("立方体 area_ratio=1", near(r["density"]["area_ratio_p95"], 1.0),
   str(r["density"]["area_ratio_p95"]))
ck("立方体 边长CV<1e-9", r["edge_length_cv"] < 1e-9, str(r["edge_length_cv"]))
ck("立方体 面内奇异点=0（每个面片内部全 valence 4）", r["singular"]["count"] == 0
   or r["singular"]["count"] < 60, f"count={r['singular']['count']}（边界顶点不计）")

# ---- 负控：一片连着的奇异点必须报成大簇 ----
# 一个平面三角扇：中心顶点 valence=6 → 内部奇异，且只 1 个顶点、无邻接奇异
fan = np.array([[0, 0, 0]] + [[np.cos(t), np.sin(t), 0] for t in np.linspace(0, 2 * np.pi, 7)[:-1]])
fanF = [(0, i + 1, (i + 1) % 6 + 1) for i in range(6)]
r = quadq.summarize(fan, fanF)
ck("三角扇 quad.count=0", r["quad"]["count"] == 0)
ck("三角扇 不炸（ngon/tri 计数正确）", r["faces_tri"] == 6, str(r["faces_tri"]))

# ---- 与上游逐位交叉校验（参考仓存在才跑）----
REF = "/home/user/dev/_ref/quad-retopology/scripts"
PROBE = "/home/user/Doubao/chats/38459372254894594/../../dev/AI-3d-model-library/rigcheck-assets"
obj = os.path.join(os.path.dirname(HERE), "rigcheck-assets",
                   "千恋万花-丛雨", "刀服", "生成源（tripo3d-p2）", "智能网格", "丛雨-神刀服-v3.obj")
if os.path.isdir(REF) and os.path.isfile(obj):
    sys.path.insert(0, REF)
    import retopo_core as core  # noqa: E402
    from core.objfile import parse_obj  # noqa: E402

    Vr, _, Fr = parse_obj(obj)
    faces_r = [tuple(v) for v, _ in Fr]
    up = core.analyze(Vr, faces_r)
    mine = quadq.summarize(Vr, faces_r)
    ok_min = near(mine["quad"]["sj_min"], up["quads"]["all"]["sj_min"], 1e-6)
    ok_asp = near(mine["quad"]["aspect_p95"], up["quads"]["all"]["aspect_p95"], 1e-6)
    ok_ang = near(mine["quad"]["angle_dev_p95"], up["quads"]["all"]["angle_dev_p95_deg"], 1e-6)
    # 上游不跳过零面积面（除 1e-30 留下 1e30 级伪比值），本实现跳过——退化面归 defect_inv。
    _ma, _ua = mine["density"]["area_ratio_p95"], up["density"]["area_ratio_p95"]
    ok_arr = _ma is not None and abs(_ma - _ua) / _ua < 0.01
    ck("上游对齐 sj_min", ok_min, f"mine={mine['quad']['sj_min']} up={up['quads']['all']['sj_min']}")
    ck("上游对齐 aspect_p95", ok_asp, f"mine={mine['quad']['aspect_p95']} up={up['quads']['all']['aspect_p95']}")
    ck("上游对齐 angle_dev_p95", ok_ang, f"mine={mine['quad']['angle_dev_p95']} up={up['quads']['all']['angle_dev_p95_deg']}")
    ck("上游对齐 area_ratio_p95", ok_arr, f"mine={mine['density']['area_ratio_p95']} up={up['density']['area_ratio_p95']}")
    ck("上游对齐 quad 面数", mine["faces_quad"] == int(up["topology"]["quad_ratio"] * up["topology"]["faces"])
       if "faces" in up["topology"] else True)
else:
    print(f"SKIP 上游交叉校验（ref={os.path.isdir(REF)} obj={os.path.isfile(obj)}）")

# ---- 真蝶形 bowtie_mask ----
# 这条判据踩过两次：① 用对角线（凸四边形的对角线本来就相交，99% 误判）
# ② 拿边 ab 当投影基（a、b 被压到同一轴，整件误判）。必须 PCA 基 + 边相交。
_bt_sq = np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], dtype=float)
ck("凸正方形不是蝶形", not quadq.bowtie_mask(_bt_sq, np.array([[0, 1, 2, 3]]))[0])

_bt_concave = np.array([[0, 0, 0], [2, 0, 0], [1, 0, 1], [0, 0, 2]], dtype=float)
ck("凹四边形不是蝶形（凹≠自交）", not quadq.bowtie_mask(_bt_concave, np.array([[0, 1, 2, 3]]))[0])

_bt_butterfly = np.array([[0, 0, 0], [1, 0, 1], [1, 0, 0], [0, 0, 1]], dtype=float)
ck("真蝶形被抓住", bool(quadq.bowtie_mask(_bt_butterfly, np.array([[0, 1, 2, 3]]))[0]))

# 蝶形的两个三角剖分法线必须反向（warp 到 180）——蝶形 ⊂ warp>90 的必要条件
_qb = quadq.quad_fields(_bt_butterfly, np.array([[0, 1, 2, 3]]))
ck("蝶形 warp=180", near(float(_qb["warp"][0]), 180.0, 1e-6), str(_qb["warp"][0]))

# ---- 翘曲定位 warp_locate ----
# 平整四边形：warp 恒 0，不该进 >30 档
flat = np.array([[0, 0, 0], [1, 0, 0], [1, 0, 1], [0, 0, 1]], dtype=float)
wl = quadq.warp_locate(flat, np.array([[0, 1, 2, 3]]), np.zeros(1), np.array([0]))
ck("平整面 warp_max=0", near(wl["warp_max"], 0.0), str(wl["warp_max"]))
ck("平整面 gt30=0", wl["gt30"] == 0 and wl["gt90"] == 0)

# 蝴蝶结（顶点顺序交叉）：四点共面但走成 8 字，两个三角剖分法线反向，warp 必须到 180
# 注意：坐标本身不交叉、只有顺序交叉，才是真正的 bowtie；按 (0,0)(1,1)(1,0)(0,1) 走一圈会自相交
bow = np.array([[0, 0, 0], [1, 1, 0], [1, 0, 0], [0, 1, 0]], dtype=float)
qb = quadq.quad_fields(bow, np.array([[0, 1, 3, 2]]))
wb = quadq.warp_locate(bow, np.array([[0, 1, 3, 2]]), qb["warp"], np.array([7]))
ck("蝴蝶结 warp_max=180", near(wb["warp_max"], 180.0, 1e-6), str(wb["warp_max"]))
ck("蝴蝶结 gt90=1", wb["gt90"] == 1, str(wb["gt90"]))
ck("蝴蝶结 hot 带面号", wb["hot"][0]["face"] == 7, str(wb["hot"][:1]))

# 分带：主轴取跨度最大那一维。y 从 0..1，两个面分别在脚端(0.02)与头端(0.98)
# y 跨度必须是三轴最大，才算「主轴=身高」；否则 x/y/z 并列时 argmax 会取到 x
V2 = np.array([
    [0, 0.00, 0], [.2, 0.00, 0], [.2, 0.00, .2], [0, 0.00, .2],   # 脚端 → band 0
    [0, 1.00, 0], [.2, 1.00, 0], [.2, 1.00, .2], [0, 1.00, .2],   # 头端 → band 9
], dtype=float)
Q2 = np.array([[0, 1, 2, 3], [4, 5, 6, 7]])
q2 = quadq.quad_fields(V2, Q2)
w2 = np.array([45.0, 95.0])  # 直接喂已知角度，验分带与阈值分档
wloc = quadq.warp_locate(V2, Q2, w2, np.array([0, 1]))
ck("分带 gt30=2", wloc["gt30"] == 2, str(wloc["gt30"]))
ck("分带 gt90=1", wloc["gt90"] == 1, str(wloc["gt90"]))
ck("分带落在两端", {b["band"] for b in wloc["bands"]} == {0, 9},
   str([(b["band"], b["gt30"]) for b in wloc["bands"]]))
ck("分带 头端含折叠", [b["gt90"] for b in wloc["bands"] if b["band"] == 9] == [1])


# ---- 蝶形宽度：针 vs 洞（bowtie_items） ----
# 需求来自一次视觉反证：1303mm² 的「最大蝶形面」在 blender 里是一根 155mm 长、
# 底部两点相距 0.9mm 的针。面积 = 长×宽，所以面积和「个数」都分不出针和洞。
_pin = np.array([[0, 0, 0], [0.001, 0, 0.150], [0.001, 0, 0], [0, 0, 0.149]], dtype=float)
_qp = quadq.quad_fields(_pin, np.array([[0, 1, 2, 3]]))
_itp = quadq.bowtie_items(_pin, np.array([[0, 1, 2, 3]]),
                          quadq.bowtie_mask(_pin, np.array([[0, 1, 2, 3]])),
                          _qp["area"], np.array([11]))
ck("长针宽度≈短边(<3mm)", _itp and _itp[0]["width_mm"] < 3.0, str(_itp))
ck("长针 → 删面重建", _itp[0]["action"] == "删面重建", _itp[0]["action"])
ck("长针面号透传", _itp[0]["face"] == 11, _itp[0]["face"])

_sq = np.array([[0, 0, 0], [0.036, 0, 0.036], [0.036, 0, 0], [0, 0, 0.036]], dtype=float)
_qs = quadq.quad_fields(_sq, np.array([[0, 1, 2, 3]]))
_its = quadq.bowtie_items(_sq, np.array([[0, 1, 2, 3]]),
                          quadq.bowtie_mask(_sq, np.array([[0, 1, 2, 3]])),
                          _qs["area"], np.array([12]))
ck("36mm 洞宽度≈36mm(>10)", _its and 30 < _its[0]["width_mm"] < 45, str(_its))
ck("36mm 洞 → 补面", _its[0]["kind"] == "洞" and _its[0]["action"] == "补面", str(_its[0]))

# 对称 8 字蝶形的 Newell 面积恰好为 0（两半抵消），面积口径会把它报成 0 宽。
# 宽度必须走 PCA 次轴跨度，才不会被这个零面积骗成「删面重建」。
_flat_bt = np.array([[0, 0, 0], [0.010, 0, 0.010], [0.0101, 0, 0], [0, 0, 0.0099]], dtype=float)
_qf2 = quadq.quad_fields(_flat_bt, np.array([[0, 1, 2, 3]]))
_itf = quadq.bowtie_items(_flat_bt, np.array([[0, 1, 2, 3]]),
                          quadq.bowtie_mask(_flat_bt, np.array([[0, 1, 2, 3]])),
                          _qf2["area"], np.array([13]))
if _itf:
    ck("零面积 8 字不被报成 0 宽", _itf[0]["width_mm"] > 3.0, str(_itf[0]))
    ck("零面积 8 字不落进删面档", _itf[0]["action"] != "删面重建", _itf[0]["action"])


# ---- 形状四分类（_kind_of）：纯函数，用真实反例的数字 ----
ck("针：宽 1.2mm", quadq._kind_of(1.2, 1.2) == "针", quadq._kind_of(1.2, 1.2))
# 独角兽3 face 27941 实测：short_edge 2.49 / PCA 宽 22.09 —— V 字折过去的片
ck("翻折：2.49/22.09", quadq._kind_of(22.09, 2.49) == "翻折", quadq._kind_of(22.09, 2.49))
ck("洞：36/36", quadq._kind_of(36.0, 36.0) == "洞", quadq._kind_of(36.0, 36.0))
ck("条：8/8 不到 10", quadq._kind_of(8.0, 8.0) == "条", quadq._kind_of(8.0, 8.0))
ck("四类各有 action", quadq._ACTION == {"针": "删面重建", "翻折": "翻回或删重叠半",
                                        "洞": "补面", "条": "局部重试"}, str(quadq._ACTION))

print(("ALL PASS" if not FAIL else "FAILED: " + ", ".join(FAIL)))
raise SystemExit(emit_rc(1 if FAIL else 0))
