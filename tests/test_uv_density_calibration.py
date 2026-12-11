# AI生成
"""test_uv_density_calibration.py — 用受控扰动给 density_spread 标出"畸变幅度"，而不是拍阈值

**问题**：`density_spread` 只在莲一件坏样本上见过 423，n=1 定不了阈值。
**做法**：不找更多坏样本（没有），而是在**真 UV** 上做受控扰动——随机挑 30% 的岛，
把它们的 UV 绕重心缩到 `scale` 倍（等价于重打包把岛压成细条）。量 spread 怎么变，
再拿真资产的读数反推"它相当于被压到多少倍"。

实测（丛雨·刀服，421 岛，30% 岛被动）：

| 缩到 | 1.0 | 0.5 | 0.3 | 0.2 | 0.1 | 0.05 | 0.02 |
|---|---|---|---|---|---|---|---|
| spread | 3.5 | 7.4 | 19.8 | 44.4 | 177.5 | 709 | 4430 |

响应近似 1/s²：面积比 = 1/s²。所以 readout 可直接翻译成"最糊的那批面比中位面糊多少倍"：

- 在用 12 件：spread 1.3–8.8 → 线密度差 **1.1×–3.0×**；
- 莲：423 → **20.6×**（≈ 岛被压到 1/13 线性尺度，落在 s=0.1 与 0.05 之间）。

断言（都是上面量出来的事实，数变了就该重标）：
1. base spread ≤5；
2. 随 scale 单调增；
3. 莲 ≥ 在用最高值的 20 倍；
4. 莲 ≈ s 落在 (0.05, 0.12) —— 给出"畸变幅度"的可解释读数。
"""
from __future__ import annotations
import sys
from pathlib import Path

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from texture_structure_probe import density_spread, uv_islands, shrink_islands, DIST  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

CLEAN = DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"
OTHER = [
    DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb",
    DIST / "千恋万花-朝武芳乃" / "制服" / "绑定工作区（tripo-p2.0）" / "fangnai_sym_animated.glb",
    DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb",
]
LIAN = DIST / "永不枯萎的世界与终焉之花-莲" / "常服" / "绑定工作区（tripo-p2.0）" / "lian_tri_atlas_animated.glb"
# 第二件"重打包"样本：Tripo 生成端自己打包的单图集（packing ON，48,273 面 / 1 材质 4 键）
TRIPO_ATLAS = (DIST.parent / "rigcheck-assets" / "永不枯萎的世界与终焉之花-莲" / "常服"
               / "生成源（tripo3d-p2）" / "贴图生成（2Kpbr）" / "莲-水手服-v1-2kpbr.obj")
SCALES = (1.0, 0.5, 0.3, 0.2, 0.1, 0.05)


def _geom(p: Path):
    import trimesh
    sc = trimesh.load(str(p), process=False)
    g = max(sc.geometry.values(), key=lambda x: len(x.faces))
    return (np.asarray(g.vertices, dtype=np.float64), np.asarray(g.faces, dtype=np.int64),
            np.asarray(g.visual.uv, dtype=np.float64))


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    if not CLEAN.exists() or not LIAN.exists():
        print("  ⚠ 样本缺失，跳过")
        return 0
    V, F, UV = _geom(CLEAN)
    base = density_spread(V, F, UV)
    curve = {}
    for s in SCALES:
        uv2 = UV if s == 1.0 else shrink_islands(V, F, UV, frac=0.3, scale=s, seed=1)
        curve[s] = density_spread(V, F, uv2)
    print("  扰动曲线：" + " → ".join(f"s={s}:{curve[s]:.1f}" for s in SCALES))
    check(base <= 5, f"基准 spread {base:.1f} ≤5（干净件）")
    seq = [curve[s] for s in SCALES]
    check(all(b >= a for a, b in zip(seq, seq[1:])), "随缩岛单调增")
    check(curve[0.3] >= 2 * curve[0.5], f"s=0.3 时 {curve[0.3]:.1f} ≥ 2× s=0.5({curve[0.5]:.1f})（1/s² 响应）")

    inuse = []
    for p in OTHER:
        if not p.exists():
            continue
        v, f, uv = _geom(p)
        inuse.append(density_spread(v, f, uv))
    li = density_spread(*_geom(LIAN))
    top = max(inuse + [base])
    print(f"  在用件最高 {top:.1f}；莲 {li:.1f}（{li / top:.0f} 倍）")
    check(li >= 20 * top, f"莲 {li:.1f} ≥ 20× 在用最高 {top:.1f}（差一档以上）")

    # 反推畸变幅度：莲落在哪两个 scale 之间（用同一件的曲线插值）
    s_eq = None
    for s1, s2 in zip(SCALES, SCALES[1:]):
        if curve[s1] <= li <= curve[s2]:
            s_eq = (s1, s2)
            break
    print(f"  莲 ≈ 岛被缩到 {s_eq}（同件曲线上）")
    # 曲线在 s=0.1 前不到 177，故 423 应落在 (0.1, 0.05] 区间
    check(li > curve[0.1], f"莲 {li:.1f} > s=0.1 的 {curve[0.1]:.1f}（比 1/10 缩放更糟）")
    check(li < curve[0.05], f"莲 {li:.1f} < s=0.05 的 {curve[0.05]:.1f}（没到 1/20）")

    # 双侧参照：Tripo 自己打包的单图集（48,273 面）也属"重打包"，但它是权威源，必须活得下来
    if TRIPO_ATLAS.exists():
        import trimesh
        sc = trimesh.load(str(TRIPO_ATLAS), process=False, force="mesh", split_object=True) \
            if False else trimesh.load(str(TRIPO_ATLAS), process=False)
        geoms = [g for g in (sc.geometry.values() if hasattr(sc, "geometry") else [sc])
                 if getattr(g.visual, "uv", None) is not None]
        g = max(geoms, key=lambda x: len(x.faces))
        v, f, uv = (np.asarray(g.vertices, dtype=np.float64), np.asarray(g.faces, dtype=np.int64),
                    np.asarray(g.visual.uv, dtype=np.float64))
        ts, ti = density_spread(v, f, uv), uv_islands(v, f, uv)
        print(f"  Tripo 单图集(权威源) spread {ts:.1f} islands {ti}")
        check(ts <= 16, f"Tripo 权威源 {ts:.1f} ≤16（候选闸不能把权威源切掉）")
        check(li / ts >= 20, f"本地重打包比权威源差 {li / ts:.0f}× ≥20×（阈值双边都有裕度）")
        li_isl = uv_islands(*_geom(LIAN))
        check(abs(li_isl - ti) / ti < 0.05,
              f"两边岛数 {li_isl} vs {ti} 相差 <5%（岛数没变，坏在按岛缩放）")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：density_spread 有可解释的响应曲线（1/s²），莲≈岛被压到 1/10–1/20")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
