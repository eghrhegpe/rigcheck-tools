"""test_anim_side — deliver 动作环 blend vs GLB 对照测试（R21-F2，2026-11-30）

**为什么有它**：AGENTS.md 硬规矩「交付数字只认 GLB」，但 deliver 链 DELIVER_CHAIN 的 anim 环
只跑 blend 侧 anim_probe（run.py cmd_deliver 4/4 步 `in_blender(blend, anim_probe, ...)`），
GLB 侧 `glb_probe --probe anim` 在 deliver 路径零调用。本测试用 8 件交付资产的真读数
量出这条缝有多大，数据定修法。

**真值口径**：交付件 = asset.json `files.glb.raw` 指针件（AGENTS：量东西先认指针件）。
动作环要回答的是「交付 GLB 里每个自带动作会不会撕裂」，所以真值 = GLB 侧通道集合。

**三个指标**（逐件）：
  覆盖率   ：GLB 侧有的动作，blend 侧 anim_probe 块给了读数的比例
  幻影     ：blend 侧有读数但 GLB 侧没有对应动作（动作名漂移/旧动作残留）
  数值偏差 ：两侧都有的动作，|blend−GLB| mm（>10% 记不一致）

**策略对照**（结论已落地，本测试留作回归钉）：
  S1 旧（blend 侧读数进 asset.json）——实测漏测 24/40 动作 + 4 幻影名
  S2 现行（GLB 侧读数进 asset.json，即 DELIVER_CHAIN anim 环跑 glb_probe --probe anim）
  退出码只钉两件事：①GLB 侧报告在盘（R38-F64 零覆盖闸）②链没退回 blend 侧（R21-F2 回归闸）。
  S1 的历史偏差不再判失败——存量账本 blend 读数不回填，差异是既定事实不是新回归。

GLB 侧读数来自 `blender -b --python _rigcheck/tools/glb/glb_probe.py -- --glb <指针件> --out
_rigcheck/reports/legacy/r21f2_<key>_glb_anim.json --probe anim`（2026-11-30 已全量跑过，
报告进仓作对照数据；缺报告时本测试会提示补跑命令）。
2026-12-04：这批件曾被 docs/218 根级冻结整改（47408c8）连根删掉，本测试随即零覆盖红；
按整改口径复位到 `legacy/`（跨资产一次性件的家），根级不再放回。

跑法：
    python _rigcheck\\test_anim_side.py            # 8 件真树
    python _rigcheck\\test_anim_side.py --verbose  # 打印每动作细节
"""
from __future__ import annotations
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import (ensure_utf8_stdio, ledger_path, auto_bind_root,   # noqa: E402
                           asset_dir_candidates)
ensure_utf8_stdio()

# 8 件交付资产 → (指针 GLB 相对仓库根, GLB 侧报告名)
# 报告 = glb_probe --probe anim 对指针件跑出来的读数（blender -b，2026-11-30）
CASES = {
    "千恋万花-丛雨":               ("congyu",      "千恋万花-丛雨/绑定成品/congyu_sym_animated.glb"),
    "千恋万花-常陆茉子":           ("matsuri",     "千恋万花-常陆茉子/绑定成品/matsuri_tripo_animated.glb"),
    "千恋万花-朝武芳乃":           ("fangnai",     "千恋万花-朝武芳乃/绑定成品/fangnai_sym_animated.glb"),
    "千恋万花-鞍马小春":           ("koharu",      "千恋万花-鞍马小春/绑定成品/koharu_sym_animated.glb"),
    "千恋万花-马庭芦花":           ("luhua",       "千恋万花-马庭芦花/绑定成品/luhua_sym_animated.glb"),
    "战舰少女-独角兽":             ("unicorn_ijn", "战舰少女-独角兽/绑定成品/unicorn_tripo_animated.glb"),
    "永不枯萎的世界与终焉之花-莲": ("lian",        "永不枯萎的世界与终焉之花-莲/绑定成品/lian_tri_animated.glb"),
    "碧蓝航线-独角兽":             ("unicorn",     "碧蓝航线-独角兽/绑定成品/unicorn_animated.glb"),
}


def load_pair(root: Path, asset: str, key: str):
    """返回 (blend_by_action, glb_by_action, note)。blend 侧读 asset.json，GLB 侧读报告。

    账本搬家（2026-12-03）：资产目录住 rigcheck-assets / rigcheck-dist（主仓根下没有），
    权威账本在 dist——blend 侧按 asset_dir_candidates × ledger_path 跨根认，
    别再把 `root/<资产>/asset.json` 写死（六仓后那条路永远不存在，blend 恒空=假对照）。
    """
    blend, aj = {}, None
    for base in asset_dir_candidates(root):
        cand = ledger_path(base / asset, auto_bind_root(base))
        if cand.is_file():
            aj = cand
            break
    if aj is None:
        return {}, {}, f"缺账本（blend 侧无从对照）"
    d = json.loads(aj.read_text(encoding="utf-8"))
    blend = ((d.get("checks") or {}).get("anim_probe") or {}).get("by_action") or {}
    # 报告在 `_rigcheck/reports/`。**两种布局都要认**：从主仓根跑时 root 是主仓，
    # 从 _rigcheck 里跑时 root 已经是工具仓本身（testrun 用 cwd=ROOT 跑，正是后一种）。
    # 旧写法 `root / "_rigcheck" / "reports"` 在后一种布局下变成 `_rigcheck/_rigcheck/reports`，
    # 永远不存在 → 永远「零覆盖」→ 被 testrun 的 _env_missing 收成 ENV，红不了也绿不了。
    # 判据要看 `reports/` 本身，不能只看 `_rigcheck/`：工具仓根下就住着一个同名嵌套目录
    # （`_rigcheck/_rigcheck/`，只剩一个 .gate_cache —— 同样是「从仓内跑时路径多套一层」的哨兵），
    # 用 `(root/"_rigcheck").is_dir()` 会被它骗成「主仓根」。
    reps = (root / "_rigcheck" / "reports") if (root / "_rigcheck" / "reports").is_dir() else (root / "reports")
    gr = reps / "legacy" / f"r21f2_{key}_glb_anim.json"
    if not gr.is_file():
        return blend, {}, f"缺 GLB 侧报告：blender -b --python _rigcheck/tools/glb/glb_probe.py -- --glb <指针件> --out {gr.relative_to(reps).as_posix()} --probe anim"
    g = json.loads(gr.read_text(encoding="utf-8"))
    glb = {e["action"]: e for e in g.get("edge_summary") or []}
    return blend, glb, ""


def run(root: Path, verbose=False):
    print("deliver 动作环对照测试（R21-F2）：真值=GLB 侧动作集合（交付件）\n")
    tot_cov = tot_glb = tot_phantom = tot_diverge = 0
    print(f"{'资产':<24} {'GLB动作':>7} {'blend覆盖':>8} {'幻影':>4} {'数值不一致':>8}")
    print("-" * 64)
    for asset, (key, glb_path) in CASES.items():
        blend, glb, note = load_pair(root, asset, key)
        if note:
            print(f"{asset:<24} [SKIP] {note}")
            continue
        glb_actions = set(glb)
        covered = {a for a in glb_actions if (blend.get(a) or {}).get("frames", 0) > 0}
        phantom = {a for a in blend if (blend[a].get("frames") or 0) > 0 and a not in glb_actions}
        diverge = []
        for a in sorted(covered):
            bm, gm = blend[a]["max_mm"], glb[a]["worst_edge_mm"]
            if gm and abs(bm - gm) / gm > 0.10:
                diverge.append((a, bm, gm))
        tot_cov += len(covered); tot_glb += len(glb_actions)
        tot_phantom += len(phantom); tot_diverge += len(diverge)
        print(f"{asset:<24} {len(glb_actions):>7} {len(covered):>8} {len(phantom):>4} {len(diverge):>8}")
        if verbose:
            for a in sorted(glb_actions - covered):
                print(f"    漏测: {a}（GLB {glb[a]['worst_edge_mm']:.1f}mm / over {glb[a]['edges_over_gate']} 边）")
            for a in sorted(phantom):
                print(f"    幻影: {a}（blend {blend[a]['max_mm']:.1f}mm，GLB 无此动作名）")
            for a, bm, gm in diverge:
                print(f"    偏差: {a} blend {bm:.1f} vs GLB {gm:.1f} mm")

    print(f"\n== 汇总（S1 = 旧 blend 侧进 asset.json，历史 findings）==")
    print(f"  覆盖率   : {tot_cov}/{tot_glb} —— GLB 动作被 blend 读数覆盖的比例")
    print(f"  幻影动作 : {tot_phantom} —— blend 有读数但交付件里不存在（名字漂移）")
    print(f"  数值不一致: {tot_diverge} —— 两侧都有但差 >10%")
    print(f"\n  S1 偏差（历史 findings，R21-F2 已据此改链）: "
          f"漏测 {tot_glb - tot_cov} 动作 + 幻影 {tot_phantom}"
          f"{'，无偏差' if tot_cov == tot_glb and not tot_phantom else ''}")
    print(f"  S2（现行 DELIVER_CHAIN anim 环 = glb_probe --probe anim）: 真值即读数源")
    print(f"\n注：两侧读数一致的动作（如茉子 afraid 173.26 vs 173.19）说明探针口径同源可比，")
    print(f"    差异纯粹来自「blend 里有什么动作 vs GLB 里导出了什么动作」——正是交付要验的东西。")
    return tot_cov, tot_glb, tot_phantom


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    tot_cov, tot_glb, tot_phantom = run(Path(a.root).resolve(), a.verbose)
    # R38-F64：GLB 侧报告 0 件在盘 = 零覆盖，不能算通过。
    if tot_glb == 0:
        print("\n× 一件 GLB 侧报告都没读到 —— 本测试零覆盖（R38-F64），不能算通过。")
        sys.exit(1)
    # R21-F2 收口（2026-12-04）：S1 偏差是**历史 findings**——deliver 动作环已按本测试
    # 实测改链（DELIVER_CHAIN anim = glb_probe --probe anim，见 rigcheck_tools 注释），
    # 存量账本的 blend 侧读数不会回填，故 S1 差异不该再当闸门（否则 selftest 永远红）。
    # 现在真正要钉的是「链别再退回 blend 侧」——机检回退才判失败：
    from rigcheck_tools import DELIVER_CHAIN
    anim = next((r for r in DELIVER_CHAIN if r["role"] == "anim"), None)
    if anim is None or anim["probe"] != "glb_probe":
        print(f"\n× DELIVER_CHAIN anim 环读数源 = {anim and anim['probe']!r}，"
              f"不是 glb_probe —— R21-F2 修复被回退，交付动作数字又成 blend 假读数。")
        sys.exit(1)
    print("\n✓ GLB 侧报告在盘且 DELIVER_CHAIN anim 环 = glb_probe（R21-F2 修复在位）")
