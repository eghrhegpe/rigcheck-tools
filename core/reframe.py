"""资产无关的参考系（L0；旧 parts/reframe.py 仅转发）：不假设身高=1、不假设裙是独立岛，全部landmark从网格自测。

给出：
  z0/z1/H            包围盒
  yL/yR/r_shin       小腿切片（12% H）分左右簇得到的腿轴与半径
  z_hip              腿管追踪：腿簇半径超过 1.8×r_shin 前最后一个高度 = 髋
  z_hem              裙壳起点：腿簇之外出现 >2.5×r_shin 的外壳的最低高度
  z_waist/z_chest/z_neck  由 z_hip 推的比例位（0.10/0.22/0.30 H）
  y_arm_max          横向臂展半宽
并提供 r_leg(z) / dleg(i) 两个场函数。
"""
import math


class Ref:
    __slots__ = ("z0", "z1", "H", "cx", "cy", "yL", "yR", "r_shin", "z_shin",
                 "z_hip", "z_hem", "y_arm_max", "waist_r", "notes")

    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, v)
        self.notes = kw.get("notes", {})

    # ---- 归一化坐标 ----
    @property
    def z_waist(self): return self.z_hip + 0.10 * self.H

    @property
    def z_chest(self): return self.z_hip + 0.22 * self.H

    @property
    def z_neck(self): return self.z_hip + 0.30 * self.H

    @property
    def z_shoulder(self): return self.z_hip + 0.27 * self.H

    def dleg(self, p):
        """到最近腿轴的横向距离（只算 x/y）。"""
        dl = math.hypot(p.x - self.cx, p.y - self.yL)
        dr = math.hypot(p.x - self.cx, p.y - self.yR)
        return (dl, dr)

    def r_leg(self, z):
        """腿管半径随高度增长：小腿 1.0 → 髋 1.45（大腿更粗）。"""
        t = (z - self.z_shin) / max(1e-6, (self.z_hip - self.z_shin))
        t = max(0.0, min(1.0, t))
        return self.r_shin * (1.0 + 0.45 * t)


def fit(co, n, hip_prior=0.47):
    """landmark：只信三样能从网格稳定量出来的东西 —— 小腿半径、左右腿轴、最大径剖面。
    髋高用品类先验 hip_prior（人形 0.47H）；裙摆由 r_max(z) 剖面突变点定，
    这样和服（长裙到 0.31H）与短裙（0.46H）都能自己找到。"""
    zs = [c.z for c in co]
    z0, z1 = min(zs), max(zs)
    H = z1 - z0
    cx = sum(c.x for c in co) / n
    cy = sum(c.y for c in co) / n
    y_arm_max = max(abs(c.y) for c in co)

    z_shin = z0 + 0.12 * H
    sl = [i for i in range(n) if abs(co[i].z - z_shin) < 0.015 * H]
    Lc = [i for i in sl if co[i].y > cy]
    Rc = [i for i in sl if co[i].y <= cy]

    def _axis(idxs):
        if not idxs:
            return 0.0, 0.0
        y = sum(co[i].y for i in idxs) / len(idxs)
        ds = sorted(math.hypot(co[i].x - cx, co[i].y - y) for i in idxs)
        return y, ds[int(0.9 * len(ds))]

    yL, rL = _axis(Lc)
    yR, rR = _axis(Rc)
    r_shin = max(1e-4, 0.5 * (rL + rR))

    # 腰部中位外径：取髋上 0.20H 的一层（此高度在裙摆之上、肩之下，只剩躯干）
    zw = z_hip_prior = z0 + (hip_prior + 0.20) * H
    wr = sorted(math.hypot(c.x - cx, c.y - cy) for c in co if abs(c.z - zw) < 0.012 * H)
    waist_r = wr[int(0.6 * len(wr))] if wr else 3.0 * r_shin

    # r_max(z) 剖面 → 裙摆（外壳半径首次持续 3 层超过 2.2×r_shin）
    step = 0.01 * H
    prof = []
    zz = z0
    while zz <= z1:
        rs = [math.hypot(c.x - cx, c.y - cy) for c in co if abs(c.z - zz) < 0.5 * step]
        prof.append((zz, max(rs) if rs else 0.0))
        zz += step
    z_hip = z0 + hip_prior * H
    z_hem = z_hip
    thr = 2.2 * r_shin
    for k in range(11, len(prof) - 9):
        z, rmax = prof[k]
        if z < z0 + 0.20 * H or z > z_hip:
            continue
        base = sorted(rv for _, rv in prof[k - 10:k])
        med = base[len(base) // 2]
        if rmax > thr and med > 1e-6 and rmax > 1.30 * med:
            z_hem = z
            break

    return Ref(z0=z0, z1=z1, H=H, cx=cx, cy=cy, yL=yL, yR=yR, r_shin=r_shin,
               z_shin=z_shin, z_hip=z_hip, z_hem=z_hem, y_arm_max=y_arm_max, waist_r=waist_r,
               notes=dict(rL=round(rL, 4), rR=round(rR, 4), waist_r=round(waist_r, 4),
                          hem_ratio=round((z_hem - z0) / H, 3)))
