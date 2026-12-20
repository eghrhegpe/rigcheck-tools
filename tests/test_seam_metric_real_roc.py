# AI生成
"""test_seam_metric_real_roc.py — 真纹理上的判别力：用「注入」造正样本，量出 AUC 与闸门代价

**为什么需要注入**：真资产没有缺陷标签，AUC 无从算起。合成件里能造标签，但纹理统计是假的。
这里在**真贴图上做指标级注入**：把同一批缝的 B 侧颜色换成同一张贴图里随机位置的颜色
（等价于"这块面贴错了"的观感缺陷），A 侧不动。干净集 = 原始评分（假定绝大多数缝无缺陷），
正样本 = 注入后的评分。于是 ROC 在真纹理统计上可算。

**三条要量的事**：
1. **判别力归谁**：RGB 欧氏距离（raw） vs 除以局部纹理梯度（loc）。任何单调变换都不改 AUC，
   所以"换零分布/换 z"不可能是判别力的来源，只有换打分函数才可能；
2. **闸门代价**：阈值取干净集 99 分位时，注入缺陷的检出率（TPR）与干净集的误报（恒 1%）；
3. **污染敏感性**：若干净集里混进 5% 缺陷，再从污染集取 99 分位当阈值，误报会涨到多少
   （参数化零分布 z 与分位闸在这件事上的差别）。

已知结论（14 件实测，本测试只钉方向）：
  AUC raw 0.93–1.00（中位 0.98）、loc 略低；TPR@1% 0.24–0.98（随资产缝卫生度变化）；
  5% 污染下误报 0–4%（大资产），n<50 的小几何不稳（0.09–0.25）。
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import _tex, sample_bilinear, probe, DIST  # noqa: E402
from seam.seam_index import seam_pairs_fast  # noqa: E402

import numpy as np  # noqa: E402

ensure_utf8_stdio()

ASSETS = [
    DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb",
    DIST / "千恋万花-朝武芳乃" / "制服" / "绑定工作区（tripo-p2.0）" / "fangnai_sym_animated.glb",
    DIST / "千恋万花-常陆茉子" / "制服" / "绑定工作区（tripo-p2.0）" / "matsuri_tripo_animated.glb",
]
N = 800
FLIPS = ((False, False), (True, False), (False, True), (True, True))


def _auc(pos: np.ndarray, neg: np.ndarray) -> float:
    """AUC = P(pos > neg)，秩和法；pos 越大越异常。"""
    allv = np.r_[pos, neg]
    r = allv.argsort().argsort() + 1
    return float((r[:len(pos)].sum() - len(pos) * (len(pos) + 1) / 2) / (len(pos) * len(neg)))


def _grad_map(tex: np.ndarray, k: int = 5) -> np.ndarray:
    d = np.zeros(tex.shape[:2], np.float32)
    d[:, :-1] += np.abs(tex[:, :-1] - tex[:, 1:]).mean(2)
    d[:-1, :] += np.abs(tex[:-1, :] - tex[1:, :]).mean(2)
    p = k // 2
    c = np.pad(d, ((p, p), (p, p)), mode="edge").cumsum(0).cumsum(1)
    c = np.pad(c, ((1, 0), (1, 0)))
    return (c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]) / (k * k)


def run_one(path: Path) -> list[dict]:
    import trimesh
    sc = trimesh.load(str(path), process=False)
    out = []
    for g in sc.geometry.values():
        uv = getattr(g.visual, "uv", None)
        if uv is None or len(g.faces) == 0:
            continue
        tex = _tex(g, 2048)
        if tex is None:
            continue
        pairs = seam_pairs_fast(g.vertices, g.faces, np.asarray(uv), N, np.random.default_rng(3))
        if len(pairs) < 50:
            continue

        def sample(P, flip, tex_):
            Q = P.copy()
            if flip[0]:
                Q[:, [0, 2]] = 1 - Q[:, [0, 2]]
            if flip[1]:
                Q[:, [1, 3]] = 1 - Q[:, [1, 3]]
            return sample_bilinear(tex_, Q[:, 0], Q[:, 1]), sample_bilinear(tex_, Q[:, 2], Q[:, 3])

        best_flip = None
        for f in FLIPS:
            ca, cb = sample(pairs, f, tex)
            score = float(np.median(np.linalg.norm(ca - cb, axis=1)))
            if best_flip is None or score < best_flip[0]:
                best_flip = (score, f)
        flip = best_flip[1]
        cA, cB = sample(pairs, flip, tex)
        s = np.linalg.norm(cA - cB, axis=1)

        Q = pairs.copy()
        if flip[0]:
            Q[:, [0, 2]] = 1 - Q[:, [0, 2]]
        if flip[1]:
            Q[:, [1, 3]] = 1 - Q[:, [1, 3]]
        gA = sample_bilinear(_grad_map(tex)[..., None], Q[:, 0], Q[:, 1])[:, 0] + 1e-3

        rng = np.random.default_rng(5)
        cf = sample_bilinear(tex, rng.random(len(s)), rng.random(len(s)))
        sp = np.linalg.norm(cA - cf, axis=1)

        thr = float(np.percentile(s, 99))
        mix = np.r_[s, sp[: max(1, int(0.05 * len(s)))]]
        thr_c = float(np.percentile(mix, 99))
        out.append(dict(
            n=len(s), auc_raw=_auc(sp, s), auc_loc=_auc(sp / gA, s / gA),
            tpr=float((sp > thr).mean()), fpr_pollute=float((s > thr_c).mean()),
        ))
        del tex
    return out


def main() -> int:
    bad = []
    rows = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    for p in ASSETS:
        if not p.exists():
            print(f"  ⚠ 样本缺失，跳过：{p.name}")
            continue
        rs = run_one(p)
        for r in rs:
            rows.append(r)
            print(f"  {p.name[:26]:<26} n={r['n']:>4} AUC raw {r['auc_raw']:.3f} / loc {r['auc_loc']:.3f}"
                  f"  TPR@1% {r['tpr']:.3f}  FPR(5%污染) {r['fpr_pollute']:.3f}")
    if not rows:
        print("  ⚠ 无可用样本，跳过")
        return 0

    big = [r for r in rows if r["n"] >= 300]
    if big:
        med = float(np.median([r["auc_raw"] for r in big]))
        check(med >= 0.90, f"raw AUC 中位 {med:.3f} ≥0.90（颜色通道在真纹理上确有判别力）")
        d = float(np.median([r["auc_loc"] - r["auc_raw"] for r in big]))
        check(d <= 0.03, f"局部梯度归一化相对 raw 的 AUC 差 {d:+.3f} ≤0.03（不优于 raw）")
        check(float(np.mean([r["tpr"] for r in big])) >= 0.20,
              f"1% 分位闸平均检出 {np.mean([r['tpr'] for r in big]):.2f} ≥0.20（闸不是空的）")
        check(max(r["fpr_pollute"] for r in big) <= 0.06,
              f"5% 污染下最大误报 {max(r['fpr_pollute'] for r in big):.3f} ≤0.06（分位闸抗污染）")
    small = [r for r in rows if r["n"] < 300]
    if small:
        print(f"  ⚠ 小几何 n<300 共 {len(small)} 个：分位闸不稳定（误报可达 {max(r['fpr_pollute'] for r in small):.0%}），不可当结论")

    if bad:
        print(f"\nFAIL：{len(bad)} 条不成立")
        return 1
    print("\nPASS：真纹理上 raw 颜色通道有判别力，局部归一化未加分，分位闸抗污染")
    return 0


if __name__ == "__main__":
    sys.exit(main())
