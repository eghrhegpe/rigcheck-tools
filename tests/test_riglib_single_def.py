# -*- coding: utf-8 -*-
"""riglib 同名定义事故的回归（2026-12-11）。

事后：`riglib.py` 里 `clear_pose` 与 `render_still` 各有**两份**顶层定义，Python 不报错、
静默保留后一份，签名却不同 —— 25 个文件 46 处 `clear_pose(arm, keep_mode=True)` 与
3 个涂色脚本的 `render_still(outdir, tag, vname)` 全部 TypeError。当年 Blender 侧还缺
`--python-exit-code`，异常退 0，所以"一直绿"。

本文件守三件事：
1. 签名取并集（keep_mode + flush）后各调用形态都能走通；
2. 同一模块不再出现「同名、不同签名」的顶层 def（后者覆盖前者 = 静默）;
3. `find(x)` 那种「同签名、按脚本顺序重定义」不算（合法，不误报）。
"""
import ast
import inspect
import warnings
import pathlib
import sys

HERE = pathlib.Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import riglib  # noqa: E402


class _M:
    def identity(self):
        pass


class _PB:
    def __init__(self, mode="QUATERNION"):
        self.rotation_mode = mode
        self.matrix_basis = _M()


class _Arm:
    def __init__(self, mode="QUATERNION"):
        self.pose = type("P", (), {"bones": [_PB(mode)]})()


def case_signature_union():
    """clear_pose 必须同时接 keep_mode 与 flush。"""
    p = inspect.signature(riglib.clear_pose).parameters
    return "keep_mode" in p and "flush" in p


def case_keep_mode_preserved():
    """keep_mode=True 不碰 rotation_mode（四元数骨的命根子）。"""
    a = _Arm("QUATERNION")
    riglib.clear_pose(a, keep_mode=True, flush=lambda: None)
    return a.pose.bones[0].rotation_mode == "QUATERNION"


def case_default_sets_xyz():
    """默认行为保留：合成姿态探针要 XYZ。"""
    a = _Arm("QUATERNION")
    riglib.clear_pose(a, flush=lambda: None)
    return a.pose.bones[0].rotation_mode == "XYZ"


def case_render_split():
    """render_still 保持 3 参规范形；窄接口改名为 render_and_save。"""
    return (list(inspect.signature(riglib.render_still).parameters)[:3] == ["outdir", "tag", "vname"]
            and list(inspect.signature(riglib.render_and_save).parameters) == ["scene", "path"])


def _sig(node):
    a = node.args
    return (tuple(x.arg for x in a.posonlyargs + a.args), tuple(x.arg for x in a.kwonlyargs))


def case_no_shadowing_defs():
    """全工具仓：同名顶层 def 出现两次且签名不同 = 后者静默覆盖前者，必须为 0。"""
    bad = []
    for p in sorted(HERE.rglob("*.py")):
        if "__pycache__" in str(p):
            continue
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(p.read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        seen = {}
        for n in tree.body:
            if isinstance(n, ast.FunctionDef):
                seen.setdefault(n.name, []).append(n)
        for name, defs in seen.items():
            if len(defs) > 1 and len({_sig(d) for d in defs}) > 1:
                bad.append("%s:%s%s" % (p.name, name, [d.lineno for d in defs]))
    if bad:
        print("    重名不同签:", bad)
    return not bad


def case_same_sig_redefinition_ok():
    """同签名重定义（hair_bind 的分块脚本写法）不误报。"""
    src = "def find(x):\n    return x\ndef find(x):\n    return x + 1\n"
    t = ast.parse(src)
    names = {}
    for n in t.body:
        names.setdefault(n.name, []).append(n)
    return len({_sig(d) for d in names["find"]}) == 1


CASES = [("签名取并集", case_signature_union),
         ("keep_mode 不改模式", case_keep_mode_preserved),
         ("默认仍设 XYZ", case_default_sets_xyz),
         ("render_still / render_and_save 分家", case_render_split),
         ("全仓无同名不同签", case_no_shadowing_defs),
         ("同签名重定义不误报", case_same_sig_redefinition_ok)]

if __name__ == "__main__":
    bad = 0
    for name, fn in CASES:
        ok = fn()
        print(("  OK " if ok else "  FAIL ") + name)
        bad += 0 if ok else 1
    print("riglib 同名定义回归 %d 项%s" % (len(CASES), "全过" if not bad else "有 %d 项不过" % bad))
    raise SystemExit(1 if bad else 0)
