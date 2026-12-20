# -*- coding: utf-8 -*-
"""parser 快照：build_parser() 的子命令/参数表一变动就红。

为什么不是 `run.py --help | md5sum`：那个 md5 只在拆函数的那一次比对有效，
除了当时的聊天记录没有任何地方会再执行它。这里把参数表序列化进
baselines/parser_snapshot.json，任何增删改参数都必须显式更新基线并进 diff。

序列化口径：
  只记「结构」——flags / dest / action / nargs / required / default / choices / type。
  不记 help 文案（改措辞不该红，那是文档的事）。
  不记 -h/--help（argparse 自动注入，不是我们声明的）。

更新基线：
  RIGCHECK_UPDATE_PARSER_SNAPSHOT=1 python3 tests/test_parser_snapshot.py
"""
import json
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

BASE = HERE / "baselines" / "parser_snapshot.json"
UPDATE_ENV = "RIGCHECK_UPDATE_PARSER_SNAPSHOT"


def _spec(act):
    """一个 add_argument 的结构指纹；不是可选项（位置参数）就返回 None。"""
    if not getattr(act, "option_strings", None):
        return None
    if act.dest == "help":
        return None
    d = {"flags": list(act.option_strings), "dest": act.dest,
         "action": act.__class__.__name__}
    if act.nargs is not None:
        d["nargs"] = act.nargs if isinstance(act.nargs, (str, int)) else "?"
    if getattr(act, "const", None) is not None:
        d["const"] = _portable(act.const)
    if getattr(act, "choices", None):
        d["choices"] = [str(c) for c in act.choices]
    if act.type is not None:
        d["type"] = getattr(act.type, "__name__", repr(act.type))
    if getattr(act, "required", False):
        d["required"] = True
    if act.default not in (None, False) and act.default != []:
        d["default"] = _portable(act.default)
    return d


def _portable(v):
    """把「本仓绝对路径」压成 `<root>/…`。

    12-12 CI 实测：基线里是 `/home/user/dev/AI-3d-model-library/rigcheck-assets`，
    runner 的 clone 在 `/home/runner/work/...`，于是「参数表与基线逐条一致」必红——
    红的是机器路径，不是参数。比较口径改成与 checkout 位置无关。
    """
    # 主仓根/工具仓根都按 paths_hash 的唯一解析结果归一：独立 worktree 下
    # `HERE.parent` 是枢纽目录，不是主仓，直接拿它替换会把路径压成
    # `<root>/AI-3d-model-library/...`，与基线里的 `<root>/rigcheck-assets` 漂移。
    from paths_hash import REPO_ROOT, TOOL_REPO_ROOT
    root = REPO_ROOT
    tool = str(TOOL_REPO_ROOT)
    # The sibling and nested layouts both refer to the same asset checkout.
    if v == str(root.parent / "rigcheck-assets"):
        return "<root>/rigcheck-assets"
    if isinstance(v, str):
        if v == tool:
            return "<root>/_rigcheck"
        for sep in (os.sep, "/", "\\"):
            prefix = tool + sep
            if v.startswith(prefix):
                tail = v[len(prefix):].replace("\\", "/")
                return "<root>/_rigcheck/" + tail
        if str(root) in v:
            return v.replace(str(root), "<root>")
    return v


def snapshot():
    """把 build_parser() 摊平成 {命令名或 __top__: [参数指纹...]} + __commands__ 清单。"""
    import run
    # --dest 默认值读取 RIGCHECK_LIAN_DEST；若录制环境带了这个变量，会把本机路径写进基线、
    # 换机就红。快照只记录结构，临时清空环境变量后再取参数表。
    old_dest = os.environ.pop("RIGCHECK_LIAN_DEST", None)
    try:
        ap = run.build_parser()
    finally:
        if old_dest is not None:
            os.environ["RIGCHECK_LIAN_DEST"] = old_dest
    snap = {"__top__": []}
    for a in ap._actions:
        if a.__class__.__name__ != "_SubParsersAction":
            s = _spec(a)
            if s:
                snap["__top__"].append(s)
            continue
        for name, sp in a.choices.items():
            snap[name] = [x for x in (_spec(z) for z in sp._actions) if x]
            snap[name].sort(key=lambda z: z["flags"][0])
    snap["__top__"].sort(key=lambda z: z["flags"][0])
    snap["__commands__"] = sorted(k for k in snap if not k.startswith("__"))
    return snap


def _dump(o):
    return json.dumps(o, ensure_ascii=False, indent=1, sort_keys=True, default=str)


def _diff(want, got):
    """返回人类可读的差异行（最多 20 条），空列表表示一致。

    同级同名参数改了属性时不报「-x / +x」两条，而是把变的那几个键
    原样打出来（`default: 45.0 → 30.0`），否则看不出到底改了什么。
    """
    out = []
    wc, gc = set(want.get("__commands__") or []), set(got.get("__commands__") or [])
    for n in sorted(wc - gc):
        out.append("-命令 %s" % n)
    for n in sorted(gc - wc):
        out.append("+命令 %s" % n)
    for cmd in sorted(wc & gc) + ["__top__"]:
        wmap = {s["flags"][0]: s for s in (want.get(cmd) or [])}
        gmap = {s["flags"][0]: s for s in (got.get(cmd) or [])}
        for f in sorted(set(wmap) | set(gmap)):
            if f not in wmap:
                out.append("+%s %s（新增）" % (cmd, f))
            elif f not in gmap:
                out.append("-%s %s（删除）" % (cmd, f))
            elif wmap[f] != gmap[f]:
                keys = sorted(k for k in set(wmap[f]) | set(gmap[f])
                              if wmap[f].get(k) != gmap[f].get(k))
                out.append("~%s %s  %s" % (cmd, f, "; ".join(
                    "%s: %r → %r" % (k, wmap[f].get(k, "<无>"), gmap[f].get(k, "<无>"))
                    for k in keys)))
    return out[:20]


def case_matches():
    """盘上的参数表必须与基线逐条相等。"""
    got = snapshot()
    if os.environ.get(UPDATE_ENV) == "1":
        BASE.write_text(_dump(got) + "\n", encoding="utf-8")
        print("  已更新 %s（%d 个命令 / %d 条参数）"
              % (BASE.name, len(got["__commands__"]),
                 sum(len(v) for k, v in got.items() if not k.startswith("__"))))
        return True
    want = json.loads(BASE.read_text(encoding="utf-8"))
    d = _diff(want, got)
    for line in d:
        print("    " + line)
    return not d


def case_commands_nonempty():
    """build_parser 崩成空 parser 时不能算「一致」。"""
    got = snapshot()
    return len(got["__commands__"]) >= 100


def case_key_args_present():
    """几条挂了就等于交付断链的关键参数，单独点名。"""
    got = snapshot()
    need = {"deliver": ["--asset", "--blend", "--glb", "--out"],
            "shots": ["--glb", "--obj", "--blend"],
            # gate 的输入件是位置参数 glb（不是 --glb），这里只点它自己的两个可选项
            "gate": ["--out", "--no-cache"]}
    for cmd, flags in need.items():
        have = {f for s in (got.get(cmd) or []) for f in s["flags"]}
        miss = [f for f in flags if f not in have]
        if miss:
            print("    %s 缺 %s" % (cmd, " ".join(miss)))
            return False
    return True


_MACHINE_ALLOWED = ("/tmp/relink_out",)


def case_no_machine_paths():
    """基线里不许出现生成时那台机器的路径（worktree 名 / 临时目录）。

    2026-12-14 实测：在 /tmp/sp_rigcheck 的 worktree 里 `RIGCHECK_UPDATE_PARSER_SNAPSHOT=1`
    生成基线，_portable 只把 root（那时是 /tmp）替换成 `<root>`，于是落下了
    `<root>/sp_rigcheck/reports/...` 与 `/tmp/relink_out`——CI 在 main/_rigcheck 里现算
    是 `<root>/_rigcheck/reports/...`，两条默认值当场不一致，红的是机器路径不是参数。
    """
    want = json.loads(BASE.read_text(encoding="utf-8"))
    bad = []
    for k, specs in want.items():
        if k.startswith("__"):
            continue
        for spec in specs:
            for name, v in spec.items():
                if isinstance(v, str) and ("sp_rigcheck" in v
                                            or (v.startswith("/tmp/")
                                                and v not in _MACHINE_ALLOWED)):
                    bad.append(f"{k} {spec.get('flags')} {name}={v}")
    for line in bad[:5]:
        print("    " + line)
    return not bad

CASES = [("参数表与基线逐条一致", case_matches),
         ("子命令数不少于 100", case_commands_nonempty),
         ("关键参数仍在", case_key_args_present),
         ("基线不含机器路径", case_no_machine_paths)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        if os.environ.get(UPDATE_ENV) == "1" and fn is case_matches:
            print("  快照已更新")
            continue
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("parser 快照判据 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    if bad:
        print(f"  改了 run.py 的 add_argument 就要更新基线，并把结果一起提交：\n"
              f"  {UPDATE_ENV}=1 python3 tests/test_parser_snapshot.py")
    sys.exit(1 if bad else 0)
