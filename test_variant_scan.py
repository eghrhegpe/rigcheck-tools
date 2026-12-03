"""test_variant_scan — 「生成源里哪些 .obj 算变体」的多策略对照测试（R19，2026-11-30）

**为什么有它**：R18-F1 把 `_has_mesh_dirs` 从「只扫一层」改成「生成源整棵 rglob」，
修好了 8 件资产的 obj_count=0，但莲暴露新病：`智能网格/3-拆件/_split/arms.obj` 等
**分件**被当变体数进去（obj_count=7，真值 1）。rglob 太宽、一层直扫太窄，
到底该按什么口径数「整模变体」——不空谈，拿 12 件真树 + 莲脏结构 + 模拟迁移后三种输入，
把 5 个候选策略跑一遍对真值，看谁全过、谁在什么情况下崩。

判据（真值 = 该资产「整模生成件」的个数，逐件人工核对，见 docs/148 §七 + 盘上结构）：
  分件（arms/face/hair/legs/lining/outfit 等）与工序中间件**不算变体**。

用法：
    python _rigcheck\\test_variant_scan.py            # 跑对照表 + 判定
    python _rigcheck\\test_variant_scan.py --verbose  # 打印每策略每资产命中的文件
"""
from __future__ import annotations
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from rigcheck_util import ensure_utf8_stdio, asset_dir_candidates   # noqa: E402  (docs/143 修复 #6)
ensure_utf8_stdio()

# ── 真值表：资产目录名 → 期望「整模变体 obj」个数 ──────────────────────────
# 来源：docs/148 §七映射表 + 盘上实际结构逐件核对。
# 莲：真源是 原始/ 的三角面 glb；智能网格/ 下的 .obj 只有 1 个整模（莲-水手服2 (1).obj）。
#     （建表时 3-拆件/_split/ 还有 6 个分件；11-30 已从生成源删除，取证留 .work/split_check/，
#      真值不变=1，合成 case C 仍保留 _split 脏结构测策略鲁棒性。）
GROUND_TRUTH = {
    "千恋万花-丛雨": 4, "千恋万花-常陆茉子": 4, "千恋万花-朝武芳乃": 4,
    "千恋万花-蕾娜": 1, "千恋万花-鞍马小春": 1, "千恋万花-马庭芦花": 4,
    "战舰少女-独角兽": 4, "樱花云-所长": 1, "永不枯萎的世界与终焉之花-莲": 1,
    "碧蓝航线-独角兽": 4, "闪耀星骑士-百可花": 2, "闪耀星骑士-静羽-心愿": 1,
}

# 分件名 token（莲 _split/ 实测；跨壳体件，非整模）
PART_TOKENS = ("arms", "face", "hair", "legs", "lining", "outfit", "body",
               "hand", "finger", "sleeve", "skirt", "shoe")
# 生成端真实选项名（docs/002 §11.1.1 层二，贴生成界面不自创）
OPTION_DIRS = {"智能网格", "高精度", "原始"}


def _src_dirs(asset: Path):
    return [p for p in asset.iterdir()
            if p.is_dir() and (p.name == "生成源" or p.name.startswith("生成源"))]


# ── 5 个候选策略：返回该资产「整模变体」obj 列表 ───────────────────────────
def s1_rglob_all(asset: Path):
    """R18 现修：生成源整棵 rglob，不管深度/名字。"""
    out = []
    for sd in _src_dirs(asset):
        out += [f for f in sd.rglob("*.obj") if f.is_file()]
    return out


def s2_depth_cap(asset: Path, cap: int = 2):
    """限深度：只认 生成源/ 下 ≤cap 层的 obj（选项/文件=1，选项/vN/文件=2；3-拆件/_split/文件=3 排除）。"""
    out = []
    for sd in _src_dirs(asset):
        for f in sd.rglob("*.obj"):
            if f.is_file() and len(f.relative_to(sd).parts) <= cap:
                out.append(f)
    return out


def s3_option_only(asset: Path):
    """只认标准选项目录（智能网格/高精度/原始）+ 生成源根扁平；非选项子目录（3-拆件/4-UV）整棵忽略。"""
    out = []
    for sd in _src_dirs(asset):
        for f in sd.rglob("*.obj"):
            if not f.is_file():
                continue
            parts = f.relative_to(sd).parts
            # 扁平（parts[0] 是文件本身）或 选项/... → 认；否则选项名不是标准三选项 → 不认
            if len(parts) == 1 or parts[0] in OPTION_DIRS:
                out.append(f)
    return out


def s4_exclude_split(asset: Path):
    """rglob 全收，但路径含 _split 的排除（分件夹约定名）。
    R20-F1：判 _split 只看**生成源以下**的分量（relative_to(sd)），不看绝对路径全分量——
    仓库/父目录名恰好含 _split 时不误杀（生产实现 status_scan._mesh_files 同口径）。"""
    out = []
    for sd in _src_dirs(asset):
        for f in sd.rglob("*.obj"):
            if f.is_file() and "_split" not in f.relative_to(sd).parts:
                out.append(f)
    return out


def s5_no_part_name(asset: Path):
    """rglob 全收，但文件名命中分件 token 的排除。"""
    out = []
    for sd in _src_dirs(asset):
        for f in sd.rglob("*.obj"):
            stem = f.stem.lower()
            if f.is_file() and not any(t in stem for t in PART_TOKENS):
                out.append(f)
    return out


STRATEGIES = {
    "S1 rglob全收(R18现修)": s1_rglob_all,
    "S2 限深≤2层": s2_depth_cap,
    "S3 只认选项目录": s3_option_only,
    "S4 排除_split": s4_exclude_split,
    "S5 排除分件名": s5_no_part_name,
}


def run(root: Path, verbose=False):
    assets = sorted(p for p in root.iterdir()
                    if p.is_dir() and p.name in GROUND_TRUTH)
    # R19-F4：防「假全过」——--root 指错（如指到 _rigcheck/）时 0 件命中，
    # 每策略 0/0 会打印「全过」。真树对照必须全量在场，缺一件就报错退出。
    if len(assets) < len(GROUND_TRUTH):
        miss = sorted(set(GROUND_TRUTH) - {a.name for a in assets})
        print(f"× root={root} 只命中 {len(assets)}/{len(GROUND_TRUTH)} 件真树，"
              f"缺: {', '.join(miss)}\n  → 请在仓库根跑：python _rigcheck\\test_variant_scan.py")
        raise SystemExit(2)
    print(f"对照测试：{len(assets)} 件真树，5 策略 × 整模变体计数\n")
    hdr = "资产".ljust(20) + "真值 " + " ".join(f"{k[:14]:<14}" for k in STRATEGIES)
    print(hdr)
    print("-" * len(hdr))
    score = {k: 0 for k in STRATEGIES}
    fail = {k: [] for k in STRATEGIES}
    for a in assets:
        gt = GROUND_TRUTH[a.name]
        row = a.name[:18].ljust(20) + f"{gt:<4} "
        for k, fn in STRATEGIES.items():
            got = len(fn(a))
            ok = (got == gt)
            score[k] += ok
            if not ok:
                fail[k].append(f"{a.name}({got}≠{gt})")
            row += (f"✓{got}" if ok else f"✗{got}").ljust(14) + " "
        print(row)
        if verbose:
            for k, fn in STRATEGIES.items():
                print(f"    {k}: {[f.name for f in fn(a)]}")
    print("\n== 判定 ==")
    for k in STRATEGIES:
        n = len(assets)
        verdict = "全过" if score[k] == n else f"{score[k]}/{n}"
        print(f"  {k:<22} {verdict}" + (f"  崩于: {', '.join(fail[k])}" if fail[k] else ""))
    return score, fail


def run_synthetic(root: Path):
    """在临时目录搭一棵「规范 v3 + 脏结构」fixture，测各策略对**未来树**的鲁棒性，
    不碰真树。覆盖三种关键形态：
      A 规范四变体：生成源（x）/智能网格/v1..v4/ 各 1 obj → 真值 4
      B 扁平四变体：生成源（x）/智能网格/ 4 obj（现状）→ 真值 4
      C 莲式脏结构：智能网格/3-拆件/_split/{arms,face}.obj + 1 整模 → 真值 1
      D 高精度混流：生成源（x）/{智能网格/2obj, 高精度/1obj} → 真值 3（都算生成件）
    """
    import tempfile
    print("\n== 合成 fixture（规范/脏结构，测前瞻鲁棒性）==")
    cases = {
        "A 规范v1..v4": (["生成源（t）/智能网格/v1/m.obj", "生成源（t）/智能网格/v2/m.obj",
                          "生成源（t）/智能网格/v3/m.obj", "生成源（t）/智能网格/v4/m.obj"], 4),
        "B 扁平四变体": (["生成源（t）/智能网格/m1.obj", "生成源（t）/智能网格/m2.obj",
                          "生成源（t）/智能网格/m3.obj", "生成源（t）/智能网格/m4.obj"], 4),
        "C 莲式脏结构": (["生成源（t）/智能网格/3-拆件/_split/arms.obj",
                          "生成源（t）/智能网格/3-拆件/_split/face.obj",
                          "生成源（t）/智能网格/3-拆件/full.obj"], 1),
        "D 高精度混流": (["生成源（t）/智能网格/a.obj", "生成源（t）/智能网格/b.obj",
                          "生成源（t）/高精度/c.obj"], 3),
        # E：分件用中文名（不在 PART_TOKENS，但在 _split 夹）→ 测 S5 的 token 表漏网
        "E 中文分件名": (["生成源（t）/智能网格/3-拆件/_split/左臂.obj",
                          "生成源（t）/智能网格/3-拆件/_split/头发.obj",
                          "生成源（t）/智能网格/3-拆件/full.obj"], 1),
        # F：整模恰好叫 body（命中 token 表）→ 测 S5 误杀真整模
        "F 整模名撞token": (["生成源（t）/智能网格/角色body.obj"], 1),
    }
    hdr = "case".ljust(16) + "真值 " + " ".join(f"{k[:12]:<12}" for k in STRATEGIES)
    print(hdr); print("-" * len(hdr))
    score = {k: 0 for k in STRATEGIES}
    for label, (files, gt) in cases.items():
        with tempfile.TemporaryDirectory() as td:
            a = Path(td) / "测试资产"
            for rel in files:
                fp = a / rel
                fp.parent.mkdir(parents=True, exist_ok=True)
                fp.write_text("o")
            row = label[:14].ljust(16) + f"{gt:<4} "
            for k, fn in STRATEGIES.items():
                got = len(fn(a)); ok = got == gt
                score[k] += ok
                row += (f"✓{got}" if ok else f"✗{got}").ljust(12) + " "
            print(row)
    print("\n  合成判定:", " | ".join(f"{k}={score[k]}/{len(cases)}" for k in STRATEGIES))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    root = Path(a.root).resolve()
    # 六仓迁移 + 账本搬家（2026-12-03）：真树（生成源等不变量）住 rigcheck-assets，
    # 账本权威已移 rigcheck-dist——探测根不能再拿 asset.json 在不在判（assets 侧账已删）。
    # 改按「候选根里哪个住着真值表资产目录」选根（asset_dir_candidates 单源跨三仓）。
    if not any((root / n).is_dir() for n in list(GROUND_TRUTH)[:3]):
        for base in asset_dir_candidates(root):
            if any((base / n).is_dir() for n in list(GROUND_TRUTH)[:3]):
                root = base
                break
    score, fail = run(root, a.verbose)
    run_synthetic(root)
    # R38-F63：本测试原先把 run() 的返回值整个丢掉 ⇒ 判定全 0 也退 0、selftest 打 ✓。
    # 2026-12-03 实测：真树 12 件 × 5 策略 = 60 格**全部 0**（资产已服装层化，
    # 而本文件内置的策略只扫资产根的 `生成源*`；生产扫描器两种形状都吃）——
    # 一个结构性回归就这样在「✓ 通过」后面躺了不知多久。故补两条出口：
    if not score:
        sys.exit(2)
    if sum(score.values()) == 0:
        print("\n× 真树上 5 个策略全部收 0 件 —— 不是「策略都不行」，是树形与策略不匹配"
              "（检查资产是否已改成 服装层/ 结构，而策略仍在资产根找 `生成源*`）。")
        sys.exit(1)
