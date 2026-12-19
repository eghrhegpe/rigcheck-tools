"""内容能量账的契约：莲平涂、小春甜品店最空、芦花细节最密。"""
import os
import sys

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from diagnostics.probes import content_energy_probe as ce  # noqa: E402
from rigcheck_util import ensure_utf8_stdio
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

ROOT = os.path.join(os.path.dirname(HERE), "rigcheck-dist")


def _find(name):
    for dirpath, _, files in os.walk(ROOT):
        for f in files:
            if f == name:
                return os.path.join(dirpath, f)
    return None


def main() -> int:
    bad = []
    for name, cond in (
        ("lian_tri_atlas_animated.glb", lambda r: r["flat_area"] >= 0.25 and r["top5_energy"] <= 0.12),
        ("koharu_dessert_2k_refit_bind.glb", lambda r: r["flat_area"] >= 0.50 and r["dn_per_cm_p50"] <= 3),
        ("luhua_sym_animated.glb", lambda r: r["dn_per_cm_p50"] >= 30),
    ):
        p = _find(name)
        if not p:
            print(f"  - 跳过 {name}（盘上没有）")
            continue
        r = ce.measure(p)
        ok = r is not None and cond(r)
        print(("  ✓ " if ok else "  ✗ ") +
              f"{name[:34]} DN/cm {r['dn_per_cm_p50']} top5 {r['top5_energy']*100:.0f}% 平涂 {r['flat_area']*100:.0f}%")
        if not ok:
            bad.append(name)
    print("content_energy 全部通过" if not bad else f"content_energy 失败 {len(bad)}")
    return 1 if bad else 0


if __name__ == "__main__":
    ensure_utf8_stdio()
    raise SystemExit(emit_rc(main()))
