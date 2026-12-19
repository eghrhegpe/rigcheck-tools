"""test_variant_scan — 「生成源里哪些 .obj 算整模变体」的口径回归（R19 立，R42-F3 退役真树）

**为什么有它**：R19 时 `_mesh_files` 两种极端都错——一层直扫太窄（8 件资产 obj_count=0），
整棵 rglob 太宽（莲 `3-拆件/_split/arms.obj` 被当变体，7≠1）。当时拿 5 个候选策略在
合成脏结构上对真值比选，S4「排 `_split` 夹」6/6 唯一全过 → 进生产。

**R42-F3：真树对照段整体退役（2026-12-04）**。理由是双重失效，实测两件事：
  1) 真树 12 件 × 5 策略 = 60 格长期全 0（资产已服装层化，而策略只 `iterdir` 资产根找
     `生成源*`），文件却退 0、selftest 还打 ✓ —— R38-F78 加的「全 0 退 1」护栏只挡住
     全 0 这一形态，挡住「大部分崩」不挡假绿。
  2) 真值表与生产是**两个口径**：`GROUND_TRUTH` 数「整模变体数」（丛雨 4），生产
     `obj_count` 数「输入侧 obj 总数」（丛雨 19）。服装层化 + 多生成线并存后，没有一条
     通用判据能同时成立（台账 R42-F3 明细：8/12 对不上）。真值表不是「红了要修代码」，
     是「尺子本身量错了东西」——留着只会长期常红，红了没人看 = 又回到零覆盖。

退役后本文件只做两件事，都绑在**生产实现**上：
  · 判据不维护副本：直接调 `status_scan._mesh_files`。R38-F68 的教训是副本会悄悄漂，
    此处实测到了：副本 S4 在服装层 case 上给 0，生产给 2（docs/713 B 方案进生产后
    副本没跟进）——留副本就是留一个测不到生产的假测试。
  · 合成脏结构 9 case，逐 case 断言**命中文件集合**（不只个数）。个数相同但收错文件
    （例如把 `_split/arms` 换成 `_split/face`）也能抓到。

口径本身怎么裁（逐服装层 / 逐资产求和 / 只认标准选项目录）另案，见台账 R42-F3 挂起项；
在裁定前本文件不声称「整模变体数」这一语义，只声称「生产的输入侧 obj 发现口径符合下列
9 种结构事实」。

用法：
    python _rigcheck\\test_variant_scan.py              # 9 case 判定，任一不过 rc=1
    python _rigcheck\\test_variant_scan.py --verbose    # 打印每 case 命中文件
    python _rigcheck\\test_variant_scan.py --selfcheck  # 把首个 case 真值 +1，应 rc=1（测测试非空转）
"""
from __future__ import annotations
import argparse
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
from rigcheck_util import ensure_utf8_stdio   # noqa: E402  (docs/143 修复 #6)
from infrastructure.registry import status_scan                            # noqa: E402  口径唯一来源，不复制实现

ensure_utf8_stdio()

# ── 合成 case：结构 → 应被算作「输入侧 obj」的相对路径集合 ───────────────────
# 每条都注明它钉的是哪次缺陷/哪条约定，删 case 前先看这里。
CASES: dict[str, tuple[list[str], list[str]]] = {
    # A：规范 v1..v4 逐变体一个子目录（docs/148 层三）。钉「层三变体都要数到」。
    "A 规范v1..v4": (
        ["生成源（t）/智能网格/v1/m.obj", "生成源（t）/智能网格/v2/m.obj",
         "生成源（t）/智能网格/v3/m.obj", "生成源（t）/智能网格/v4/m.obj"],
        ["生成源（t）/智能网格/v1/m.obj", "生成源（t）/智能网格/v2/m.obj",
         "生成源（t）/智能网格/v3/m.obj", "生成源（t）/智能网格/v4/m.obj"],
    ),
    # B：扁平四变体（存量 8 资产的现状形状）。钉「选项目录下扁平文件要数到」。
    "B 扁平四变体": (
        ["生成源（t）/智能网格/m1.obj", "生成源（t）/智能网格/m2.obj",
         "生成源（t）/智能网格/m3.obj", "生成源（t）/智能网格/m4.obj"],
        ["生成源（t）/智能网格/m1.obj", "生成源（t）/智能网格/m2.obj",
         "生成源（t）/智能网格/m3.obj", "生成源（t）/智能网格/m4.obj"],
    ),
    # C：莲式脏结构（R19 立此测试的直接起因）。钉「_split 夹整棵不收，但同目录整模照收」。
    "C 莲式_split脏结构": (
        ["生成源（t）/智能网格/3-拆件/_split/arms.obj",
         "生成源（t）/智能网格/3-拆件/_split/face.obj",
         "生成源（t）/智能网格/3-拆件/full.obj"],
        ["生成源（t）/智能网格/3-拆件/full.obj"],
    ),
    # D：智能网格 + 高精度两条生成线并存。钉「不只认 智能网格 一个选项名」。
    "D 高精度混流": (
        ["生成源（t）/智能网格/a.obj", "生成源（t）/智能网格/b.obj",
         "生成源（t）/高精度/c.obj"],
        ["生成源（t）/智能网格/a.obj", "生成源（t）/智能网格/b.obj",
         "生成源（t）/高精度/c.obj"],
    ),
    # E：分件用中文名（不在任何 token 表里）。钉「按夹子排除不按文件名」——
    #    与 C 同真值，差别在于证明判据不依赖英文分件名。
    "E 中文分件名": (
        ["生成源（t）/智能网格/3-拆件/_split/左臂.obj",
         "生成源（t）/智能网格/3-拆件/_split/头发.obj",
         "生成源（t）/智能网格/3-拆件/full.obj"],
        ["生成源（t）/智能网格/3-拆件/full.obj"],
    ),
    # F：整模文件名恰好含 part token（body）。钉「不按文件名排除」——
    #    R19 的 S5「排除分件名」策略就是在这里误杀真整模（0≠1）被淘汰的。
    "F 整模名撞token": (
        ["生成源（t）/智能网格/角色body.obj"],
        ["生成源（t）/智能网格/角色body.obj"],
    ),
    # G：服装层各带自己的生成源（docs/713 B 方案，2026-12-01 进生产）。
    #    钉「服装层内的 生成源* 子树算该服装的输入侧」——R42-F3 退役时实测：
    #    副本策略在此 case 上 0≠2，即真树段早已测不到这段生产逻辑。
    "G 服装层各带生成源": (
        ["居家服/生成源（t）/智能网格/v1/home.obj",
         "校服/生成源（t）/智能网格/v1/school.obj"],
        ["居家服/生成源（t）/智能网格/v1/home.obj",
         "校服/生成源（t）/智能网格/v1/school.obj"],
    ),
    # H：服装层内也有 _split 分件。钉 A/B/C/G 的组合：进服装层生成源子树、仍排 _split。
    "H 服装层内_split": (
        ["居家服/生成源（t）/智能网格/3-拆件/_split/arms.obj",
         "居家服/生成源（t）/智能网格/full.obj"],
        ["居家服/生成源（t）/智能网格/full.obj"],
    ),
    # I：服装层只靠 `参考图` 认出来，生成源是空的，层根下还有件散件。
    #    钉「服装层身份按**目录名**判，不靠同后缀文件出现在哪些子目录反推」——
    #    2026-12-06 一资产一趟盘的首版正是反推，此处 0→1 静默多收，本 case 拦住。
    "I 空生成源服装层": (
        ["服装甲/参考图/", "服装甲/生成源（t）/", "服装甲/散件.obj"],
        [],
    ),
}


def _mk_tree(base: Path, files: list[str]) -> Path:
    a = base / "测试资产"
    for rel in files:
        fp = a / rel
        if rel.endswith("/"):            # 只建目录（案例要「空的 生成源」这种结构）
            fp.mkdir(parents=True, exist_ok=True)
            continue
        fp.parent.mkdir(parents=True, exist_ok=True)
        fp.write_text("o", encoding="utf-8")
    return a


def run(verbose: bool = False, selfcheck: bool = False) -> int:
    items = list(CASES.items())
    if selfcheck:
        label, (files, want) = items[0]
        # 真值故意 +1：若判定逻辑是空转（恒真），这里仍会「通过」——那才是真问题。
        items[0] = (label + "[自检·真值+1]", (files, want + [f"{x}·不存在" for x in want]))
    print(f"合成脏结构判定：{len(items)} case × 生产 status_scan._mesh_files\n")
    hdr = "case".ljust(26) + "期望  实得  判定"
    print(hdr)
    print("-" * len(hdr))
    bad = []
    for label, (files, want) in items:
        with tempfile.TemporaryDirectory() as td:
            a = _mk_tree(Path(td), files)
            got = sorted(str(p.relative_to(a)).replace("\\", "/")
                         for p in status_scan._mesh_files(a, ".obj"))
        exp = sorted(want)
        ok = got == exp
        if not ok:
            bad.append(label)
        print(f"{label[:24].ljust(26)}{len(exp):<5} {len(got):<5} {'✓' if ok else '✗'}")
        if verbose or not ok:
            only_got = [g for g in got if g not in exp]
            miss = [e for e in exp if e not in got]
            for g in only_got:
                print(f"    多收: {g}")
            for m in miss:
                print(f"    漏收: {m}")
    print()
    if bad:
        print(f"× {len(bad)}/{len(items)} case 崩: {', '.join(bad)}")
        print("  → 生产 _mesh_files 的发现口径与结构事实不符；改判据前先确认是代码错还是 case 写错。")
        return 1
    print(f"✓ {len(items)}/{len(items)} case 全过（口径 = status_scan._mesh_files，无副本）")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--selfcheck", action="store_true",
                    help="首个 case 真值 +1，期望 rc=1 —— 验证判定逻辑非空转")
    a = ap.parse_args()
    sys.exit(run(a.verbose, a.selfcheck))
