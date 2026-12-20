# -*- coding: utf-8 -*-
"""uv_verdict.py — 一条命令给出 UV 的「档 + 依据」，八件一张表

为什么要它：§二十.118 里「采纳 hc」是聊天里的一句话，判据散在三个数字和一段
文字里；换个人复跑，既不知道哪条是闸门，也不知道哪条只是读数。这里把判决收成
一个函数 `judge()`：

  读数（尺子，不改）：charts / seam / vis / dist p50-p99 / texel density
  判据（闸门，四档）：
    FAIL  翻面 >0 ｜ dist_p99 > ABS_P999_MAX ｜ charts > CHART_FAIL
    WARN  dist_p95 > P95_MAX ｜ 逐面密度 p5 < DENS_P5_MIN × 中位
    PASS  以上都不触
    KNOWN 显式登记为已知项/结构线的件（由 --known 传入，不靠脚本猜）

闸门值一律从 mesh_guard 取（P95_MAX / ABS_P999_MAX），本文件不另立常数，
避免「同一件两个 p95」那种漂移。

用法：
  python3 uv_verdict.py --part head=x.obj --part body=y.obj \
      [--known body] [--res 4096] [--json out.json] [--md out.md]
"""

import argparse
import os as _os, sys as _sys   # noqa: E402  族目录引导（2026-12-12 分层）：仓库根 + 族内互引
_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))))  # 仓库根
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))                     # 族内互引
from core import limits as LIM
import json
import math
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))

from core import mesh_guard
import uv_seam_metrics as M
import uv_swap_core
import uv_topology as TOPO
from proc_io import write_json  # noqa: E402

P95_MAX = getattr(mesh_guard, "P95_MAX", 1.30)
ABS_P999_MAX = getattr(mesh_guard, "ABS_P999_MAX", 3.0)
CHART_FAIL = LIM.limit("uv_verdict", "charts")   # AGENTS 的岛数闸门：>200 视为碎成噪声
DENS_P5_MIN = LIM.param("uv_verdict", "dens_p5_min")   # 逐面纹素密度 p5 相对中位的下限
CHART_REGRESS = 2.0       # 相对基线：片数涨过 2 倍算回归
VIS_REGRESS = 1.5         # 相对基线：可见缝/√A 涨过 1.5 倍算回归


# ------------------------------------------------------------------ 读数
def density_stats(path, res):
    """逐面纹素密度（相对件内中位）。翻面另计，翻面是硬失败不是警告。"""
    V, VT, Fl = uv_swap_core.read_obj(path)
    vi = np.array([f[0] for f in Fl], int) - 1
    ti = np.array([f[1] for f in Fl], int) - 1
    P3 = V[vi]
    a3 = 0.5 * np.linalg.norm(np.cross(P3[:, 1] - P3[:, 0], P3[:, 2] - P3[:, 0]), axis=1)
    P2 = VT[ti]
    s = (P2[:, 1, 0] - P2[:, 0, 0]) * (P2[:, 2, 1] - P2[:, 0, 1]) \
        - (P2[:, 2, 0] - P2[:, 0, 0]) * (P2[:, 1, 1] - P2[:, 0, 1])
    a2 = 0.5 * s
    flip = int((a2 < -1e-12).sum())
    ok = (a3 > 1e-14) & (abs(a2) > 1e-14)
    d = np.sqrt(abs(a2[ok]) * res * res / a3[ok])
    med = float(np.median(d)) if len(d) else 0.0
    if med <= 0:
        return {"flip": flip, "area3": float(a3.sum()), "p50": 0.0,
                "p5_ratio": 0.0, "below90": 0.0}
    rel = d / med
    return {
        "flip": flip,
        "area3": float(a3.sum()),
        "p50": round(float(np.percentile(d, 50)), 4),
        "p5_ratio": round(float(np.percentile(rel, 5)), 3),
        "below90": round(float((rel < 0.9).mean()), 3),
    }


def _face_index(path):
    """按「三顶点排序后」建面键→面号，跨版本对齐用（两个文件的顶点顺序不一定同）。"""
    V, _VT, Fl = uv_swap_core.read_obj(path)
    key = {}
    for i, f in enumerate(Fl):
        key[tuple(sorted(f[0]))] = i
    return V, Fl, key


def density_vs(ref_path, cand_path, res):
    """候选 UV 相对参考 UV 的逐面密度比（同一批面按顶点三元组配对）。"""
    Vr, Fr, kr = _face_index(ref_path)
    Vc, Fc, kc = _face_index(cand_path)
    common = [k for k in kr if k in kc]
    if not common:
        return {"common": 0}
    ir = np.array([kr[k] for k in common])
    ic = np.array([kc[k] for k in common])
    # 3D 面积取参考件（几何同一份）
    vi = np.array([Fr[i][0] for i in ir], int) - 1
    ti = np.array([Fr[i][1] for i in ir], int) - 1
    Vr_ = np.asarray(Vr, float)
    P3 = Vr_[vi]
    a3 = 0.5 * np.linalg.norm(np.cross(P3[:, 1] - P3[:, 0], P3[:, 2] - P3[:, 0]), axis=1)
    def dens(path, faces, tis):
        _V, VT, _F = uv_swap_core.read_obj(path)
        UV = np.asarray(VT, float)
        P2 = UV[np.array([faces[i][1] for i in range(len(faces))], int) - 1]
        s2 = (P2[:, 1, 0] - P2[:, 0, 0]) * (P2[:, 2, 1] - P2[:, 0, 1]) \
             - (P2[:, 2, 0] - P2[:, 0, 0]) * (P2[:, 1, 1] - P2[:, 0, 1])
        return np.sqrt(abs(0.5 * s2) * res * res / np.maximum(a3, 1e-14))
    dr = dens(ref_path, [Fr[i] for i in ir], None)
    dc = dens(cand_path, [Fc[i] for i in ic], None)
    ok = (a3 > 1e-14) & (dr > 0) & (dc > 0)
    if not bool(ok.any()):
        return {"common": 0}
    ratio = dc[ok] / dr[ok]
    return {
        "common": int(ok.sum()),
        "ratio_p50": round(float(np.median(ratio)), 4),
        "ratio_p5": round(float(np.percentile(ratio, 5)), 4),
        "below90": round(float((ratio < 0.9).mean()), 4),
        "above110": round(float((ratio > 1.1).mean()), 4),
    }


def read_part(path, res, label=None):
    V, F, UV, UVp = M.load_obj(path)
    r = M.measure(V, F, UVp, UV, label=label or os.path.basename(path))[0]
    topo = TOPO.report(*TOPO.load(path))
    r["topo"] = {"shells": topo["shells"], "loops": topo["pinholes"] + topo["real_open"],
                 "bowtie": topo["bowtie_verts"],
                 "main_shell_faces": topo["shell_detail"][0]["faces"] if topo["shell_detail"] else 0,
                 "main_shell_loops": topo["shell_detail"][0]["loops"] if topo["shell_detail"] else 0}
    d = density_stats(path, res)
    r.update(d)
    r["area"] = d["area3"]          # 未取整的面积：归一化件只有 1e-3 量级，round(.,1) 会把它变 0
    return r


# ------------------------------------------------------------------ 判决
def judge(r, known=False, base=None):
    """四档判决 + 命中原因（判据只在这里，别处不许再写一套）。"""
    why = []
    # 码是自描述的，不复用 grade() 的 PASS/BLUR_* 与 mesh_guard 的 PASS/FAIL：
    # 那两套回答的是「能不能采样取色 / 会糊多少面积」，这里回答「缝多不多、畸变超没超、能不能装回」。
    def _area(d):
        return d["area"] if "area" in d else d.get("area_mm2", 0.0)

    area_val = _area(r)
    if area_val <= LIM.tol("exact"):
        return "INVALID_SCALE", ["面积退化(%.2g)——尺度或退化面，读数无效" % area_val]
    if r.get("flip", 0) > 0:
        why.append("翻面 %d 面" % r["flip"])
    if r["dist_p99"] > ABS_P999_MAX:
        why.append("p99 %.3f>%.2f" % (r["dist_p99"], ABS_P999_MAX))
    if r["charts"] > CHART_FAIL:
        why.append("片数 %d>%d" % (r["charts"], CHART_FAIL))
    if why:
        return "FAIL_GEOM", why
    if r["dist_p95"] > P95_MAX:
        why.append("p95 %.3f>%.2f" % (r["dist_p95"], P95_MAX))
    if r.get("p5_ratio", 1.0) < DENS_P5_MIN:
        why.append("密度 p5 %.2f<%.2f" % (r["p5_ratio"], DENS_P5_MIN))
    if base is not None:
        # 回归轨：绝对闸门管「能不能交」，回归轨管「这一版比上一版差了多少」。
        # 没有这一轨，把 -u 收紧到 3.5 的那次实验会被判 OK——片数 5→49、可见缝 ×2 都看不见。
        if r["charts"] > CHART_REGRESS * max(base["charts"], 1):
            why.append("片数回归 %d vs 基线 %d（%.1f×）"
                       % (r["charts"], base["charts"], r["charts"] / max(base["charts"], 1)))
        bs = math.sqrt(_area(base) + 1e-24)
        rs = math.sqrt(_area(r) + 1e-24)
        bvis = base["seam_vis_mm"] / bs
        rvis = r["seam_vis_mm"] / rs
        if bvis > 0 and rvis > VIS_REGRESS * bvis:
            why.append("可见缝回归 %.2f vs 基线 %.2f（%.1f×）" % (rvis, bvis, rvis / bvis))
    if why:
        return "WARN", why
    if r["seam_vis_mm"] <= 0.0 and r["seam_len_mm"] <= 0.0:
        return "SEAM_CLEAN", []
    if known:
        return "KNOWN", ["登记为已知项/结构线"]
    return "OK", []


def _parse_args(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--part", action="append", default=[],
                    help="名字=路径，可重复")
    ap.add_argument("--known", action="append", default=[],
                    help="登记为已知项的名字，可重复")
    ap.add_argument("--res", type=int, default=4096, help="图集边长，默认 4096")
    ap.add_argument("--json", default=None)
    ap.add_argument("--md", default=None)
    ap.add_argument("--base", action="append", default=[],
                    help="名字=路径，与同名 --part 比回归，可重复")
    ap.add_argument("--vs", action="append", default=[],
                    help="参考=候选，比跨版本逐面纹素密度，可重复")
    args = ap.parse_args(argv)
    if not args.part:
        ap.error("至少要一个 --part 名=路径")
    return ap, args


def _load_bases(ap, args):
    bases = {}
    for spec in args.base:
        name, _, path = spec.partition("=")
        if not path:
            ap.error("--base 要写成 名字=路径：%r" % spec)
        bases[name] = read_part(path, args.res, label=name)
    return bases


def _decision_line(name, r):
    sq = math.sqrt(r.get("area", r["area_mm2"])) or float("nan")
    return ("UVDEC %-12s %-5s charts=%-4d seam/sqrtA=%-6.2f vis/sqrtA=%-6.2f "
            "p95=%.3f p99=%.3f 密度p5=%.2f 翻面=%d %s"
            % (name, r["verdict"], r["charts"],
               r["seam_len_mm"] / sq, r["seam_vis_mm"] / sq,
               r["dist_p95"], r["dist_p99"], r.get("p5_ratio", 0),
               r.get("flip", 0), "/".join(r["why"])))


def _eval_parts(ap, args, bases):
    rows = []
    for spec in args.part:
        name, _, path = spec.partition("=")
        if not path:
            ap.error("--part 要写成 名字=路径：%r" % spec)
        r = read_part(path, args.res, label=name)
        v, why = judge(r, known=name in args.known, base=bases.get(name))
        r["verdict"] = v
        r["why"] = why
        rows.append((name, r))
        print(_decision_line(name, r))
    return rows


def _print_density_rows(ap, args):
    for spec in args.vs:
        ref, _, cand = spec.partition("=")
        if not cand:
            ap.error("--vs 要写成 参考=候选：%r" % spec)
        d = density_vs(ref, cand, args.res)
        print("UVDENS %-28s common=%d 比 p50=%.3f p5=%.3f <0.9=%.1f%% >1.1=%.1f%%"
              % (os.path.basename(cand), d.get("common", 0), d.get("ratio_p50", 0),
                 d.get("ratio_p5", 0), 100 * d.get("below90", 0),
                 100 * d.get("above110", 0)))
        if args.json:
            write_json(args.json + ".dens.json", d, indent=1)


def _write_markdown(args, rows):
    lines = ["| 件 | 档 | 片 | 缝/√A | 可见/√A | p95 | p99 | 密度 p5 | 翻面 | 依据 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
    for n, r in rows:
        sq = math.sqrt(r.get("area", r["area_mm2"])) or float("nan")
        lines.append("| %s | %s | %d | %.2f | %.2f | %.3f | %.3f | %.2f | %d | %s |"
                     % (n, r["verdict"], r["charts"],
                        r["seam_len_mm"] / sq, r["seam_vis_mm"] / sq,
                        r["dist_p95"], r["dist_p99"],
                        r.get("p5_ratio", 0), r.get("flip", 0),
                        "；".join(r["why"]) or "—"))
    with open(args.md, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    print("UVDEC md=%s" % args.md)


def main(argv=None):
    ap, args = _parse_args(argv)
    bases = _load_bases(ap, args)
    rows = _eval_parts(ap, args, bases)
    _print_density_rows(ap, args)
    if args.json:
        write_json(args.json, [{"name": n, **r} for n, r in rows], indent=1)
        print("UVDEC json=%s" % args.json)
    if args.md:
        _write_markdown(args, rows)
    return 0 if all(not r["verdict"].startswith("FAIL") and r["verdict"] != "INVALID_SCALE"
                    for _n, r in rows) else 1


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        raise SystemExit(0)
