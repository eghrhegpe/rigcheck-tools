# AI生成
"""joint_loops.py — 关节带布线体检（把 `docs/002` §三「肩肘膝内侧 ≥3 圈循环边」变成能跑的数）

为什么存在（2026-12-01 缺口复核）：
  002 §三 写的是硬要求「肩膀、手肘、膝盖内侧至少 3 圈循环边，否则弯曲必塌」，
  但 `_rigcheck/*.py` 里**没有任何命令量它**——要到绑骨后的形变闸门（超线边）才暴露，
  而那时摆 metarig + 刷权重的成本已经花掉了。这是白模阶段唯一「可检却无命令」的项。

口径（先说清「量的是什么」，代理指标不许冒充原指标）：
  「循环边」是 **quad 流**上的概念。本命令量的是**关节带的 quad 流质量**，不是圈数：
    A. 带内 quad 占比 ≥50% → 判**环贯通率**（hy31 口径：带内四边面中「≥2 条边的邻面
       也是四边」的占比，`docs/180` 用它证明过拆件前提）≥0.6 为 OK，断裂为 WARN。
    B. 带内 quad 占比 <50%（纯三角件，混元 3.x 实测 0%）→ 明说「原口径不适用」，
       代之以**关节带顶点密度**（点/%H 带宽）；密度低 = 弯曲时没足够顶点可分配。
       **B 档的 OK 带星号，不等于「循环边够」**——星号就是为了防止被读成 A（AGENTS：指标必须带口径）。
  **圈数没量**：按肢体轴给顶点分层数不出环，两轮实测见 `band_metrics` 头注的死路留证；
  真要数得做边环游走，另开一轮（`docs/184` 余项）。
  实测轴向：Tripo p2 智能网格 OBJ 带内 quad 72–82%（走 A），混元 3.x = 0%（走 B）——
  同一条 002 §三 的要求在两条生成线上口径不同，这本身就是本命令要给出的数。

关节定位：白模没有骨，按**肢体截面半径剖面的内部极小值**找肘/膝；同时打印标准比例位
  （膝 0.28H / 肘 0.62·臂长）与「臂中心高度跌落」定位的肩位供对照，
  `--assume-apose` 可强制走比例位。带内再切一层**管壁**（离截面中心 ≤1.3×半径），
  否则长发/裙摆混进腿柱，读数不是这条肢体的。

用法：
  python _rigcheck/joint_loops.py x.obj                 # 人读（逐关节一行）
  python _rigcheck/joint_loops.py x.obj --json out.json # 读数落 reports/
  python _rigcheck/joint_loops.py x.obj --assume-apose
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引

from riglib import in_blender  # noqa: E402
import argparse
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
from proc_io import write_json  # noqa: E402

from tools.geometry import obj_facing as OF  # noqa: E402  取点/轴向口径与朝向判据同源，别各量一遍
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

QUAD_MIN = 0.50       # 带内 quad 占比低于此 → 判「无 quad 流」，走判据 B
THRU_MIN = 0.60       # 判据 A：环贯通率下限（docs/180 实测 100% 为可拆上限）
DENSITY_WARN = 40.0   # 判据 B：点/%H 带宽下限（阈值来自 docs/184 六件实测表）
EDGE_COARSE_MM = 15.0  # 判据 A 的配对读数：带内边长中位数超此 = 连通但太稀（docs/184：
                       # quadriflow 20k 件膝带 22.4mm / 密度 7.5，Tripo 件 2~10mm / 22~113）
BAND_HALF = 0.06      # 关节带半宽（腿占身高 6%，手臂占臂长 6%）


def face_index(faces):
    """面-顶点表 + 边表 + 每个 quad 的「≥2 条边有邻接 quad」标记。

    2026-12-06：边表从逐面双重循环改成 numpy 的 repeat/roll。输出顺序与旧实现逐位一致：
    fo 仍是「每面每条边连续两个相同面号」，vo 仍是 [v_j, v_{j+1}] 交错，e0/e1 由它切出。

    `quad_ok[fi]` 预计算旧 `e2q` 的贯通判据：该 quad 至少有 2 条边被 >1 个 quad 共用。
    之前 `band_metrics` 每个关节带都重新建/查 `e2q` 的 set 并 `tuple(sorted(...))`；
    现在 edge→quad 数只扫一遍，六个关节带直接按布尔数组求和，判据不变。
    """
    nf = len(faces)
    flens = np.fromiter((len(x) for x in faces), dtype=np.int64, count=nf)
    flat = np.fromiter((v for idx in faces for v in idx), dtype=np.int64)
    total = len(flat)
    starts = np.concatenate(([0], np.cumsum(flens)[:-1])) if nf else np.empty(0, dtype=np.int64)
    ends = starts + flens - 1
    nxt = np.arange(total, dtype=np.int64) + 1
    nxt[ends] = starts
    e0, e1 = flat, flat[nxt]
    vo = np.empty(total * 2, dtype=np.int64)
    vo[0::2], vo[1::2] = e0, e1
    fo = np.repeat(np.arange(nf, dtype=np.int64), flens * 2)
    quads = np.nonzero(flens == 4)[0]
    qedge: dict[tuple[int, int], int] = {}
    for fi in quads:
        idx = faces[int(fi)]
        for j in range(4):
            a, b = idx[j], idx[(j + 1) % 4]
            ek = (a, b) if a < b else (b, a)
            qedge[ek] = qedge.get(ek, 0) + 1
    quad_ok = np.zeros(nf, dtype=bool)
    for fi in quads:
        idx = faces[int(fi)]
        shared = 0
        for j in range(4):
            a, b = idx[j], idx[(j + 1) % 4]
            if qedge.get((a, b) if a < b else (b, a), 0) > 1:
                shared += 1
        quad_ok[fi] = shared >= 2
    return {"fo": fo, "vo": vo, "flens": flens, "e0": e0, "e1": e1, "quad_ok": quad_ok}


def radius_profile(t, a, b, lo, hi, nbins=36, ref=None):
    """沿肢体轴 t 分箱：每箱 (箱心, 截面半径 p90, 点数, 基准中位数, 截面中心 a, 截面中心 b)。"""
    m = (t >= lo) & (t <= hi)
    if int(m.sum()) < 120:
        return None
    edges = np.linspace(lo, hi, nbins + 1)
    k = np.clip(np.searchsorted(edges, t[m], side="right") - 1, 0, nbins - 1)
    aa, bb = a[m], b[m]
    rr = ref[m] if ref is not None else None
    out = []
    for i in range(nbins):
        sel = k == i
        if int(sel.sum()) < 12:
            continue
        ca, cb = float(np.median(aa[sel])), float(np.median(bb[sel]))
        r = float(np.percentile(np.hypot(aa[sel] - ca, bb[sel] - cb), 90))
        out.append((float(0.5 * (edges[i] + edges[i + 1])), r, int(sel.sum()),
                    float(np.median(rr[sel])) if rr is not None else None, ca, cb))
    return out if len(out) >= 6 else None


def tube_only(prof, tn, a, b, factor=1.3):
    """关节带内再切一层：只留**肢体管壁**（离该高度截面中心 ≤ factor×半径）。

    为什么必须切（2026-12-01 实测）：腿柱 ±6%H 的带里同时住着长发、裙摆和另一条腿的
    边缘，t 值被铺成连续分布 → 「环距」量出 0.98mm、带内 123 圈的假数。
    切到管壁后才是在量这条肢体自己的布线。`tn` 与 prof 同单位（归一化肢体轴坐标）。
    """
    bc = np.array([p[0] for p in prof])
    mids = (bc[:-1] + bc[1:]) / 2.0
    idx = np.searchsorted(mids, tn)
    keep = np.zeros(len(tn), dtype=bool)
    pos = np.arange(len(tn))
    for i, p in enumerate(prof):
        sel = pos[idx == i]
        if sel.size == 0:
            continue
        d = np.hypot(a[sel] - p[4], b[sel] - p[5])
        keep[sel[d <= factor * p[1]]] = True
    return keep


def joint_from_profile(prof, lo, hi):
    """截面半径剖面的内部极小值 = 关节（膝/肘）。返回 ((t, 半径, 点数), 是否找到)。"""
    best = None
    for i in range(1, len(prof) - 1):
        p = prof[i]
        if not (lo <= p[0] <= hi):
            continue
        if p[1] <= prof[i - 1][1] and p[1] <= prof[i + 1][1]:
            if best is None or p[1] < best[1]:
                best = p
    return (best or (None, None, 0)), bool(best)


def band_metrics(inside, P, half, H, faces, fx):
    """关节带读数：顶点密度、边长中位数、quad 占比、环贯通率。

    死路留证（2026-12-01，两轮都栽）：**按肢体轴给顶点分层来数「环」是量不出环的**。
    第一版用固定 mm 步长 → 数出来的圈数只跟窗口高度成正比，与网格好坏无关；
    第二版改成「相邻间隙上四分位」自适应 → 丛雨膝带仍量出环距 0.98mm / 123 圈，
    因为 Tripo 的 quad 流根本不对齐身高轴（顶点高度近连续分布），切到管壁内也一样。
    真要数循环边得做**沿肢体的边环游走**（从一根跨界边出发绕一圈再前进一环），
    那是另一个算法，不在本命令里糊一个代理数冒充。
    """
    n = int(inside.sum())
    if n < 20:
        return {"pts": n, "note": "带内点太少"}
    sel = inside[fx["e0"]] & inside[fx["e1"]]
    edge_mm = None
    if int(sel.sum()):
        d = P[fx["e0"][sel]] - P[fx["e1"][sel]]
        edge_mm = round(float(np.median(np.linalg.norm(d, axis=1))) * 1000, 2)
    hit = np.bincount(fx["fo"][inside[fx["vo"]]], minlength=len(faces)) > 0
    quad_hit = hit & (fx["flens"] == 4)
    quad_ratio = float(quad_hit.sum()) / max(1, int(hit.sum()))
    thru = None
    if quad_hit.any():
        thru = round(int(fx["quad_ok"][quad_hit].sum()) / int(quad_hit.sum()), 3)
    span_pctH = (2 * half / H) * 100.0
    return {"pts": n, "faces": int(hit.sum()),
            "density_pts_per_pctH": round(n / max(span_pctH, 1e-6), 1),
            "edge_len_mm": edge_mm,
            "quad_ratio": round(quad_ratio, 3), "ring_throughput": thru}


def verdict(m):
    if "note" in m:
        return "SKIP", m["note"]
    if m["quad_ratio"] >= QUAD_MIN:
        if (m["ring_throughput"] or 0) < THRU_MIN:
            return "WARN", (f"quad 流在（带内 {m['quad_ratio']:.0%}）但贯通仅 {m['ring_throughput']} "
                            f"<{THRU_MIN} → 关节带 quad 流断裂，弯曲易塌")
        if (m["edge_len_mm"] or 0) > EDGE_COARSE_MM:
            return "WARN", (f"quad 流连通（{m['ring_throughput']}）但带内边长 {m['edge_len_mm']}mm "
                            f">= {EDGE_COARSE_MM}mm、密度仅 {m['density_pts_per_pctH']} 点/%H "
                            "→ 布线连通不等于够密，弯曲仍靠少量顶点撑")
        return "OK", (f"quad 流在（带内 {m['quad_ratio']:.0%}）且贯通 {m['ring_throughput']} ≥{THRU_MIN}")
    if m["density_pts_per_pctH"] >= DENSITY_WARN:
        return "OK*", (f"无 quad 流（带内 {m['quad_ratio']:.0%}），『3 圈循环边』口径不适用；"
                       f"代理判据密度 {m['density_pts_per_pctH']} 点/%H ≥{DENSITY_WARN}"
                       f"（星号=不是 A 判据的 PASS）")
    return "WARN", (f"无 quad 流（带内 {m['quad_ratio']:.0%}）且代理密度仅 "
                    f"{m['density_pts_per_pctH']} 点/%H <{DENSITY_WARN} → 先 remesh/补二级骨链")


def analyze(path, assume_apose=False, cloud=None, geom=None):
    if geom is not None:
        P_all, faces, weld = geom["P_all"], geom["faces"], geom["weld"]
        keep, shells, Pk = geom["keep"], geom["shells"], geom["P"]
        up, hor, H, fit = geom["up"], geom["hor"], geom["H"], geom["fit"]
        u = (P_all - fit["center"]) @ fit["lr_axis"]
        v = (P_all - fit["center"]) @ fit["fb_axis"]
        w = P_all[:, up] - P_all[:, up].min()
        au = np.abs(u)
        max_u = float(np.percentile(au[keep], 99.5)) or 1.0
    else:
        P_all, faces, weld = cloud if cloud is not None else OF.load_cloud(path)
        keep, shells = OF._body_mask(P_all, faces, "strays")
        Pk = P_all[keep]
        if len(Pk) < 500:
            return {"ok": False, "reason": f"剔屑后点太少（{len(Pk)}）"}
        up, hor, H, _ext = OF.up_frame(Pk)
        fit = OF.mirror_fit(Pk, up, hor, H)
        u = (P_all - fit["center"]) @ fit["lr_axis"]
        v = (P_all - fit["center"]) @ fit["fb_axis"]
        w = P_all[:, up] - P_all[:, up].min()
        au = np.abs(u)
        max_u = float(np.percentile(au[keep], 99.5)) or 1.0
    if len(Pk) < 500:
        return {"ok": False, "reason": f"剔屑后点太少（{len(Pk)}）"}
    fx = face_index(faces)

    limbs = []
    for name, side in (("L", 1), ("R", -1)):
        # 腿：肢体轴 = 身高 w，横向限制在髋宽内（长发/裙摆同域，靠半径剖面挑带）
        leg = keep & (np.sign(u) == side) & (au <= 0.40 * max_u) & (w >= 0.02 * H) & (w <= 0.52 * H)
        prof = radius_profile(w[leg] / H, u[leg], v[leg], 0.02, 0.52)
        if prof:
            j, found = joint_from_profile(prof, 0.18, 0.45)
            kw = j[0] if (found and not assume_apose) else 0.28
            limbs.append({"joint": "膝 " + name, "mask": leg, "t": w, "tn": w / H,
                          "ca": u, "cb": v, "prof": prof, "tc": kw * H, "half": BAND_HALF * H,
                          "how": "截面极小值" if (found and not assume_apose) else "标准比例 0.28H",
                          "radius_mm": round(j[1] * 1000, 1) if found else None})
        # 手臂：肢体轴 = 离体中心的水平距离 |u|，截面用 (前后, 高度)。
        # au 下限 0.10·臂长：再往里就是躯干自己（首测肩带吞进 2,878 个躯干点，环数假 1）。
        arm = keep & (np.sign(u) == side) & (au >= 0.10 * max_u) & (w >= 0.50 * H) & (w <= 0.92 * H)
        prof_a = radius_profile(au[arm] / max_u, v[arm], w[arm], 0.10, 1.0, ref=w[arm] / H)
        if prof_a:
            j, found = joint_from_profile(prof_a, 0.30, 0.85)
            el = j[0] if (found and not assume_apose) else 0.62
            limbs.append({"joint": "肘 " + name, "mask": arm, "t": au, "tn": au / max_u,
                          "ca": v, "cb": w, "prof": prof_a, "tc": el * max_u,
                          "half": BAND_HALF * max_u,
                          "how": "截面极小值" if (found and not assume_apose) else "标准比例 0.62·臂长",
                          "radius_mm": round(j[1] * 1000, 1) if found else None})
            # 肩 = 臂中心高度第一次跌到 0.82H 之下的位置（A/T-pose 通用）
            sh = next((p[0] for p in prof_a if 0.10 <= p[0] <= 0.45 and p[3] is not None
                       and p[3] < 0.82), None)
            limbs.append({"joint": "肩 " + name, "mask": arm, "t": au, "tn": au / max_u,
                          "ca": v, "cb": w, "prof": prof_a,
                          "tc": (sh if sh else 0.14) * max_u, "half": BAND_HALF * max_u,
                          "how": f"臂中心高度跌落 @{'%.2f·臂长' % sh if sh else '未找到，取 0.14'}",
                          "radius_mm": None})

    out = {"ok": True, "file": os.path.basename(path), "height_m": round(H, 3),
           "arm_reach_m": round(max_u, 3), "up_axis": OF.AXIS_NAME[up],
           "quad_global_pct": round(100.0 * int((fx["flens"] == 4).sum()) / max(1, len(faces)), 1),
           "cloud": {"raw_nv": weld.get("raw_nv"), "weld_nv": weld.get("weld_nv"), **shells},
           "joints": []}
    for lm in limbs:
        band = lm["mask"] & (np.abs(lm["t"] - lm["tc"]) <= lm["half"])
        inside = band & tube_only(lm["prof"], lm["tn"], lm["ca"], lm["cb"])
        m = band_metrics(inside, P_all, lm["half"], H, faces, fx)
        m["band_pts"] = int(band.sum())
        m["joint"] = lm["joint"]
        m["center_mm"] = round(lm["tc"] * 1000, 1)
        m["located_by"] = lm["how"]
        m["limb_radius_mm"] = lm["radius_mm"]
        m["verdict"], m["why"] = verdict(m)
        out["joints"].append(m)
    order = {"OK": 0, "OK*": 1, "WARN": 2, "SKIP": 3}
    out["worst"] = min((j["verdict"] for j in out["joints"]), key=lambda s: order.get(s, 9)) \
        if out["joints"] else "SKIP"
    return out


def render(r):
    if not r.get("ok"):
        return f"判不出: {r.get('reason')}"
    c = r["cloud"]
    ln = [f"文件      : {r['file']}（身高 {r['height_m']}m up={r['up_axis']}，臂展半宽 {r['arm_reach_m']}m）",
          f"取点      : 焊 {c.get('raw_nv', 0):,}→{c.get('weld_nv', 0):,} 点｜连通块 {c.get('comps')}"
          f"（剔离群 {c.get('stray_comps', 0)} 块 {c.get('stray_pts', 0):,} 点）→ 用 {c.get('pts_kept_pct')}%",
          f"全局四边面: {r['quad_global_pct']}%",
          f"{'关节':<6}{'带心mm':>9}{'带内点':>8}{'管壁点':>8}{'密度点/%H':>11}{'边长mm':>8}"
          f"{'quad%':>8}{'贯通':>8}  判定"]
    for j in r["joints"]:
        ln.append(f"{j['joint']:<6}{j['center_mm']:>9.1f}{j.get('band_pts', 0):>8}{j.get('pts', 0):>8}"
                  f"{j.get('density_pts_per_pctH', '—'):>11}{str(j.get('edge_len_mm')):>8}"
                  f"{100 * j.get('quad_ratio', 0):>7.1f}%"
                  f"{str(j.get('ring_throughput')):>8}  {j['verdict']}｜{j['why']}"
                  + f"｜定位 {j['located_by']}")
    ln.append("注：圈数未量（『≥3 圈循环边』需边环游走，见头注死路留证）；"
              "本表判的是 quad 流连通性 / 三角件的关节带密度。")
    return "\n".join(ln)


def main(argv=None):
    argv = sys.argv[sys.argv.index("--") + 1:] if ("--" in sys.argv and in_blender()) else \
        (argv if argv is not None else sys.argv[1:])
    ap = argparse.ArgumentParser(prog="joint_loops.py", add_help=True,
                                 description="白模关节带布线体检（002 §三 的可测化）")
    ap.add_argument("path")
    ap.add_argument("--json", dest="json_out", default=None, help="读数落盘路径")
    ap.add_argument("--assume-apose", action="store_true", help="按标准比例取带，不搜截面极小值")
    a = ap.parse_args(argv)
    src = os.path.abspath(a.path)
    if not os.path.isfile(src):
        print(f"文件不存在: {src}")
        return 2
    r = analyze(src, assume_apose=a.assume_apose)
    if a.json_out:
        os.makedirs(os.path.dirname(os.path.abspath(a.json_out)), exist_ok=True)
        write_json(a.json_out, r, indent=1)
        print(f"JSON      : {a.json_out}")
    print(render(r))
    return 0 if r.get("ok") else 1


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(main())
