#!/usr/bin/env python3
"""blender_shim.py — 让 `run.py` 的 blender 脚本族在「只有 bpy、没有 blender 可执行文件」的机器上跑。

    RIGCHECK_BLENDER=/abs/_rigcheck/blender_shim.py  python3 _rigcheck/run.py views --blend x.blend ...

为什么存在（2026-12-06）：本机装的是 bpy 5.3（pip 包），没有 Blender 安装目录，
`blender_path.find()` 直接抛错 → `run.py views / shots / bindgate` 全部够不着。
实测 `bpy.ops.wm.open_mainfile()` 在 bpy 下可用，所以把
`blender -b [x.blend] --python-exit-code 2 --python S -- args`
翻译成「开 blend → runpy 跑 S → 异常按 --python-exit-code 退出」即可。

支持的 Blender 参数子集（够 run_blender 用即可，其余忽略并告警）：
  -b  [file.blend]   --python-exit-code N   --python SCRIPT   -- args...
"""
import os
import runpy
import sys


def main():
    argv = sys.argv[1:]
    blend = None
    script = None
    exit_code = None
    tail = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "-b":
            nxt = argv[i + 1] if i + 1 < len(argv) else ""
            if nxt and not nxt.startswith("-"):
                blend, i = nxt, i + 2
            else:
                i += 1
            continue
        if a == "--python":
            script, i = argv[i + 1], i + 2
            continue
        if a == "--python-exit-code":
            exit_code, i = int(argv[i + 1]), i + 2
            continue
        if a == "--":
            tail = argv[i + 1:]
            break
        i += 1  # 未识别的参数（-noaudio / --factory-startup …）直接跳过

    if not script:
        print("blender_shim: 缺少 --python", file=sys.stderr)
        return 2

    try:
        import bpy
    except ImportError:
        # 直接经由 /usr/bin/env 启动时可能落到无 bpy 的 python；按约定换到
        # BPY_PYTHON 或 ~/bpyenv/bin/python 重新执行（换机/换 HOME 不再靠 shebang 写死）。
        alt = os.environ.get("BPY_PYTHON") or os.path.expanduser("~/bpyenv/bin/python")
        if alt and os.path.exists(alt) and os.path.realpath(alt) != os.path.realpath(sys.executable):
            os.execv(alt, [alt, os.path.abspath(__file__), *sys.argv[1:]])
        raise
    if blend:
        bpy.ops.wm.open_mainfile(filepath=os.path.abspath(blend))
    # 脚本一律按「Blender 里那样」给 sys.argv：脚本名 + -- + 业务参数
    sys.argv = [script, "--"] + tail
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        return int(e.code or 0)
    except BaseException:
        import traceback
        traceback.print_exc()
        return exit_code if exit_code is not None else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
