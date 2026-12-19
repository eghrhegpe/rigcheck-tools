# -*- coding: utf-8 -*-
"""关节落点（ADR-009 §二十.61）：按「肢体内部的比例」定，不按 z 高度定。

为什么不能按高度：A/T-pose 下上臂可能是横的。实测 25 件拿「肩 z − 0.186H」当肘位，
肘误差中位 12.8%H——那是姿态造成的假误差，不是摆位误差。换成与姿态无关的比例后，
同一批数据里「真错」只剩两族。

人体节段（Drillis & Contini，按身高归一）：
  上臂 0.186  前臂 0.146  手 0.108   大腿 0.245  小腿 0.246
由此得到两个落点比例：
  肘 = 上臂 / (上臂+前臂) = 0.186/0.332 = 0.560
  膝 = 大腿 / (大腿+小腿) = 0.245/0.491 = 0.499

判据：比例落在 0.56±0.10 / 0.50±0.10 内算「分配合理」；出带先怀疑摆位，不怀疑角色。
渲染/剪影只用来找肢体轴（轮廓给方向），关节在轮廓内部，剪影宽度极小值给不出关节——
实测同一件 4 个极小值里只有 1 个贴近真值，其余是裙摆、靴口、大腿根（`landmark.json`）。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
HUMAN = {"up": 0.186, "fore": 0.146, "hand": 0.108, "thigh": 0.245, "shin": 0.246}
ELBOW_FRAC = HUMAN["up"] / (HUMAN["up"] + HUMAN["fore"])   # 0.560
KNEE_FRAC = HUMAN["thigh"] / (HUMAN["thigh"] + HUMAN["shin"])  # 0.499
TOL = 0.10      # 与人体比例差 10 个点内算合理（风格容差）
BROKEN = 0.20   # 差 20 个点以上不算风格，是摆位错了


def frac(a, b):
    """a 在 a+b 上的占比；全零返回 None。"""
    if a <= 0 or b <= 0:
        return None
    return a / (a + b)


def _verdict(v, ref, name, tol, broken):
    if v is None:
        return [f"{name}缺段"], 2
    d = v - ref
    if abs(d) <= tol:
        return [], 0
    return [f"{name}偏{'上' if d < 0 else '下'} {abs(d) * 100:.0f} 点"], (2 if abs(d) > broken else 1)


def audit(up_mm, fore_mm, thigh_mm, shin_mm, tol=TOL, broken=BROKEN):
    """按人体比例判肘/膝落点。只判「分得对不对」，不判总长。
    level: 0=合理 1=偏离（可能风格）2=错位（摆位错）"""
    e = frac(up_mm, fore_mm)
    k = frac(thigh_mm, shin_mm)
    f1, l1 = _verdict(e, ELBOW_FRAC, "肘", tol, broken)
    f2, l2 = _verdict(k, KNEE_FRAC, "膝", tol, broken)
    return {"elbow_frac": None if e is None else round(e, 3),
            "knee_frac": None if k is None else round(k, 3),
            "elbow_ref": round(ELBOW_FRAC, 3), "knee_ref": round(KNEE_FRAC, 3),
            "level": max(l1, l2), "flags": f1 + f2, "ok": not (f1 + f2)}


def place(anchor_mm, total_mm, seg_fracs=(HUMAN["up"], HUMAN["fore"])):
    """给定锚点（肩/髋）与该段总长，返回各关节的里程位置（mm，从锚点起算）。
    例：肩 0、上臂+前臂 332mm → 肘 186mm、腕 332mm（按人体比例切分总长）。
    """
    s = sum(seg_fracs)
    out = 0.0
    pos = []
    for f in seg_fracs:
        out += total_mm * f / s
        pos.append(round(out, 1))
    return {"anchor_mm": anchor_mm, "joints_mm": pos}


if __name__ == "__main__":
    import sys

    print("joint_prior 是库：import audit / place；用法见 test_joint_prior.py", file=sys.stderr)
    raise SystemExit(2)
