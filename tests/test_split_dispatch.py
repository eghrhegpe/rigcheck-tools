# -*- coding: utf-8 -*-
"""test_split_dispatch.py — 整模拆件策略单一决策点（纯 python，无需 Blender）

    python3 tests/test_split_dispatch.py

钉住：
  1. choose_mode：最大壳 ≥50% → zones（单壳），否则 shells；
  2. split_inprocess：auto 先 zone_split，被守卫挡回 rc=2 再 part_split；被挡回时不留输出；
  3. 防回潮：bind_flow.py / run.py 都引 split_dispatch，不再各自直调 zone_split/part_split。
"""
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from split import split_dispatch  # noqa: E402

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  ok  " + name)
    else:
        FAIL += 1
        print("  FAIL " + name + (" :: " + str(detail) if detail else ""))


def _install_fakes(zone_rc=2, shell_rc=0):
    """假 zone_split / part.part_split 模块：记录调用顺序，按设定 rc 行事。"""
    calls = []

    zm = types.ModuleType("tools.part.zone_split")

    def zmain(argv):
        calls.append(("zone_split", list(argv)))
        if zone_rc == 0:
            out = argv[argv.index("--out") + 1]
            Path(out).write_text("x")
        return zone_rc

    zm.main = zmain
    tm = types.ModuleType("tools")
    tm.__path__ = []
    tpm = types.ModuleType("tools.part")
    tpm.__path__ = []
    tm.part = tpm
    tpm.zone_split = zm
    sys.modules["tools"] = tm
    sys.modules["tools.part"] = tpm
    sys.modules["tools.part.zone_split"] = zm
    # zone_split 唯一实现已下沉 core（2026-12-20）：split_dispatch 改从 core 取，桩同步注入 core
    import core as _core_pkg
    _core_pkg.zone_split = zm
    sys.modules["core.zone_split"] = zm
    pm = types.ModuleType("part")
    psm = types.ModuleType("part.part_split")

    def pmain(argv):
        calls.append(("part_split", list(argv)))
        if shell_rc == 0:
            out = argv[argv.index("--out") + 1]
            Path(out).write_text("x")
        return shell_rc

    psm.main = pmain
    psm.PART_SPLIT_REV = 2
    pm.part_split = psm
    # split_dispatch 现按 tools.part 导 part_split（ddc455fa 归位）：假包同步挂上子模块
    tpm.part_split = psm
    sys.modules["tools.part.part_split"] = psm
    import tools.part as tp
    tp.zone_split = zm
    sys.modules["tools.part.zone_split"] = zm
    sys.modules["part"] = pm
    sys.modules["part.part_split"] = psm
    # part_split 唯一实现同样已下沉 core：split_dispatch 从 core 取，桩同步注入 core
    _core_pkg.part_split = psm
    sys.modules["core.part_split"] = psm
    return calls


def main() -> int:
    check("单壳(100/102) → zones", split_dispatch.choose_mode([100, 1, 1]) == "zones")
    check("多壳(40/30/30) → shells", split_dispatch.choose_mode([40, 30, 30]) == "shells")
    check("恰好 50% 归 zones（与 zone_split 守卫 >= 同口径）",
          split_dispatch.choose_mode([50, 50]) == "zones")
    check("空输入 → shells", split_dispatch.choose_mode([]) == "shells")

    with tempfile.TemporaryDirectory() as tmp:
        out = str(Path(tmp) / "parts.blend")
        # ① 单壳：zone_split 成功 → 不进 part_split
        calls = _install_fakes(zone_rc=0)
        rc, tool = split_dispatch.split_inprocess(out, out_json=str(Path(tmp) / "z.json"))
        check("zone 成功 → rc0/tool=zone_split", (rc, tool) == (0, "zone_split"), (rc, tool))
        check("zone 成功时不再调 part_split", [c[0] for c in calls] == ["zone_split"], calls)

        # ② 多壳：zone_split 被守卫挡回 rc=2 → 自动 part_split；挡回期间不产文件
        Path(out).unlink(missing_ok=True)
        calls = _install_fakes(zone_rc=2, shell_rc=0)
        rc, tool = split_dispatch.split_inprocess(out, hair_chain="DEF-hair", segments=3)
        check("zone rc=2 → 回退 part_split 成功", (rc, tool) == (0, "part_split"), (rc, tool))
        check("调用顺序 zone→shell", [c[0] for c in calls] == ["zone_split", "part_split"], calls)
        pa = [c[1] for c in calls if c[0] == "part_split"][0]
        check("hair-chain/segments 透传给 part_split",
              "--hair-chain" in pa and "DEF-hair" in pa and "3" in pa, pa)

        # ③ zone 非 2 的失败（真错）不吞、不回退
        Path(out).unlink(missing_ok=True)
        calls = _install_fakes(zone_rc=1, shell_rc=0)
        rc, tool = split_dispatch.split_inprocess(out)
        check("zone rc=1 → 直接失败不回退", (rc, tool) == (1, "zone_split") and len(calls) == 1,
              (rc, tool, calls))

    # 防回潮：两编排都只走 dispatcher
    bf = (ROOT / "bind" / "bind_flow.py").read_text(encoding="utf-8")
    bc = (ROOT / "workflows" / "binding" / "bindchain.py").read_text(encoding="utf-8")
    check("bind_flow 走 split_dispatch.split_inprocess", "split_dispatch.split_inprocess(" in bf)
    check("bind_flow 不再直调 part_split.main", "part_split.main(" not in bf)
    check("bind_flow 不再直调 zone_split", "zone_split.main(" not in bf)
    check("bindchain 走 split_dispatch.run_via_blender",
          "split_dispatch.run_via_blender(" in bc)
    check("bindchain 不再自带 try_split 副本", "def try_split(script, out, extra):" not in bc)

    print("split_dispatch 判据 %d/%d %s" % (PASS, PASS + FAIL, "全过" if not FAIL else "有失败"))
    return 1 if FAIL else 0


if __name__ == "__main__":
    raise SystemExit(main())