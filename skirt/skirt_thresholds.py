"""skirt_thresholds.py — 裙几何质量门的唯一阈值来源。

**这些是工程初始分档，不是统计标定出来的物理临界值。** 改阈值只改这一个文件；
报告里会把当次生效的阈值原样写进 meta，保证历史读数可复算。

三个指标各自独立，谁都不单独构成硬失败：

  面积比 r_A = A(t)/A(rest)      —— 判断局部塌缩
  邻面反目 C_min（1 环，共边）   —— 判断局部绕向冲突
  持续性（连续采样数）           —— 排除单帧数值噪声

「是不是新出现的」由口径本身保证：反目量取的是**面相对自己 rest 朝向**的 cos，
rest 本来就有的褶皱不会改变这个量；只有整片一起滚过去才会同时变负，用
`neighbor_flip_frac` 把这种整体转动排除。
"""
import os as _rjo, sys as _rjs
_rjs.path.insert(0, _rjo.path.dirname(_rjo.path.dirname(_rjo.path.abspath(__file__))))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json  # noqa: E402
from dataclasses import dataclass, asdict
import json
from pathlib import Path


@dataclass(frozen=True)
class Thresholds:
    # --- 面积分档（相对 rest）---
    area_severe: float = 0.05      # < 5%：严重塌缩
    area_high: float = 0.12        # 5–12%：高度塌缩
    area_mid: float = 0.25         # 12–25%：中度塌缩；> 25% 不单独报警

    # --- 邻面反目（cos）---
    cos_severe: float = -0.8       # < -0.8：强烈反目
    cos_suspect: float = -0.5      # -0.8..-0.5：可疑反目；>= -0.5 不算反目
    neighbor_flip_frac: float = 0.5  # 1 环邻面里也翻了的比例 >= 此值 ⇒ 判为整体转动，不算局部反目
    delta_c_min: float = -1.5     # 边相对 rest 的 cos 恶化量下限；-1.5 ≈ 从平边(+1)越到 -0.5
    collar_cos_self_max: float = 0.3  # 过渡面：自身没翻过 90°，但已被邻近翻转带拽得站起来了

    # --- 法线可靠下限（低于此不判反目，只记 NORMAL_UNRELIABLE）---
    normal_area_ratio_min: float = 0.005   # 当前面积 < rest 的 0.5%
    rest_area_min_mm2: float = 0.5         # rest 面积太小直接跳过

    # --- 持续性 ---
    persist_samples: int = 2       # 连续「坏采样」达到这个数才算硬失败（step=0.5 时 = 1 帧）
    recommended_step: float = 0.5  # 采样步长上限：425 只持续 1.5 帧，粗采样会跳过去

    # --- 硬失败的附加条件 ---
    severe_requires_collapse: bool = True  # 强烈反目仍要求面积跌进 area_high，否则降为预警

    def meta(self):
        return asdict(self)


DEFAULT = Thresholds()

# 分类标签（报告与回归 fixture 共用同一套字符串）
SEVERE = "SEVERE_OPPOSITION"
SUSPECT = "SUSPECT_OPPOSITION"
COLLAPSE_ONLY = "COLLAPSE_ONLY"
UNRELIABLE = "NORMAL_UNRELIABLE"
NONE = "NO_OPPOSITION"


class ConfigError(ValueError):
    """门槛配置缺文件 / 缺键 —— 不降级、不猜默认值。"""


# 外置配置必须给的键（gate_rev 2）：判据口径、两条阈值、计数线、兼容线、标定域、证据域，
# 一个都不能省。`max_delta_mm` / `max_absolute_mm` 允许显式 null（未标定），但键必须存在——
# 「没写」和「写了但还没标定」是两种意思，前者抛错，后者让判据返回 UNVERIFIED。
PEN_CONFIG_KEYS = ("gate_rev", "criteria_mode", "max_points", "max_delta_mm",
                   "max_absolute_mm", "legacy_single_point_mm", "calibrated_for",
                   "evidence_domain", "threshold_status")
PEN_MODES = ("delta_over_rest", "absolute")
PEN_STATUS = ("uncalibrated", "calibrated")
PEN_VERDICTS = ("PASS", "FAIL", "UNVERIFIED")
PEN_ROOT = TOOL_REPO_ROOT        # _rigcheck/
PEN_CONFIG_PATH = PEN_ROOT / "configs" / "skirt_pen_gate.json"

_EVIDENCE_KEYS = ("asset_id", "asset", "asset_fingerprint", "skeleton_signature",
                  "rest_ref", "peak", "delta_mm", "measurement_params",
                  "calibrated_at", "status", "reference", "diagnostic_all_frames_min",
                  "protocol")
_REFERENCE_KEYS = ("source", "frames", "reads", "consistent", "selection_rule",
                   "all_frames_min_is_diagnostic_only", "tolerance_mm")


def _need(obj, keys, what, source):
    missing = [k for k in keys if k not in obj]
    if missing:
        raise ConfigError(f"{what}缺键 {missing}（{source}）：不许回落代码默认值")


def _is_num(v):
    return not isinstance(v, bool) and isinstance(v, (int, float))


def _num(v, key, source):
    if not _is_num(v):
        raise ConfigError(f"{key} 必须是数字，实际 {type(v).__name__}（{source}）")
    return float(v)


def _sig_string(d, source):
    """骨架指纹的规范写法：`armature|bones|SKIRT-列x层|sha1:骨名排序哈希`。

    三件信息缺一不可：骨数、裙链拓扑、排序骨名哈希。只写角色名的话，
    换一套骨名但骨数相同的资产会被误判成「同一体系」。
    """
    _need(d, ("armature", "bones", "skirt_chain", "sorted_bone_name_sha1_16"), "skeleton_signature", source)
    _need(d["skirt_chain"], ("cols", "layers"), "skeleton_signature.skirt_chain", source)
    return "%s|%s|SKIRT-%sx%s|sha1:%s" % (
        d["armature"], d["bones"], d["skirt_chain"]["cols"], d["skirt_chain"]["layers"],
        d["sorted_bone_name_sha1_16"])


@dataclass(frozen=True)
class AssetRecord:
    """单个资产的穿透标定记录 —— 数字全部读自 evidence 文件，配置文件只留引用。

    字段对齐 2026-12-14 定的记录表：asset_id / asset_fingerprint / skeleton_signature /
    rest_ref_mm / peak_mm / delta_mm / sample_frames / sample_points / evidence /
    calibrated_at / status。指纹的意义是防「同路径换件后还宣称已标定」——数字是从
    旧几何夹出来的，几何一换就必须重标，不能继续用。
    """

    asset_id: str
    asset_path: str
    evidence: str
    asset_sha256: str
    asset_size: int
    skeleton_signature: str
    rest_ref_mm: float
    rest_frame: int
    peak_mm: float
    peak_frame: int
    delta_mm: float
    sample_frames: int
    sample_points: int
    calibrated_at: str
    status: str
    reference: dict

    def meta(self):
        return {"asset_id": self.asset_id, "asset_path": self.asset_path,
                "asset_sha256": self.asset_sha256, "asset_size": self.asset_size,
                "skeleton_signature": self.skeleton_signature,
                "rest_ref_mm": self.rest_ref_mm, "rest_frame": self.rest_frame,
                "peak_mm": self.peak_mm, "peak_frame": self.peak_frame,
                "delta_mm": self.delta_mm, "sample_frames": self.sample_frames,
                "sample_points": self.sample_points, "evidence": self.evidence,
                "calibrated_at": self.calibrated_at, "status": self.status,
                "reference": self.reference}

    @staticmethod
    def check_reference(ref, rest, rest_mm, source):
        """rest 基准的出身校验（2026-12-14 裁决的机器化）。

        只允许取自声明过的未驱动帧；两帧互校不一致必须报错（禁止静默挑较小值）；
        全段最小值只能当诊断；读数必须能对上 rest_ref_mm 本身。
        """
        _need(ref, _REFERENCE_KEYS, "reference", source)
        if ref["source"] != "undriven_pose":
            raise ConfigError(f"reference.source 必须是 undriven_pose，实际 {ref['source']!r}（{source}）"
                              "：驱动帧算出来的最小值不是静止基准")
        if not ref["all_frames_min_is_diagnostic_only"]:
            raise ConfigError(f"reference 必须声明 all_frames_min_is_diagnostic_only=true（{source}）"
                              "：全段最小值是动画过程中的读数，不能进基准计算")
        if ref["consistent"] is not True:
            raise ConfigError(f"两帧未驱动读数不一致（{source}）：必须报告差异并重新确认基准，"
                              "禁止静默挑其中一个值；该资产暂不入标定域")
        frames = [int(f) for f in ref["frames"]]
        reads = {int(x["f"]): float(x["depth_mm"]) for x in ref["reads"]}
        if set(reads) != set(frames):
            raise ConfigError(f"reference.reads 的帧号必须与 frames 一致：{sorted(reads)} vs {frames}（{source}）")
        if int(rest["f"]) not in frames:
            raise ConfigError(f"rest_ref.f={rest['f']} 不在声明的未驱动帧 {frames} 里（{source}）")
        gap = abs(reads[int(rest["f"])] - rest_mm)
        if gap > float(ref["tolerance_mm"]):
            raise ConfigError(f"rest_ref_mm={rest_mm} 与 reference.reads 同帧读数差 {gap:.3f}mm 超容差（{source}）："
                              "基准值必须能从声明帧复算出来")
        return {"source": ref["source"], "frames": frames, "reads": reads,
                "spread_mm": float(ref.get("spread_mm", 0.0)),
                "consistent": True, "selection_rule": ref["selection_rule"],
                "all_frames_min_is_diagnostic_only": True}


    @classmethod
    def from_evidence(cls, path, declared_id, declared_sig, source="<evidence>"):
        p = Path(path)
        if not p.is_file():
            raise ConfigError(f"标定条目指向的证据文件不存在：{p}（{source}）"
                              "：引用不到证据的标定域等于空口宣称")
        ev = read_json(p)
        _need(ev, _EVIDENCE_KEYS, "证据文件", str(p))
        if ev["asset_id"] != declared_id:
            raise ConfigError(f"证据文件 asset_id 与配置条目不符：{ev['asset_id']!r} vs "
                              f"{declared_id!r}（{p}）")
        sig = _sig_string(ev["skeleton_signature"], str(p))
        if declared_sig and sig != declared_sig:
            raise ConfigError(f"骨架签名与配置条目不符：{sig} vs {declared_sig}（{p}）"
                              "：两个资产共用一条标定记录前，先确认它们真是同一套骨架")
        fg = ev["asset_fingerprint"]
        _need(fg, ("sha256", "size_bytes"), "asset_fingerprint", str(p))
        sha = fg["sha256"]
        if not (isinstance(sha, str) and len(sha) == 64 and all(c in "0123456789abcdef" for c in sha)):
            raise ConfigError(f"asset_fingerprint.sha256 必须是 64 位小写十六进制（{p}）")
        rest, peak = ev["rest_ref"], ev["peak"]
        _need(rest, ("f", "depth_mm"), "rest_ref", str(p))
        _need(peak, ("f", "depth_mm"), "peak", str(p))
        r_mm = _num(rest["depth_mm"], "rest_ref.depth_mm", str(p))
        p_mm = _num(peak["depth_mm"], "peak.depth_mm", str(p))
        delta = _num(ev["delta_mm"], "delta_mm", str(p))
        if abs(delta - (p_mm - r_mm)) > 0.05:
            raise ConfigError(f"delta_mm 与 rest/peak 对不上（{p}）：{delta} vs {p_mm}-{r_mm}"
                              "：Δ 是派生量，手改了它就必须同时改读数")
        _need(ev["measurement_params"], ("frames_sampled",), "measurement_params", str(p))
        frames = int(ev["measurement_params"]["frames_sampled"])
        _need(peak, ("over_thresh_points",), "peak", str(p))
        pts = int(peak["over_thresh_points"])
        try:
            import datetime as _dt
            _dt.date.fromisoformat(str(ev["calibrated_at"]))
        except Exception:
            raise ConfigError(f"calibrated_at 必须是 ISO 日期（YYYY-MM-DD）：{ev['calibrated_at']!r}（{p}）")
        if not isinstance(ev["status"], str) or not ev["status"].strip():
            raise ConfigError(f"证据文件 status 必须是非空说明（{p}）")
        ref = cls.check_reference(ev["reference"], rest, r_mm, str(p))
        proto = ev["protocol"]
        _need(proto, ("family_id", "protocol_id", "parts"), "protocol", str(p))
        for k in ("family_id", "protocol_id"):
            v = proto[k]
            if not (isinstance(v, str) and len(v) == 16 and all(c in "0123456789abcdef" for c in v)):
                raise ConfigError(f"protocol.{k} 必须是 16 位十六进制（{p}）：协议无法追溯的读数不许入标定域")
        _need(proto["parts"], ("skeleton_fingerprint", "angle_deg", "thresh_mm", "count_semantics"),
              "protocol.parts", str(p))
        if proto["parts"]["skeleton_fingerprint"] != sig:
            raise ConfigError(f"protocol.parts.skeleton_fingerprint 与证据骨架签名不符（{p}）："
                              "换骨架后必须换协议，不能沿用旧 protocol_id")
        diag = ev["diagnostic_all_frames_min"]
        _need(diag, ("f", "depth_mm", "note"), "diagnostic_all_frames_min", str(p))
        return cls(asset_id=declared_id, asset_path=str(ev["asset"]), evidence=str(p),
                   asset_sha256=sha, asset_size=int(fg["size_bytes"]),
                   skeleton_signature=sig, rest_ref_mm=r_mm, rest_frame=int(rest["f"]),
                   peak_mm=p_mm, peak_frame=int(peak["f"]), delta_mm=delta,
                   sample_frames=frames, sample_points=pts,
                   calibrated_at=str(ev["calibrated_at"]), status=ev["status"].strip(),
                   reference=dict(ref, diagnostic=diag))


@dataclass(frozen=True)
class PenGate:
    """裙穿透验收门（gate_rev 2）—— 只做类型契约与校验，数值一律来自外部配置。

    与上面 `Thresholds`（几何质量门，工程初始分档）分开：那边判「面塌/反目」，这边判
    「顶点陷进腿多深」。门槛**不写进 dataclass 默认参数**——单角色夹出来的经验值一旦
    变成代码默认值，换资产时会被静默继承成「全局真理」。

    两条判据（criteria_mode 决定主判据）：
      Δ = peak − rest_ref      动画新增穿透；阈值 max_delta_mm
      peak                     绝对峰值；阈值 max_absolute_mm（兜住静止态自带严重穿模）
      max_points               超阈顶点数上限（计数线随 absolute 阈值）

    `max_mm` 保留为 legacy 属性（= `legacy_single_point_mm`），只给 solver 的 THRESH 与
    `skirt_fix_verify` 的 frames_over 读：那是 miko 的历史读数口径，换 schema 不能让它漂。
    """

    gate_rev: int
    criteria_mode: str
    max_delta_mm: object          # float | None（None = 显式未标定）
    max_absolute_mm: object       # float | None
    max_points: int
    legacy_single_point_mm: float
    assets: tuple
    evidence_domain: str
    threshold_status: str

    @property
    def max_mm(self):
        """legacy 单点线（v1 语义）。新判据请用 `judge()` 或 `max_absolute_mm`。"""
        return self.legacy_single_point_mm

    @property
    def calibrated_for(self):
        """标定域（资产 id 元组）。跨资产前必须重夹的重灾区。"""
        return tuple(a.asset_id for a in self.assets)

    def asset(self, asset_id):
        for a in self.assets:
            if a.asset_id == asset_id:
                return a
        raise ConfigError(f"不在标定域内的资产：{asset_id!r}（已标定：{list(self.calibrated_for)}）")

    def calibrated_assets(self):
        """真正 status=calibrated 的条目（证据冻结但判据未定的不算）。"""
        return tuple(a.asset_id for a in self.assets if a.status == "calibrated")

    def coverage(self):
        """标定覆盖率：按「骨架体系 × 资产」两维记，不按角色数记。"""
        return {"assets": len(self.assets),
                "calibrated": len(self.calibrated_assets()),
                "skeletons": len({a.skeleton_signature for a in self.assets})}

    def judge(self, asset_id=None, rest_mm=None, peak_mm=None):
        """判一档读数。阈值未标定时返回 UNVERIFIED —— 不许用空结果冒充通过。"""
        if asset_id is not None:
            rec = self.asset(asset_id)
            rest, peak, delta = rec.rest_ref_mm, rec.peak_mm, rec.delta_mm
        else:
            if rest_mm is None or peak_mm is None:
                raise ConfigError("judge() 需要 asset_id，或同时给 rest_mm 与 peak_mm")
            rest, peak = float(rest_mm), float(peak_mm)
            delta = peak - rest

        def at(v, line):
            if line is None:
                return "UNVERIFIED"
            return "PASS" if v <= line else "FAIL"

        if self.criteria_mode == "delta_over_rest":
            dv = at(delta, self.max_delta_mm)
        else:
            dv = at(delta, self.max_absolute_mm)
        av = at(peak, self.max_absolute_mm)
        lv = at(peak, self.legacy_single_point_mm)
        if "FAIL" in (dv, av):
            overall = "FAIL"
        elif "UNVERIFIED" in (dv, av):
            overall = "UNVERIFIED"
        else:
            overall = "PASS"
        return {"asset_id": asset_id, "criteria_mode": self.criteria_mode,
                "rest_ref_mm": round(rest, 3), "peak_mm": round(peak, 3),
                "delta_mm": round(delta, 3),
                "delta_verdict": dv, "absolute_verdict": av,
                "legacy_single_point_verdict": lv, "overall": overall,
                "threshold_status": self.threshold_status,
                "thresholds": {"max_delta_mm": self.max_delta_mm,
                               "max_absolute_mm": self.max_absolute_mm,
                               "max_points": self.max_points,
                               "legacy_single_point_mm": self.legacy_single_point_mm}}

    def meta(self):
        return {"gate_rev": self.gate_rev, "criteria_mode": self.criteria_mode,
                "max_delta_mm": self.max_delta_mm, "max_absolute_mm": self.max_absolute_mm,
                "max_points": self.max_points,
                "legacy_single_point_mm": self.legacy_single_point_mm,
                "threshold_status": self.threshold_status,
                "calibrated_for": list(self.calibrated_for),
                "coverage": self.coverage(),
                "assets": [a.meta() for a in self.assets],
                "evidence_domain": self.evidence_domain}

    @classmethod
    def from_mapping(cls, cfg, source="<mapping>", evidence_root=None):
        _need(cfg, PEN_CONFIG_KEYS, "裙穿透门槛配置", source)
        if not isinstance(cfg["gate_rev"], int) or isinstance(cfg["gate_rev"], bool) or cfg["gate_rev"] < 2:
            raise ConfigError(f"gate_rev 必须是 >=2 的整数（{source}）")
        if cfg["criteria_mode"] not in PEN_MODES:
            raise ConfigError(f"criteria_mode 必须是 {PEN_MODES} 之一（{source}）")
        if cfg["threshold_status"] not in PEN_STATUS:
            raise ConfigError(f"threshold_status 必须是 {PEN_STATUS} 之一（{source}）")

        lines = {}
        for k in ("max_delta_mm", "max_absolute_mm"):
            v = cfg[k]
            if v is None:
                lines[k] = None
            elif _is_num(v):
                lines[k] = float(v)
            else:
                raise ConfigError(f"配置 {k} 必须是数字或显式 null，实际 {type(v).__name__}（{source}）")
        if cfg["threshold_status"] == "calibrated" and None in lines.values():
            raise ConfigError(f"threshold_status=calibrated 但阈值仍是 null（{source}）："
                              "两条阈值必须同时给出数字，缺一条就只能是 uncalibrated")
        if cfg["threshold_status"] == "uncalibrated" and None not in lines.values():
            raise ConfigError(f"threshold_status=uncalibrated 但两条阈值都已给数字（{source}）："
                              "标定状态与阈值不一致，改状态要显式改")

        if not isinstance(cfg["max_points"], int) or isinstance(cfg["max_points"], bool) or cfg["max_points"] <= 0:
            raise ConfigError(f"max_points 必须是正整数（{source}）")
        legacy = _num(cfg["legacy_single_point_mm"], "legacy_single_point_mm", source)
        if legacy <= 0:
            raise ConfigError(f"legacy_single_point_mm 必须 > 0（{source}）")

        cal = cfg["calibrated_for"]
        if not isinstance(cal, list) or not cal:
            raise ConfigError(f"配置 calibrated_for 必须是非空资产列表（{source}）："
                              "空标定域等于把门槛当全局真理，正是要防的事")
        root = Path(evidence_root) if evidence_root else PEN_ROOT
        recs, ids = [], []
        for item in cal:
            if not isinstance(item, dict):
                raise ConfigError(f"calibrated_for 的条目必须是结构体（{source}）："
                                  "字符串标定域分不清骨架体系、也没有证据指针")
            _need(item, ("asset_id", "evidence", "skeleton_signature"), "calibrated_for 条目", source)
            if item["asset_id"] in ids:
                raise ConfigError(f"标定域里 asset_id 重复：{item['asset_id']!r}（{source}）")
            ids.append(item["asset_id"])
            ev_path = root / item["evidence"] if not Path(item["evidence"]).is_absolute() else Path(item["evidence"])
            recs.append(AssetRecord.from_evidence(ev_path, item["asset_id"],
                                                  item["skeleton_signature"], source))

        if not isinstance(cfg["evidence_domain"], str) or not cfg["evidence_domain"].strip():
            raise ConfigError(f"配置 evidence_domain 必须是非空说明（{source}）")
        return cls(gate_rev=int(cfg["gate_rev"]), criteria_mode=cfg["criteria_mode"],
                   max_delta_mm=lines["max_delta_mm"], max_absolute_mm=lines["max_absolute_mm"],
                   max_points=int(cfg["max_points"]), legacy_single_point_mm=legacy,
                   assets=tuple(recs), evidence_domain=cfg["evidence_domain"].strip(),
                   threshold_status=cfg["threshold_status"])

    @classmethod
    def load(cls, path=None, evidence_root=None):
        p = Path(path) if path else PEN_CONFIG_PATH
        if not p.is_file():
            raise ConfigError(f"缺裙穿透门槛配置：{p}"
                              "（阈值与标定域必须外置，不许写死在代码里）")
        return cls.from_mapping(read_json(p), str(p),
                                evidence_root or p.parent.parent)


_CACHE = {}


def pen_gate(path=None) -> PenGate:
    """按路径缓存的门槛单源。求解器、验收件、测试都走这一个入口。"""
    key = str(Path(path) if path else PEN_CONFIG_PATH)
    if key not in _CACHE:
        _CACHE[key] = PenGate.load(path)
    return _CACHE[key]
