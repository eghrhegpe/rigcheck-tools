"""裙几何质量门：纯 numpy 的正控 / 负控（不需要 bpy）。

覆盖：共边 1 环（只共顶点不算）、面积分档、反目分档、强反目但面积只塌两成要降级、
单帧不判硬失败、两段异常不能合并、法线不可靠要压掉、rest 本来就夹紧的褶皱不算新反目、
空间聚类、报告回归对照。
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

from skirt import skirt_geometry_metrics as GM
from skirt import skirt_topology as TP
from skirt import skirt_temporal_analysis as TA
from skirt import skirt_thresholds as TH
from skirt import skirt_report as RP

FAIL = []


def ck(name, cond, extra=""):
    if cond:
        print(f"PASS {name}  {extra}")
    else:
        print(f"FAIL {name}  {extra}")
        FAIL.append(name)


# ---------- 1. 拓扑：共边才算 1 环 ----------
tri = [(0, 1, 2), (1, 3, 2)]
pairs = GM.face_geometry  # 占位，避免 lint 未用
tp = TP.build(np.array(tri), np.array([1.0, 1.0]))
ck("两三角共享一边：配对 1 条", len(tp["pairs"][0]) == 1)
ck("边界边 4", tp["boundary_edges"] == 4, str(tp["boundary_edges"]))
ck("非流形 0", tp["nonmanifold_edges"] == 0)

three = [(0, 1, 2), (0, 1, 3), (0, 1, 4)]
tp3 = TP.build(np.array(three), np.array([1.0, 1.0, 1.0]))
ck("三面共一边：非流形 1", tp3["nonmanifold_edges"] == 1, str(tp3))

# 只共顶点：不应进 1 环
vertex_only = TP.build(np.array([(0, 1, 2), (0, 3, 4)]), np.array([1.0, 1.0]))
ck("只共顶点不成邻面", len(vertex_only["pairs"][0]) == 0)

# rest 退化面标记
deg = TP.build(np.array(tri), np.array([1.0e-4, 1.0]))
ck("rest 退化面被标出", deg["rest_degenerate"][0] and not deg["rest_degenerate"][1])

# ---------- 2. 度量：翻转一面时 cos 的符号 ----------
co = np.array([[0, 0, 0], [1, 0, 0], [0, 1, 0], [1, 1, 0]], dtype=float)
tri2 = np.array([(0, 1, 2), (1, 3, 2)])
A, N, _ = GM.face_geometry(co, tri2)
ck("共面两三角 cos=+1", abs(float(GM.edge_cos(N, tp["pairs"])[0]) - 1.0) < 1e-9,
   str(GM.edge_cos(N, tp["pairs"])))
co_flip = co.copy()
co_flip[2] = [10, 10, 0]          # 把面 0 折到对面去
A2, N2, _ = GM.face_geometry(co_flip, tri2)
ck("折过去 cos<0", float(GM.edge_cos(N2, tp["pairs"])[0]) < 0,
   "%.3f" % GM.edge_cos(N2, tp["pairs"])[0])
mn, cnt = GM.face_min_cos(GM.edge_cos(N2, tp["pairs"]), tp["pairs"], 2)
ck("每面都能拿到邻面最小 cos", np.isfinite(mn).all() and cnt.sum() == 2, str(mn))

# ---------- 3. 判档 ----------
f = 5
ratio = np.array([0.03, 0.20, 0.10, 0.001, 0.99])
cos_self = np.array([-0.99, -0.90, np.nan, -1.0, np.nan])
frac = np.zeros(f)
face_min = np.array([0.03, 0.20, 0.10, 0.001, 0.99])
unrel = np.zeros(f, dtype=bool)
dc = np.zeros(f)
codes = TA.classify(ratio, cos_self, frac, face_min, dc, unrel)
ck("严重塌缩+强反目 → SEVERE", codes[0] == TA.CODE[TH.SEVERE], TA.LABELS[codes[0]])
ck("强反目但只塌两成 → 降级 SUSPECT", codes[1] == TA.CODE[TH.SUSPECT], TA.LABELS[codes[1]])
ck("只塌不反目 → COLLAPSE_ONLY", codes[2] == TA.CODE[TH.COLLAPSE_ONLY], TA.LABELS[codes[2]])
ck("面积近零 → NORMAL_UNRELIABLE", codes[3] == TA.CODE[TH.UNRELIABLE], TA.LABELS[codes[3]])
ck("正常面 → NO_OPPOSITION", codes[4] == TA.CODE[TH.NONE], TA.LABELS[codes[4]])

# 整片一起翻：自己也翻了，但邻面同样在翻 → 不能算局部反目
rigid = TA.classify(np.array([0.11]), np.array([-0.99]), np.array([0.9]), np.array([0.11]),
                    np.array([0.0]), np.zeros(1, dtype=bool))
ck("整体刚性转动不算反目（只剩塌缩档）", rigid[0] == TA.CODE[TH.COLLAPSE_ONLY], TA.LABELS[rigid[0]])

# 邻居翻了、自己没翻：不能被连坐
neighbor = TA.classify(np.array([0.9]), np.array([0.95]), np.array([0.8]), np.array([0.9]),
                       np.array([-1.9]), np.zeros(1, dtype=bool))
ck("邻面翻了但自己没翻 → NO_OPPOSITION", neighbor[0] == TA.CODE[TH.NONE], TA.LABELS[neighbor[0]])

# 过渡面（1765 实测读数）：自身 cos +0.045 没翻过 90°，但边上 Δc -1.87、面积剩 22.7%
collar = TA.classify(np.array([0.254]), np.array([0.045]), np.array([0.0]), np.array([0.227]),
                     np.array([-1.874]), np.zeros(1, dtype=bool))
ck("过渡面 → SUSPECT（只预警、不与真翻同级）", collar[0] == TA.CODE[TH.SUSPECT], TA.LABELS[collar[0]])
# 424/427：边上 Δc 也很负，但自身 cos 还有 +0.93
nos = TA.classify(np.array([0.653]), np.array([0.932]), np.array([0.0]), np.array([0.653]),
                  np.array([-1.997]), np.zeros(1, dtype=bool))
ck("自身没动、只有邻居翻 → NO_OPPOSITION", nos[0] == TA.CODE[TH.NONE], TA.LABELS[nos[0]])

# ---------- 4. 持续性：单帧不算，两段不合并 ----------
frames = np.arange(10.0, 12.0 + 1e-9, 0.5)      # 5 个采样
codes_seq = np.full((len(frames), 1), TA.CODE[TH.NONE], dtype=np.int8)
codes_seq[1, 0] = TA.CODE[TH.SEVERE]             # 单帧 → 不硬失败
r_seq = np.array([[1.0], [0.02], [1.0], [1.0], [1.0]])
c_seq = np.array([[np.nan], [-0.99], [np.nan], [np.nan], [np.nan]])
epi = TA.episodes(codes_seq, r_seq, c_seq, frames)
verd, hard, warn, _ = TA.verdict(epi)
ck("单帧 SEVERE 不判 FAILED", verd != "FAILED" and len(hard) == 0, verd)

codes_seq2 = np.full((len(frames), 1), TA.CODE[TH.NONE], dtype=np.int8)
codes_seq2[0:2, 0] = TA.CODE[TH.SEVERE]
codes_seq2[3:5, 0] = TA.CODE[TH.SEVERE]           # 中间隔一帧正常
epi2 = TA.episodes(codes_seq2, np.ones((len(frames), 1)) * 0.03,
                   np.ones((len(frames), 1)) * -0.99, frames)
ck("两段异常拆成两个区间", len(epi2) == 2, str([(e["start_frame"], e["end_frame"]) for e in epi2]))
verd2, hard2, _, _ = TA.verdict(epi2)
ck("两段各 2 采样 → 各算硬失败", verd2 == "FAILED" and len(hard2) == 2, str(verd2))

# ---------- 5. 口径自检 ----------
ck("邻面翻转比例阈值存在", "neighbor_flip_frac" in TH.DEFAULT.meta())
ck("不再有 rest_aligned_min（已被相对自身 rest 取代）",
   "rest_aligned_min" not in TH.DEFAULT.meta())
ck("有符号面积换号式的判据已被弃用", not hasattr(TH.DEFAULT, "zero_cross_deg"))
frac_map = GM.neighbor_flag_frac(np.array([True, False]), (np.array([0]), np.array([1])), 2)
ck("邻面翻转比例算对（各 1 个邻居）", np.allclose(frac_map, [0.0, 1.0]), str(frac_map))

# ---------- 6. 聚类 ----------
tri_cl = np.array([(0, 1, 2), (1, 3, 2), (4, 5, 6), (5, 7, 6)])
tp_cl = TP.build(tri_cl, np.ones(4))
seed = np.array([True, True, False, False])
comps = TP.components(seed, tp_cl["pairs"], 4)
ck("相邻两面并成一区", len(comps) == 1 and comps[0][1] == [0, 1], str(comps))
seed2 = np.array([True, False, True, False])
comps2 = TP.components(seed2, tp_cl["pairs"], 4)
ck("不相邻两面拆成两区", len(comps2) == 2, str(comps2))

# ---------- 7. 报告与回归对照 ----------
rep = RP.build("t", "x.blend", 1, 60, 0.5, TH.DEFAULT, {}, "shadow")
tp_s = TP.build(np.array(tri), np.array([1.0, 1.0]))
RP.add_object(rep, "tripo_part_7", tp_s,
              [{"face": 425, "label": TH.SEVERE, "start_frame": 27.5, "end_frame": 30.0,
                "n_samples": 6, "min_ratio": 0.03, "min_cos": -0.999, "worst_frame": 27.5}],
              [{"id": 0, "n_faces": 1, "faces": [425], "worst_face": 425, "min_ratio": 0.03}],
              "FAILED", {}, None)
md = RP.markdown(rep)
ck("Markdown 里有面号与判词", "425" in md and "FAILED" in md)
diffs = RP.compare(rep, {"expect": {"tripo_part_7": {"425": TH.SEVERE, "426": TH.NONE}}})
ck("未出现的面按 NO_OPPOSITION 比对，全对即 0 差异", len(diffs) == 0, str(diffs))
diffs2 = RP.compare(rep, {"expect": {"tripo_part_7": {"425": TH.SUSPECT}}})
ck("标签不符能被抓出", len(diffs2) == 1 and diffs2[0][3] == TH.SEVERE, str(diffs2))

# ---------- 6. 采样护栏 ----------
ck("0.5 步长不算欠采样", not (0.5 > TH.DEFAULT.recommended_step + 1e-9))
ck("2.0 步长判为欠采样", 2.0 > TH.DEFAULT.recommended_step + 1e-9)

# ---------- 8. 穿透门 v2：口径分开、阈值外置、标定域可追溯 ----------
g = TH.pen_gate()
ck("gate_rev >= 2 且判据口径显式声明", g.gate_rev >= 2 and g.criteria_mode in TH.PEN_MODES,
   str(g.criteria_mode))
ck("legacy 单点线仍是 10.0（miko 历史读数不漂）",
   g.max_mm == 10.0 and g.max_points == 20, str({k: g.meta()[k] for k in ("max_delta_mm", "max_absolute_mm", "max_points", "legacy_single_point_mm")}))
ck("标定域非空且每条都能指到证据文件",
   len(g.calibrated_for) == 2 and all(a.evidence and a.asset_sha256 for a in g.assets),
   str(g.calibrated_for))
ck("覆盖率按骨架体系记：2 资产 / 1 体系（card2 与 card1 同签名不算新体系）",
   g.coverage() == {"assets": 2, "calibrated": 1, "skeletons": 1}, str(g.coverage()))
ck("阈值未标定 → 两条判据都 UNVERIFIED，绝不返回 PASS",
   all(g.judge(a)["overall"] == "UNVERIFIED" for a in g.calibrated_for), str(g.judge(g.calibrated_for[0])))
ck("legacy 线只作参考读数，不参与 overall",
   g.judge("miko_full_body_skirt")["legacy_single_point_verdict"] == "FAIL"
   and g.judge("miko_full_body_skirt")["overall"] == "UNVERIFIED")
ck("不在标定域的资产必须抛 ConfigError", True)
try:
    g.judge("some_other_asset")
    ck("不在标定域的资产必须抛 ConfigError", False)
except TH.ConfigError:
    pass
try:
    TH.PenGate()
    ck("PenGate 无参构造应报 TypeError", False)
except TypeError:
    ck("PenGate 无参构造应报 TypeError", True)

import json as _json, tempfile as _tf, pathlib as _pl, copy as _cp
GOOD = _json.loads(TH.PEN_CONFIG_PATH.read_text(encoding="utf-8"))


def _reject(mutate, why):
    """把真实配置改一处，必须抛 ConfigError；没抛就是判据漏了。"""
    cfg = _cp.deepcopy(GOOD)
    mutate(cfg)
    with _tf.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fp:
        _json.dump(cfg, fp, ensure_ascii=False)
        path = fp.name
    try:
        TH.PenGate.load(path, evidence_root=TH.PEN_ROOT)
        ck(why, False)
    except TH.ConfigError:
        ck(why, True)


def _drop(k):
    return lambda c: c.pop(k)


_reject(_drop("max_delta_mm"), "缺 max_delta_mm 键必须抛 ConfigError（null 才是未标定）")
_reject(_drop("calibrated_for"), "缺 calibrated_for 必须抛 ConfigError")
_reject(lambda c: c.update(threshold_status="calibrated"),
        "status=calibrated 但阈值仍 null 必须抛 ConfigError")
_reject(lambda c: c.update(threshold_status="uncalibrated", max_delta_mm=12.0, max_absolute_mm=30.0),
        "status=uncalibrated 却给了阈值必须抛 ConfigError（状态与数值不许矛盾）")
_reject(lambda c: c.update(calibrated_for=[]), "空标定域必须抛 ConfigError")
_reject(lambda c: c.update(calibrated_for=["miko_full_body_skirt"]),
        "字符串式标定域必须抛 ConfigError（升级后只收结构体）")
_reject(lambda c: c["calibrated_for"][1].update(skeleton_signature="RIG-geo|52|SKIRT-8x3|sha1:deadbeefdeadbeef"),
        "骨架签名与证据文件不符必须抛 ConfigError")
_reject(lambda c: c["calibrated_for"].append(_cp.deepcopy(c["calibrated_for"][0])),
        "标定域内 asset_id 重复必须抛 ConfigError")

# 证据文件里的 reference 规则（2026-12-14 裁决的机器化）
EV_SRC = TH.PEN_ROOT / "baselines" / "skirt_pen_card2.json"
EV_SIG = "RIG-geo|52|SKIRT-8x3|sha1:a9f53c38267f9391"


def _reject_evidence(mutate, why):
    raw = _json.loads(EV_SRC.read_text(encoding="utf-8"))
    mutate(raw)
    with _tf.TemporaryDirectory() as td:
        evp = _pl.Path(td) / "ev.json"
        evp.write_text(_json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        cfg = _cp.deepcopy(GOOD)
        cfg["calibrated_for"] = [{"asset_id": raw["asset_id"], "evidence": str(evp),
                                 "skeleton_signature": EV_SIG,
                                 "status": raw["status"]}]
        with _tf.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as fp:
            _json.dump(cfg, fp, ensure_ascii=False)
            path = fp.name
        try:
            TH.PenGate.load(path, evidence_root=TH.PEN_ROOT)
            ck(why, False)
        except TH.ConfigError:
            ck(why, True)


_reject_evidence(lambda e: e.pop("reference"), "证据缺 reference 块必须抛 ConfigError")
_reject_evidence(lambda e: e["reference"].update(source="driven_frame"),
                 "reference.source 非 undriven_pose 必须抛 ConfigError")
_reject_evidence(lambda e: e["reference"].update(all_frames_min_is_diagnostic_only=False),
                 "允许全段最小值进基准必须抛 ConfigError")
_reject_evidence(lambda e: e["reference"].update(consistent=False),
                 "两帧未驱动读数不一致必须抛 ConfigError（禁止静默挑较小值）")
_reject_evidence(lambda e: e["rest_ref"].update(depth_mm=2.797),
                 "rest_ref_mm 与声明帧读数对不上必须抛 ConfigError（全段最小值不许当基准）")
_reject_evidence(lambda e: e["reference"].update(frames=[12, 13]),
                 "rest_ref.f 不在声明帧内必须抛 ConfigError")
# 协议块（2026-12-14 P0）：读数不可追溯就不许入标定域
_reject_evidence(lambda e: e.pop("protocol"), "证据缺 protocol 块必须抛 ConfigError")
_reject_evidence(lambda e: e["protocol"].update(family_id="xx"),
                 "family_id 非 16 位十六进制必须抛 ConfigError")
_reject_evidence(lambda e: e["protocol"]["parts"].update(skeleton_fingerprint="RIG-geo|52|X"),
                 "protocol 骨架指纹与证据签名不符必须抛 ConfigError")

ck("缺配置文件时抛 ConfigError 而不是猜默认",
   _pl.Path("/tmp/definitely-no-such-pen-gate.json").is_file() is False)
try:
    TH.PenGate.load("/tmp/definitely-no-such-pen-gate.json")
    ck("缺配置文件必须抛 ConfigError", False)
except TH.ConfigError:
    ck("缺配置文件必须抛 ConfigError", True)

print()
print("FAILED:", FAIL if FAIL else "无")
raise SystemExit(1 if FAIL else 0)
