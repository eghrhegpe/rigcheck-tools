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


# 外置配置必须给的键：数值、标定域、证据域，一个都不能省。
PEN_CONFIG_KEYS = ("max_mm", "max_points", "evidence_domain", "calibrated_for")
PEN_CONFIG_PATH = Path(__file__).resolve().parent.parent / "configs" / "skirt_pen_gate.json"


@dataclass(frozen=True)
class PenGate:
    """裙穿透验收门（mm / 点数）—— 只做类型契约与校验，数值一律来自外部配置。

    与上面 `Thresholds`（几何质量门，工程初始分档）分开：那边判「面塌/反目」，这边判
    「顶点陷进腿多深」。门槛（10mm / 20 点）**不写进 dataclass 默认参数**——单角色
    夹出来的经验值一旦变成代码默认值，换资产时会被静默继承成「全局真理」。
    数值、证据域、标定域统一读 `configs/skirt_pen_gate.json`，缺文件或缺键直接抛错。

    字段：
      max_mm / max_points   门槛数值（校验类型，不做 smart default）
      calibrated_for        这套门槛证明过哪些资产（tuple）；跨资产前必须重夹的重灾区
      evidence_domain       数值由哪一档数据夹出来（人读的来源说明）
    """

    max_mm: float
    max_points: int
    calibrated_for: tuple
    evidence_domain: str

    def meta(self):
        return {"max_mm": self.max_mm, "max_points": self.max_points,
                "calibrated_for": list(self.calibrated_for),
                "evidence_domain": self.evidence_domain}

    @classmethod
    def from_mapping(cls, cfg, source="<mapping>"):
        missing = [k for k in PEN_CONFIG_KEYS if k not in cfg]
        if missing:
            raise ConfigError(f"裙穿透门槛配置缺键 {missing}（{source}）"
                              "：数值、标定域、证据域都必须显式给出，不许回落代码默认值")
        for k in ("max_mm", "max_points"):
            v = cfg[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                raise ConfigError(f"配置 {k} 必须是数字，实际 {type(v).__name__}（{source}）")
        cal = cfg["calibrated_for"]
        if not isinstance(cal, list) or not cal:
            raise ConfigError(f"配置 calibrated_for 必须是非空资产列表（{source}）："
                              "空标定域等于把门槛当全局真理，正是要防的事")
        if not isinstance(cfg["evidence_domain"], str) or not cfg["evidence_domain"].strip():
            raise ConfigError(f"配置 evidence_domain 必须是非空说明（{source}）")
        return cls(max_mm=float(cfg["max_mm"]), max_points=int(cfg["max_points"]),
                   calibrated_for=tuple(cal), evidence_domain=cfg["evidence_domain"].strip())

    @classmethod
    def load(cls, path=None):
        p = Path(path) if path else PEN_CONFIG_PATH
        if not p.is_file():
            raise ConfigError(f"缺裙穿透门槛配置：{p}"
                              "（max_mm / max_points 必须外置，不许写死在代码里）")
        return cls.from_mapping(json.loads(p.read_text(encoding="utf-8")), str(p))


_CACHE = {}


def pen_gate(path=None) -> PenGate:
    """按路径缓存的门槛单源。求解器、验收件、测试都走这一个入口。"""
    key = str(Path(path) if path else PEN_CONFIG_PATH)
    if key not in _CACHE:
        _CACHE[key] = PenGate.load(path)
    return _CACHE[key]
