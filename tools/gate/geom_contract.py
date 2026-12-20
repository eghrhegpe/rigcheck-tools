# -*- coding: utf-8 -*-
"""geom_contract —— 纯几何合同（不依赖 bpy），2026-12-15。

为什么要有这一层：
    docs/909 审计出的最大空洞是「几何层在 CI 里零覆盖」——资源区只取索引，
    bpy job 用的是合成骨架、零资产。于是 1.97× 拉伸、45° 超阈边 5→10、
    变换尺度被烘进坐标这三类历史问题，只有人手工能发现。
    这一层不碰真实资产，先把**判据本身**钉住：给定一份几何，能不能把
    「非流形边 / 退化面 / 超阈折边数 / 拉伸峰值 / 尺寸合同」量对、判对。

分层（第二轮的 level 1）：
    · 本模块：纯 numpy，输入顶点 + 面，输出读数与违规项；CI 直接跑。
    · 第二级（未做）：真实资产 + Blender 后台，固定版本 / 固定输入 / 比对基线。

口径不写死：阈值全在 configs/geom_contract.json，缺键直接抛错（不猜默认值），
与 core/stretch_gate.py 同一套纪律。

用法：
    python3 tools/gate/geom_contract.py --check          # 跑内置夹具自检（负控套件）
    python3 tools/gate/geom_contract.py --json           # 机读
"""
from __future__ import annotations
# path bootstrap: repo root + script dir (moved into tools/gate)
import os as _rc_os, sys as _rc_sys  # noqa: E402
_rc_ROOT = _rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.dirname(_rc_os.path.abspath(__file__))))
for _rc_p in (_rc_ROOT, _rc_os.path.dirname(_rc_os.path.abspath(__file__))):
    if _rc_p not in _rc_sys.path:
        _rc_sys.path.insert(0, _rc_p)
import os as _os, sys as _sys
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))
from paths_hash import TOOL_REPO_ROOT  # noqa: E402
from proc_io import read_json  # noqa: E402

import argparse
import json
import sys
from pathlib import Path

import numpy as np

HERE = TOOL_REPO_ROOT
sys.path.insert(0, str(HERE))

from core import topo  # noqa: E402

CONFIG = HERE / "configs" / "geom_contract.json"
CONFIG_KEYS = ("stretch_ratio_max", "over_angle_deg", "over_angle_max_edges",
               "bbox_tol_frac", "degenerate_area_eps")


class ConfigError(ValueError):
    """配置缺键 / 读不到 —— 不降级、不猜默认值。"""


def load_config(path=None) -> dict:
    p = Path(path) if path else CONFIG
    if not p.is_file():
        raise ConfigError("缺几何合同配置：%s（阈值必须外置）" % p)
    cfg = read_json(p)
    miss = [k for k in CONFIG_KEYS if k not in cfg]
    if miss:
        raise ConfigError("配置缺键：%s（%s）" % (miss, p))
    for k in CONFIG_KEYS:
        if not isinstance(cfg[k], (int, float)) or isinstance(cfg[k], bool):
            raise ConfigError("配置 %s 必须是数字，实际 %s" % (k, type(cfg[k]).__name__))
    return cfg


def _as_arrays(V, F):
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    F = [np.asarray(f, dtype=np.int64).ravel() for f in F]
    return V, F


def bbox_mm(V) -> dict:
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    lo, hi = V.min(axis=0), V.max(axis=0)
    size = hi - lo
    return {"lo": lo.tolist(), "hi": hi.tolist(), "size": size.tolist(),
            "diag": float(np.linalg.norm(size))}


def face_areas(V, F):
    """多边形面积（Newell 法，对三角/四边/多边形同式）。"""
    V, F = _as_arrays(V, F)
    out = np.zeros(len(F), dtype=np.float64)
    for i, poly in enumerate(F):
        P = V[poly]
        n = np.zeros(3)
        k = len(poly)
        for j in range(k):
            a, b = P[j], P[(j + 1) % k]
            n += np.cross(a, b)
        out[i] = 0.5 * float(np.linalg.norm(n))
    return out


def degenerate_faces(V, F, eps: float) -> list:
    return [int(i) for i, a in enumerate(face_areas(V, F)) if a < float(eps)]


def edge_stats(F) -> dict:
    _, F2 = _as_arrays([[0, 0, 0]], F)
    E, C = topo.face_edge_counts(F2)
    return {"edges": len(E), "boundary": int((C == 1).sum()),
            "nonmanifold": int((C >= 3).sum())}


def dihedral_deg(V, F):
    """每条边两侧面的法线夹角（度）。边界边 / 非流形边不参与。"""
    V, F = _as_arrays(V, F)
    normals = []
    for poly in F:
        P = V[poly]
        n = np.zeros(3)
        k = len(poly)
        for j in range(k):
            a, b = P[j], P[(j + 1) % k]
            n += np.cross(a, b)
        ln = np.linalg.norm(n)
        normals.append(n / ln if ln > 0 else np.zeros(3))
    owner = {}
    for fi, poly in enumerate(F):
        k = len(poly)
        for j in range(k):
            a, b = int(poly[j]), int(poly[(j + 1) % k])
            key = (a, b) if a < b else (b, a)
            owner.setdefault(key, []).append(fi)
    out = {}
    for key, fl in owner.items():
        if len(fl) != 2:
            continue
        c = float(np.clip(np.dot(normals[fl[0]], normals[fl[1]]), -1.0, 1.0))
        out[key] = float(np.degrees(np.arccos(c)))
    return out


def over_angle_edges(V, F, deg: float) -> list:
    d = dihedral_deg(V, F)
    return [k for k, v in d.items() if v > float(deg)]


def stretch_ratio_p95(V0, V1, F) -> float:
    """逐边伸长比 = |L1/L0|，取 p95。L0 为 0 的边跳过（退化不计入比值）。"""
    V0, F = _as_arrays(V0, F)
    V1 = np.asarray(V1, dtype=np.float64).reshape(-1, 3)
    E, _ = topo.face_edge_counts(F)
    if len(E) == 0:
        return 0.0
    a, b = E[:, 0], E[:, 1]
    l0 = np.linalg.norm(V0[a] - V0[b], axis=1)
    l1 = np.linalg.norm(V1[a] - V1[b], axis=1)
    ok = l0 > 0
    if not ok.any():
        return 0.0
    r = l1[ok] / l0[ok]
    return float(np.percentile(r, 95))


def check_bbox(V, contract_bbox_mm, tol_frac: float) -> list:
    """尺寸合同：实际包围盒对角与合同值的偏差超过 tol 即违规（抓「把缩放烘进坐标」）。"""
    if not contract_bbox_mm:
        return []
    got = bbox_mm(V)["diag"]
    want = float(contract_bbox_mm.get("diag"))
    if want <= 0:
        return []
    dev = abs(got - want) / want
    if dev > float(tol_frac):
        return ["包围盒对角 %.3fmm 偏离合同 %.3fmm（%.1f%% > %.1f%%）"
                % (got, want, dev * 100.0, float(tol_frac) * 100.0)]
    return []


def judge(V, F, cfg=None, contract_bbox_mm=None, V_rest=None) -> dict:
    """一份几何的全部读数 + 违规清单。空清单 = PASS。"""
    cfg = cfg or load_config()
    V, F = _as_arrays(V, F)
    es = edge_stats(F)
    deg_faces = degenerate_faces(V, F, cfg["degenerate_area_eps"])
    over = over_angle_edges(V, F, cfg["over_angle_deg"])
    ratio = stretch_ratio_p95(V_rest if V_rest is not None else V, V, F)
    bad = []
    if es["nonmanifold"]:
        bad.append("非流形边 %d 条" % es["nonmanifold"])
    if deg_faces:
        bad.append("退化面 %d 个（面号 %s）" % (len(deg_faces), deg_faces[:8]))
    if len(over) > cfg["over_angle_max_edges"]:
        bad.append("超 %.0f° 折边 %d 条 > 上限 %d"
                   % (cfg["over_angle_deg"], len(over), cfg["over_angle_max_edges"]))
    if ratio > cfg["stretch_ratio_max"]:
        bad.append("拉伸比 p95 %.3f× > 上限 %.2f×" % (ratio, cfg["stretch_ratio_max"]))
    bad.extend(check_bbox(V, contract_bbox_mm, cfg["bbox_tol_frac"]))
    return {"bbox": bbox_mm(V), "edges": es["edges"], "boundary": es["boundary"],
            "nonmanifold": es["nonmanifold"], "degenerate": len(deg_faces),
            "over_angle": len(over), "stretch_ratio_p95": round(ratio, 4),
            "violations": bad}


# —— 夹具：每个都是「一个已知的答案」——

def _grid(nx=2, ny=2, size=100.0, height=0.0):
    V = []
    for j in range(ny + 1):
        for i in range(nx + 1):
            V.append([size * i / nx, size * j / ny, height])
    F = []
    for j in range(ny):
        for i in range(nx):
            a = j * (nx + 1) + i
            F.append([a, a + 1, a + nx + 2, a + nx + 1])
    return V, F


def _hinges(n, seg=10.0, deg=60.0):
    """n 个互不相连的折页，每个翻 deg 度 —— 用来数超阈折边（每条脊 = 1 条）。"""
    th = np.radians(deg)
    V, F = [], []
    for k in range(n):
        z = k * 3 * seg
        o = len(V)
        V += [[0.0, 0.0, z], [seg, 0.0, z],
              [0.0, seg, z], [0.0, seg * np.cos(th), z + seg * np.sin(th)]]
        F += [[o, o + 1, o + 2], [o, o + 1, o + 3]]
    return V, F


def fixtures():
    """name → (V, F, 期望违规关键词列表, 额外 judge 参数)"""
    out = {}
    gv, gf = _grid()
    out["flat_grid"] = (gv, gf, [], {})

    sv = [[x * 1.9, y, z] for x, y, z in gv]
    out["stretched_1.9x"] = (sv, gf, ["拉伸比"], {"V_rest": gv})

    nv, nf = _grid()
    nf = nf + [[0, 1, 3], [1, 0, 4]]  # 在 (0,1) 边上再挂两个面 → 该边被 3 个面共用
    out["nonmanifold"] = (nv, nf, ["非流形边"], {})

    # 四个点全共线 → 面面积为 0（不是「重复点」，重复点只会退化成三角形）
    dv = [[0.0, 0.0, 0.0], [10.0, 0.0, 0.0], [20.0, 0.0, 0.0], [30.0, 0.0, 0.0]]
    df = [[0, 1, 2, 3]]
    out["degenerate"] = (dv, df, ["退化面"], {})

    h5 = _hinges(5)
    out["hinges_5"] = (h5[0], h5[1], [], {})
    h9 = _hinges(9)
    out["hinges_9"] = (h9[0], h9[1], ["超 45° 折边"], {})

    cv, cf = _grid()
    scaled = [[x * 1.97, y * 1.97, z] for x, y, z in cv]
    contract = {"diag": judge(cv, cf)["bbox"]["diag"]}
    out["bbox_scale_bake"] = (scaled, cf, ["包围盒"], {"contract_bbox_mm": contract})
    return out


def run_fixtures(cfg=None) -> dict:
    cfg = cfg or load_config()
    rows = []
    for name, (V, F, want, extra) in fixtures().items():
        r = judge(V, F, cfg, **extra)
        joined = " / ".join(r["violations"])
        got = [w for w in want if w in joined]
        ok = len(got) == len(want)
        if want and not ok:
            ok = False
        if not want and r["violations"]:
            ok = False
        rows.append({"case": name, "expect": want, "violations": r["violations"],
                     "metrics": {k: r[k] for k in ("nonmanifold", "degenerate",
                                                   "over_angle", "stretch_ratio_p95")},
                     "ok": ok})
    return {"ok": all(x["ok"] for x in rows), "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="纯几何合同（不依赖 bpy）")
    ap.add_argument("--check", action="store_true", help="跑内置夹具自检")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    res = run_fixtures()
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        for r in res["rows"]:
            mark = "OK  " if r["ok"] else "×   "
            print("%s%-16s nm=%d deg=%d over=%d stretch=%.2f  %s"
                  % (mark, r["case"], r["metrics"]["nonmanifold"], r["metrics"]["degenerate"],
                     r["metrics"]["over_angle"], r["metrics"]["stretch_ratio_p95"],
                     "；".join(r["violations"])[:60]))
        n_ok = sum(1 for r in res["rows"] if r["ok"])
        print("geom-contract 夹具自检：%d/%d" % (n_ok, len(res["rows"])))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())