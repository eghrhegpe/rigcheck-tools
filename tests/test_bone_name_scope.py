# -*- coding: utf-8 -*-
"""test_bone_name_scope.py — 骨名归属判据（is_local / side_of / basename，纯 python）

    python3 _rigcheck/test_bone_name_scope.py

为什么要有（2026-12-11）：`is_local` 在第七批重构里归位时只认「家族名」和「家族名.」，
把 MMD 的指骨与扭转骨（人指１ / 親指０ / 手捩3）判成「同侧他肢」，参照模型上
异链权重从 0 直接读成 0.498——判据把好模型判红，比漏判更难查。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from rigcheck_util import basename, ensure_utf8_stdio, is_local, side_of  # noqa: E402
from core.verdict import emit_rc  # noqa: E402


def main() -> int:
    ensure_utf8_stdio()
    cases = [
        # (骨名, 侧, 区域, 期望)
        ("手首.L", "L", "hand", True),
        ("手捩3.L", "L", "hand", True),        # MMD 扭转骨：家族名+数字，没有点
        ("親指０.L", "L", "hand", True),        # 全角数字
        ("人指１.L", "L", "hand", True),
        ("中指１.L", "L", "hand", True),
        ("DEF-f_index.01.L", "L", "hand", True),
        ("手首.R", "L", "hand", False),        # 跨侧
        ("手捩3.R", "L", "hand", False),
        ("足首.L", "L", "foot", True),
        ("つま先.L", "L", "foot", True),
        ("足先EX.L", "L", "foot", True),       # 脚趾末端的 deform 骨，属本链
        ("足先EX.L", "L", "hand", False),      # 区域不混用
        ("手捩3.L", "L", "foot", False),
    ]
    bad = 0
    for name, sd, region, want in cases:
        got = is_local(name, sd, region)
        if got != want:
            bad += 1
            print(f"  [FAIL] is_local({name},{sd},{region})={got} 期望 {want}")
    print(f"is_local {len(cases) - bad}/{len(cases)}")

    names = [
        ("DEF-shin.L.001", "shin", "L"),
        ("DEF-foot.L", "foot", "L"),
        ("手首.R", "手首", "R"),
        ("手捩3.L", "手捩3", "L"),
    ]
    for n, b, s in names:
        if basename(n) != b or side_of(n) != s:
            bad += 1
            print(f"  [FAIL] {n} → basename={basename(n)!r} side={side_of(n)!r}，期望 {b!r}/{s!r}")
    print(f"basename/side_of {len(names)} 项")

    print("判词: " + ("BONESCOPE_FAIL" if bad else "BONESCOPE_OK"))
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(emit_rc(main()))
