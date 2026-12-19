"""test_layout_names — 模型目录名三判据「期望值断言」回归测试（R19-F6 建，R20-B6/7 修）

**背景**：v3 目录名识别曾有两处独立定义（run.py layout 正则 / status_scan 指针正则 / 空目录红旗判据），
实测漂移后 R19-F6 收敛到 status_scan.is_model_dir_name 单一入口。本测试拿**真树目录名 + 定名槽位 +
合成边界名**喂给三判据，逐条对**期望值**（R20-B6：旧版只判三判据互等，期望列是摆设，恒真无判别力）。

判据分工（R20-B7 定性）：
  run.py:_is_model_dir / ss.is_model_dir_name —— 「目录名是不是模型目录」，两者同函数，必须相等；
  ss._RE_REF_REL —— 「这段文本像不像资产内路径」，语义更宽，允许多认（如 绑定成品/），不许少认。

用法：
    python _rigcheck\\test_layout_names.py
"""
from __future__ import annotations
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio   # noqa: E402  (docs/143 修复 #6)
ensure_utf8_stdio()
import run as runmod          # noqa: E402  (_is_model_dir → status_scan.is_model_dir_name)
from infrastructure.registry import status_scan as ss      # noqa: E402  (_RE_REF_REL / is_model_dir_name)
__import__("sys").path.insert(0, __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__))))
from core.verdict import emit_rc  # noqa: E402  （判决出口：core/verdict.py）

# ── 语料：真树在盘的名字 + 合成边界名 ──────────────────────────────────────
# R20-B7：REAL 改为 (name, note, expected) 三元组——旧格式只写名字没期望值，
# 断言 `a==b==c` 只判三谓词一致，不判对不对。新格式显式写期望，断言改为逐谓词比对。
# 绑定成品：is_model_dir=False（不是模型目录，是交付件槽位），_ref_re=True（路径正则更宽，
# 允许匹配 docs 里的 `绑定成品/...` 引用，见 status_scan:_ref_re docstring）。
REAL = [
    ("生成源（tripo3d-p2）", "真树在盘", True),
    ("生成源（混元3d-3.0）", "真树在盘", True),
    ("生成源（混元3d-3.1）", "真树在盘", True),
    ("生成源（tripo3d-h3.1）", "真树在盘", True),
    ("obj智能拓扑模型（tripo3d-p2）", "真树在盘", True),
    ("obj原始模型（混元3d-3.0）", "真树在盘", True),
    ("glb智能拓扑模型（tripo3d-p2）", "真树在盘", True),
    ("glb高精度模型（tripo3d-p2）", "真树在盘", True),
    ("三角面原始模型（tripo3d-p2）", "真树在盘", True),
    ("四边面原始模型（tripo3d-p2）", "真树在盘", True),
    ("obj再贴图模型失败案例（tripo3d-p2）", "真树在盘", False),  # 失败案例夹，不算模型目录
    ("绑定成品", "交付件槽位（is_model_dir=False 但 _ref_re=True 是设计）", None),
    ("参考图", "立绘槽位（两谓词都 False）", False),
    ("模型输出", "定名目录（MODEL_DIRS_EXTRA）", True),
    ("生成基础建模", "定名目录（MODEL_DIRS_EXTRA）", True),
]
SYNTH = [
    ("生成源（hy3d-3.1）", "新端进树（148 §一 墙一的主角）", True),
    ("生成源（腾讯混元-3.1）", "中文端名", True),
    ("生成源（未注）", "查不到版本（002 §11.1.1 允许）", True),
    ("生成源", "无括号层一（002：目录名 = 生成源 或 生成源（…））", True),
    ("生成源（待定）", "new_asset 脚手架占位", True),
    ("生成源(tripo3d-p2)", "半角括号——有意不认（防临时目录误判，status_scan:119 注释）", False),
    ("生成源（tripo3d-p2）-变体", "run.py 正则带 -变体 尾；status_scan 认不认？", True),
    ("hy3.1智能拓扑模型（hy3d-3.1）", "旧格式+新端前缀（148 墙一 FAIL 案例）", False),
    ("腾讯混元模型（hunyuan-3.1）", "旧格式+中文端（148 墙一 FAIL 案例）", False),
    ("智能网格", "层二选项名（不是层一，不该单独被认成模型目录）", False),
]

def _empty_flag(name: str) -> bool:
    """R19-F6 收敛后：empty_dirs 走共享入口 is_model_dir_name（不再复刻子串判据）。"""
    return ss.is_model_dir_name(name)

def _ref_re(name: str) -> bool:
    """_RE_REF_REL 对该目录名开头的相对路径是否匹配（路径正则仍独立——它要匹配的是
    docs 里的整段路径引用，语义是「这段文本像不像资产内路径」，与「目录名是不是模型目录」
    不是同一判据，允许比 is_model_dir_name 宽）。"""
    return bool(ss._RE_REF_REL.search(f"{name}/智能网格/v1/x.obj")) or \
           bool(ss._RE_REF_REL.search(f"{name}/x.obj"))

def main():
    print(f"{'目录名':<34} {'run.py':<7} {'ss正则':<7} {'ss空判':<7} {'期望':<7} 备注")
    print("-" * 100)
    drift = []
    cases = [(n, note, exp) for n, note, exp in REAL] + \
            [(n, d, exp) for n, d, exp in SYNTH]
    for name, note, exp in cases:
        a = bool(runmod._is_model_dir(name))
        b = _ref_re(name)
        c = _empty_flag(name)
        # R20-B6 断言修正：旧版只判 a==b==c（三份自洽 = 恒真，SYNTH 期望列摆设）。
        # 现在逐条对**期望值**：
        #   a/c 必须等于期望（None = 不判 a/c，只判 a==c 自洽）；
        #   b（路径正则）允许比 a 宽（_ref_re docstring 的设计），但不许比 a 窄。
        ok_ac = (a == c) and (exp is None or a == exp)
        ok_b = (not a) or b
        marks = "✓" if (ok_ac and ok_b) else "≠"
        if not (ok_ac and ok_b):
            drift.append((name, a, b, c, exp, note))
        print(f"{name:<34} {str(a):<7} {str(b):<7} {str(c):<7} "
              f"{('-' if exp is None else str(exp)):<7} {marks} {note}")
    print(f"\n== 判定 ==")
    print(f"全部符合期望: {len(cases)-len(drift)}/{len(cases)}")
    for name, a, b, c, exp, note in drift:
        print(f"  漂移: {name}  run={a} 正则={b} 空判={c} 期望={exp}  ← {note}")
    if drift:
        print("\n结论：判据与期望不符——要么定义漂移了，要么期望要随规范更新。")
    return drift

if __name__ == "__main__":
    # R38-F63：main() 返回 drift 列表（非空 = 判据与期望不符），原样丢弃 ⇒ 漂移也退 0。
    raise SystemExit(emit_rc(1 if main() else 0))
