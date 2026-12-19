# -*- coding: utf-8 -*-
"""chain_gap.py — 骨链覆盖闸：网格件在空间上跨了几段骨，就必须有对应顶点组。

    blender -b -P chain_gap.py -- --blend x.blend [--json out.json] [--rigid 名单]

为什么：按 zone/近邻自动赋权时，若件名被误判（如腿被命名 skirt_*），整段骨链会静默丢失，
静息看不出来，摆到极限姿态才撕裂（2026-12-09 制服 v2 事故）。

锐评整改（2026-12-19）——旧版的事故驱动硬编码条件换成分空间归一化判据：
  - `--blend` 只要给了就显式打开（旧版仅在当前无文件时加载，传入另一个路径会被静默忽略）；
  - 骨链用 chain_common.discover_seg_names（根骨 + 任意 .NNN，与 resolve/cov 同一条链）；
  - 网格与骨骼统一到**骨架局部空间**（各自 matrix_world 显式转换），对象旋转/位移不再失真；
  - 尺度用资产自身高度 H 归一（默认阈值按 H=1.9m 标定的比例：span≥0.158H、lat≤0.084H），
    可用 --min-span-frac / --max-lat-frac 覆盖；横向判据另有细长度通道 lat≤0.45×span（真实
    lenag6t3 的宽腿件 lat/span≈0.31 不再被绝对横宽误排成 NO_EVIDENCE），跨身高 >0.70H 的整身
    单件单独排除（不被细长度通道误当腿件）；
  - 左右侧由「顶点到左/右腿骨链的平均最近距离」决定，不再假设左右沿 Y 轴；
  - 骨是否属于该件：z 区间相交且骨段到件顶点的最近距离 ≤ max(0.035·S, 1.5·件半径)，
    粗壮肢体（半径>35mm）不再把正确的骨排除；
  - 零覆盖不再是 OK：一个肢体长件都没筛出来 → VERDICT NO_EVIDENCE + 退出码 2，
    并逐个件打印排除原因（Scope Contract）；只有一侧有腿链骨时 missing_sides 记入结果并判 FAIL
    （另一侧零证据不能因「没查到缺链」而 OK）；形态像长件但 z/距离都够不到同侧腿骨的件
    （手臂/裙片等）记 SKIP 而不是「want 为空 → 0 缺失 → OK」的假绿。
退出码：0 VERDICT OK；2 FAIL / NO_EVIDENCE。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json  # noqa: E402
import bpy, sys  # noqa: E402
import numpy as np  # noqa: E402
from chain import chain_common as CC  # noqa: E402

REF_H = 1.9              # 默认阈值标定时的参照身高（m）
MIN_SPAN_FRAC = 0.30 / REF_H
MAX_LAT_FRAC = 0.16 / REF_H
# 横向绝对阈值只适配「细长独立肢体件」；真实资产里的腿件常是宽裙摆/粗腿（如 lenag6t3 的
# leg_L_material：span=0.386H、lat=0.121H，lat/span=0.31），会被 0.084H 误排除成 NO_EVIDENCE。
# 横向阈值再加一条「相对自身长度的细长度」通道：lat <= 0.45×span 也算长件候选（躯干/裙片/手臂
# 的 lat/span 约 0.6~1.2，仍被排除；是否算腿件还由后面的同侧腿骨近邻判定把关）。
SLENDER_RATIO = 0.45
# 全身单件（如 Matsuri_Tripo_Body 高 0.95H、首尾窄）不是「单肢长件」：不设上限会被细长度通道放进来，
# 再用整件均值权重判缺链（实测把有 shin 权重的全身件误判 FAIL）。单肢（腿/手臂）实际都 <0.6H。
MAX_SPAN_FRAC = 0.70


def parse_argv(argv):
    def kv(k, d=None):
        return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d
    return dict(blend=kv("blend"), rigid=[s for s in (kv("rigid", "") or "").split(",") if s],
                json=kv("json"),
                min_span_frac=float(kv("min-span-frac", MIN_SPAN_FRAC)),
                max_lat_frac=float(kv("max-lat-frac", MAX_LAT_FRAC)))


def analyze(rigid=(), min_span_frac=MIN_SPAN_FRAC, max_lat_frac=MAX_LAT_FRAC):
    arm = CC.largest_armature()
    if arm is None:
        raise RuntimeError("CHAIN-GAP-NO-ARM 场景里没有 ARMATURE")
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
    if not meshes:
        raise RuntimeError("CHAIN-GAP-NO-MESH 场景里没有可检网格")

    # 统一到骨架局部空间（z 向上是骨架惯例）：整机旋转/对象位移不再影响尺度与左右判定
    co = {o.name: CC.mesh_coords_in_space(o, arm) for o in meshes}
    allco = np.concatenate(list(co.values()))
    H = float(allco[:, 2].max() - allco[:, 2].min()) or 1.0
    S = H / REF_H
    chains = {s: CC.leg_segments(arm, s, world=False) for s in ("L", "R")}
    missing_sides = [s for s in ("L", "R") if not chains[s]]
    if len(missing_sides) == 2:
        raise RuntimeError("CHAIN-GAP-NO-CHAIN 骨架没有 thigh/shin/foot/toe 腿链骨（零证据）")

    rows, bad, excluded = [], [], []
    for o in meshes:
        def excl(why):
            excluded.append({"part": o.name, "why": why})
        if o.name.startswith("WGT-"):
            excl("WGT- 权重组载体"); continue
        if o.name in rigid:
            excl("rigid 白名单"); continue
        P = co[o.name]
        zmin, zmax = float(P[:, 2].min()), float(P[:, 2].max())
        span = zmax - zmin
        lat = float(max(P[:, 0].max() - P[:, 0].min(), P[:, 1].max() - P[:, 1].min()))
        if span < min_span_frac * H:
            excl("span %.3fm < %.3fm(%.1f%%H)" % (span, min_span_frac * H, 100 * min_span_frac)); continue
        if span > MAX_SPAN_FRAC * H:
            excl("整身/跨身高 %.2fH > %.2fH，不是单肢件" % (span / H, MAX_SPAN_FRAC)); continue
        lat_lim = max(max_lat_frac * H, SLENDER_RATIO * span)
        if lat > lat_lim:
            excl("lat %.3fm > %.3fm（%.1f%%H 或 %.2f×span）"
                 % (lat, lat_lim, 100 * lat_lim / H, SLENDER_RATIO)); continue
        # 左右侧：顶点到左/右腿骨链的平均最近距离，谁近算谁（不假设左右沿 Y 轴）
        dside = {}
        for s, ch in chains.items():
            per_vertex = np.full(len(P), np.inf)
            for _n, h, t in ch:
                per_vertex = np.minimum(per_vertex, CC.point_seg_dist(P, h, t))
            dside[s] = float(per_vertex.mean()) if ch else float("inf")
        side = "L" if dside["L"] <= dside["R"] else "R"
        if not chains[side]:
            # 件归到了没有腿链骨的一侧：不能当成「无需覆盖」放过（零证据假绿）
            rows.append({"part": o.name, "side": side, "z": [round(zmin, 3), round(zmax, 3)],
                         "v": len(P), "want": [], "missing": [], "no_chain": True, "w": {}})
            bad.append(rows[-1])
            continue
        radius = lat / 2.0
        far_lim = max(0.035 * S, 1.5 * radius)
        want = []
        for n, h, t in chains[side]:
            segz = sorted((float(h[2]), float(t[2])))
            if segz[1] < zmin - 0.02 * S or segz[0] > zmax + 0.02 * S:
                continue
            if float(CC.point_seg_dist(P, h, t).min()) > far_lim:
                continue
            want.append(n)
        if not want:
            # 形态像长件但没有任何同侧腿骨落在 z 窗口/近邻阈值内 → 不是腿件（手臂/裙片等）
            excl("无腿链骨匹配（z %.3f~%.3f，距同侧腿骨均 > %.3fm）" % (zmin, zmax, far_lim))
            continue
        order, W = CC.weight_matrix_of(o, only=want)   # 只读本件需要的腿链组列，避免大件全组稠密矩阵
        have = {n: float(W[:, j].mean()) for j, n in enumerate(order)}
        miss = [n for n in want if have.get(n, 0.0) < 0.01]
        rows.append({"part": o.name, "side": side, "z": [round(zmin, 3), round(zmax, 3)],
                     "v": len(P), "want": want, "missing": miss,
                     "w": {n: round(have.get(n, 0.0), 3) for n in want}})
        if miss:
            bad.append(rows[-1])

    if not rows:
        verdict = "NO_EVIDENCE"
    elif bad or missing_sides:
        verdict = "FAIL"
    else:
        verdict = "OK"
    return dict(rows=rows, missing=bad, excluded=excluded, verdict=verdict,
                missing_sides=missing_sides,
                scale={"height_m": round(H, 3), "min_span_m": round(min_span_frac * H, 3),
                       "max_lat_m": round(max_lat_frac * H, 3),
                       "slender_ratio": SLENDER_RATIO, "max_span_m": round(MAX_SPAN_FRAC * H, 3)})


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = parse_argv(argv)
    if opt["blend"]:
        # 显式给了路径就打开它——哪怕当前会话已经开着另一个文件（旧版会静默忽略）
        if not _os.path.exists(opt["blend"]):
            print("GATE CHAIN_GAP｜输入不存在：%s" % opt["blend"])
            return 2
        bpy.ops.wm.open_mainfile(filepath=opt["blend"])
    elif not bpy.data.filepath:
        print("GATE CHAIN_GAP｜未指定 --blend 且当前没有打开文件")
        return 2

    try:
        res = analyze(rigid=opt["rigid"], min_span_frac=opt["min_span_frac"],
                      max_lat_frac=opt["max_lat_frac"])
    except RuntimeError as e:
        print("GATE CHAIN_GAP FAIL｜%s" % e)
        print("VERDICT FAIL")
        return 2
    rows, bad = res["rows"], res["missing"]
    sc = res["scale"]
    print("GATE CHAIN_GAP｜H=%.2fm 阈值 span≥%.2fm lat≤%.2fm｜肢体长件 %d 个｜缺链 %d 个｜排除 %d 个%s"
          % (sc["height_m"], sc["min_span_m"], sc["max_lat_m"], len(rows), len(bad), len(res["excluded"]),
             ("｜缺腿链骨侧 " + ",".join(res["missing_sides"])) if res.get("missing_sides") else ""))
    if res.get("missing_sides") and rows:
        print("  GATE CHAIN_GAP FAIL｜缺少腿链骨侧：%s（该侧无法验证，零证据不得判 OK）"
              % ",".join(res["missing_sides"]))
    for r in res["excluded"]:
        print("  SKIP %s：%s" % (r["part"], r["why"]))
    for r in rows:
        print("  CHAIN %s（%s）w=%s" % (r["part"], r["side"], r["w"]))
    for r in bad:
        if r.get("no_chain"):
            print("  GATE CHAIN_GAP FAIL｜%s（%s 侧, v=%d, z %.2f~%.2f）该侧没有腿链骨"
                  % (r["part"], r["side"], r["v"], r["z"][0], r["z"][1]))
            continue
        print("  GATE CHAIN_GAP FAIL｜%s（%s 侧, v=%d, z %.2f~%.2f）应覆盖 %s，缺 %s"
              % (r["part"], r["side"], r["v"], r["z"][0], r["z"][1],
                 "/".join(x.replace("DEF-", "") for x in r["want"]),
                 ", ".join(x.replace("DEF-", "") for x in r["missing"])))
    if res["verdict"] == "NO_EVIDENCE":
        print("GATE CHAIN_GAP NO_EVIDENCE｜没有任何网格件满足肢体长件判据（零样本不得判 OK）")
    print("VERDICT " + res["verdict"])
    if opt["json"]:
        write_json(opt["json"], res, indent=1)
    return 0 if res["verdict"] == "OK" else 2


if __name__ == "__main__":
    raise SystemExit(main())