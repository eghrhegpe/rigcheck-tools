"""test_stage_strategies — 版本链阶段判据对照测试（R21-F1，2026-11-30）

**为什么有它**：status_scan 的 POINTER_MISMATCH 黄旗判据是「版本链没有 ≥S{pointer} 的件」，
而版本链阶段来自 `_stage_of` 文件名关键词（tex→5 / animated→4 / rigged→2）。
茉子实测翻车：S5 贴图成品命名 `matsuri_rigged_v5/6/7`（历史语义=贴图迭代不是绑骨），
被误判 S2 → 黄旗宣称「链里没有 S5 件」，而盘上有、说明.md 还点了名。
同时摸底证明**逐件 GLB 事实也判不了意图**：Tripo 重做线从 S2 件起就带生成端贴图
（unicorn_girl_rigged img=3 是绑骨件、matsuri_tripo_animated img=1 是 S4 动画件），
「img>0 → S5」是假信号。不空谈，拿 12 件真树 + 合成 case 把 4 策略跑一遍对真值。

判据真值 = 「该资产盘上是否存在 ≥S{pointer} 阶段的成品件」（逐件人工核对说明.md + 盘上文件，
台账 R21-F1 记根因）。黄旗只该在真值=否时响。

策略：
  S1 名字链（现行）    ：链里有无 name-stage ≥ pointer 的件
  S2 ev 兜底（拟修）   ：S1 之外，证据集 ev（asset.json images/探针读数）含 pointer 即算有件
  S3 逐件事实兜底      ：S1 之外，盘上存在 img>0 且 anim==0 的「专职贴图件」即算有件
  S4 登记制（上限）    ：asset.json versions 字段人工登记——真值本身，作为对照上限

跑法：
    python _rigcheck\\test_stage_strategies.py            # 真树 12 件
    python _rigcheck\\test_stage_strategies.py --verbose  # 打印每件细节
"""
from __future__ import annotations
import argparse
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
from rigcheck_util import ensure_utf8_stdio   # noqa: E402
ensure_utf8_stdio()

# S1「现行实现」必须是**生产函数本身**（R38-F68）：此前这里复制了一份 _stage_of 的逐字副本，
# 注释还写「修生产时这里必须同步改才绿」——但没有任何东西强制同步，改生产这份副本照旧绿，
# 直到副本自己过期也不会红。改成 import 生产函数：S1 策略的分数从此就是生产的分数。
from infrastructure.registry.status_scan import _stage_of as _name_stage   # noqa: E402

# ── 真值表：资产目录名 → 盘上是否真有 ≥S{pointer} 的成品件（人工核对，非任何策略输出）──
# 核对依据：说明.md 原文 + 绑定成品/ 盘上文件 + glbchunk 摸底（img/anim/skin 计数）。
#   茉子 pointer=5：matsuri_rigged_v5/6/7 是 stageG/stageI 贴图成品（说明.md:103 点名 v7）→ True
#   其余 PASS 件 pointer 与链一致（丛雨/芦花 textured 在链；芳乃/小春/莲/双独角兽 animated 在链）→ True
#   4 件 S1 资产无 asset.json，黄旗块根本不跑 → None（不参与判定）
HAS_FILE_AT_POINTER = {
    "千恋万花-丛雨": True, "千恋万花-常陆茉子": True, "千恋万花-朝武芳乃": True,
    "千恋万花-鞍马小春": True, "千恋万花-马庭芦花": True, "战舰少女-独角兽": True,
    "永不枯萎的世界与终焉之花-莲": True, "碧蓝航线-独角兽": True,
    "千恋万花-蕾娜": None, "樱花云-所长": None,
    "闪耀星骑士-百可花": None, "闪耀星骑士-静羽-心愿": None,
}


def glb_facts_head(glb: Path) -> tuple[int, int]:
    """只读 GLB 的 JSON chunk（不吞 BIN）：返回 (images, animations) 计数。"""
    with open(glb, "rb") as f:
        hdr = f.read(20)
        if len(hdr) < 20 or struct.unpack("<I", hdr[:4])[0] != 0x46546C67:
            return 0, 0
        json_len = struct.unpack("<I", hdr[12:16])[0]
        js = f.read(json_len)
    try:
        j = json.loads(js)
    except Exception:
        return 0, 0
    return len(j.get("images", [])), len(j.get("animations", []))


def load_real_tree(root: Path):
    """从 status.json + 盘上取每件的 (pointer, ev, name链, 专职贴图件存在?, 登记versions)。"""
    st = json.loads((root / "_rigcheck/reports/status.json").read_text(encoding="utf-8"))
    out = {}
    for a in st["assets"]:
        d = a["dir"]
        if d not in HAS_FILE_AT_POINTER:
            continue
        ptr, ev = a.get("pointer"), set(a.get("evidence") or [])
        names = [v["name"] for v in a.get("versions") or []]
        bound = root / d / "绑定成品"
        dedicated_tex = False
        if bound.is_dir():
            for g in bound.glob("*.glb"):
                img, anim = glb_facts_head(g)
                if img > 0 and anim == 0:
                    dedicated_tex = True
                    break
        aj = root / d / "asset.json"
        reg = False
        if aj.is_file():
            regstages = [v.get("stage", 0) for v in
                         (json.loads(aj.read_text(encoding="utf-8")).get("versions") or [])]
            reg = bool(regstages) and max(regstages) >= (ptr or 0)
        out[d] = dict(ptr=ptr, ev=ev, names=names, dedicated_tex=dedicated_tex,
                      reg=reg, has_json=aj.is_file())
    return out


def s1_name(c):
    return any(_name_stage(n) >= c["ptr"] for n in c["names"])


def s2_ev(c):
    return s1_name(c) or c["ptr"] in c["ev"]


def s3_facts(c):
    return s1_name(c) or c["dedicated_tex"]


def s4_registry(c):
    return c["reg"]


STRATS = {"S1 名字链(现行)": s1_name, "S2 ev兜底(拟修)": s2_ev,
          "S3 事实兜底": s3_facts, "S4 登记制(上限)": s4_registry}

# ── 合成 case：真树只有茉子一个反例，边界要靠合成撑 ──
# 每个 case = (pointer, name链, ev, 专职贴图件, 登记stages, 真值)
SYNTH = {
    "A 茉子式:贴图件名rigged": (5, ["x_animated", "x_rigged_v7"], {2, 4, 5}, True, [5], True),
    "B 真缺S5:只有动画件":     (5, ["x_animated"], {2, 4}, False, [], False),
    "C 指针件带生成贴图,无专职贴图件": (5, ["x_tripo_animated"], {2, 4, 5}, False, [], True),
    # C 真值=有件：贴图已在指针件上（小春「PBR 直用」先例），S1 漏、S2 救、S3 漏（保守过头）、S4 看登记
    "D 链含textured正常S5":    (5, ["x_animated", "x_textured"], {2, 4}, False, [], True),
    "E S4声称,链有S5件":       (4, ["x_textured"], {2, 4, 5}, True, [5], True),
    # E 真值=有件（链里 textured ≥4）；各策略都该 True，测不误杀
}


def run(root: Path, verbose=False):
    tree = load_real_tree(root)
    rows = []
    for d, c in sorted(tree.items()):
        if c["ptr"] is None or not c["has_json"]:
            rows.append((d, None))   # 黄旗块不跑，不参与判定
            continue
        rows.append((d, c))
    print(f"真树对照：{len(rows)} 件（判据=「链里有无 ≥S{{pointer}} 件」，真值人工核对）\n")
    hdr = "资产".ljust(22) + "ptr " + " ".join(f"{k[:13]:<13}" for k in STRATS)
    print(hdr); print("-" * len(hdr))
    score = {k: 0 for k in STRATS}
    n = 0
    for d, c in rows:
        if c is None:
            continue
        truth = HAS_FILE_AT_POINTER[d]
        n += 1
        row = d[:20].ljust(22) + f"S{c['ptr']} "
        for k, fn in STRATS.items():
            got = fn(c)
            ok = got == truth
            score[k] += ok
            row += (("✓" if ok else "✗") + f"{got!s:<5}").ljust(14) + " "
        print(row + f"(真值 {truth})")
        if verbose:
            print(f"    ev={sorted(c['ev'])} names={c['names']} 专职贴图件={c['dedicated_tex']}")

    print("\n合成 case：")
    print(hdr); print("-" * len(hdr))
    for label, (ptr, names, ev, dtex, reg, truth) in SYNTH.items():
        c = dict(ptr=ptr, names=names, ev=ev, dedicated_tex=dtex,
                 reg=bool(reg) and max(reg) >= ptr, has_json=True)
        n += 1
        row = label[:20].ljust(22) + f"S{ptr} "
        for k, fn in STRATS.items():
            got = fn(c)
            ok = got == truth
            score[k] += ok
            row += (("✓" if ok else "✗") + f"{got!s:<5}").ljust(14) + " "
        print(row + f"(真值 {truth})")

    print("\n== 判定 ==")
    for k in STRATS:
        print(f"  {k:<16} {score[k]}/{n}")
    print("\n注：S4 登记制在真树上全灭（asset.json versions 无人写=空），它是**上限不是现状**；")
    print("    真树唯一反例茉子由 S2 救回；S3 在合成 C 上保守过头（贴图已在指针件仍判无件）。")
    return score


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=str(HERE.parent))   # 主仓根：testrun 以 _rigcheck 为 cwd 跑，默认 "." 会拼成 _rigcheck/_rigcheck
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    score = run(Path(a.root).resolve(), a.verbose)
    # R38-F63：原版丢弃 run() 返回值 ⇒ 全灭也退 0、selftest 打 ✓（本文件 0 个 assert）。
    # 与 test_variant_scan 同族：真树若全部 0，先怀疑树形/策略不匹配，不是「策略都不行」。
    if not score or sum(score.values()) == 0:
        print("\n× 真树上所有策略全 0 —— 检查资产是否已服装层化而策略仍在资产根找 `生成源*`。")
        sys.exit(1)
