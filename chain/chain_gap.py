# -*- coding: utf-8 -*-
"""chain_gap.py — 骨链覆盖闸：网格件在空间上跨了几段骨，就必须有对应顶点组。

    blender -b -P chain_gap.py -- --blend x.blend [--json out.json] [--rigid 名单]

为什么：按 zone/近邻自动赋权时，若件名被误判（如腿被命名 skirt_*），整段骨链会静默丢失，
静息看不出来，摆到极限姿态才撕裂（2026-12-09 制服 v2 事故）。

锐评整改（2026-12-19）——旧版的事故驱动硬编码条件换成分空间归一化判据：
  - `--blend` 只要给了就显式打开（旧版仅在当前无文件时加载，传入另一个路径会被静默忽略）；
  - 骨链用 chain_common.discover_seg_names（根骨 + 任意 .NNN，与 resolve/cov 同一条链）；
  - 网格与骨骼统一到**世界空间**（各自 matrix_world），对象变换不同不再失真；
  - 尺度用资产自身高度 H 归一（默认阈值按 H=1.9m 标定的比例：span≥0.158H、lat≤0.084H），
    可用 --min-span-frac / --max-lat-frac 覆盖；
  - 左右侧由「顶点到左/右腿骨链的平均最近距离」决定，不再假设左右沿 Y 轴；
  - 骨是否属于该件：z 区间相交且骨段到件顶点的最近距离 ≤ max(0.035·S, 1.5·件半径)，
    粗壮肢体（半径>35mm）不再把正确的骨排除；
  - 零覆盖不再是 OK：一个肢体长件都没筛出来 → VERDICT NO_EVIDENCE + 退出码 2，
    并逐个件打印排除原因（Scope Contract）。
退出码：0 VERDICT OK；2 FAIL / NO_EVIDENCE。
"""
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from rigcheck_util import write_json  # noqa: E402
import bpy, sys, json  # noqa: E402
import numpy as np  # noqa: E402
import chain as CH  # noqa: E402
from chain import chain_common as CC  # noqa: E402

REF_H = 1.9              # 默认阈值标定时的参照身高（m）
MIN_SPAN_FRAC = 0.30 / REF_H
MAX_LAT_FRAC = 0.16 / REF_H


def parse_argv(argv):
    def kv(k, d=None):
        return argv[argv.index("--" + k) + 1] if ("--" + k) in argv else d
    return dict(blend=kv("blend"), rigid=[s for s in (kv("rigid", "") or "").split(",") if s],
                json=kv("json"),
                min_span_frac=float(kv("min-span-frac", MIN_SPAN_FRAC)),
                max_lat_frac=float(kv("max-lat-frac", MAX_LAT_FRAC)))


def _bone_segments(arm, side):
    """该侧腿链骨段（世界空间）：[(name, head_w, tail_w)]。"""
    names = set(arm.data.bones.keys())
    M = np.array(arm.matrix_world, dtype=np.float64)
    out = []
    for kind in CH.KINDS_ORDER:
        for n in CC.discover_seg_names(kind, side, names):
            b = arm.data.bones[n]
            h = np.array(b.head_local[:], dtype=np.float64)
            t = np.array(b.tail_local[:], dtype=np.float64)
            out.append((n, h @ M[:3, :3].T + M[:3, 3], t @ M[:3, :3].T + M[:3, 3]))
    return out


def _world_co(ob):
    me = ob.data
    co = np.empty(len(me.vertices) * 3, dtype=np.float64)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    M = np.array(ob.matrix_world, dtype=np.float64)
    return co @ M[:3, :3].T + M[:3, 3]


def _vertex_groups_sum(ob):
    """{组名: 平均每顶点权重}（该件内）。"""
    n = len(ob.data.vertices)
    out = {}
    gi = {g.index: g.name for g in ob.vertex_groups}
    for v in ob.data.vertices:
        for ge in v.groups:
            nm = gi.get(ge.group)
            if nm is not None:
                out[nm] = out.get(nm, 0.0) + ge.weight
    return {k: w / max(n, 1) for k, w in out.items()}


def analyze(rigid=(), min_span_frac=MIN_SPAN_FRAC, max_lat_frac=MAX_LAT_FRAC):
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if not arms:
        raise RuntimeError("CHAIN-GAP-NO-ARM 场景里没有 ARMATURE")
    arm = max(arms, key=lambda a: len(a.data.bones))
    meshes = [o for o in bpy.data.objects if o.type == "MESH" and len(o.data.vertices)]
    if not meshes:
        raise RuntimeError("CHAIN-GAP-NO-MESH 场景里没有可检网格")

    co = {o.name: _world_co(o) for o in meshes}
    allco = np.concatenate(list(co.values()))
    H = float(allco[:, 2].max() - allco[:, 2].min()) or 1.0
    S = H / REF_H
    chains = {s: _bone_segments(arm, s) for s in ("L", "R")}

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
        if lat > max_lat_frac * H:
            excl("lat %.3fm > %.3fm(%.1f%%H)" % (lat, max_lat_frac * H, 100 * max_lat_frac)); continue
        # 左右侧：顶点到左/右腿骨链的平均最近距离，谁近算谁（不假设左右沿 Y 轴）
        dside = {}
        for s, ch in chains.items():
            per_vertex = np.full(len(P), np.inf)
            for _n, h, t in ch:
                per_vertex = np.minimum(per_vertex, CC.point_seg_dist(P, h, t))
            dside[s] = float(per_vertex.mean()) if ch else float("inf")
        side = "L" if dside["L"] <= dside["R"] else "R"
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
        have = _vertex_groups_sum(o)
        miss = [n for n in want if have.get(n, 0.0) < 0.01]
        rows.append({"part": o.name, "side": side, "z": [round(zmin, 3), round(zmax, 3)],
                     "v": len(P), "want": want, "missing": miss,
                     "w": {n: round(have.get(n, 0.0), 3) for n in want}})
        if miss:
            bad.append(rows[-1])

    if not rows:
        verdict = "NO_EVIDENCE"
    else:
        verdict = "FAIL" if bad else "OK"
    return dict(rows=rows, missing=bad, excluded=excluded, verdict=verdict,
                scale={"height_m": round(H, 3), "min_span_m": round(min_span_frac * H, 3),
                       "max_lat_m": round(max_lat_frac * H, 3)})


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

    res = analyze(rigid=opt["rigid"], min_span_frac=opt["min_span_frac"], max_lat_frac=opt["max_lat_frac"])
    rows, bad = res["rows"], res["missing"]
    sc = res["scale"]
    print("GATE CHAIN_GAP｜H=%.2fm 阈值 span≥%.2fm lat≤%.2fm｜肢体长件 %d 个｜缺链 %d 个｜排除 %d 个"
          % (sc["height_m"], sc["min_span_m"], sc["max_lat_m"], len(rows), len(bad), len(res["excluded"])))
    for r in res["excluded"]:
        print("  SKIP %s：%s" % (r["part"], r["why"]))
    for r in rows:
        print("  CHAIN %s（%s）w=%s" % (r["part"], r["side"], r["w"]))
    for r in bad:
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