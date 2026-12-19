# -*- coding: utf-8 -*-
"""anim_probe_nonla.py — 旧版兼容入口，委托 anim_probe（真实动作逐帧形变标准入口）。

历史：本文件原先复制了一份不读 NLA 的旧采样实现，与 anim_probe.py 分叉。
现保留文件仅为兼容旧调用命令，实际逻辑/输出 schema（含 edge_summary、tool_rev、
--status）统一由 anim_probe.main 提供，不再平行维护第二套测量代码。
"""
import os as _os
import sys as _sys

_sys.path.insert(0, _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))))
_sys.path.insert(0, _os.path.dirname(_os.path.abspath(__file__)))


def opts():
    """兼容旧测试/调用：保留 kv_opts 解析函数名。"""
    from core.cli import kv_opts
    return kv_opts()


def main():
    from anim_probe import main as probe_main
    return probe_main()


if __name__ == "__main__":
    _sys.exit(main())
