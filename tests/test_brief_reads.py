"""brief 派生层的形状与解析判据（docs/1005 §七「信息差」一族）。

三处都是**同一个错法**：派生层自己造事实，而不是把真源如实投影出来——
① `STAGE_DOCS` 值漏尾逗号 → 值是字符串，`list()` 把它拆成单字符，brief「该读」打成碎片；
② `.work` 只扫顶层 → 脚本进子目录的资产被报成「0 个可复用」（莲实测顶层 0 / 递归 46）；
③ `_next_step_text` 命中正文里任意一句「…下一步入口…」再取下一行 → 抓到半截引用块
   （莲曾打印 `> （docs/116-tripo_mesh_redo_line…`），读者以为那是当前落点。

R38-F65：断言收进 main() + `__main__` 守卫——原先模块顶层直接 `sys.exit(...)`，
`python -m unittest` 之类的发现式收集一 import 就杀进程。

跑法：`python _rigcheck\\run.py selftest --only brief_reads`（cwd 必须是主仓根，见 docs/220）。
"""
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import run as runmod  # noqa: E402
from rigcheck_util import ensure_utf8_stdio  # noqa: E402

ensure_utf8_stdio()


def main():
    fails = []

    # ── ① STAGE_DOCS 形状 ──
    for stage, val in runmod.STAGE_DOCS.items():
        if not isinstance(val, tuple):
            fails.append(f"STAGE_DOCS S{stage} 的值是 {type(val).__name__}，必须是 tuple"
                         "（单元素也要写尾逗号，否则下游 list() 拆成字符）")
            continue
        if not val or not all(isinstance(x, str) and x.strip() for x in val):
            fails.append(f"STAGE_DOCS S{stage} 含空/非字符串条目：{val!r}")
    if set(runmod.STAGE_DOCS) != set(range(7)):
        fails.append(f"STAGE_DOCS 键集不是 S0–S6：{sorted(runmod.STAGE_DOCS)}")

    # ── ② _stage_reads 兜底：真源退化成字符串也不许拆字符 ──
    _real = runmod.STAGE_DOCS
    try:
        runmod.STAGE_DOCS = {4: "102(IK_FK=1.0+span验真)"}
        got = runmod._stage_reads(4)
        if got != ["102(IK_FK=1.0+span验真)"]:
            fails.append(f"_stage_reads 对退化值没兜底：{got!r}")
        runmod.STAGE_DOCS = {4: ("a", "b")}
        if runmod._stage_reads(4) != ["a", "b"]:
            fails.append("_stage_reads 正常 tuple 路径被改坏")
        if runmod._stage_reads(99) != []:
            fails.append("_stage_reads 未定义阶段应给空列表")
    finally:
        runmod.STAGE_DOCS = _real

    # ── ③ _work_items：顶层 + 一层子目录都要看得见 ──
    with tempfile.TemporaryDirectory() as td:
        w = Path(td) / ".work"
        (w / "bind_tripo").mkdir(parents=True)
        (w / "deep" / "deeper").mkdir(parents=True)
        (w / "top.py").write_text("#", encoding="utf-8")
        (w / "readme.md").write_text("#", encoding="utf-8")
        (w / "bind_tripo" / "stageB_rigify.py").write_text("#", encoding="utf-8")
        (w / "deep" / "deeper" / "too_deep.py").write_text("#", encoding="utf-8")
        (w / "png_only").mkdir()
        (w / "png_only" / "shot.png").write_bytes(b"\x89PNG")
        items, subs = runmod._work_items(w)
        if "top.py" not in items or "readme.md" not in items:
            fails.append(f"_work_items 漏顶层件：{items}")
        if "bind_tripo/stageB_rigify.py" not in items:
            fails.append(f"_work_items 漏一层子目录件（旧口径只扫顶层，莲 46 件报 0）：{items}")
        if any("too_deep" in x for x in items):
            fails.append(f"_work_items 越过了限深 2 层：{items}")
        if subs != ["bind_tripo", "deep"]:
            # 子目录清单是「哪里有脚本可以翻」，不受限深影响（限深只管 items，防的是把整棵归档树倒进简报）
            fails.append(f"私有子目录应只列含脚本的目录：{subs}")

    # ── ④ _next_step_text：只认「下一步」在行首 ──
    with tempfile.TemporaryDirectory() as td:
        d = Path(td)

        def probe(text):
            (d / "说明.md").write_text(text, encoding="utf-8")
            return runmod._next_step_text(d)

        got = probe("# x\n\n正文里顺带一句：本地 quad remesh 不作默认步骤；\n"
                    "> （`docs/116-tripo_mesh_redo_line.md`），或直接进 S6 等定调。\n")
        if got != "":
            fails.append(f"正文中段的「下一步入口」不该被当落点：{got!r}")

        got = probe("# x\n\n> **下一步入口**：S5 可选——贴图凑合可用；网格已由 Tripo 直出\n")
        if not got.startswith("S5 可选"):
            fails.append(f"行内「下一步入口：」没取到冒号后的正文：{got!r}")

        got = probe("# x\n\n## 下一步\n\nS2 绑定：先跑 `run.py rigfit`\n")
        if not got.startswith("S2 绑定"):
            fails.append(f"标题式「下一步」没取到紧随的正文行：{got!r}")

        got = probe("**阶段指针（手写）**：S3.5 完，未开绑。下一步入口：`redo_weld` → rigfit\n")
        if got != "":
            fails.append(f"「下一步」不在行首仍被抓取（宁缺不假）：{got!r}")

        (d / "说明.md").unlink()
        if runmod._next_step_text(d) != "":
            fails.append("缺 说明.md 应返回空串")

    print("\n".join(f"× {x}" for x in fails) if fails else "test_brief_reads: ALL PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
