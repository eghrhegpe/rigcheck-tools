# AI生成
"""test_seam_scale_budget.py — 大规模扫描的成本预算契约：贴图工作分辨率决定时间与内存

**为什么**：全表原生分辨率跑 14 件要 141s、峰值 2.4GB（8K float32 单张 805MB，
一件三张 8K 就顶到 swap）。降采样到 2048 后 3 进程 7.5s——**18.8×**。
但这是有代价的：读数会漂（8K 全 vs 2048：τ 1.31e-3→3.92e-3、一致率 .62→.55）。
所以预算必须是"显式模式"，不是悄悄降采样：

1. 2K 工作分辨率解码 ≤0.6s，且 float 峰值 ≤64MB（并行 3 进程才敢开）；
2. 单件（含解码）总时长 ≤2s，否则全表扫描没有可行性；
3. 记下原生字节数预算：8K 原生 = 805MB，是 2048 的 16 倍——并行数乘以它就会 OOM。

用法：
    python _rigcheck/test_seam_scale_budget.py           # 约 3s
    python _rigcheck/test_seam_scale_budget.py --full    # 另验证原生解码确实 ≥3s（约 5s / 800MB）
"""
from __future__ import annotations
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import _tex, probe, DIST  # noqa: E402

ensure_utf8_stdio()

ASSET = DIST / "千恋万花-鞍马小春" / "私服" / "绑定工作区（obj-8K 重绑）" / "bind_koharu_obj8k.glb"


def main(argv=None) -> int:
    import trimesh
    argv = argv or sys.argv[1:]
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    if not ASSET.exists():
        print(f"  ⚠ 样本缺失，跳过：{ASSET.name}")
        return 0
    sc = trimesh.load(str(ASSET), process=False)
    g = list(sc.geometry.values())[0]
    native = max(g.visual.material.baseColorTexture.size)
    native_mb = native * native * 3 * 4 / 1e6
    print(f"样本：{ASSET.name}（原生 {native}px，float32 预算 {native_mb:.0f}MB）")

    t0 = time.time()
    tex = _tex(g, 2048)
    dt = time.time() - t0
    mb = tex.nbytes / 1e6
    print(f"  2048 解码 {dt*1000:.0f}ms，float 峰值 {mb:.0f}MB，{tex.shape[:2]}")
    check(dt <= 0.6, f"2048 解码 {dt*1000:.0f}ms ≤600ms（3 进程并行才可行）")
    check(mb <= 64, f"float 峰值 {mb:.0f}MB ≤64MB")
    check(native_mb / mb >= 8, f"原生/2048 内存比 {native_mb/mb:.0f}× ≥8×（并行数要按这个算）")
    from seam.seam_real_probe import texture_tau
    tau = texture_tau(tex)
    print(f"  τ={tau*1000:.2f}e-3（1 LSB = 3.92e-3）")
    check(tau <= 2 / 255, f"2K 工作分辨率下 τ={tau*1000:.2f}e-3 撞 1 LSB 地板（≤2/255），不能当内容分母")
    del tex

    tm = {}
    t0 = time.time()
    probe(str(ASSET), max_seams=1200, max_tex=2048, timing=tm)
    whole = time.time() - t0
    print(f"  单件总时长 {whole*1000:.0f}ms（解 {tm.get('decode_ms',0):.0f} / 缝 {tm.get('enum_ms',0):.0f}）")
    check(whole <= 2.0, f"单件 {whole:.2f}s ≤2s（全表 14 件可扫）")

    if "--full" in argv:
        sc2 = trimesh.load(str(ASSET), process=False)      # 必须重载：draft 就地改图，不可逆
        g2 = list(sc2.geometry.values())[0]
        t0 = time.time()
        t_full = _tex(g2, 0)
        dt_full = time.time() - t0
        print(f"  原生解码 {dt_full*1000:.0f}ms / {t_full.nbytes/1e6:.0f}MB（对照）")
        check(dt_full >= 3.0, f"原生解码 {dt_full:.1f}s ≥3s（降采样确有必要）")
        check(dt_full / dt >= 3.0, f"提速 {dt_full/dt:.1f}× ≥3×")
        del t_full

    if bad:
        print(f"\nFAIL：{len(bad)} 条预算不成立")
        return 1
    print("\nPASS：成本预算成立（2K 工作分辨率 + 并行 3 是本机可行档）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
