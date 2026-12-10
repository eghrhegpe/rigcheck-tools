# -*- coding: utf-8 -*-
"""命令行取参的单一实现。

本仓统一契约：`script.py -- <input...> [--key value ...]`。`--` 之后才是本脚本的参数，
Blender 自己的 `-b -P` 一律在前面。这里只放"读 `--` 之后那段"的两个原子动作；
具体怎么解释参数（位置参数几个、要不要默认值）仍归各脚本，不进 core。
"""
import sys as _sys


def payload(argv=None):
    """`--` 之后的参数列表；没有 `--` 时为空。"""
    a = list(_sys.argv if argv is None else argv)
    return a[a.index("--") + 1:] if "--" in a else []


def kv_opts(argv=None):
    """成对的 `--key value` → `{key: value}`（键去前导 `-`）。

    只吃成对参数：落单的最后一个（奇数长度）**丢弃**，不报错——历史行为，改它会
    让老调用从"静默忽略"变成"抛异常"。值一律是原始字符串，转 int/float 由调用方做。
    """
    a = payload(argv)
    kv = {}
    for i in range(0, len(a) - 1, 2):
        kv[a[i].lstrip("-")] = a[i + 1]
    return kv
