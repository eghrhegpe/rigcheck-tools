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


@dataclass(frozen=True)
class PenGate:
    """裙穿透验收门（mm）。

    与上面 `Thresholds`（几何质量门）分开：那边判「面塌/反目」，这边判「顶点陷进腿多深」。
    历史口径写在 `skirt_pen_fix_lib` 的注释里（≤10mm / ≤20 点），2026-12-14 收进这里，
    求解器与验收件不再各写一个默认值；环境变量 `PEN_THRESH_MM` 仍可覆盖。
    """

    max_mm: float = 10.0
    max_points: int = 20

    def meta(self):
        return asdict(self)


DEFAULT_PEN = PenGate()
