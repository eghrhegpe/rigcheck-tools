# AI生成
"""repack_scale_probe.py — 同一资产在 1K/2K/4K 重打包：尺度、覆盖、密度会不会随档位漂

**为什么**：前一轮的「第三件样本」是等来的；这一轮是**造**的——档位是我定的，
所以能把 1K/2K/4K 三档一次性都跑出来。三个问题一次回答：

1. `spread` 随档位变吗？→ 若不变，spread 闸就是一个数（不必按档位分设）；
   若变，说明闸必须挂档位。**先验上它应该不变**：spread = p95÷p5(a2/a3)，对整体 UV 缩放免疫。
   这个"应该不变"要在数据上验一遍，不能凭推理了事。
2. `coverage` 随档位变吗？→ 4 texel 的 gutter 在 1024 上占 0.39% 边长、在 4096 上只占 0.098%，
   所以低档位 gutter 相对更贵，覆盖率必然更低。**若覆盖率也基本不变**，说明空置是布局问题，
   跟分辨率无关（那降档就纯粹是砍信息，不省浪费）。
3. 岛间相对尺度守恒吗？→ 每个岛的 uv 面积占比在 1K 与 4K 之间应该一致；
   漂移大就是 "xatlas 按档位重排岛"（等于 §13.1 那个 423 的坏因）。

用法：
    python _rigcheck/repack_scale_probe.py --all --json-out /tmp/repack.json
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from uv_ledger_probe import util  # noqa: E402
from texture_structure_probe import DIST, density_spread, island_labels  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

DEFAULT_CASES = {
    "莲·常服": str(DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"),
    "小春·obj8K": str(DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb"),
}
RES = (1024, 2048, 4096)
PADDING = 4


def _island_area_fractions(verts, faces, uv) -> np.ndarray:
    """每个 UV 岛占整张 UV 面积的比例（与档位无关，应该守恒）。"""
    V = np.asarray(verts, dtype=np.float64)
    F = np.asarray(faces, dtype=np.int64)
    UV = np.asarray(uv, dtype=np.float64)
    t2 = UV[F]
    a2 = 0.5 * np.abs((t2[:, 1, 0] - t2[:, 0, 0]) * (t2[:, 2, 1] - t2[:, 0, 1])
                      - (t2[:, 2, 0] - t2[:, 0, 0]) * (t2[:, 1, 1] - t2[:, 0, 1]))
    lab, n = island_labels(V, F, UV)
    ids = np.arange(n)
    tot = np.bincount(lab, weights=a2, minlength=n)[ids]
    s = tot.sum()
    return tot / s if s > 0 else tot


def run_one(name: str, path: str, padding: int = PADDING) -> dict:
    import trimesh
    from xatlas_pack import atlas_generate

    sc = trimesh.load(path, process=False)
    g = max(list(sc.geometry.values()), key=lambda x: len(x.faces))
    V = np.asarray(g.vertices, dtype=np.float32)
    F = np.asarray(g.faces, dtype=np.uint32)
    area = float(sum(x.area for x in sc.geometry.values()))

    rows = []
    for res in RES:
        vm, idx, uv, used = atlas_generate(V, F, resolution=res, padding=padding,
                                          brute_force=False)
        # xatlas 返回的是重映射后的顶点/面；uv 与 vmapping 对齐
        V2 = V[np.asarray(vm)]
        F2 = np.asarray(idx, dtype=np.int64).reshape(-1, 3)
        u = util(V2, F2, np.asarray(uv))
        frac = _island_area_fractions(V2, F2, np.asarray(uv))
        rows.append({
            "res": res,
            "islands": u["islands"],
            "coverage": round(u["coverage"], 4),
            "overlap": round(u["overlap"], 4),
            "degenerate": round(u["degenerate"], 4),
            "uv_area": round(u["uv_area"], 4),
            "spread": round(density_spread(V2, F2, np.asarray(uv)), 2),
            "texel_density": round(res * (u["coverage"] / area) ** 0.5, 0),
            "_frac": frac,
        })
    base = rows[-1]["_frac"]  # 4K 作基准
    for r in rows:
        f = r.pop("_frac")
        n = min(len(f), len(base))
        m = (f[:n] > 0) & (base[:n] > 0)
        drift = np.abs(np.log(f[:n][m] / base[:n][m])) if m.sum() > 10 else np.array([np.nan])
        r["island_frac_p50_drift"] = round(float(np.median(drift)), 3)
        r["island_frac_p95_drift"] = round(float(np.percentile(drift, 95)), 3)
        r["islands_vs_4k"] = int(n)
    return {"name": name, "path": path, "area_m2": round(area, 3),
            "padding": padding, "rows": rows}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("glb", nargs="?")
    ap.add_argument("--padding", type=int, default=PADDING)
    ap.add_argument("--json-out")
    a = ap.parse_args(argv)
    cases = DEFAULT_CASES if a.all else ({Path(a.glb).stem: a.glb} if a.glb else {})
    if not cases:
        ap.error("给一个 .glb 或 --all")
    out = []
    for name, p in cases.items():
        r = run_one(name, p, a.padding)
        out.append(r)
        print(f"\n{name}  面积 {r['area_m2']} m²  padding {a.padding} texel")
        print(f"  {'档位':>6}{'岛':>7}{'覆盖':>8}{'重叠':>8}{'spread':>8}{'密度px/m':>10}"
              f"{'岛占比漂移 p50/p95':>22}")
        for x in r["rows"]:
            print(f"  {x['res']:>6}{x['islands']:>7}{x['coverage']:>8.3f}{x['overlap']:>8.3f}"
                  f"{x['spread']:>8.2f}{x['texel_density']:>10.0f}"
                  f"{x['island_frac_p50_drift']:>12.3f}/{x['island_frac_p95_drift']:.3f}")
    if a.json_out:
        Path(a.json_out).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n读法：spread 对整体缩放免疫（p95÷p5 是比值）→ 预期三档一致；覆盖率随档位下降 = gutter 相对变贵；")
    print("      岛占比漂移 = 打包链有没有按档位重排岛（>0.05 就该怀疑保尺度那条链）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
