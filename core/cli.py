# -*- coding: utf-8 -*-
"""命令行取参的单一实现。

本仓统一契约：`script.py -- <input...> [--key value ...]`。`--` 之后才是本脚本的参数，
Blender 自己的 `-b -P` 一律在前面。这里只放"读 `--` 之后那段"的两个原子动作；
具体怎么解释参数（位置参数几个、要不要默认值）仍归各脚本，不进 core。
"""
import sys as _sys


def require_input_file(path, label="输入文件", *, allow_empty=False):
    """输入文件存在性/非空校验：失败打印一行并返回 False，调用方回 rc=2（不抛 traceback）。"""
    from pathlib import Path
    p = Path(path)
    if not p.is_file():
        print(f"× {label}不存在或不是文件：{path}", file=_sys.stderr)
        return False
    if not allow_empty and p.stat().st_size == 0:
        print(f"× {label}为空：{path}", file=_sys.stderr)
        return False
    return True


def require_input_dir(path, label="输入目录"):
    """输入目录存在性校验：失败打印一行并返回 False。"""
    from pathlib import Path
    if not Path(path).is_dir():
        print(f"× {label}不存在或不是目录：{path}", file=_sys.stderr)
        return False
    return True


def payload(argv=None):
    """`--` 之后的参数列表；没有 `--` 时为空。"""
    a = list(_sys.argv if argv is None else argv)
    return a[a.index("--") + 1:] if "--" in a else []


def fail(msg, code=2):
    """业务拒绝的统一出口：消息进 stderr，退出码默认 2（fail-closed）。

    `run.py` 只把 rc≥2 当失败；`raise SystemExit("msg")` 的退出码是 1，会被当软失败放行。
    """
    print(msg, file=_sys.stderr)
    raise SystemExit(code)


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


def _bail(msg, tok, to_stderr, code=None):
    """旧手写版的三种报错口径，逐字保留：
    `SystemExit("文案")` / `stderr + SystemExit(2)` / `stderr 打一句 + SystemExit(2)`。"""
    import sys as _sys
    if isinstance(msg, str):
        msg = msg.format(tok) if tok is not None else msg
    if to_stderr:
        print(msg if isinstance(msg, str) else f"exit {msg}", file=_sys.stderr)
    raise SystemExit(msg if code is None else code)


def spec(argv=None, *, defaults, casts=None, flags=None, options=None,
         strict=False, unknown_msg="unknown arg: {}", unknown_stderr=False, unknown_code=None,
         required=(), require_msg=None, require_stderr=False, require_code=None):
    """声明式取参：把「一串 if argv[i] == '--x'」压成一张表。

    2026-12-12 普查：`parse_argv` 在本仓根级有 **18 份**，其中 16 份结构与同一份逐字近似
    ——同一个 while + if 链抄了 16 遍。抄出来的不只是行数，是**同一个 bug 抄了 16 遍**：
    末尾落单的 `--out`（没有值）在 16 份里全都 `IndexError`，只能靠入口的 exit_cli 兜成 rc=2。

    defaults : {key: 默认值}；值的类型就是该 key 的 cast（int/float/str）
    casts    : {key: int|float|str}，覆盖默认推断
    flags    : {token: (key, value)}，一段式开关（`--dry` / `--no-normalize`）
    options  : {token: key}，取值项的白名单。不给时只有「非 bool 的 key 与 token 同名」才算
               取值项——与旧手写版的严格度一致：`--bbone_off` 在旧版是"不认识的 token"
               （旧版认的是 `--bbone-off`），必须被静默跳过，不能因为 key 存在就吃下去。

    strict   : 不认识的 token 不再静默跳过，而是 `SystemExit(unknown_msg.format(tok))`。
               `unknown_msg` 给 int 时按退出码处理（`SystemExit(2)`）；`unknown_stderr=True`
               先把消息打到 stderr——旧手写版两种口径都有，这里**逐字保留**，不统一。
    required : 解析完必须为真的 key；假值则同样走 `require_msg` / `require_stderr`。

    与旧手写版逐字一致的行为（有 golden 样本钉住）：
      - 只读 `--` 之后那段；不认识的 token 默认静默跳过；同名 key 后者覆盖前者。
    唯一**刻意改进**：值落单在末尾时保留默认值，不再 IndexError。
    """
    a = payload(argv)
    out = dict(defaults)
    casts = casts or {}
    flags = flags or {}
    if options is None:
        options = {k: k for k in out if type(out[k]) is not bool}
    i = 0
    while i < len(a):
        tok = a[i]
        if not tok.startswith("--"):
            i += 1
            continue
        name = tok.lstrip("-")
        if name in flags:
            k, v = flags[name]
            out[k] = v
            i += 1
            continue
        key = options.get(name)
        if key is None:
            if strict:
                _bail(unknown_msg, tok, unknown_stderr, unknown_code)
            i += 1
            continue
        if i + 1 >= len(a):
            i += 1                      # 落单：保留默认（旧写法在这里 IndexError）
            continue
        raw = a[i + 1]
        cast = casts.get(key) or (type(out[key]) if out[key] is not None else str)
        if type(out[key]) is bool:
            cast = str                  # bool 只由 flags 翻；"--x 0" 不许变成 False
        out[key] = cast(raw)
        i += 2
    for k in required:
        if not out.get(k):
            _bail(require_msg if require_msg is not None else "缺少必需参数: --{}",
                  k.replace("_", "-"), require_stderr, require_code)
    return out


def opt_auto(argv, name, default):
    """`name=value` 一段式，**按字符串形态**转换：带小数点 → float，否则 int。

    与 `opt(..., eq=True)` 的差别只在转换规则：opt 按 `type(default)`，
    opt_auto 按字面量。保留后者是因为有三个脚本的 default 是 int（`arg("sectors", 6)`）
    但调用点会再包一层 `int(...)`，用户传 `sectors=6.0` 时 opt 会 ValueError，
    而 opt_auto 得到 6.0 再被调用方 int 回 6——这是历史行为，不改。
    收编自 cloth_bake_layers / skirt_panel_bones / skirt_weight_transfer 三份逐字相同的实现。
    """
    for a in argv:
        if a.startswith(name + "="):
            v = a.split("=", 1)[1]
            return float(v) if "." in v else int(v)
    return default


def parse_probe_args(argv=None):
    """Parse positional probe inputs and long options without a Blender separator."""
    argv = list(_sys.argv[1:] if argv is None else argv)
    pos, kv = [], {}
    i = 0
    while i < len(argv):
        a = argv[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(argv) and not argv[i + 1].startswith("--"):
                v = argv[i + 1]
                i += 1
            else:
                v = "1"
            kv[k.replace("-", "_")] = v
        else:
            pos.append(a)
        i += 1
    return pos, kv


def probe_options(argv):
    """Only named probe options, preserving the original last-value-wins behavior."""
    return parse_probe_args(argv)[1]


def root_write_parser(description):
    """资产根 + `--write`（默认干跑）的共享 argparse 入口。"""
    import argparse
    ap = argparse.ArgumentParser(description=description)
    ap.add_argument("root", help="资产树根")
    ap.add_argument("--write", action="store_true", help="落盘（默认干跑）")
    return ap


def run_root_write(run, argv=None):
    """`script.py [root] [--write]` 共享主入口：UTF-8 stdio → `run(Path(root), write)` 返回退出码。"""
    from pathlib import Path
    from proc_io import ensure_utf8_stdio
    ensure_utf8_stdio()
    argv = list(_sys.argv[1:] if argv is None else argv)
    args = [a for a in argv if not a.startswith("-")]
    return run(Path(args[0] if args else "."), "--write" in argv)
