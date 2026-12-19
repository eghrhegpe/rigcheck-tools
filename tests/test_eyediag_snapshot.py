# AI生成
"""test_eyediag_snapshot.py — 真件快照回归（默认跳过，起 Blender 约 40s）。

用途：判据管住了（test_eyediag_core），但"量本身漂没漂"没人拦。这个测试钉一组
**同一口径下的读数快照**：件数、每件深度区间、骨旋转 px、平移 mm。口径或实现一动，
数值就会偏，测试当场报出偏了多少。

怎么用（默认不跑，避免拖慢 selftest）：
    EYEDIAG_BLEND=<工作件.blend> EYEDIAG_GOLDEN=<golden.json> \
    python _rigcheck/test_eyediag_snapshot.py

生成 golden（首次或口径有意变更时）：
    python _rigcheck/run.py eyediag --blend <blend> --out <golden.json>

容差为什么是这几个数（写死，改要写理由）：
  - 深度 ±0.5mm：最近顶点口径本身有 ~1mm 量级保守性，再紧就是测抖动不是测漂移
  - 旋转 px ±2：20° 下 6mm 级位移，2px ≈ 0.6mm
  - 平移 mm ±0.1：数值位移，本应几乎不动
  - 件数/骨架名/判词：必须**逐字相同**，变了就是结构变了
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
ROOT = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import rigcheck_util  # noqa: E402
rigcheck_util.ensure_utf8_stdio()

TOL = {"gap_mm": 0.5, "move_px": 2.0, "shift_mm": 0.1}


def _load(p) -> dict:
    return json.loads(Path(p).read_text(encoding="utf-8"))


def main() -> int:
    blend = os.environ.get("EYEDIAG_BLEND", "")
    golden = os.environ.get("EYEDIAG_GOLDEN", "")
    if not (blend and golden):
        print("跳过（不算通过）：未给 EYEDIAG_BLEND / EYEDIAG_GOLDEN（快照回归默认不跑）")
        return 0
    if not (Path(blend).is_file() and Path(golden).is_file()):
        print(f"跳过（不算通过）：件不存在 blend={blend} golden={golden}")
        return 0

    with tempfile.TemporaryDirectory() as td:
        out = Path(td) / "now.json"
        cmd = [sys.executable, str(HERE / "run.py"), "eyediag",
               "--blend", blend, "--out", str(out)]
        p = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=300)
        if not out.is_file():
            print(f"× 没产出读数：rc={p.returncode}\n{p.stdout[-600:]}\n{p.stderr[-600:]}")
            return 1
        now = _load(out)
    gold = _load(golden)

    bad = []
    for k in ("verdict", "ok"):
        if now.get(k) != gold.get(k):
            bad.append(f"{k}: {gold.get(k)!r} → {now.get(k)!r}")
    gs, ns = gold.get("stats") or {}, now.get("stats") or {}
    for k in ("head", "armature", "parts"):
        if gs.get(k) != ns.get(k):
            bad.append(f"stats.{k}: {gs.get(k)!r} → {ns.get(k)!r}")

    grows = {r["part"]: r for r in gold.get("readings") or []}
    nrows = {r["part"]: r for r in now.get("readings") or []}
    if set(grows) != set(nrows):
        bad.append(f"件集合变了：{sorted(grows)} → {sorted(nrows)}")
    for name in sorted(set(grows) & set(nrows)):
        g, n = grows[name], nrows[name]
        for key, tol in (("gap_min", TOL["gap_mm"]), ("gap_max", TOL["gap_mm"]),
                         ("gap_mean", TOL["gap_mm"]), ("shift_mm", TOL["shift_mm"]),
                         ("bone_move_px", TOL["move_px"]),
                         ("cover", 0.02)):
            gv, nv = g.get(key), n.get(key)
            if key == "cover" and (gv is None or nv is None):
                continue   # 没渲图就没有覆盖量，跳过而不是判漂
            if gv is None or nv is None:
                if gv != nv:
                    bad.append(f"{name}.{key}: {gv} → {nv}")
                continue
            d = abs(float(nv) - float(gv))
            if d > tol:
                bad.append(f"{name}.{key}: {gv} → {nv}（Δ{d:.2f} > {tol}）")

    if bad:
        print("× 快照漂移：")
        for b in bad:
            print("   -", b)
        return 1
    print(f"eyediag 快照回归 OK（件 {len(nrows)}，判词 {now.get('verdict')}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
