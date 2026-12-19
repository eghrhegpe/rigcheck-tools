# -*- coding: utf-8 -*-
"""toollint 宿主分叉判据的双模例外（2026-12-11）。

口径：`runner="py"` 说的是**外层进程**不开 Blender。一个脚本自己
`subprocess.run([BLENDER, "-b", "--python-exit-code", "1", "-P", __file__, "--", "--facts"])` 把同一文件交给 Blender
跑内部模式，`import bpy` 只在那台里执行——这是合法双模，不是声明分叉。

反过来必须守住：**缺这处 spawn 就得照样报**，所以例外判据是结构的（AST 里同时有
`subprocess.*` 调用、`-P` 常量、`__file__` 引用），不是名单。
"""
import pathlib
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import toollint  # noqa: E402

DUAL = '''import subprocess, sys, os
def collect(blend):
    import bpy
    return {}
def main():
    p = subprocess.run(["/opt/blender", "-b", "--python-exit-code", "1", "-P", os.path.abspath(__file__),  # noqa: B2  夹具内容
                        "--", "x.blend", "--facts"], capture_output=True, text=True)
    return p
'''


def _w(text):
    d = pathlib.Path(tempfile.mkdtemp())
    f = d / "probe.py"
    f.write_text(text, encoding="utf-8")
    return f


def case_dual_detected():
    """spawn + `-P` + `__file__` 三件齐 → 判双模。"""
    return toollint._self_spawns_blender(_w(DUAL)) is True


def case_no_spawn_is_fork():
    """碰 bpy 但没有 spawn → 不是双模（此路必须保持「报分叉」）。"""
    f = _w("def collect(b):\n    import bpy\n    return bpy\n")
    return toollint._self_spawns_blender(f) is False


def case_spawn_without_p_flag():
    """起了子进程但没 `-P`（比如只是 `-b file.blend`）→ 不算双模。"""
    f = _w('import subprocess\ndef go():\n    subprocess.run(["blender", "-b", __file__])\n')
    return toollint._self_spawns_blender(f) is False


def case_foreign_file_not_dual():
    """`-P` 但我传的是别人的文件、不传 `__file__` → 不算双模（避免「起了 Blender」就豁免）。"""
    f = _w('import subprocess\ndef go():\n    subprocess.run(["blender", "-b", "--python-exit-code", "1", "-P", "pose_canonical.py"])\n')
    return toollint._self_spawns_blender(f) is False


def case_list_into_var():
    """`cmd = [...-P, __file__]` 再 `subprocess.run(cmd)` —— 分两行也要认（hair_wind_test 实测漏判）。"""
    f = _w('import subprocess, os\ncmd = ["blender", "-b", "-P", os.path.abspath(__file__), "--"]\n'
           'def go():\n    subprocess.run(cmd)\n')
    return toollint._self_spawns_blender(f) is True


def case_helper_self_detected():
    """run_capture(blender_argv(..., __file__)) 统一写法仍判双模。"""
    f = _w('from proc_io import run_capture\nfrom blender_path import blender_argv\nimport os\n'
           'def go():\n    return run_capture(blender_argv("blender", os.path.abspath(__file__), "--facts"))\n')
    return toollint._self_spawns_blender(f) is True


def case_helper_attribute_self_detected():
    """blender_path.blender_argv(... __file__) 属性调用也判双模。"""
    f = _w('import blender_path\nfrom proc_io import run_capture\nimport os\n'
           'def go():\n    return run_capture(blender_path.blender_argv("blender", os.path.abspath(__file__), "x"))\n')
    return toollint._self_spawns_blender(f) is True


def case_helper_foreign_not_dual():
    """blender_argv 传的是别人的脚本 → 不算双模。"""
    f = _w('from proc_io import run_capture\nfrom blender_path import blender_argv\n'
           'def go():\n    return run_capture(blender_argv("blender", "pose_canonical.py", "x"))\n')
    return toollint._self_spawns_blender(f) is False


def case_real_coverage_lian():
    """真件：tools/geometry/coverage_lian.py 就是双模（现走 run_capture(blender_path.blender_argv(...))）。"""
    return toollint._self_spawns_blender(HERE / "tools/geometry/coverage_lian.py") is True


def case_tree_no_dual_mismatch():
    """整树判定：coverage_lian 不再出现在分叉名单里。"""
    mis, _undecl, _n = toollint.check_blender_dep(HERE)
    return not [m for m in mis if m[0] == "coverage_lian"]


CASES = [("双模三件齐 → 判双模", case_dual_detected),
         ("碰 bpy 无 spawn → 仍判分叉", case_no_spawn_is_fork),
         ("有 spawn 无 -P → 不算双模", case_spawn_without_p_flag),
         ("-P 传别人文件 → 不算双模", case_foreign_file_not_dual),
         ("列表存变量再 run → 判双模", case_list_into_var),
         ("run_capture(blender_argv(__file__)) → 双模", case_helper_self_detected),
         ("blender_path.blender_argv(__file__) → 双模", case_helper_attribute_self_detected),
         ("blender_argv 传别人脚本 → 不算双模", case_helper_foreign_not_dual),
         ("真件 coverage_lian → 双模", case_real_coverage_lian),
         ("整树分叉名单不含 coverage_lian", case_tree_no_dual_mismatch)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("toollint dual-host 判据 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    sys.exit(1 if bad else 0)
