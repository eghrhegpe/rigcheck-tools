# -*- coding: utf-8 -*-
"""weight_joint_warp.py — 保权改骨位（ADR-009 §二十.63）：挪关节必须连权重过渡带一起挪，但不必重算权重。

§二十.62 已证：骨骼挪了、权重过渡带留在原处 = 白挪；清空重算（heat）会丢掉手工权重、
且过渡带更抖（台阶 0.083 vs 源 0.019）。这里的做法是**只重排权重归属、不改权重总量**：

1. 在肢体链坐标里定义「旧膝/新膝」两个比例位；
2. 按软链接把每个顶点从新坐标映到旧坐标（`remap_param`）；
3. 在旧坐标处取源件的「大腿↔小腿混合比 α」（`alpha_profile` / `alpha_at`）；
4. 顶点的大腿+小腿总权重 mass 保持不变，只把 mass 按 α 拆成两侧（`split`）。

于是过渡带的形状（平滑度）逐点继承源件，位置跟着关节走。
骨链本身必须是**重新生成**的（改 metarig → rigify generate），手工挪骨会留下约束
不一致：实测同一套权重，手挪骨后摆膝 60° 最坏边拉伸 11.5×，重生成后仅 3.17×（=源件水平）。
"""

import os as _os, sys as _sys  # noqa: E402
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))


def remap_param(z, old, new):
    """把新链坐标 z(mm) 映到旧链坐标。old/new = (hip_mm, ankle_mm, knee_mm)。

    两段各自按自身长度比例线性映射：膝以上用「大腿」比例，膝以下用「小腿」比例。
    """
    for t in (old, new):
        if t[0] == t[1]:
            raise ValueError("hip 与 ankle 不能重合")
    f_old = (old[0] - old[2]) / (old[0] - old[1])
    f_new = (new[0] - new[2]) / (new[0] - new[1])
    if f_old <= 0 or f_new <= 0:
        raise ValueError("膝必须严格落在髋与踝之间")
    t_new = (new[0] - z) / (new[0] - new[1])
    if t_new <= f_new:
        t_old = t_new * f_old / f_new
    else:
        t_old = f_old + (t_new - f_new) * (1 - f_old) / (1 - f_new)
    return old[0] - t_old * (old[0] - old[1])


def alpha_profile(rows, step=5):
    """rows: [(z_mm, alpha)] → 按 step 分箱的 [(z, alpha)]，α 截断到 [0,1]。

    源件的 α 沿腿向下应单调升（脚侧全是小腿）；分箱均值允许有毛刺，这里不做累积
    单调化——累积会把「起点 α 小」误扩成整条腿 α=1（踩过这个坑）。
    """
    bins = {}
    for z, a in rows:
        bins.setdefault(round(z / step) * step, []).append(a)
    prof = sorted((k, sum(v) / len(v)) for k, v in bins.items())
    return [(k, min(max(a, 0.0), 1.0)) for k, a in prof]


def alpha_at(prof, z):
    """在剖面里线性插值取 α；出界按端点值。"""
    if not prof:
        raise ValueError("空剖面")
    if z <= prof[0][0]:
        return prof[0][1]
    if z >= prof[-1][0]:
        return prof[-1][1]
    for i in range(1, len(prof)):
        k0, a0 = prof[i - 1]
        k1, a1 = prof[i]
        if z <= k1:
            return a0 + (a1 - a0) * ((z - k0) / (k1 - k0))
    return prof[-1][1]


def split(mass, alpha, shares):
    """把总权重 mass 按 α 拆给两组；shares 是组内原占比（同组内保持相对比例）。"""
    guard = sum(shares.values())
    out = {}
    for name, s in shares.items():
        out[name] = mass * (s / guard if guard > 1e-9 else 1.0 / len(shares))
    return out


def split_nonzero(mass, alpha, shares):
    """同 split，但只为原本有权重的组分配（避免凭空造出第 5、6 根影响骨）。

    实测踩过：把 mass 平摊给整条腿的所有组（左右+两段），单点影响数从 4 涨到 6，
    被 §二十.69 的「影响数 ≤4」检查抓出来。
    """
    keep = {k: v for k, v in shares.items() if v > 1e-6}
    return split(mass, alpha, keep) if keep else {}


def remap_alpha(alpha_new_z, src_alpha, old, new):
    """顶点在「新链」z 处的 α 目标值：映回旧链再查源件剖面。"""
    return alpha_at(src_alpha, remap_param(alpha_new_z, old, new))
