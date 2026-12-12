# AI生成
"""test_seam_real_probe_integrity.py — 真资产缝探针的完整性契约：读数不为空、不被约定骗、不越界

**背景**：`seam_real_probe.py` 把合成件里的 τ 换成真数。这个探针本身会坏——UV 约定错、贴图没读到、
缝没配出来——而坏掉的探针最危险的不是报错，是**给出一个看起来正常的数**（例如约定反了导致
median 0.37、一致率 0.04，仍能算 z 并输出）。本测试只钉探针的完整性，不做判据判断：

1. 缝配得出来（≥100 条），否则说明 UV 图/索引解析坏了；
2. 读数在 [0, sqrt(3)]（RGB 欧氏距离上界），且 median > 0（全零说明把普通边当成了缝）；
3. 一致率 ≥0.4：多数缝本来应连续；低于它说明 UV↔贴图约定不对，此时 z 不可用；
4. τ > 0：贴图不是纯色。

**为什么只测一件**：完整表见 `python seam_real_probe.py --all`（14 件约 1 分钟）。
单件 2s，够进 selftest；选丛雨刀服——它是 6 件成品之一，路径稳定。

用法：
    python _rigcheck/test_seam_real_probe_integrity.py     # 退出码 0 = 4 条契约全过
"""
from __future__ import annotations
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio  # noqa: E402
from seam.seam_real_probe import probe, DIST  # noqa: E402
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ensure_utf8_stdio()

ASSET = DIST / "千恋万花-丛雨" / "刀服" / "绑定工作区（tripo-p2.0）" / "congyu_jindoufu_v4.glb"


def main() -> int:
    bad = []

    def check(cond: bool, msg: str) -> None:
        print(("  ✓ " if cond else "  ✗ ") + msg)
        if not cond:
            bad.append(msg)

    if not ASSET.exists():
        print(f"  ⚠ 样本缺失，跳过：{ASSET.name}")
        return 0

    r = probe(str(ASSET), max_seams=800)
    print(f"样本：{ASSET.name}")
    for k in ("faces", "seams", "median", "mad", "p95", "z3", "tau", "agree", "flip"):
        print(f"  {k:<7} {r.get(k)}")

    check(r.get("seams", 0) >= 100, f"缝数 {r.get('seams')} ≥100（UV/索引解析正常）")
    check(0 < r.get("median", 0) < 1.733 and r.get("max", 0) <= 1.733 + 1e-3,
          f"median={r.get('median'):.3f} 在 (0,√3]，max={r.get('max'):.3f} 未越界")
    check(r.get("agree", 0) >= 0.40,
          f"一致率 {r.get('agree',0):.2f} ≥0.40（UV↔贴图约定没反，z 才有意义）")
    check(r.get("tau", 0) > 0, f"τ={r.get('tau',0)*1000:.2f}e-3 > 0（贴图不是纯色）")

    if bad:
        print(f"\nFAIL：{len(bad)} 条契约不成立")
        return 1
    print("\nPASS：4 条完整性契约全过（真 GLB，约 2s）")
    return 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
