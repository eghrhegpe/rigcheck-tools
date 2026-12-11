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


def opt(argv, name, default=None, cast=None, eq=False):
    """从参数列表取一个开关的值；没给就用 `default`。

    `eq=False`（默认）认 `name value` 两段式，也是全仓最多的写法；
    `eq=True` 认 `name=value` 一段式（skirt 族那批）。

    两处刻意的历史行为，不改：
    - `name` 出现在**末尾且没有值**时返回 `default`，不抛 IndexError
      （`ik_shot.py` 的注释记着：早期版本会崩掉整批渲染）；
    - `cast` 缺省时按 `type(default)` 转；`default is None` 则原样返回字符串，
      因为 None 的 type 是 NoneType，调不动。
    """
    a = list(argv)
    if eq:
        pre = name if name.endswith("=") else name + "="
        for x in a:
            if x.startswith(pre):
                v = x[len(pre):]
                return (cast or str)(v) if cast else (type(default)(v) if default is not None else v)
        return default
    if name not in a:
        return default
    i = a.index(name) + 1
    if i >= len(a):
        return default
    v = a[i]
    if cast:
        return cast(v)
    return type(default)(v) if default is not None else v


def opt_in(argv, eq=False):
    """把 `argv` 绑进一个 `opt(name, default)` ：模块级常量的常见形态。

    用法：`opt = cli.opt_in(argv)`，一处一行，替掉每个脚本各自抄的那八行。
    """
    def _opt(name, default=None, cast=None):
        return opt(argv, name, default, cast=cast, eq=eq)
    return _opt


def exit_calls(tree):
    """AST 里所有「进程出口」节点：`sys.exit(...)` 与 `raise SystemExit(...)`。

    静态检查用（判定某脚本会不会自己退出），不执行代码。
    """
    import ast as _ast
    out = []
    for n in _ast.walk(tree):
        if (isinstance(n, _ast.Call) and isinstance(n.func, _ast.Attribute)
                and n.func.attr == "exit" and isinstance(n.func.value, _ast.Name)
                and n.func.value.id == "sys"):
            out.append(n)
        elif (isinstance(n, _ast.Raise) and isinstance(n.exc, _ast.Call)
              and getattr(n.exc.func, "id", "") == "SystemExit"):
            out.append(n)
    return out


def parse_range(s, default):
    """`"lo,hi,step"` → 等距列表（含两端）；空串/坏值/step≤0/hi<lo 一律退回 `default`。

    `default` 也是三元组 `(lo, hi, step)`。这是"扫掠区间"的唯一解析口径：
    曾经 `pose_sweep` / `bind_gate` 各写一份，且都默认"坏值不报错、静默用默认"——
    静默是有意的：扫掠是探索工具，参数打错不该中断一次已经跑了几分钟的扫描。
    """
    try:
        lo, hi, step = [float(x) for x in str(s).split(",")]
    except (TypeError, ValueError):
        lo, hi, step = default
    if step <= 0 or hi < lo:
        lo, hi, step = default
    n = int(round((hi - lo) / step))
    return [lo + i * step for i in range(n + 1)]
